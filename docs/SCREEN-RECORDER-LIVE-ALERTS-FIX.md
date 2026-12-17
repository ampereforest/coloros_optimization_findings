# ColorOS 17 `OplusScreenRecorder` Live-Alerts Fix (v2.4, `vc 170006009`)

Reproducible root-cause forensics and APK-only, zero-loop fix for the broken **`Indicator location` -> Live Alerts** flow after re-signing ColorOS 17 (`PLZ110 17.0.1.200` / Android 17) `OplusScreenRecorder.apk` (`v17.6.6`) with a custom ROM/release key — including **clean-install / clear-data resilience (v2.3)** and **clean expanded-capsule & shade `CallStyle` rendering with zero End-Call icon and bright white text in both Light & Dark modes (v2.4)**.

---

## 1. Root Cause: Cert-Bound `AUTH_CODE` -> OCS `1002` -> UMS Drops the Recorder UPK

When `OplusScreenRecorder.apk` is modified (e.g., with `01-OplusScreenRecorder-ultra-120fps-custom-screenoff.patch`) and re-signed with a custom release key instead of OPPO's stock signing certificate, the native **Live Alerts** integration breaks silently:

1. **Manifest `AUTH_CODE` is bound to OPPO's certificate:**
   - `OplusScreenRecorder.apk` declares `com.oplus.ocs.card.AUTH_CODE` (`@string/seedling_card_code`, `0x7f1101d7`), containing two OPPO-signed DER ECDSA tokens bound to the stock Oplus signing certificate. New tokens cannot be minted without OPPO's private key.
2. **UMS gates UPK ingestion on OCS `CARD_CLIENT` authentication:**
   - `com.oplus.pantanal.ums` (`Scanner` -> `AuthenUtil.checkPermissionsWithCode`) discovers `com.oplus.seedling.action.SEEDLING_CARD` providers (`RecordCardWidgetProvider`) and authenticates each host via `content://com.oplus.ocs.out.OpenCapabilityProvider/authenticate` (`capability_client=CARD_CLIENT`, hosted by stock-signed `com.coloros.ocs.opencapabilityservice`).
   - OCS rejects the re-signed `com.oplus.screenrecorder` with **`authResultCode=1002`** (while stock-signed hosts such as Sound Recorder `268451844` pass with **`1001`** and are cached in `ocs_cache_table`).
   - UMS drops `com.oplus.screenrecorder` from `legalPackageList` and never ingests its bundled UPK (`assets/upk/ScreenRecorderSeedlingOS15.upk`, `serviceId=268451849`) into `static_setting.db` (`fluid_cloud`, `0` rows for `268451849`) or `card_configs` (`SeedlingLocalCardConfig`, `0` rows).
3. **Resulting UI failure:**
   - `SeedlingCommonUtil.o()` calls `content://com.oplus.pantanal.ums.statictis` `queryFluidCloud(queryType=1001, serviceId="268451849")`, which returns `fluidCloudResult=null` -> `false`.
   - `Settings > Screen recording > Other > Indicator location` (`m0.h0()`) is stuck on **"Floating Window"**, `Settings > Live Alerts` omits **"Screen recording"**, and tapping `Indicator location` (`m0.e()` -> `common/m.c()`) launches `com.oplus.notificationmanager/.FluidSeedingItemDetailActivity`, which immediately bounces back to `FluidSeedingSettingMainActivity` (a dead end).
   - Even forcing UMS `insert_advice_settings {serviceId=268451849, serviceSwitch=1}` has no effect because UMS refuses to store switches for unregistered services.
4. **Why stock Light Live Alert is also unavailable:**
   - The recorder's fallback Light Live Alert path (`common/d.B()`) requires `oplus.software.support_lite_livealert` or `com.oplus.software.support.mini_capsule`, neither of which is enabled on this ROM (`oplus.software.support_fluid_entry` + `oplus.software.fluid_replace_ntf` are active instead).

Restoring the UMS-backed entry inside `Settings > Live Alerts` would require patching stock-signed `OpenCapabilityService` or `UMS`. Instead, Android 17 provides a clean **APK-only** path inside `OplusScreenRecorder.apk`.

---

## 2. Why Android 17 `MetricStyle` + Ongoing `CallStyle` Fallback Works Without OCS, UMS, or Reboot

Tracing `services.jar` (`NotificationManagerService.fixNotificationWithChannel`, `AppOpsService.resetAllModes`), `oplus-services.jar` (`OplusNotificationPromotedController`), `SystemUI` (`OplusLiveAlertNotificationsRepository`), and `SystemUIPlugin` (`RequestHandler.onLiveNotificationPost`, `rule/d`, `CallStyleDataConverter`):

