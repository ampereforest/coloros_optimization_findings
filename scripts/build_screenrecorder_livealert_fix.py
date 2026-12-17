#!/usr/bin/env python3
"""Build OplusScreenRecorder Live-Alerts Fix APK (v2.4, versionCode 170006009).

Replaces the dead-end UMS/NotificationManager "Indicator location" jump (broken by OCS
authResultCode=1002 after re-signing OplusScreenRecorder.apk) with a native COUI bottom-sheet
chooser ("Live Alerts" default vs "Floating Window", persisted in Settings.System
`recording_settings_indicator_live_update`).

In Live Alerts mode:
  - Suppresses the stock FloatView with a leak-free `LiveIndicator` (preserves selfie camera).
  - When `NotificationManager.canPostPromotedNotifications()` is true (normal boot / upgrade),
    posts an Android 17 promoted `Notification.MetricStyle` Live Update (`liveAlertShowFlag=7`,
    3 controls: Pause/Resume, Microphone, Done; no OCS/UMS/cloud allowlist required).
  - When `NotificationManager.canPostPromotedNotifications()` is false (immediately after
    `pm uninstall-system-updates` + `pm clear` before a reboot, when `AppOpsService.resetAllModes`
    wipes `POST_PROMOTED_NOTIFICATIONS` and `OplusNotificationPromotedController` has not re-run),
    falls back to ongoing `Notification.CallStyle.forOngoingCall` (`callType=2`, `liveAlertShowFlag=1`)
    with `android.hangUpIntent` stripped post-build, `[Pause, Done, Microphone]` in user slots 1-3,
    and `oplus_key_action_type=1` + `oplus_bg_color=0x36B0B0B0` so the expanded capsule card renders
    clean bright-white `[Pause/Resume] [Done]` on frosted glass and the notification shade renders
    `[Pause] [Done] [Microphone]` with zero End-Call icon and zero "Hang up" button in Light & Dark modes.
  - Draws a capsule-only coral-red recording dot (`#FF6C61`, 96x96 transparent bitmap) in
    `extras["oplus_small_icon"]` while leaving app/launcher/QS icons 100% stock.
  - Adds a 3rd notification action (Microphone) wired through the stock non-exported
    `NotificationControlMonitor` (`oplus.intent.action.RECORD_MIC_CLICK`) to toggle only the
    mic AudioRecord (`e0.R()` + `RecordEventType.z`) with zero video encoder restart.

APK delta vs base (v17.6.6, vc 170006006):
  - `classes.dex`, `classes2.dex`, `resources.arsc`, `res/`: byte-identical (preserves RROs).
  - `AndroidManifest.xml`: 4-byte `android:versionCode` bump (170006006 -> 170006009), same size.
  - `classes3.dex`: 7 smali hooks across 4 classes (5 `.smali` files), reassembled with `smali -a 35`.
  - `classes4.dex`: compiled from `src/screenrecorder-livealert/src/` against Android 17
    `android.jar` + compile-only `stubs/` (stubs are never packaged).

Requirements: `baksmali`, `smali`, `javac`, `d8`, `zipalign`, `apksigner`, `aapt2`, and Android
API 37 `android.jar` (via CLI flags, `ANDROID_HOME`/`ANDROID_SDK_ROOT`, or `PATH`).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ANDROID_VERSION_CODE_ATTR = 0x0101021B
TYPE_INT_DEC = 0x10

LUM = "Lcom/oplus/screenrecorder/liveupdate/LiveUpdateMode;"
LIND = "Lcom/oplus/screenrecorder/liveupdate/LiveIndicator;"
SIG_RE = re.compile(r"^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$", re.I)

M0_H0_RE = re.compile(
    r"(    iget-object p1, p0, Lcom/oplus/screenrecorder/setting/m0;->b0:"
    r"Lcom/coui/appcompat/preference/COUIJumpPreference;\n\n"
    r"(?:    \.line \d+\n)*)"
    r"(    if-eqz p4, :cond_[0-9a-f]+\n)"
)

NCM_B_RE = re.compile(
    r'(    const-string v1, "oplus\.intent\.action\.RECORD_RIGHT_CLICK"\n\n'
    r"(?:    \.line \d+\n)*"
    r"    invoke-virtual \{v0, v1\}, Landroid/content/IntentFilter;->addAction\(Ljava/lang/String;\)V\n)"
)

F_METHOD_NEW = f""".method private final f()Landroid/app/Notification;
    .registers 5

    iget-object v2, p0, Ld7/m;->h:Ls/h$c;

    invoke-static {{}}, Ljava/lang/System;->currentTimeMillis()J

    move-result-wide v0

    invoke-virtual {{v2, v0, v1}}, Ls/h$c;->s(J)Ls/h$c;

    move-result-object v2

    sget-object v0, Ld7/h;->a:Ld7/h;

    invoke-virtual {{v0}}, Ld7/h;->m()Landroid/os/Bundle;

    move-result-object v0

    invoke-virtual {{v2, v0}}, Ls/h$c;->a(Landroid/os/Bundle;)Ls/h$c;

    move-result-object v2

    invoke-virtual {{v2}}, Ls/h$c;->b()Landroid/app/Notification;

    move-result-object v2

    const-string v0, "build(...)"

    invoke-static {{v2, v0}}, Lkotlin/jvm/internal/h;->e(Ljava/lang/Object;Ljava/lang/String;)V

    iget-object v0, p0, Ld7/m;->a:Landroid/content/Context;

    iget v1, p0, Ld7/m;->f:I

    invoke-static {{v0, v2, v1}}, {LUM}->transform(Landroid/content/Context;Landroid/app/Notification;I)Landroid/app/Notification;

    move-result-object v2

    return-object v2
