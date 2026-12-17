# ColorOS 17 Screen Recorder Patch (`cos-screen-recorder-patch`)

Clean, reproducible smali patches, Java Live-Updates helper, and standalone Python patchers for ColorOS 17 (`PLZ110 17.0.1.200` / Android 17) `OplusScreenRecorder` (`v17.6.6`), preserving 100% native COUI UI with zero LSPosed or root runtime dependencies.

## Features Included

1. **`Ultra` Definition (`1200×2670, 32 Mbps`)**
   - Adds `Ultra` above `High` in `Definition` (`g1.smali`, `x0.smali`, `m0.smali`, `h6/h.smali`), recording at full native panel resolution (`min(x,y)&~1 × max(x,y)&~1`) at `32 Mbps` AVC (`28 Mbps` HEVC).
2. **`Custom` Sliders (`Native` Resolution + `32 Mbps` Bitrate)**
   - Extends the native COUI `Custom` sliders on non-2K panels (`i1.smali`, `x0.smali`, `m0.smali`, `h6/h.smali`) to 4 resolution stops (`480p / 720p / 1080p / Native`) and 6 bitrate stops (`1 / 2 / 4 / 8 / 16 / 32 Mbps`), honoring exact user-selected bitrate on both AVC and HEVC.
3. **`90 fps` and `120 fps` Zero-Copy Frame Rate Options**
   - Adds `120 fps` and `90 fps` to the Frame rate picker (`m0.smali`) routed through zero-copy `DynamicVideoRecorder` (`h6/h.smali` -> `m6/e.smali`), requesting ColorOS VRR `IOPlusRefreshRate` (`m6/e.smali`) and setting `MediaFormat` `operating-rate`, `max-fps-to-encoder`, and `repeat-previous-frame-after` (`m6/o.smali`).