1. **Normal boot / upgrade path (`Notification.MetricStyle`, `liveAlertShowFlag=7`):**
   - `SystemUI` routes promoted ongoing notifications (`FLAG_PROMOTED_ONGOING`, `0x40000`) into `SeedlingPlugin` (`SystemUIPlugin.apk`), which makes **zero** `OpenCapabilityProvider` / `CARD_CLIENT` calls.
   - Inside `RequestHandler.onLiveNotificationPost`, `rule/d.i(android.template)` classifies styles into `{None, Standard, BigText, Custom, Progress, Call, Metric}`:
     - `Standard` / `Progress` require cloud-pushed package allowlists (`rule/b` defaults empty).
     - **`NotificationLAStyle.Metric`** (`android.app.Notification$MetricStyle`, Android 17 / API 37) passes directly via `rule/d.f()` (`!isGroupSummary && isPromotedOngoing`) for **any package**, requiring **neither OCS nor UMS nor cloud allowlists**.
   - `OplusScreenRecorder.apk` already declares `android.permission.POST_PROMOTED_NOTIFICATIONS`, which `OplusNotificationPromotedController.initSysAppPromotedPermission()` (`oplus-services.jar`) grants at boot via `mAppOps.setUidMode(0xa3, uid, MODE_ALLOWED)`.
   - Replacing the stock `RemoteViews` foreground notification (`0x7d3` in `d7/m` `RecordingNotifyControl`) with a promoted `MetricStyle` Live Update automatically renders both the native notch capsule and the 3-pill shade card (`Pause · Microphone · Done`).

2. **Why v2.2 failed immediately after `pm uninstall-system-updates` + `pm clear` (Root Cause of v2.3 Fix):**
   - Running `pm uninstall-system-updates com.oplus.screenrecorder` invokes `AppOpsService.resetAllModes(userId, "com.oplus.screenrecorder")` (`services.jar`), which **wipes `Uid mode: POST_PROMOTED_NOTIFICATIONS: allow` back to `MODE_IGNORED`** and strips `GRANTED_BY_DEFAULT`.
   - `OplusNotificationPromotedController` (`oplus-services.jar`) **only** re-runs `updateNotificationPromotedPermissions()` during **boot** (`onStartPhase()`) and **`ACTION_USER_SWITCHED`** (`OplusNotificationManagerHelper$1`) — **never** on `PACKAGE_ADDED`, `PACKAGE_REPLACED`, or `PACKAGE_DATA_CLEARED`.
   - Until the next reboot, `NotificationManagerService.fixNotificationWithChannel()` sees `checkPermissionForDataDelivery(POST_PROMOTED_NOTIFICATIONS) != 0` and strips `FLAG_PROMOTED_ONGOING`, causing `SystemUIPlugin` `rule/d.f()` to reject `MetricStyle` (`liveAlertShowFlag=0`) — leaving only a regular shade notification and **no notch capsule**.

