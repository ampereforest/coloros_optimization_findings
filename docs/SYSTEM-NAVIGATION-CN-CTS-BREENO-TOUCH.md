# System navigation on a CN ColorOS 17 port: why it turned "Global", and how Breeno Touch + Circle to Search coexist

Target: Xiaomi 15 (`dada`) running ColorOS 17 `PLZ110_17.0.1.200(CN01)` with a Global Oppo AI stack merged in (v10.0, Sprint 1).

Symptom: `Settings > System & update > System navigation` showed the Global layout. A bottom `Other` card held "Circle to Search" and "Digital assistant from Google". The CN gesture-card rows "Touch and hold the gesture guide bar to use Breeno Touch" and "…to use Circle to Search" were missing.

## Root cause (two independent gates, proven from bytecode and live state)

**Gate 1, the Global `Other` card.** In `NavigationBarSettingsFragment` (CN `Settings.apk`), the category `gesture_circle_to_search_component_pref_key` (Circle to Search + Digital assistant from Google) is kept only when `CustomizeFeatureUtils.isSupportCircleToSearch()` is true. That method is just:

```
hasSystemFeature("com.google.android.feature.CONTEXTUAL_SEARCH")
```

Stock CN declares no such feature, so the card is removed there. The port ships `/product/etc/sysconfig/sysconfig_contextual_search.xml`, a single `<feature>` line added together with the Google app (`VelvetCtS`), so CN Settings draws the Global card. No region flag was involved: `ro.vendor.oplus.regionmark=CN` throughout.

**Gate 2, the missing Breeno Touch row (and the CtS row placed after it).** The row is visible only when `mGestureSideWakeCuiSwitchIsShow()` returns true:

- the guide bar is not hidden, AND
- either `NavBarUtil.isSupportOcr()` is true, or `oplus.speechassist.main.type == 2`.

`isSupportOcr()` reads the `com.coloros.colordirectservice` meta-data `com.direct.home_navigation.enable` (and also requires not-taskbar and not-EXP). The Global AI port had replaced the CN Breeno Touch app (`ColorDirectService` 17.7.4) with the Global "Screen recognition" build (17.4.14). The Global build:

| Check | CN 17.7.4 | Global 17.4.14 |
| --- | --- | --- |
| `com.direct.home_navigation.enable` meta-data | `true` | absent |
| `full_screen_ocr` entrance (what SystemUI sends) | present | absent (dex hits 0) |
| `InvokeEntranceService.onBind()` | real binder | `return null` |
| Components | 132 | 61 |

So with the Global build the row could only be hidden, and even if shown, the hold could never launch Breeno Touch. SystemUI's `OtherBusinessManager` decides the hold behaviour from the same meta-data: `OplusOcrScreenBusiness` (Breeno Touch) when it is present, `SpeedChassistMainBusiness` (voice assistant) otherwise.

## Fix (surgical, rootless)

1. **Settings, one page only.** In `NavigationBarSettingsFragment` (11 call sites) and its `$4` inner class (3 call sites), the call to `CustomizeFeatureUtils.isSupportCircleToSearch()` is rerouted to `NavCircleToSearchUi.isGlobalCtsUi()Z`, which returns `false`. That is exactly what stock CN evaluates. The `CONTEXTUAL_SEARCH` feature stays declared, so the Google app and the rest of Settings are untouched. Patch: [`patches/09-system-navigation-cn-cts-breeno/settings_classes2_navbar_cn_layout.smali.patch`](../patches/09-system-navigation-cn-cts-breeno/settings_classes2_navbar_cn_layout.smali.patch). Dex delta is exactly 3 classes.
2. **Breeno Touch app.** `/my_stock/app/ColorDirectService/` goes back to stock CN 17.7.4 (APK + 21 `lib/arm64` libs, same OPPO cert, in-place upgrade). Trade-off: the 17 Global-only components of that app are dropped (Smart Chat, Article Summary, AI copywriting IME, TTS read-aloud, Extract, Global screen-recognition settings). Mind Space, Mind Pilot, Gemini, Translate, UMS and the widgets are separate packages and stay Global.
3. **SystemUI needs no change.** The existing hold hooks (`DadaCircleToSearchHelper` in both hold businesses, plus `OplusNavigationHandle`) already route the hold to CtS when `circle_to_search_enable_navi=1`. Otherwise it goes to the native business picked from the meta-data.

Mutual exclusion (already in the Settings toggle code, verified on device):

| Action | `circle_to_search_enable_navi` | `oplus_home_handle_wake_up_ocr_enable` | `oplus_gesture_handle_cui_enable` |
| --- | --- | --- | --- |
| CtS → ON | 1 | 0 | 0 |
| Breeno Touch → ON | 0 | 1 | unchanged |
| Both OFF | allowed | allowed | allowed |

## Verification (live, `dada`)

- **Layout.** The page matches the stock CN order in Light and Dark mode: Hide gesture guide bar, Breeno Touch, Circle to Search, Vibrate on back navigation, Mistouch prevention, Learn gestures, then Sensitivity to back gesture. There is no `Other` card. "Swipe animations (beta)" is stock CN, re-added unconditionally in gesture mode and keyed by `oplus_third_part_apps_predictive_back`, so it stays.
- **Circle to Search hold.** Touch-down → `DadaCtS` trigger takes +830 ms, which is the stock long-press threshold. Then `START LAUNCH_CONTEXTUAL_SEARCH` +39 ms → entrypoint displayed +38 ms → `LensientActivity` displayed +232 ms. **Trigger → overlay = 317 ms.**
- **Breeno Touch hold.** Touch-down → `OcrScreenBusiness.onLongPressed` +824 ms (the binding is pre-warmed during `onPreLongPress`). Then `START` +129 ms → first frame +70 ms. **Trigger → first frame ≈ 199 ms.** On the launcher, CDS shows its stock "not supported on this page" toast (the launcher is on its OCR block list).
- **Errors.** 0 `FATAL`, 0 ANR, 0 AVCs for Settings / CDS / `my_stock`. CDS cold start logs one-shot init noise only (e.g. `SchedAssist`: `/proc/oplus_scheduler` is absent on 6.12 kernels).
- **Idle.** Screen off for 60 s: Settings 0 ticks, CDS 0 ticks, system busy 0.97 %, temperatures falling.

## Differences from earlier guides

- `ColorOS-V6-Standalone-Mods` module 08 ships `sysconfig_contextual_search.xml` and the in-card CtS toggle. That feature file is what flips CN Settings into the Global layout, and the guide did not touch the fragment's gate or the Global CDS behind the missing Breeno Touch row.
- ONextBox (LSPosed) does the opposite on purpose: it hooks `isSupportCircleToSearch()` → `true` to force the Global card on. A port that wants the CN layout must not enable that hook.

## Porting pitfall

Overlaying an APK into an existing system app directory with deterministic mtimes (e.g. `1230768000`) leaves the **directory** mtime unchanged. PMS's `PackageCacher` compares that directory mtime with its cache file and keeps the old parse, so the device still reports the old `versionName`. Wipe `/data/system/package_cache/*` (and the app's stale dalvik-cache) once when staging, and before a dirty flash.