.end method"""

F_METHOD_OLD_RE = re.compile(
    r"^\.method private final f\(\)Landroid/app/Notification;\n.*?^\.end method",
    re.S | re.M,
)
F_METHOD_OLD_CALLS = [
    "iget-object p0, p0, Ld7/m;->h:Ls/h$c;",
    "invoke-virtual {p0, v0, v1}, Ls/h$c;->s(J)Ls/h$c;",
    "invoke-virtual {v0}, Ld7/h;->m()Landroid/os/Bundle;",
    "invoke-virtual {p0, v0}, Ls/h$c;->a(Landroid/os/Bundle;)Ls/h$c;",
    "invoke-virtual {p0}, Ls/h$c;->b()Landroid/app/Notification;",
    'const-string v0, "build(...)"',
    "return-object p0",
]


def run(cmd: list[str], env: dict[str, str]) -> str:
    print("+", " ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd)), flush=True)
    res = subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
    return "\n".join(
        line for line in (res.stdout + res.stderr).splitlines() if not line.startswith("Picked up")
    )


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def replace_once(text: str, old: str, new: str, where: str) -> str:
    count = text.count(old)
    assert count == 1, f"{where}: anchor found {count}x, expected 1"
    return text.replace(old, new)


def insert_after_registers(text: str, method_header: str, registers: str, code: str, where: str) -> str:
    return replace_once(
        text,
        f"{method_header}\n    {registers}\n",
        f"{method_header}\n    {registers}\n\n{code}",
        where,
    )


def patch_m0(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # 1. h0(): drive row assignment text from LiveUpdateMode.isLive() instead of dead UMS switch.
    matches = list(M0_H0_RE.finditer(text))
    assert len(matches) == 1, f"m0.h0: anchor found {len(matches)}x, expected 1"
    m = matches[0]
    hook = (
        f"{m.group(1)}"
        "    invoke-virtual {p0}, Landroidx/fragment/app/Fragment;->getContext()Landroid/content/Context;\n\n"
        "    move-result-object p4\n\n"
        f"    invoke-static {{p4}}, {LUM}->isLive(Landroid/content/Context;)Z\n\n"
        "    move-result p4\n\n"
        f"{m.group(2)}"
    )
    text = text[: m.start()] + hook + text[m.end() :]
    # 2. e(): open the native COUI chooser instead of the dead-end NotificationManager jump.
    text = replace_once(
        text,
        "    invoke-static {p0}, Lcom/oplus/screenrecorder/common/m;->c(Landroid/app/Activity;)V\n",
        f"    invoke-static {{p0, v0}}, {LUM}->showChooser(Landroid/app/Activity;"
        "Lcom/coui/appcompat/preference/COUIPreference;)V\n",
        "m0.e",
    )
    path.write_text(text, encoding="utf-8")


def patch_q1(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # 3. F(): in Live mode return leak-free LiveIndicator (no FloatView) before stock branches.
    text = insert_after_registers(
        text,
        ".method protected F()Lcom/oplus/screenrecorder/floatwindow/view/f0;",
        ".registers 4",
        "    invoke-virtual {p0}, Lcom/oplus/screenrecorder/floatwindow/view/e;->K()Landroid/content/Context;\n\n"
        "    move-result-object v0\n\n"
        f"    invoke-static {{v0}}, {LUM}->isLive(Landroid/content/Context;)Z\n\n"
        "    move-result v1\n\n"
        "    if-eqz v1, :live_update_off\n\n"
        f"    new-instance v1, {LIND}\n\n"
        "    new-instance v2, Lcom/oplus/screenrecorder/floatwindow/view/l1;\n\n"
        "    invoke-direct {v2, p0}, Lcom/oplus/screenrecorder/floatwindow/view/l1;-><init>"
        "(Lcom/oplus/screenrecorder/floatwindow/view/q1;)V\n\n"
        f"    invoke-direct {{v1, v0, v2}}, {LIND}-><init>(Landroid/content/Context;Lp9/l;)V\n\n"
        "    return-object v1\n\n"
        "    :live_update_off\n",
        "q1.F",
    )
    path.write_text(text, encoding="utf-8")


def patch_d7_m(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # 4. f(): preserve stock Notification build sequence (shifted regs so `this` survives), then transform().
    matches = F_METHOD_OLD_RE.findall(text)
    assert len(matches) == 1, f"d7/m.f: found {len(matches)}x"
    old = matches[0]
    for call in F_METHOD_OLD_CALLS:
        assert call in old, f"d7/m.f: stock body changed, missing {call!r}"
    assert old.count("invoke-") == 6, "d7/m.f: unexpected extra calls in stock body"
    text = text.replace(old, F_METHOD_NEW)
    # 5. w(ZJJJ): pass timer state to LiveUpdateMode.onTime() at method entry.
    text = insert_after_registers(
        text,
        ".method public final w(ZJJJ)V",
        ".registers 11",
        f"    invoke-static/range {{p1 .. p7}}, {LUM}->onTime(ZJJJ)V\n",
        "d7/m.w",
    )
    path.write_text(text, encoding="utf-8")


def patch_notification_monitor(smali_dir: Path) -> None:
    mon = smali_dir / "com/oplus/screenrecorder/floatwindow/monitor/NotificationControlMonitor.smali"
    text = mon.read_text(encoding="utf-8")
    # 6. b(): register RECORD_MIC_CLICK on the existing RECEIVER_NOT_EXPORTED (0x4) filter.
    matches = list(NCM_B_RE.finditer(text))
    assert len(matches) == 1, f"NotificationControlMonitor.b: anchor found {len(matches)}x, expected 1"
    m = matches[0]
    addition = (
        f"{m.group(1)}\n"
        '    const-string v1, "oplus.intent.action.RECORD_MIC_CLICK"\n\n'
        "    invoke-virtual {v0, v1}, Landroid/content/IntentFilter;->addAction(Ljava/lang/String;)V\n"
    )
    text = text[: m.start()] + addition + text[m.end() :]
    assert "const/4 v2, 0x4\n" in text, "NotificationControlMonitor.b: receiver flag is no longer RECEIVER_NOT_EXPORTED"
    mon.write_text(text, encoding="utf-8")
    # 7. mReceiver$1.onReceive(): hand off to LiveUpdateMode; true -> early return.
    rcv = mon.with_name("NotificationControlMonitor$mReceiver$1.smali")
    rcv_text = insert_after_registers(
        rcv.read_text(encoding="utf-8"),
        ".method public onReceive(Landroid/content/Context;Landroid/content/Intent;)V",
        ".registers 4",
        f"    invoke-static {{p1, p2}}, {LUM}->onControlBroadcast(Landroid/content/Context;Landroid/content/Intent;)Z\n\n"
        "    move-result v0\n\n"
        "    if-eqz v0, :live_update_not_ours\n\n"
        "    return-void\n\n"
        "    :live_update_not_ours\n",
        "mReceiver$1.onReceive",
    )
    rcv.write_text(rcv_text, encoding="utf-8")


def patch_manifest(axml: bytes, base_vc: int, new_vc: int) -> bytes:
    """Rewrite 4-byte android:versionCode of <manifest> in binary AXML; nothing else moves."""
    data = bytearray(axml)
    assert struct.unpack_from("<HHI", data, 0) == (0x0003, 8, len(data)), "not a binary XML document"
    pool_type, pool_hdr, pool_size = struct.unpack_from("<HHI", data, 8)
    assert pool_type == 0x0001
    count, _, flags, strings_start, _ = struct.unpack_from("<IIIII", data, 16)
    offsets = struct.unpack_from(f"<{count}I", data, 8 + pool_hdr)

    def string(index: int) -> str:
        pos = 8 + strings_start + offsets[index]
        if flags & 0x100:
            pos += 2 if data[pos] & 0x80 else 1
            length = data[pos]
            if length & 0x80:
                length = ((length & 0x7F) << 8) | data[pos + 1]
                pos += 1
            return bytes(data[pos + 1 : pos + 1 + length]).decode("utf-8")
        length = struct.unpack_from("<H", data, pos)[0]
        return bytes(data[pos + 2 : pos + 2 + 2 * length]).decode("utf-16-le")

    off = 8 + pool_size
    res_type, _, res_size = struct.unpack_from("<HHI", data, off)
    assert res_type == 0x0180, "resource map missing"
    res_ids = struct.unpack_from(f"<{(res_size - 8) // 4}I", data, off + 8)
    off += res_size
    while off < len(data):
        chunk_type, _, chunk_size = struct.unpack_from("<HHI", data, off)
        if chunk_type == 0x0102:
            _, name, attr_start, attr_size, attr_count = struct.unpack_from("<iiHHH", data, off + 16)
            if string(name) == "manifest":
                for k in range(attr_count):
                    attr = off + 16 + attr_start + k * attr_size
                    _, attr_name, raw, _, _, value_type, value = struct.unpack_from("<iiiHBBI", data, attr)
                    if attr_name < len(res_ids) and res_ids[attr_name] == ANDROID_VERSION_CODE_ATTR:
                        assert (raw, value_type, value) == (-1, TYPE_INT_DEC, base_vc), (raw, value_type, value)
                        struct.pack_into("<I", data, attr + 16, new_vc)
                        return bytes(data)
                raise AssertionError("<manifest> has no android:versionCode")
        off += chunk_size
    raise AssertionError("<manifest> element not found")


def resolve_android_jar(explicit: Path | None) -> Path:
    if explicit:
        return explicit
    env_jar = os.environ.get("ANDROID_JAR")
    if env_jar:
        return Path(env_jar)
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(var)
        if sdk:
            candidates = sorted(Path(sdk).glob("platforms/android-37*/android.jar"), reverse=True)
            if candidates:
                return candidates[0]
    raise SystemExit("Pass --android-jar (API 37 android.jar) or set ANDROID_JAR / ANDROID_HOME")


def resolve_bt_tool(explicit: str | None, build_tools: Path | None, name: str) -> str:
    if explicit:
        return explicit
    if build_tools:
        cand = build_tools / name
        if cand.is_file():
            return str(cand)
    for var in ("ANDROID_BUILD_TOOLS",):
        bt = os.environ.get(var)
        if bt and (Path(bt) / name).is_file():
            return str(Path(bt) / name)
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(var)
        if sdk:
            cands = sorted(Path(sdk).glob(f"build-tools/*/{name}"), reverse=True)
            if cands:
                return str(cands[0])
    return name


def build_classes4(
    src_dir: Path,
    stubs_dir: Path,
    android_jar: Path,
    javac: str,
    d8: str,
    build_dir: Path,
    env: dict[str, str],
) -> Path:
    stub_cls, cls, dex = build_dir / "stubcls", build_dir / "cls", build_dir / "dex4"
    for d in (stub_cls, cls, dex):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    stubs = sorted(str(p) for p in stubs_dir.rglob("*.java"))
    srcs = sorted(str(p) for p in src_dir.rglob("*.java"))
    assert stubs and srcs, f"Missing Java files in {src_dir} or {stubs_dir}"
    common = [javac, "-nowarn", "-source", "8", "-target", "8", "-bootclasspath", str(android_jar)]
    run(common + ["-d", str(stub_cls)] + stubs, env)
    run(common + ["-cp", str(stub_cls), "-d", str(cls)] + srcs, env)
    classes = sorted(str(p) for p in cls.rglob("*.class"))
    run(
        [
            d8,
            "--release",
            "--min-api",
            "31",
            "--lib",
            str(android_jar),
            "--classpath",
            str(stub_cls),
            "--output",
            str(dex),
        ]
        + classes,
        env,
    )
    return dex / "classes.dex"


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent.parent
    default_root = repo_root / "src/screenrecorder-livealert"

    ap = argparse.ArgumentParser(description="Build OplusScreenRecorder Live-Alerts Fix APK (v2.4).")
    ap.add_argument("--in-apk", type=Path, required=True, help="Base OplusScreenRecorder.apk (vc 170006006)")
    ap.add_argument("--out-apk", type=Path, required=True, help="Output APK path")
    ap.add_argument("--src-dir", type=Path, default=default_root / "src", help="Java source directory")
    ap.add_argument("--stubs-dir", type=Path, default=default_root / "stubs", help="Compile-only stubs directory")
    ap.add_argument("--work-dir", type=Path, default=None, help="Scratch directory (defaults to mkdtemp in TMPDIR)")
    ap.add_argument("--android-jar", type=Path, default=None, help="Android API 37 android.jar")
    ap.add_argument("--build-tools", type=Path, default=None, help="Android SDK build-tools directory")
    ap.add_argument("--baksmali", default="baksmali")
    ap.add_argument("--smali", default="smali")
    ap.add_argument("--javac", default="javac")
    ap.add_argument("--d8", default=None)
    ap.add_argument("--zipalign", default=None)
    ap.add_argument("--apksigner", default=None)
    ap.add_argument("--aapt2", default=None)
    ap.add_argument("--no-debug-info", action="store_true", help="Pass --debug-info false to baksmali")
    ap.add_argument("--base-version-code", type=int, default=170006006)
    ap.add_argument("--version-code", type=int, default=170006009)
    ap.add_argument("--skip-version-bump", action="store_true", help="Leave AndroidManifest.xml unchanged")
    ap.add_argument("--expected-in-sha256", default=None, help="Optional SHA-256 check for --in-apk")
    ap.add_argument("--keystore", type=Path, default=os.environ.get("SR_KEYSTORE"), help="Signing keystore (.p12/.jks)")
    ap.add_argument("--ks-key-alias", default=os.environ.get("SR_KS_KEY_ALIAS"), help="Keystore alias")
    ap.add_argument("--ks-pass", default=os.environ.get("SR_KS_PASS"), help="apksigner --ks-pass value (e.g. file:...)")
    ap.add_argument("--expected-cert-sha256", default=None, help="Optional signer SHA-256 digest check")
    ap.add_argument("--api", type=int, default=35)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    in_apk = args.in_apk.resolve()
    out_apk = args.out_apk.resolve()
    android_jar = resolve_android_jar(args.android_jar)
    d8 = resolve_bt_tool(args.d8, args.build_tools, "d8")
    zipalign = resolve_bt_tool(args.zipalign, args.build_tools, "zipalign")
    apksigner = resolve_bt_tool(args.apksigner, args.build_tools, "apksigner")
    aapt2 = resolve_bt_tool(args.aapt2, args.build_tools, "aapt2")

    if args.expected_in_sha256:
        actual = sha256(in_apk)
        assert actual == args.expected_in_sha256.lower(), f"input SHA-256 mismatch: {actual}"

    build_dir = args.work_dir or Path(tempfile.mkdtemp(prefix="cos_sr_livealert_"))
    build_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("JAVA_TOOL_OPTIONS", "-Xmx4g")

    with zipfile.ZipFile(in_apk) as z:
        names = [i.filename for i in z.infolist()]
        assert "classes4.dex" not in names and "classes3.dex" in names
        (build_dir / "classes3.orig.dex").write_bytes(z.read("classes3.dex"))

    smali_dir = build_dir / "classes3"
    shutil.rmtree(smali_dir, ignore_errors=True)
    baksmali_cmd = [args.baksmali, "d", "-j", str(args.jobs)]
    if args.no_debug_info:
        baksmali_cmd += ["--debug-info", "false"]
    baksmali_cmd += ["-o", str(smali_dir), str(build_dir / "classes3.orig.dex")]
    run(baksmali_cmd, env)

    patch_m0(smali_dir / "com/oplus/screenrecorder/setting/m0.smali")
    patch_q1(smali_dir / "com/oplus/screenrecorder/floatwindow/view/q1.smali")
    patch_d7_m(smali_dir / "d7/m.smali")
    patch_notification_monitor(smali_dir)

    dex3 = build_dir / "classes3.dex"
    run([args.smali, "a", "-a", str(args.api), "-j", str(args.jobs), "-o", str(dex3), str(smali_dir)], env)
    dex4 = build_classes4(args.src_dir, args.stubs_dir, android_jar, args.javac, d8, build_dir, env)

    with zipfile.ZipFile(in_apk) as z:
        raw_manifest = z.read("AndroidManifest.xml")
    manifest = (
        raw_manifest
        if args.skip_version_bump
        else patch_manifest(raw_manifest, args.base_version_code, args.version_code)
    )

    unaligned, aligned = build_dir / "unaligned.apk", build_dir / "aligned.apk"
    with zipfile.ZipFile(in_apk) as zin, zipfile.ZipFile(unaligned, "w") as zout:
        for info in zin.infolist():
            if SIG_RE.match(info.filename):
                continue
            zi = zipfile.ZipInfo(info.filename, date_time=(2009, 1, 1, 0, 0, 0))
            zi.external_attr = info.external_attr
            if info.filename.endswith(".dex") or info.filename == "resources.arsc":
                zi.compress_type = zipfile.ZIP_STORED
            else:
                zi.compress_type = info.compress_type
            if info.filename == "classes3.dex":
                data = dex3.read_bytes()
            elif info.filename == "AndroidManifest.xml":
                data = manifest
            else:
                data = zin.read(info.filename)
            zout.writestr(zi, data)
            if info.filename == "classes3.dex":
                z4 = zipfile.ZipInfo("classes4.dex", date_time=(2009, 1, 1, 0, 0, 0))
                z4.external_attr = info.external_attr
                z4.compress_type = zipfile.ZIP_STORED
                zout.writestr(z4, dex4.read_bytes())

    run([zipalign, "-f", "-P", "16", "4", str(unaligned), str(aligned)], env)
    run([zipalign, "-c", "-P", "16", "4", str(aligned)], env)

    out_apk.parent.mkdir(parents=True, exist_ok=True)
    out_apk.unlink(missing_ok=True)
    if args.keystore:
        sign_cmd = [
            apksigner,
            "sign",
            "--ks",
            str(args.keystore),
            "--v1-signing-enabled",
            "true",
            "--v2-signing-enabled",
            "true",
            "--v3-signing-enabled",
            "true",
            "--min-sdk-version",
            "23",
            "--out",
            str(out_apk),
        ]
        if args.ks_key_alias:
            sign_cmd += ["--ks-key-alias", args.ks_key_alias]
        if args.ks_pass:
            sign_cmd += ["--ks-pass", args.ks_pass]
        sign_cmd.append(str(aligned))
        run(sign_cmd, env)
        Path(str(out_apk) + ".idsig").unlink(missing_ok=True)

        verify = run(
            [apksigner, "verify", "--verbose", "--print-certs", "--min-sdk-version", "23", str(out_apk)],
            env,
        )
        for scheme in (
            "v1 scheme (JAR signing): true",
            "v2 scheme (APK Signature Scheme v2): true",
            "v3 scheme (APK Signature Scheme v3): true",
        ):
            assert scheme in verify, f"signature check failed: {scheme}"
        if args.expected_cert_sha256:
            assert f"certificate SHA-256 digest: {args.expected_cert_sha256.lower()}" in verify, "signer mismatch"
        run([zipalign, "-c", "-P", "16", "4", str(out_apk)], env)
    else:
        shutil.copyfile(aligned, out_apk)

    with zipfile.ZipFile(in_apk) as zin, zipfile.ZipFile(out_apk) as zout:
        dexes = [i for i in zout.infolist() if i.filename.endswith(".dex")]
        assert [d.filename for d in dexes] == ["classes.dex", "classes2.dex", "classes3.dex", "classes4.dex"], dexes
        for d in dexes:
            assert d.compress_type == zipfile.ZIP_STORED, f"{d.filename} compressed"
        base_payload = {i.filename for i in zin.infolist() if not SIG_RE.match(i.filename)}
        out_payload = {i.filename for i in zout.infolist() if not SIG_RE.match(i.filename)}
        assert out_payload == base_payload | {"classes4.dex"}, out_payload ^ base_payload
        changed = sorted(n for n in base_payload if zin.read(n) != zout.read(n))
        expected_changed = ["classes3.dex"] if args.skip_version_bump else ["AndroidManifest.xml", "classes3.dex"]
        assert changed == expected_changed, f"unexpected changed entries: {changed}"
        if not args.skip_version_bump:
            old_mf, new_mf = zin.read("AndroidManifest.xml"), zout.read("AndroidManifest.xml")
            diff = [i for i in range(len(old_mf)) if old_mf[i] != new_mf[i]]
            assert len(old_mf) == len(new_mf) and len(diff) <= 4 and diff[-1] - diff[0] < 4, diff

    if shutil.which(aapt2) or Path(aapt2).is_file():
        badging = run([aapt2, "dump", "badging", str(out_apk)], env).splitlines()[0]
        expected_vc = args.base_version_code if args.skip_version_bump else args.version_code
        assert f"versionCode='{expected_vc}'" in badging, badging
        print(badging)

    digest = sha256(out_apk)
    print(f"SUCCESS: {out_apk.name} size={out_apk.stat().st_size} sha256={digest}")


if __name__ == "__main__":
    main()
