# ColorOS 17 Screen Recorder Patch (`cos-screen-recorder-patch`)

Clean, reproducible smali patches and standalone Python patcher for ColorOS 17 (`PLZ110 17.0.1.200` / Android 17) `OplusScreenRecorder` (`v17.6.6`), preserving 100% native COUI UI with zero LSPosed or root runtime dependencies.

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

## Patch Files (`patches/09-screen-recorder/`)

| Patch File | Target Binary | Purpose |
| --- | --- | --- |
| `01-OplusScreenRecorder-ultra-120fps-custom-screenoff.patch` | `/my_stock/priv-app/OplusScreenRecorder/OplusScreenRecorder.apk` | Ultra, Custom `Native`/`32 Mbps`, `90/120 fps`, `Screen-off recording` UI + event filter |
| `02-services-MediaProjectionStopController-screenoff.patch` | `/system/framework/services.jar` | Scoped `STOP_REASON_KEYGUARD` exemption when `Screen-off recording` is ON |
| `03-SystemUI-ScreenRecorderTile-screenoff.patch` | `/system_ext/priv-app/SystemUI/SystemUI.apk` | Allow Screen Recorder QS tile on lockscreen when `Screen-off recording` is ON |
| `04-OplusAppPlatform-shield-cert-bridge.patch` | `/system_ext/priv-app/OplusAppPlatform/OplusAppPlatform.apk` | Shield ECDSA cert bridge for system-only ROM-signed `com.oplus.screenrecorder` |

## Usage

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

## Credits

- **ONextBox** (`MiToverG422/ONextBox`) — original Xposed hook architecture for ColorOS 17 keyguard/screen-off recording, adapted here into a native rootless `Settings.System`-backed ROM patch.
