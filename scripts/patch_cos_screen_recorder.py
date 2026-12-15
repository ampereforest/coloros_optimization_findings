#!/usr/bin/env python3
"""
ColorOS 17 Screen Recorder Patcher (Ultra 1200x2670 32Mbps + Custom Native/32Mbps + 90/120fps + Screen-off recording)

Applies the verified unified smali patches in patches/09-screen-recorder/ cleanly to stock
ColorOS 17 (PLZ110 17.0.1.200 / Android 17) system binaries:
  - OplusScreenRecorder.apk  (Ultra 1200x2670 32Mbps, Custom Native + 32Mbps, 90/120fps zero-copy,
                              native COUI 'Screen-off recording' toggle above 'Show screen touches')
  - services.jar             (MediaProjectionStopController.isExempt scoped to com.oplus.screenrecorder)
  - SystemUI.apk             (ScreenRecorderTile.screenRecordDisabled lockscreen bypass when toggle ON)
  - OplusAppPlatform.apk     (Shield ECDSA cert bridge for system-only ROM-signed OplusScreenRecorder)

Requirements on PATH (or via CLI flags): baksmali, smali, patch, zipalign, apksigner.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

SIG_RE = re.compile(r"^META-INF/([^/]+\.(SF|RSA|DSA|EC)|MANIFEST\.MF)$", re.I)


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=str(cwd) if cwd else None, env=env)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def find_dex_with_class(archive: Path, descriptor: bytes, baksmali: str, probe_dir: Path, env: dict[str, str]) -> str:
    probe_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "r") as zf:
        for dn in sorted(n for n in zf.namelist() if "/" not in n and n.endswith(".dex")):
            raw = zf.read(dn)
            if descriptor not in raw:
                continue
            dpath = probe_dir / dn
            dpath.write_bytes(raw)
            out = probe_dir / f"probe_{dn[:-4]}"
            if out.exists():
                shutil.rmtree(out)
            subprocess.run(
                [baksmali, "d", "--debug-info", "false", "-j", "4", "-o", str(out), "--classes", descriptor.decode(), str(dpath)],
                check=True, env=env,
            )
            dpath.unlink()
            rel = descriptor.decode().lstrip("L").rstrip(";") + ".smali"
            if (out / rel).is_file():
                shutil.rmtree(out)
                return dn
            shutil.rmtree(out)
    raise RuntimeError(f"Class {descriptor.decode()} not found in {archive}")


def patch_archive(
    in_file: Path,
    out_file: Path,
    patch_file: Path,
    dex_names: list[str],
    work_dir: Path,
    args: argparse.Namespace,
    env: dict[str, str],
    sign: bool = True,
    min_sdk: int = 23,
    patch_subst: dict[str, str] | None = None,
    dex_remap: dict[str, str] | None = None,
) -> None:
    if work_dir.exists():
        shutil.rmtree(work_dir)
    sm_root = work_dir / "smali"
    sm_root.mkdir(parents=True)

    actual_dex_map: dict[str, str] = {}
    with zipfile.ZipFile(in_file, "r") as zf:
        for logical_dex in dex_names:
            actual_dex = (dex_remap or {}).get(logical_dex, logical_dex)
            actual_dex_map[logical_dex] = actual_dex
            sub = logical_dex[:-4]
            dpath = work_dir / f"in_{actual_dex}"
            dpath.write_bytes(zf.read(actual_dex))
            run([args.baksmali, "d", "--debug-info", "false", "-j", str(args.jobs), "-o", str(sm_root / sub), str(dpath)], env=env)
            dpath.unlink()

    patch_text = patch_file.read_text(encoding="utf-8")
    if patch_subst:
        for k, v in patch_subst.items():
            patch_text = patch_text.replace(k, v)
    applied_patch = work_dir / patch_file.name
    applied_patch.write_text(patch_text, encoding="utf-8")
    run(["patch", "-p1", "--no-backup-if-mismatch", "-i", str(applied_patch)], cwd=sm_root, env=env)

    new_dex_bytes: dict[str, bytes] = {}
    for logical_dex, actual_dex in actual_dex_map.items():
        sub = logical_dex[:-4]
        out_dex = work_dir / f"out_{actual_dex}"
        run([args.smali, "a", "-a", str(args.api), "-j", str(args.jobs), "-o", str(out_dex), str(sm_root / sub)], env=env)
        new_dex_bytes[actual_dex] = out_dex.read_bytes()

    unaligned = work_dir / f"unaligned_{out_file.name}"
    aligned = work_dir / f"aligned_{out_file.name}"
    with zipfile.ZipFile(in_file, "r") as zin, zipfile.ZipFile(unaligned, "w") as zout:
        for info in zin.infolist():
            fn = info.filename
            if sign and SIG_RE.match(fn):
                continue
            zi = zipfile.ZipInfo(fn, date_time=(2009, 1, 1, 0, 0, 0))
            zi.external_attr = info.external_attr
            if fn in new_dex_bytes:
                zi.compress_type = zipfile.ZIP_STORED
                zout.writestr(zi, new_dex_bytes[fn])
            elif ("/" not in fn and fn.endswith(".dex")) or fn == "resources.arsc":
                zi.compress_type = zipfile.ZIP_STORED
                zout.writestr(zi, zin.read(fn))
            else:
                zi.compress_type = info.compress_type
                zout.writestr(zi, zin.read(fn))

    run([args.zipalign, "-f", "-P", "16", "4", str(unaligned), str(aligned)], env=env)
    run([args.zipalign, "-c", "-P", "16", "4", str(aligned)], env=env)

    out_file.parent.mkdir(parents=True, exist_ok=True)
    if sign and args.keystore:
        cmd = [
            args.apksigner, "sign",
            "--ks", str(args.keystore),
            "--v1-signing-enabled", "true",
            "--v2-signing-enabled", "true",
            "--v3-signing-enabled", "true",
            "--min-sdk-version", str(min_sdk),
            "--out", str(out_file),
        ]
        if args.ks_key_alias:
            cmd += ["--ks-key-alias", args.ks_key_alias]
        if args.ks_pass:
            cmd += ["--ks-pass", args.ks_pass]
        cmd.append(str(aligned))
        run(cmd, env=env)
        run([args.apksigner, "verify", "--verbose", "--min-sdk-version", str(min_sdk), str(out_file)], env=env)
        run([args.zipalign, "-c", "-P", "16", "4", str(out_file)], env=env)
    else:
        shutil.copyfile(aligned, out_file)

    print(f"BUILT {out_file} ({out_file.stat().st_size:,} B, sha256={sha256_file(out_file)})", flush=True)


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    default_patches = repo_root / "patches/09-screen-recorder"

    ap = argparse.ArgumentParser(description="Apply ColorOS 17 Screen Recorder smali patches.")
    ap.add_argument("--patches-dir", type=Path, default=default_patches)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, default=None)
    ap.add_argument("--screen-recorder-apk", type=Path, default=None)
    ap.add_argument("--services-jar", type=Path, default=None)
    ap.add_argument("--systemui-apk", type=Path, default=None)
    ap.add_argument("--app-platform-apk", type=Path, default=None)
    ap.add_argument("--cert-sha1", type=str, default=None, help="40-hex SHA-1 of your APK signing cert for OplusAppPlatform Shield bridge")
    ap.add_argument("--keystore", type=Path, default=None)
    ap.add_argument("--ks-key-alias", type=str, default=None)
    ap.add_argument("--ks-pass", type=str, default=None)
    ap.add_argument("--baksmali", default="baksmali")
    ap.add_argument("--smali", default="smali")
    ap.add_argument("--zipalign", default="zipalign")
    ap.add_argument("--apksigner", default="apksigner")
    ap.add_argument("--api", type=int, default=35)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()

    work = args.work_dir or Path(tempfile.mkdtemp(prefix="cos_sr_patch_"))
    work.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("JAVA_TOOL_OPTIONS", "-Xmx4g")

    if args.screen_recorder_apk:
        patch_archive(
            args.screen_recorder_apk,
            args.out_dir / "OplusScreenRecorder.apk",
            args.patches_dir / "01-OplusScreenRecorder-ultra-120fps-custom-screenoff.patch",
            ["classes2.dex", "classes3.dex"],
            work / "sr",
            args, env, sign=True, min_sdk=23,
        )

    if args.services_jar:
        actual_dex = find_dex_with_class(
            args.services_jar,
            b"Lcom/android/server/media/projection/MediaProjectionStopController;",
            args.baksmali, work / "probe_svc", env,
        )
        patch_archive(
            args.services_jar,
            args.out_dir / "services.jar",
            args.patches_dir / "02-services-MediaProjectionStopController-screenoff.patch",
            ["classes2.dex"],
            work / "svc",
            args, env, sign=False, dex_remap={"classes2.dex": actual_dex},
        )

    if args.systemui_apk:
        actual_dex = find_dex_with_class(
            args.systemui_apk,
            b"Lcom/oplus/systemui/qs/tiles/ScreenRecorderTile;",
            args.baksmali, work / "probe_sysui", env,
        )
        patch_archive(
            args.systemui_apk,
            args.out_dir / "SystemUI.apk",
            args.patches_dir / "03-SystemUI-ScreenRecorderTile-screenoff.patch",
            ["classes4.dex"],
            work / "sysui",
            args, env, sign=True, min_sdk=21, dex_remap={"classes4.dex": actual_dex},
        )

    if args.app_platform_apk:
        if not args.cert_sha1 or not re.fullmatch(r"[0-9A-Fa-f]{40}", args.cert_sha1):
            raise SystemExit("--cert-sha1 (40 hex chars, no colons) is required when patching OplusAppPlatform.apk")
        patch_archive(
            args.app_platform_apk,
            args.out_dir / "OplusAppPlatform.apk",
            args.patches_dir / "04-OplusAppPlatform-shield-cert-bridge.patch",
            ["classes.dex"],
            work / "ap",
            args, env, sign=True, min_sdk=23,
            patch_subst={"__ROM_SIGNING_CERT_SHA1__": args.cert_sha1.upper()},
        )


if __name__ == "__main__":
    main()