3. **v2.3 -> v2.4 Clean-Install / Clear-Data Fallback (`Notification.CallStyle`, `liveAlertShowFlag=1`) & Expanded-Card / Shade Fix:**
   - In `SystemUIPlugin` `rule/d.d()`, **`Notification.CallStyle` with `android.callType == 2` (`CALL_TYPE_ONGOING`)** and `!isGroupSummary` requires **no `isPromotedOngoing()` check, no `POST_PROMOTED_NOTIFICATIONS` AppOp, no OCS, no UMS, and no cloud allowlist** — returning `liveAlertShowFlag=7` if promoted else **`liveAlertShowFlag=1`**.
   - `OplusLiveAlertNotificationsRepository` checks `(flag & 1) > 0` to call `addLiveAlert()`, rendering the **Live Alerts notch capsule** immediately.
   - `CallStyleDataConverter` (`shared/data/parse/c`) inherits `NotificationStyleDataConverter.g()` (capsule icon -> reads **`extras["oplus_small_icon"]`** -> exact same `#FF6C61` `Ø 30 px` coral-red dot) and `s.i()` (reads `shortCriticalText` when paused or `android.showChronometer` when running -> exact same live stopwatch `00:xx` / `"Paused"`), while `c.r()` uses `Person.getIcon()` (set to `ctx.getApplicationInfo().icon` -> stock red camcorder app icon).
   - **Why v2.3 had an End-Call icon & dark text on the tapped expanded capsule card (and how v2.4 eliminates BOTH from expanded card & shade):**
     - **Why Priority 1 (self-granting `POST_PROMOTED_NOTIFICATIONS` inside the APK) is blocked:** `NotificationManagerService$Stub.setCanBePromoted()` requires `uid ∈ {0, 1000, 1001, 2000}` or `android.permission.STATUS_BAR_SERVICE` (recorder holds `STATUS_BAR`, not `STATUS_BAR_SERVICE`), `OplusNotificationPromotedController.setPackagePromotePolicy()` requires caller `com.oplus.notificationmanager`, and `SystemUIPlugin.apk`'s `12` bundled JSON assets contain `0` entries for `com.oplus.screenrecorder`.
     - **Why Priority 2 (3 buttons on a `CallStyle` expanded capsule card without End Call) is mathematically blocked:** `NotificationManagerService` unconditionally rewrites `CallStyle` notifications via `CallStyle.getActionsListWithSystemActions()`, prepending `makeNegativeAction()` (`"Hang Up"`, `key_action_priority=true`) at slot `0`, and `CallStyleDataConverter.c()` executes `.take(3)` before `oplus.actionsIndex`, leaving at most **2 user actions** on the expanded capsule card.
     - **v2.4 Pure-Framework Fix (zero End-Call icon, zero `"Hang up"`, bright white text in BOTH Light & Dark modes):**
       1. **Eliminate End-Call phone icon on expanded & AoD cards:** Call `built.extras.remove("android.hangUpIntent")` immediately after `builder.build()`. Inside `CallStyleDataConverter.t()`, when both `android.declineIntent` and `android.hangUpIntent` are `null`, `t()` returns **`null`**, causing both `c.c()` (expanded capsule card) and `c.f()` (AoD/lockscreen mini-card) to skip the red phone icon completely.
       2. **Eliminate `"Hang up"` in the Notification Shade too (while keeping a working 3rd Microphone button):** Attach 3 real user actions **`[Pause/Resume, Done, Microphone]`** to `CallStyle`. `NMS` stores `[HangUp(intent=null), Pause, Done, Microphone]` (4 actions):
          - In the **expanded capsule card**, `CallStyleDataConverter.c()` runs `.take(3)` -> `[HangUp, Pause, Done]` -> skips `HangUp` (`t() == null`) -> renders clean **`[Pause/Resume] [Done]`**.
          - In the **notification shade**, `Notification$CallStyle.makeCallLayout()` reverses `mActions` on `callType == 2` so `HangUp` lands at index `3`, and `Notification$Builder.getEffectiveActions()` caps non-blank actions at `3` (`v7 >= 3 -> break`), mathematically dropping `HangUp` on every inflation pass and rendering clean **`[Pause] [Done] [Microphone]`** (`0` `"Hang up"` buttons, working live mic toggle).
       3. **Fix dark unreadable pill text in Light Mode:** Unlike `MetricStyle` (`s.o()` sets explicit `#e6ffffff`), `CallStyleDataConverter.u()` leaves `textColor = null` unless `oplus_key_action_type = 1` + `oplus_key_action_config = {"oplus_bg_color": <int>}` is present. Because `shared/utils/a.e(color)` evaluates RGB relative luminance **ignoring alpha** and `bean/b.K(ctx, bg)` returns bright white (`0x7f060501`) iff `e(bg) <= 0.5` while `bean/b.l(bg, #FF1A1A1A, 1.3)` preserves translucent alpha iff blended contrast `>= 1.3`, passing **`0x36B0B0B0` (`917549232`)** yields blended contrast `1.53 >= 1.3` and RGB luma `0.434 <= 0.5` — rendering sleek translucent frosted glass pills matched to native `MetricStyle` with explicit **bright white text (`0x7f060501`)** in both Light and Dark modes.
   - At every notification post, `LiveUpdateMode.buildLiveUpdate()` checks `NotificationManager.canPostPromotedNotifications()`:
     - **`true`** (normal boot / upgrade) -> posts promoted **`MetricStyle`** (`FLAG_PROMOTED_ONGOING`, `entryFlag=7`, `Pause · Microphone · Done` on both expanded card and shade).
     - **`false`** (immediately after `uninstall-system-updates` + `pm clear` before reboot) -> posts clean v2.4 **`CallStyle`** (`callType=2`, `entryFlag=1`, identical red-dot + stopwatch/`Paused` notch capsule, bright-white frosted **`Pause/Resume · Done`** expanded capsule card, and clean **`Pause · Done · Microphone`** shade card — zero End-Call icon anywhere). On the next reboot, once `OplusNotificationPromotedController` restores `Uid mode: allow`, it automatically upgrades back to promoted `MetricStyle` with zero user action.