4. **Native Rootless `Screen-off recording` Toggle (Credit: [ONextBox](https://github.com/MiToverG422/ONextBox))**
   - Inserts a native COUI `COUISwitchPreference` titled **`Screen-off recording`** (default **OFF**) directly below `Auto pause` and above `Show screen touches` in `Settings > Screen recording > Other`, persisted in `Settings.System` key `recording_settings_screen_off_recording` (`0`/`1`).
   - Filters `SCREEN_OFF_TIME_OUT` and `ACTION_SCREEN_OFF` (preserving `ACTION_SHUTDOWN`) in `OplusScreenRecorder`, keeps the Quick Settings tile enabled while locked (`QuickPanelService` + `SystemUI` `ScreenRecorderTile`), and exempts `com.oplus.screenrecorder` from Android 17's `STOP_REASON_KEYGUARD` projection kill (`services.jar` `MediaProjectionStopController.isExempt()`).
5. **APK-Only `Live Alerts` Fix v2.4 (`vc 170006009`) — See [Full Technical Report](../../docs/SCREEN-RECORDER-LIVE-ALERTS-FIX.md)**
   - Fixes the dead-end `Indicator location` bounce caused by OCS `authResultCode=1002` after custom re-signing, replacing it with a native COUI bottom-sheet chooser (`Live Alerts` default vs `Floating Window`, persisted in `Settings.System` `recording_settings_indicator_live_update`).
   - In Live Alerts mode, suppresses `FloatView` with a leak-free `LiveIndicator` (preserving selfie-camera overlay) and posts an Android 17 promoted `Notification.MetricStyle` Live Update (`liveAlertShowFlag=7`, `Pause · Microphone · Done`, no OCS/UMS/cloud allowlist required).
   - **Clean-install / clear-data resilient with clean expanded card & shade (v2.4):** When `pm uninstall-system-updates` + `pm clear` resets `POST_PROMOTED_NOTIFICATIONS` to `ignore` before reboot (`OplusNotificationPromotedController` only re-grants on boot / `USER_SWITCHED`), automatically falls back to ongoing `Notification.CallStyle.forOngoingCall` (`callType=2`, `liveAlertShowFlag=1`) with `android.hangUpIntent` stripped post-build, `[Pause, Done, Microphone]` in slots 1–3, and frosted-glass pill styling (`0x36B0B0B0` -> explicit bright white text `0x7f060501`): the expanded capsule card renders clean **`[Pause/Resume] [Done]`** and the shade renders **`[Pause] [Done] [Microphone]`** with **zero End-Call icon, zero `"Hang up"`, and zero dark text** in both Light and Dark modes (verified across 3/3 consecutive clean-slate cycles + clear-data-after-update).
   - Renders a capsule-only coral-red recording dot (`#FF6C61`, `96×96` transparent bitmap via `extras["oplus_small_icon"]` -> `Ø 30 px` `#FD6A5F` in the notch pill) while leaving app, launcher, and QS icons 100% stock.
   - Adds a 3rd notification action (**Microphone**) wired through stock non-exported `NotificationControlMonitor` (`oplus.intent.action.RECORD_MIC_CLICK` -> `e0.R()` + `RecordEventType.z`) to start/stop only the mic `AudioRecord` with zero video encoder restart, reflecting live mic state on line 2 (`"Microphone sound on"` / `"Recording…"`).
   - 100% stock `R.string` localization (zero hardcoded user-visible strings), byte-identical `resources.arsc` & `res/` for RRO compatibility, and a 4-byte binary AXML `versionCode` bump (`170006006 -> 170006009`).

## Patch Files (`patches/09-screen-recorder/`)

| Patch File | Target Binary | Purpose |
| --- | --- | --- |
| `01-OplusScreenRecorder-ultra-120fps-custom-screenoff.patch` | `/my_stock/priv-app/OplusScreenRecorder/OplusScreenRecorder.apk` | Ultra, Custom `Native`/`32 Mbps`, `90/120 fps`, `Screen-off recording` UI + event filter |
| `02-services-MediaProjectionStopController-screenoff.patch` | `/system/framework/services.jar` | Scoped `STOP_REASON_KEYGUARD` exemption when `Screen-off recording` is ON |
| `03-SystemUI-ScreenRecorderTile-screenoff.patch` | `/system_ext/priv-app/SystemUI/SystemUI.apk` | Allow Screen Recorder QS tile on lockscreen when `Screen-off recording` is ON |
| `04-OplusAppPlatform-shield-cert-bridge.patch` | `/system_ext/priv-app/OplusAppPlatform/OplusAppPlatform.apk` | Shield ECDSA cert bridge for system-only ROM-signed `com.oplus.screenrecorder` |
| `05-OplusScreenRecorder-livealerts-fix-v2.4.patch` | `OplusScreenRecorder.apk` (`classes3.dex`, on top of `01`) | 7 smali hooks across 4 classes (5 files) wiring `LiveUpdateMode` + `LiveIndicator` + `RECORD_MIC_CLICK` |

Additional Live-Alerts v2.4 sources & proofs:
- [`src/screenrecorder-livealert/src/`](../../src/screenrecorder-livealert/src/) — `LiveUpdateMode.java`, `LiveIndicator.java` (compiled into `classes4.dex`)
- [`src/screenrecorder-livealert/stubs/`](../../src/screenrecorder-livealert/stubs/) — 16 compile-only stubs (never packaged)
- [`scripts/build_screenrecorder_livealert_fix.py`](../../scripts/build_screenrecorder_livealert_fix.py) — standalone builder (`classes3.dex` hooks + `classes4.dex` + 4-byte `versionCode` bump to `170006009` + 16 KB `zipalign` + V1/V2/V3 `apksigner`)
- [`proof/`](proof/) — UI-only proof crops (including v2.4 expanded capsule cards & Light/Dark shade cards) & Ultra VBR bitrate logs (`v2.4-video-ultra-bitrate.txt`, `v2-ultra-noise-bitrate.txt`)
- [`docs/SCREEN-RECORDER-LIVE-ALERTS-FIX.md`](../../docs/SCREEN-RECORDER-LIVE-ALERTS-FIX.md) — full forensics, architecture, 3× clean-slate verification, and honest known limits

## Usage

### Step 1 — Base ROM Patches (`01`–`04`)

Requires `baksmali`, `smali`, `patch`, `zipalign`, and `apksigner` (Android Build Tools with 16 KB `-P 16` support):

```bash
python3 scripts/patch_cos_screen_recorder.py \
  --screen-recorder-apk stock/OplusScreenRecorder.apk \
  --services-jar stock/services.jar \
  --systemui-apk stock/SystemUI.apk \
  --app-platform-apk stock/OplusAppPlatform.apk \
  --cert-sha1 <YOUR_40_HEX_SIGNING_CERT_SHA1> \
  --keystore path/to/your-release.p12 \
  --ks-key-alias your-alias \
  --ks-pass file:path/to/pass.txt \
  --out-dir out/
```

Remove stale prebuilt `oat/` directories for replaced APKs (and clear `/data/misc/apexdata/com.android.art/dalvik-cache/arm64/system@framework@services.jar@classes.*` on dirty flash so ART reloads the patched `services.jar`).

### Step 2 — Live-Alerts Fix v2.4 (`05` + `classes4.dex`, APK-Only)

Requires JDK (`javac`), Android Build Tools (`d8`, `zipalign`, `apksigner`, `aapt2`), and Android 17 (API 37) `android.jar`:

```bash
python3 scripts/build_screenrecorder_livealert_fix.py \
  --in-apk out/OplusScreenRecorder.apk \
  --out-apk out/OplusScreenRecorder-livealert-fix.apk \
  --android-jar "$ANDROID_HOME/platforms/android-37/android.jar" \
  --build-tools "$ANDROID_HOME/build-tools/37.0.0" \
  --keystore path/to/your-release.p12 \
  --ks-key-alias your-alias \
  --ks-pass file:path/to/pass.txt
```

Install over the ROM's `OplusScreenRecorder.apk` (same signing key) as an `UPDATED_SYSTEM_APP` (`vc 170006009`), or bake directly into the system image:

```bash
adb install -r out/OplusScreenRecorder-livealert-fix.apk

# Rollback to the system partition APK at any time:
adb shell pm uninstall-system-updates com.oplus.screenrecorder
```

## Credits

- **ONextBox** (`MiToverG422/ONextBox`) — original Xposed hook architecture for ColorOS 17 keyguard/screen-off recording, adapted here into a native rootless `Settings.System`-backed ROM patch.