---

## 3. APK-Only Solution Architecture (v2.4, `vc 170006009`)

Everything ships inside `OplusScreenRecorder.apk` with **zero** changes to `services.jar`, `oplus-services.jar`, `SystemUI.apk`, `SystemUIPlugin.apk`, `UMS.apk`, or `OpenCapabilityService.apk`, and **zero** KernelSU modules, background daemons, polling loops, or `java.util.Timer` threads.

### 3.1 Payload Delta vs Base (`v17.6.6`, `vc 170006006`)

| APK Entry | Change |
| :--- | :--- |
| `classes.dex`, `classes2.dex` | **Byte-identical** (untouched) |
| `resources.arsc`, `res/` | **Byte-identical** (preserves RRO overlays & stock app/launcher/QS icons) |
| `AndroidManifest.xml` | **4-byte in-place `versionCode` bump** (`170006006` -> `170006009`, binary AXML offset `18224`, attr `0x0101021b`, `TYPE_INT_DEC` `0x10`, `raw=-1`; identical file size `38,936 B`, zero string-pool changes) |
| `classes3.dex` | **7 smali hooks** across 4 classes (5 `.smali` files) — see [`05-OplusScreenRecorder-livealerts-fix-v2.4.patch`](../patches/09-screen-recorder/05-OplusScreenRecorder-livealerts-fix-v2.4.patch) |
| `classes4.dex` *(new)* | Compiled from `src/screenrecorder-livealert/src/` (`LiveUpdateMode.java`, `LiveIndicator.java`) against Android 17 (API 37) `android.jar` + 16 compile-only stubs (`stubs/`, never packaged) |

Keeping `resources.arsc` and `res/` byte-identical guarantees 100% compatibility with static RRO language overlays targeting `com.oplus.screenrecorder` and ensures launcher, app-list, status-bar, and Quick Settings icons remain bit-for-bit stock.

### 3.2 Seven Smali Hooks in `classes3.dex`

| # | Class & Method | Hook Behavior |
| :-: | :--- | :--- |
| 1 | `com/oplus/screenrecorder/setting/m0.h0()` | Reads `LiveUpdateMode.isLive(getContext())` instead of the dead UMS flag `p4` to choose `control_type_fluid` ("Live Alerts") vs `control_type_float` ("Floating Window") on the `Indicator location` row. |
| 2 | `com/oplus/screenrecorder/setting/m0.e()` | Replaces the dead-end `common/m.c(Activity)` jump with `LiveUpdateMode.showChooser(Activity, COUIPreference)`. |
| 3 | `com/oplus/screenrecorder/floatwindow/view/q1.F()` | Before the stock seedling/Light-Live-Alert/floating branches, returns `new LiveIndicator(ctx, l1)` when `LiveUpdateMode.isLive(ctx)` is `true`. |
| 4 | `d7/m.f()` | Preserves the exact 6-call stock `Notification` build sequence (with registers shifted so `this` survives) and passes `(ctx, notification, state)` through `LiveUpdateMode.transform()`. |
| 5 | `d7/m.w(ZJJJ)` | Forwards `(running, chronoBase, unused, passMs)` to `LiveUpdateMode.onTime()` at method entry. |
| 6 | `com/oplus/screenrecorder/floatwindow/monitor/NotificationControlMonitor.b()` | Appends `"oplus.intent.action.RECORD_MIC_CLICK"` to the existing `RECEIVER_NOT_EXPORTED` (`0x4`) `IntentFilter` alongside `RECORD_LEFT_CLICK` and `RECORD_RIGHT_CLICK`. |
| 7 | `NotificationControlMonitor$mReceiver$1.onReceive()` | Calls `LiveUpdateMode.onControlBroadcast(ctx, intent)` at method entry; returns immediately when `true` so stock `LEFT`/`RIGHT` handling stays untouched. |

### 3.3 Native COUI Chooser & Leak-Free Indicator

- **Chooser (`LiveUpdateMode.showChooser`):** Mirrors the stock frame-rate picker (`m0.T0()`), using `com.coui.appcompat.dialog.e` with `COUIAlertDialog_BottomAssignment`, `setting/b` single-choice adapter (`coui_select_dialog_singlechoice`), radio selection state, and Cancel button.
- **Persistence:** `Settings.System` integer key **`recording_settings_indicator_live_update`** — **`1`** = **Live Alerts** (default since v2), **`0`** = **Floating Window** (100% stock `FloatView` + stock custom notification `0x7f0c0116`).
- **Indicator (`LiveIndicator extends floatwindow/view/j`):** Suppresses `FloatView` creation with empty lifecycle overrides while preserving base class `j`'s selfie-camera overlay (`CameraViewControl`). Stock `floatwindow/view/g0` (Light-Live-Alert indicator) was intentionally **not** reused because its constructor registers a `d7/k` listener on a static list with no unregister method, leaking an instance on every recording.

### 3.4 Capsule-Only Coral-Red Recording Dot (`extras["oplus_small_icon"]`)

Tracing `SystemUIPlugin`'s `NotificationStyleDataConverter` (`shared/data/parse/s.g()`) and icon shaper (`heytap/log/strategy/f.e()`):

1. For the notch capsule's `left` icon slot, `s.g()` resolves `extras["oplus.substAppIcon"]` / `ApplicationInfo.icon`, then **overrides it** with `extras["oplus_small_icon"]` (`Icon`) ahead of `Notification.getSmallIcon()`.
2. `f.e()` tints `VectorDrawable`s white, whereas a bitmap `Icon` is scaled preserving aspect ratio and transparency (`bean/b.d()`) and rendered **as-is (no tint)** as long as mean non-transparent luma `(299R + 587G + 114B) / 1000 >= 30`.
3. `LiveUpdateMode.recordingDot()` draws and caches a `96×96` `ARGB_8888` transparent bitmap containing a centered anti-aliased `#FF6C61` circle (COUI night `label_theme_red`, luma ~149) with diameter `0.47 × 96 ≈ 45 px` and attaches it **only** to `extras["oplus_small_icon"]` on the promoted Live Update notification.
4. **Measured match:** Decoded from the recorded H.264 stream (same video pipeline as the native reference), the capsule renders a solid **`Ø 30 px`** **`#FD6A5F` / `#FD6B5F`** dot beside the white stopwatch — matching the native reference (`Ø 27–33 px`, `#FD6D5F` / `#FD695F`, `<= 3` per RGB channel) — while the notification card icon, status-bar icon, launcher icon, and Quick Settings tile stay 100% stock red camcorder.

### 3.5 Third Notification Action: Live Microphone Toggle

The expanded Live Update card exposes 3 stock-wired actions (`Pause`/`Resume` | `Microphone` | `Done`):

- **Broadcast security:** `ACTION_MIC` (`"oplus.intent.action.RECORD_MIC_CLICK"`, request code `0x7d33`) uses an own-package `PendingIntent.getBroadcast` (`FLAG_IMMUTABLE | FLAG_UPDATE_CURRENT`) received by `NotificationControlMonitor`, which keeps `RECEIVER_NOT_EXPORTED` (`0x4`) so external apps cannot trigger it.
- **Exact stock audio switch (`LiveUpdateMode.toggleMicrophone`):** Replicates the official seedling card's `SeedlingUtils.l(false)` state machine:
  1. Guards `FloatCommonUtils.d` (`micRecordDisabled`, active while a call owns the mic).
  2. Reads `common/e0.o(ctx).g()` (`recording_settings_audio_source`: `0` none, `1` system [stock default], `2` mic, `4` both) and steps **`0 -> 2`**, **`2 -> 0`**, **`1 -> 4`**, **`4 -> 1`**.
  3. Persists via `e0.R(next)` and posts `RecordEventType.z` (`AUDIO_SOURCE_CHANGE_FROM_FLOAT`) on `common/event/b`.
  4. The stock audio pipeline (`z6/d0.p()` -> in-call check `FloatCommonUtils.b()` -> `h6/a.e()` -> `h6/h.y()` -> `i6/j.f()` -> `L()` -> `e0()` -> `E()`) starts or stops **only** the mic `AudioRecord` (`i6/o`) on the audio handler thread — **zero `MediaCodec` or `MediaMuxer` restart**.
- **Deliberate omissions vs `SeedlingUtils.l(false)`:**
  - Omits `RecordEventType.I` (`MUX_AUDIO_MODE_FLOAT`), whose only handler (`floatwindow/view/e.J` case `5` -> `X()` -> `i0(false)`) opens the stock `1200×746` `FloatView` headset/echo-tips popup over the screen and inside the recording until dismissed.
  - Omits `SeedlingUtils.w()`'s seedling-card tip text and its lingering 2 s `java.util.Timer`.
- **Live state on line 2:** ColorOS renders the Live Update card's second line from the **`Notification.Metric` label** (not `setContentText`). `buildLiveUpdate()` passes `line` (`talkback_audio_mic_open` = `"Microphone sound on"` while recording with mic active; `"Recording…"` when mic is off; `"Paused"` while paused) to both `new Notification.Metric(elapsed, line)` and `setContentText(line)`, and `repost()` updates `NotificationManager.notify(0x7d3, ...)` only if `0x7d3` is still posted.

### 3.6 100% Stock `R.string` Localization (Zero Hardcoded UI Strings)

Bytecode string inspection of `classes4.dex` confirms **zero** user-visible string literals (only log tags/messages, setting key, broadcast actions, and `"oplus_small_icon"`). All 14 visible texts are resolved at runtime from stock non-final `R.string` fields (`29–31` built-in locales in the APK + `42–44` locales when paired with an RRO language overlay):

| Resource Package & Field | ID | English Text | Usage |
| :--- | :---: | :--- | :--- |
| `common.R.string.app_name` | `0x7f11001f` | Screen recording | Card title |
| `floatwindow.R.string.notify_recording_tips` | `0x7f11016c` | Recording… | Line 2 (running, mic off) |
| `floatwindow.R.string.notify_recording_paused` | `0x7f110169` | Paused | Line 2 & short critical text (paused) |
| `floatwindow.R.string.talkback_audio_mic_open` | `0x7f110211` | Microphone sound on | Line 2 (running, mic on) |
| `floatwindow.R.string.notify_recording_pause` | `0x7f110168` | Pause | Action 1 (running) |
| `floatwindow.R.string.notify_recording_continue` | `0x7f110166` | Resume | Action 1 (paused) |
| `floatwindow.R.string.permission_dialog_mic` | `0x7f110181` | Microphone | Action 2 (mic toggle) |
| `floatwindow.R.string.notify_recording_stop` | `0x7f11016b` | Done | Action 3 (stop) |
| `setting.R.string.control_type_tips` | `0x7f110080` | Choose indicator location | COUI chooser title |
| `setting.R.string.control_type_fluid` | `0x7f11007c` | Live Alerts | Option 1 & row value |
| `setting.R.string.control_type_fluid_summary` | `0x7f11007d` | Show the screen recording indicator in the status bar… | Option 1 summary |
| `setting.R.string.control_type_float` | `0x7f11007a` | Floating Window | Option 2 & row value |
| `setting.R.string.control_type_float_summary` | `0x7f11007b` | Show the screen recording indicator in a floating window… | Option 2 summary |
| `setting.R.string.recorder_clean_storage_cancel` | `0x7f1101ae` | Cancel | Chooser cancel button |

---

## 4. Build, Install & Rollback

### 4.1 Build from Base APK

Requires `baksmali`, `smali`, `javac` (JDK 11–21), Android Build Tools (`d8`, `zipalign` with `-P 16`, `apksigner`, `aapt2`), and Android 17 (API 37) `android.jar` (for `Notification.MetricStyle`):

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

- Pass `--no-debug-info` if you prefer stripping `.line` directives (the script's smali hooks match both stock debug-info and `--debug-info false` smali).
- Signing credentials can also be supplied via `SR_KEYSTORE`, `SR_KS_KEY_ALIAS`, and `SR_KS_PASS`.
- Because `android:versionCode` is bumped from `170006006` to `170006009` and signed with the **same release key** as the installed system APK, it installs cleanly over `/my_stock/priv-app/OplusScreenRecorder/` as an `UPDATED_SYSTEM_APP` while retaining `PRIVILEGED` permissions:

```bash
adb install -r out/OplusScreenRecorder-livealert-fix.apk
```

### 4.2 Rollback

To remove the `/data/app` update and revert immediately to the system partition APK:

```bash
adb shell pm uninstall-system-updates com.oplus.screenrecorder
```

---

## 5. Live Verification Results & Proofs

Verified on ColorOS 17 (`PLZ110 17.0.1.200`, Android 17 / API 37, `1200×2670` OLED panel):

| Check | Result |
| :--- | :--- |
| **Package & Signatures** | `versionCode=170006009`, `versionName=17.6.6`, `UPDATED_SYSTEM_APP` + `PRIVILEGED`, V1/V2/V3 verified, `zipalign -c -P 16 4` OK, all 4 DEXes + `resources.arsc` `ZIP_STORED`. |
| **Light & Dark Expanded Capsule Card + Shade (Pre-Reboot `CallStyle`)** | **PASS**: Tapping the notch capsule in both Light and Dark modes renders crisp bright-white **`[Pause/Resume] [Done]`** on frosted `0x36B0B0B0` glass pills with **zero End-Call icon** and **zero dark text**; expanding the notification shade renders clean **`[Pause] [Done] [Microphone]`** with **zero `"Hang up"`** button and working live mic toggle (`1 -> 4 -> 1`, `0` popups). |
| **3× Clean-Slate Certification** | **3/3 consecutive PASS** (`pm uninstall-system-updates` -> `pm clear` -> delete `indicator_live_update` key -> `adb install -r` v2.4 -> start recording with normal first-run prompts only, `POST_PROMOTED_NOTIFICATIONS=ignore`): immediate Live Alerts notch capsule (`entryFlag=1`, `onShow-capsule`, `FloatView=0`, coral-red dot + live stopwatch), tapped expanded card verified visually (`Pause · Done`, bright white text, zero End-Call icon), `Pause -> Resume -> Done` clean stop (`id=2003=0`, `ServiceRecord=0`). |
| **Clear-Data-After-Update Survival** | **PASS**: `pm clear` + deleted `indicator_live_update` key with v2.4 already installed -> immediate Live Alerts notch capsule & clean bright-white expanded card (`FloatView=0`, `id=2003=0`, `ServiceRecord=0`). |
| **Post-Boot `MetricStyle` Path** | **PASS**: With `Uid mode: POST_PROMOTED_NOTIFICATIONS: allow` (matching `OplusNotificationPromotedController.onStartPhase()` after reboot), v2.4 posts promoted `Notification.MetricStyle` (`FLAG_PROMOTED_ONGOING`, `entryFlag=7`, `Pause · Microphone · Done` pills, working mic toggle `1 -> 4 -> 1`, `0` popups, clean stop). |
| **Notch Capsule (Light, Dark, Paused, Video)** | Solid coral-red dot **`Ø 30 px`** (`#FD6A5F` / `#FD6B5F` via video path vs native `#FD6D5F` `Ø 27–33 px`) + running stopwatch (or `"Paused"` when paused). Confirmed visible over full-screen Video Player playback on top-edge swipe-down. No `FloatView` window. |
| **Stock Icons Preserved** | Notification card icon, Quick Settings tile, launcher icon, and `res/` + `resources.arsc` are 100% unchanged. |
| **Floating Window Parity** | Switching via COUI chooser to `Floating Window` (`key=0`) restores stock `FloatView` (`FLOAT_VIEW_COUNT=3`, `0` Live Alert events), stock custom notification (`0x7f0c0116`), and empty notch; switching back restores `Live Alerts` (`key=1`). |
| **Real Video-Player Ultra `32 Mbps` + `120 fps`** | Full-screen stock Video Player (`com.coloros.video`, muted `1912×1080` H.264 30 fps) recorded at Ultra `1200×2670` (`mBitrate=32000000`, `bitrate-mode=1` VBR, `mFrameRate=120`, `mIFrameInterval=1`): `17.24 s`, `2,177` frames, **`avg_fps=126.30`** (`120–146 fps`), **`6.40 Mbps`** overall / **`15.58 Mbps`** 1 s peak, AAC-LC `48 kHz 128 kbps` (see [`v2.4-video-ultra-bitrate.txt`](../patches/09-screen-recorder/proof/v2.4-video-ultra-bitrate.txt)). |
| **High-Entropy Ultra VBR Stress** | `c2.qti.avc.encoder` H.264 High (`mBitrate=32000000`, `mFrameRate=120`): `0.14–0.22 Mbps` static, `1.3–7.6 Mbps` UI motion, **`189.6–199.74 Mbps` sustained for 11 s of full-screen 120 Hz color noise** at **`126–134 fps`** (see [`v2-ultra-noise-bitrate.txt`](../patches/09-screen-recorder/proof/v2-ultra-noise-bitrate.txt)). |
| **Stability, Thermal & Idle** | `0` crashes / `FATAL EXCEPTION`, `0` ANRs, `0` recorder/SystemUI SELinux AVCs, `NONCOMMENT_LOOP_HITS=0`, `OplusScreenRecorder` & `SystemUI` idle CPU **`0.0%`**, `psci_idle`, `GPUCLK=160 MHz`, settled idle thermal `33.6 °C` SoC / `30.3 °C` battery. |

### UI Proofs (`patches/09-screen-recorder/proof/`)

| Expanded Capsule Card (v2.4 Clean-Slate Running) | Expanded Capsule Card (v2.4 Clean-Slate Paused) | Shade Card (v2.4 Clean-Slate Light) |
| :---: | :---: | :---: |
| ![Expanded Card Running](../patches/09-screen-recorder/proof/v2.4-expanded-card-running.png) | ![Expanded Card Paused](../patches/09-screen-recorder/proof/v2.4-expanded-card-paused.png) | ![Shade Card Light](../patches/09-screen-recorder/proof/v2.4-shade-card-light.png) |

| Shade Card (v2.4 Clean-Slate Dark) | Notch Capsule (Clean-Slate over Video) | Notch Capsule (Clean-Slate Paused) |
| :---: | :---: | :---: |
| ![Shade Card Dark](../patches/09-screen-recorder/proof/v2.4-shade-card-dark.png) | ![Capsule CallStyle Video](../patches/09-screen-recorder/proof/v2.3-capsule-callstyle-video.png) | ![Capsule CallStyle Paused](../patches/09-screen-recorder/proof/v2.3-capsule-callstyle-paused.png) |

| Notch Capsule (Promoted `MetricStyle`) | Settings Row (Default) | COUI Chooser |
| :---: | :---: | :---: |
| ![Capsule Red Dot](../patches/09-screen-recorder/proof/v2-capsule-recording-dot.png) | ![Settings Row](../patches/09-screen-recorder/proof/v2-settings-row-default-live-alerts.png) | ![COUI Chooser](../patches/09-screen-recorder/proof/indicator-chooser.png) |

| Shade Card (`MetricStyle` Light, Mic On) | Shade Card (`MetricStyle` Dark, Mic Off) | QS Tile (Stock Unchanged) |
| :---: | :---: | :---: |
| ![Card Light Mic On](../patches/09-screen-recorder/proof/v2-card-light-mic-on.png) | ![Card Dark](../patches/09-screen-recorder/proof/v2-card-dark.png) | ![QS Tile](../patches/09-screen-recorder/proof/v2-qs-tile-unchanged.png) |

---

## 6. Known Limits

1. **Pre-reboot `CallStyle` expanded capsule card has 2 actions (`Pause/Resume · Done`); 3rd `Microphone` action lives in the shade until reboot:** Immediately after `pm uninstall-system-updates` + `pm clear` (before the next reboot), `POST_PROMOTED_NOTIFICATIONS` is `ignore` and v2.4 uses `Notification.CallStyle.forOngoingCall`. Because `NotificationManagerService` reserves slot `0` for the framework's priority action and `CallStyleDataConverter` truncates to 3 slots (`.take(3)`), at most 2 user actions (`Pause/Resume` and `Done`) fit on the tapped expanded capsule card (with **zero** End-Call icon and bright white text), while the notification shade exposes all 3 controls (`Pause · Done · Microphone`) with **zero** `"Hang up"` button. After the next reboot, once `OplusNotificationPromotedController` restores `Uid mode: allow`, v2.4 automatically upgrades back to promoted `MetricStyle` (`Pause · Microphone · Done` on both expanded capsule card and shade).
2. **English `"Microphone"` pill width:** In ColorOS's `3 × 300 px` notification action-pill row, English `"Microphone"` (`permission_dialog_mic`) overflows the text box by ~1 glyph (rendered with ColorOS's edge fade or ellipsis). It is the shortest stock localized mic string; shorter locales (`de Mikrofon`, `zh 麦克风`, `ja マイク`, `ko 마이크`, `ru Микрофон`) fit cleanly. Avoiding truncation in English would require adding a custom string resource (breaking the 100% stock-string / byte-identical `resources.arsc` contract).
3. **`Settings > Live Alerts` list still omits Screen Recording:** That list enumerates UMS `fluid_cloud` services, which remain gated on stock-signed OCS `CARD_CLIENT` auth (`1001`). Restoring that system list entry requires patching OCS or UMS rather than `OplusScreenRecorder.apk` alone.
4. **Echo-tips popup suppressed:** `RecordEventType.I` (`MUX_AUDIO_MODE_FLOAT`) is intentionally omitted on mic toggle so the stock `1200×746` `FloatView` tips dialog does not appear on top of active recordings.
5. **High-entropy Ultra bitrate overshoot:** On incompressible full-screen 120 Hz color noise, Qualcomm's stock `c2.qti.avc.encoder` VBR rate control peaks at `189–200 Mbps` despite `mBitrate=32000000` (proving VBR is uncapped; stock encoder behavior, untouched by this patch).
