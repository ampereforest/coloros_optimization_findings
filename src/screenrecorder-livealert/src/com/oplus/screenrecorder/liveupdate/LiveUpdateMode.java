package com.oplus.screenrecorder.liveupdate;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Person;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.drawable.Icon;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.Settings;
import android.service.notification.StatusBarNotification;
import android.util.Log;
import android.widget.ListView;

import com.coui.appcompat.dialog.e;
import com.coui.appcompat.preference.COUIPreference;
import com.oplus.screenrecorder.common.e0;
import com.oplus.screenrecorder.common.event.RecordEventType;
import com.oplus.screenrecorder.common.event.b;
import com.oplus.screenrecorder.common.event.g;
import com.oplus.screenrecorder.floatwindow.util.FloatCommonUtils;

import java.time.Duration;

/**
 * "Indicator location" for OplusScreenRecorder.
 *
 * <p>Live alerts (default since v2, versionCode 170006007; clean-install/clear-data resilient since v2.3,
 * versionCode 170006008; clean expanded-card/shade CallStyle fallback since v2.4, versionCode 170006009):
 * no floating window ({@link LiveIndicator}); the recording notification enters ColorOS Live Alerts
 * directly through SystemUI's SeedlingPlugin without UMS or the OCS card authorization that custom
 * re-signing breaks.
 * <ul>
 *   <li>When {@link NotificationManager#canPostPromotedNotifications()} is true (normal boot / upgrade),
 *       posts an Android 17 promoted {@link Notification.MetricStyle} Live Update ({@code liveAlertShowFlag=7})
 *       with 3 controls ({@code Pause/Resume · Microphone · Done}).
 *   <li>When {@link NotificationManager#canPostPromotedNotifications()} is false (immediately after
 *       {@code pm uninstall-system-updates} / {@code pm clear} before a reboot, when {@code resetAllModes}
 *       clears {@code POST_PROMOTED_NOTIFICATIONS} and {@code OplusNotificationPromotedController} has not
 *       re-run), falls back to {@link Notification.CallStyle#forOngoingCall} ({@code callType=2}), which
 *       SystemUIPlugin admits to the notch capsule ({@code liveAlertShowFlag=1}) with the exact same
 *       {@code oplus_small_icon} recording dot and chronometer without requiring {@code isPromotedOngoing}.
 *       To prevent the CallStyle fallback from showing an End Call phone icon or dark low-contrast text,
 *       v2.4 strips {@code android.hangUpIntent} post-build (so {@code CallStyleDataConverter} omits the
 *       negative phone action on the expanded capsule card &amp; AoD card), places {@code Pause}, {@code Done},
 *       and {@code Microphone} in user action slots 1–3 (so the expanded capsule card's {@code .take(3)}
 *       renders only {@code Pause · Done} while the shade's reversed 3-button cap drops {@code Hang up}
 *       completely and renders {@code Pause · Done · Microphone}), and sets {@code oplus_key_action_type=1}
 *       + {@code oplus_bg_color=0x36B0B0B0} so ColorOS preserves frosted-glass pills with bright white text
 *       in both Light and Dark modes.
 * </ul>
 * <p>Floating window: stock behaviour, untouched.
 *
 * <p>Called from smali hooks in classes3.dex; nothing here runs in a loop or on a timer.
 */
public final class LiveUpdateMode {
    static final String KEY = "recording_settings_indicator_live_update";

    private static final String TAG = "SR-LiveUpdate";
    private static final int MODE_FLOAT = 0;
    private static final int MODE_LIVE = 1;
    private static final int DEFAULT_MODE = MODE_LIVE;

    private static final int STATE_RECORDING = 0;
    private static final int STATE_PAUSED = 1;
    private static final int CHOICE_LIVE = 0;
    private static final int CHOICE_FLOAT = 1;
    private static final int NOTIFICATION_ID = 0x7d3;

    private static final String ACTION_PAUSE_RESUME = "oplus.intent.action.RECORD_LEFT_CLICK";
    private static final String ACTION_STOP = "oplus.intent.action.RECORD_RIGHT_CLICK";
    /** Registered next to LEFT/RIGHT in NotificationControlMonitor (RECEIVER_NOT_EXPORTED). */
    private static final String ACTION_MIC = "oplus.intent.action.RECORD_MIC_CLICK";
    private static final int REQUEST_PAUSE_RESUME = 0x7d31;
    private static final int REQUEST_STOP = 0x7d32;
    private static final int REQUEST_MIC = 0x7d33;

    /** Audio sources of recording_settings_audio_source (common.e0.g()). */
    private static final int SOURCE_SYSTEM = 1;
    private static final int SOURCE_MIC = 2;
    private static final int SOURCE_BOTH = 4;

    /**
     * SystemUIPlugin reads this Icon before Notification.getSmallIcon() for the capsule's left picture
     * (shared/data/parse/s.g()), so only the capsule changes; status bar, QS and launcher icons stay stock.
     */
    private static final String EXTRA_CAPSULE_ICON = "oplus_small_icon";
    /** COUI label_theme_red (night): the capsule is always black; native reference measured #FD6D5F. */
    private static final int RECORDING_DOT_COLOR = 0xFFFF6C61;
    private static final int DOT_CANVAS_PX = 96;
    private static final float DOT_DIAMETER_RATIO = 0.47f;

    /** SystemUIPlugin CallStyleDataConverter extras for clean 2-button bright-text fallback cards. */
    private static final String EXTRA_KEY_ACTION_TYPE = "oplus_key_action_type";
    private static final String EXTRA_KEY_ACTION_CONFIG = "oplus_key_action_config";
    private static final String EXTRA_HANG_UP_INTENT = "android.hangUpIntent";
    /**
     * 0x36B0B0B0 (917549232) over #FF1A1A1A dark glass: contrast 1.53 (>= 1.3 keeps translucent alpha)
     * and RGB luminance 0.434 (<= 0.5 forces bright white textColor 0x7f060501 in CallStyleDataConverter).
     */
    private static final String CALL_STYLE_PILL_CONFIG = "{\"oplus_bg_color\":917549232}";

    private static volatile long sChronoBase;
    private static volatile long sPassMs;
    private static volatile Notification sLastStock;
    private static volatile int sLastState = -1;
    private static volatile Icon sDotIcon;

    private LiveUpdateMode() {
    }

    public static boolean isLive(Context ctx) {
        if (ctx == null) {
            return false;
        }
        try {
            return Settings.System.getInt(ctx.getContentResolver(), KEY, DEFAULT_MODE) == MODE_LIVE;
        } catch (RuntimeException ex) {
            return DEFAULT_MODE == MODE_LIVE;
        }
    }

    static void setLive(Context ctx, boolean live) {
        try {
            Settings.System.putInt(ctx.getContentResolver(), KEY, live ? MODE_LIVE : MODE_FLOAT);
        } catch (RuntimeException ex) {
            Log.w(TAG, "persist failed", ex);
        }
    }

    /** Head of RecordingNotifyControl.w(running, chronoBase, unused, passMs). */
    public static void onTime(boolean running, long chronoBase, long unused, long passMs) {
        sChronoBase = chronoBase;
        sPassMs = passMs;
    }

    /** Tail of RecordingNotifyControl.f(): every post of notification 0x7d3 goes through here. */
    public static Notification transform(Context ctx, Notification stock, int state) {
        boolean active = state == STATE_RECORDING || state == STATE_PAUSED;
        sLastStock = active ? stock : null;
        sLastState = state;
        if (!active || stock == null || !isLive(ctx)) {
            return stock;
        }
        try {
            return buildLiveUpdate(ctx, stock, state == STATE_RECORDING);
        } catch (RuntimeException ex) {
            Log.w(TAG, "live update build failed, posting stock notification", ex);
            return stock;
        }
    }

    /**
     * Head of NotificationControlMonitor's receiver. Returns true when the broadcast was ours (the mic
     * toggle), so the stock LEFT/RIGHT handling is skipped only for that action.
     */
    public static boolean onControlBroadcast(Context ctx, Intent intent) {
        if (ctx == null || intent == null || !ACTION_MIC.equals(intent.getAction())) {
            return false;
        }
        try {
            toggleMicrophone(ctx.getApplicationContext());
            repost(ctx.getApplicationContext());
        } catch (RuntimeException ex) {
            Log.w(TAG, "mic toggle failed", ex);
        }
        return true;
    }

    /**
     * Same steps as the official recording card's mic button (SeedlingUtils.l(false)): guard
     * micRecordDisabled, step the source, persist, post AUDIO_SOURCE_CHANGE_FROM_FLOAT. The recorder then
     * starts or stops only the mic AudioRecord (i6.j.e0 -> E), on its audio thread; the encoder and muxer
     * are not touched. Left out on purpose: the card-only tip text with its 2 s Timer, and
     * MUX_AUDIO_MODE_FLOAT, whose only handler (floatwindow.view.e.X -> i0) opens the echo-tips dialog,
     * a window that would stay over the screen, and in the recording, until dismissed.
     */
    private static void toggleMicrophone(Context ctx) {
        if (FloatCommonUtils.d) {
            Log.i(TAG, "mic toggle ignored: micRecordDisabled");
            return;
        }
        e0 settings = e0.o(ctx);
        int current = settings.g();
        int next;
        switch (current) {
            case SOURCE_SYSTEM:
                next = SOURCE_BOTH;
                break;
            case SOURCE_MIC:
                next = 0;
                break;
            case SOURCE_BOTH:
                next = SOURCE_SYSTEM;
                break;
            default:
                next = SOURCE_MIC;
                break;
        }
        settings.R(next);
        b.b().a(new g(RecordEventType.z));
        Log.i(TAG, "mic toggle: audio source " + current + " -> " + next);
    }

    /** Refresh the card label after a mic toggle; never re-creates a notification that is gone. */
    private static void repost(Context ctx) {
        Notification stock = sLastStock;
        int state = sLastState;
        if (stock == null || (state != STATE_RECORDING && state != STATE_PAUSED) || !isLive(ctx)) {
            return;
        }
        NotificationManager nm = ctx.getSystemService(NotificationManager.class);
        if (nm == null || !isPosted(nm)) {
            return;
        }
        nm.notify(NOTIFICATION_ID, buildLiveUpdate(ctx, stock, state == STATE_RECORDING));
    }

    private static boolean isPosted(NotificationManager nm) {
        for (StatusBarNotification sbn : nm.getActiveNotifications()) {
            if (sbn.getId() == NOTIFICATION_ID && sbn.getTag() == null) {
                return true;
            }
        }
        return false;
    }

    private static boolean isMicOn(Context ctx) {
        try {
            int source = e0.o(ctx).g();
            return source == SOURCE_MIC || source == SOURCE_BOTH;
        } catch (RuntimeException ex) {
            return false;
        }
    }

    private static boolean canPostPromoted(Context ctx) {
        try {
            NotificationManager nm = ctx.getSystemService(NotificationManager.class);
            return nm != null && nm.canPostPromotedNotifications();
        } catch (RuntimeException ex) {
            return false;
        }
    }

    private static Icon appIcon(Context ctx, Icon fallback) {
        int res = ctx.getApplicationInfo().icon;
        return res != 0 ? Icon.createWithResource(ctx, res) : fallback;
    }

    private static Notification buildLiveUpdate(Context ctx, Notification stock, boolean running) {
        Icon smallIcon = stock.getSmallIcon();
        if (smallIcon == null) {
            return stock;
        }
        long now = SystemClock.elapsedRealtime();
        long passMs = Math.max(0L, sPassMs);
        long base = sChronoBase;
        if (base <= 0L || base > now) {
            base = now - passMs;
        }
        CharSequence appName = ctx.getText(com.oplus.screenrecorder.common.R.string.app_name);
        CharSequence status = ctx.getText(running
                ? com.oplus.screenrecorder.floatwindow.R.string.notify_recording_tips
                : com.oplus.screenrecorder.floatwindow.R.string.notify_recording_paused);
        // The mic pill keeps one short label; its state is shown on the card's second line, which ColorOS
        // takes from the metric label (content text is kept in step for other renderers).
        CharSequence line = running && isMicOn(ctx)
                ? ctx.getText(com.oplus.screenrecorder.floatwindow.R.string.talkback_audio_mic_open)
                : status;
        Bundle capsule = new Bundle();
        capsule.putParcelable(EXTRA_CAPSULE_ICON, recordingDot());

        Notification.Builder builder = new Notification.Builder(ctx, stock.getChannelId())
                .setSmallIcon(smallIcon)
                .setContentTitle(appName)
                .setContentText(line)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setColor(stock.color)
                .setVisibility(stock.visibility)
                .setContentIntent(stock.contentIntent)
                .setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
                .setRequestPromotedOngoing(true)
                .addExtras(capsule);

        Notification.Action micAction = action(ctx,
                com.oplus.screenrecorder.floatwindow.R.string.permission_dialog_mic,
                ACTION_MIC, REQUEST_MIC);
        boolean promoted = canPostPromoted(ctx);
        if (promoted) {
            Notification.Action pauseAction = action(ctx, running
                    ? com.oplus.screenrecorder.floatwindow.R.string.notify_recording_pause
                    : com.oplus.screenrecorder.floatwindow.R.string.notify_recording_continue,
                    ACTION_PAUSE_RESUME, REQUEST_PAUSE_RESUME);
            Notification.Metric.TimeDifference elapsed = running
                    ? Notification.Metric.TimeDifference.forStopwatch(base,
                            Notification.Metric.TimeDifference.FORMAT_CHRONOMETER)
                    : Notification.Metric.TimeDifference.forPausedStopwatch(Duration.ofMillis(passMs),
                            Notification.Metric.TimeDifference.FORMAT_CHRONOMETER);
            builder.setStyle(new Notification.MetricStyle().addMetric(new Notification.Metric(elapsed, line)))
                    .addAction(pauseAction)
                    .addAction(micAction)
                    .addAction(action(ctx, com.oplus.screenrecorder.floatwindow.R.string.notify_recording_stop,
                            ACTION_STOP, REQUEST_STOP));
        } else {
            // Post-uninstall/clear-data fallback before reboot: POST_PROMOTED_NOTIFICATIONS is reset to
            // ignore by AppOpsService.resetAllModes, so MetricStyle cannot be promoted. Ongoing CallStyle
            // (android.callType=2) is admitted to the Live Alerts notch capsule by SystemUIPlugin with the
            // same oplus_small_icon red dot and chronometer without requiring isPromotedOngoing.
            // Strip android.hangUpIntent post-build so CallStyleDataConverter.t() returns null (zero
            // End-Call phone icon on expanded/AoD cards), and add [Pause, Done, Microphone] so:
            //   - Expanded capsule card (.take(3) on [HangUp, Pause, Done, Mic]) renders clean [Pause] [Done]
            //     with bright white text on translucent frosted glass pills (zero End-Call icon).
            //   - Notification shade (CallStyle.makeCallLayout reverses to put HangUp last at index 3, and
            //     getEffectiveActions caps at 3 non-blank actions) drops HangUp completely and renders
            //     [Pause] [Done] [Microphone] (zero "Hang up" button, working mic toggle).
            Person recorder = new Person.Builder()
                    .setName(appName)
                    .setIcon(appIcon(ctx, smallIcon))
                    .build();
            PendingIntent stopPending = pending(ctx, ACTION_STOP, REQUEST_STOP);
            Notification.Action callPause = styledAction(ctx, running
                    ? com.oplus.screenrecorder.floatwindow.R.string.notify_recording_pause
                    : com.oplus.screenrecorder.floatwindow.R.string.notify_recording_continue,
                    ACTION_PAUSE_RESUME, REQUEST_PAUSE_RESUME);
            Notification.Action callStop = styledAction(ctx,
                    com.oplus.screenrecorder.floatwindow.R.string.notify_recording_stop,
                    ACTION_STOP, REQUEST_STOP);
            builder.setStyle(Notification.CallStyle.forOngoingCall(recorder, stopPending))
                    .addAction(callPause)
                    .addAction(callStop)
                    .addAction(micAction);
        }

        if (running) {
            builder.setWhen(System.currentTimeMillis() - (now - base))
                    .setShowWhen(true)
                    .setUsesChronometer(true);
        } else {
            builder.setShowWhen(false)
                    .setShortCriticalText(status.toString());
        }
        Notification built = builder.build();
        if (!promoted && built.extras != null) {
            built.extras.remove(EXTRA_HANG_UP_INTENT);
        }
        return built;
    }

    /** Solid recording dot on a transparent square, drawn once; the plugin scales it into the capsule slot. */
    private static Icon recordingDot() {
        Icon icon = sDotIcon;
        if (icon == null) {
            Bitmap bitmap = Bitmap.createBitmap(DOT_CANVAS_PX, DOT_CANVAS_PX, Bitmap.Config.ARGB_8888);
            Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
            paint.setColor(RECORDING_DOT_COLOR);
            float centre = DOT_CANVAS_PX / 2f;
            new Canvas(bitmap).drawCircle(centre, centre, DOT_CANVAS_PX * DOT_DIAMETER_RATIO / 2f, paint);
            icon = Icon.createWithBitmap(bitmap);
            sDotIcon = icon;
        }
        return icon;
    }

    private static PendingIntent pending(Context ctx, String intentAction, int requestCode) {
        Intent intent = new Intent(intentAction).setPackage(ctx.getPackageName());
        return PendingIntent.getBroadcast(ctx, requestCode, intent,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    /** Own-package broadcasts handled by NotificationControlMonitor, like the stock notification buttons. */
    private static Notification.Action action(Context ctx, int titleRes, String intentAction, int requestCode) {
        return new Notification.Action.Builder((Icon) null, ctx.getText(titleRes),
                pending(ctx, intentAction, requestCode)).build();
    }

    /** CallStyle fallback action styled with frosted glass pill and bright white text in SystemUIPlugin. */
    private static Notification.Action styledAction(Context ctx, int titleRes, String intentAction, int requestCode) {
        Bundle extras = new Bundle();
        extras.putInt(EXTRA_KEY_ACTION_TYPE, 1);
        extras.putString(EXTRA_KEY_ACTION_CONFIG, CALL_STYLE_PILL_CONFIG);
        return new Notification.Action.Builder((Icon) null, ctx.getText(titleRes),
                pending(ctx, intentAction, requestCode))
                .addExtras(extras)
                .build();
    }

    /** "Indicator location" row click (RecordSettingFragment.e): native COUI single-choice dialog. */
    public static void showChooser(final Activity activity, final COUIPreference row) {
        if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
            return;
        }
        final CharSequence[] titles = {
                activity.getText(com.oplus.screenrecorder.setting.R.string.control_type_fluid),
                activity.getText(com.oplus.screenrecorder.setting.R.string.control_type_float),
        };
        CharSequence[] summaries = {
                activity.getText(com.oplus.screenrecorder.setting.R.string.control_type_fluid_summary),
                activity.getText(com.oplus.screenrecorder.setting.R.string.control_type_float_summary),
        };
        final int checked = isLive(activity) ? CHOICE_LIVE : CHOICE_FLOAT;
        com.oplus.screenrecorder.setting.b adapter = new com.oplus.screenrecorder.setting.b(activity,
                com.support.dialog.R.layout.coui_select_dialog_singlechoice, titles, summaries, checked);
        e dialogBuilder = new e(activity, com.support.dialog.R.style.COUIAlertDialog_BottomAssignment);
        dialogBuilder.p0(com.oplus.screenrecorder.setting.R.string.control_type_tips);
        dialogBuilder.o0(adapter, checked, new DialogInterface.OnClickListener() {
            @Override
            public void onClick(DialogInterface dialog, int which) {
                if (which == CHOICE_LIVE || which == CHOICE_FLOAT) {
                    setLive(activity, which == CHOICE_LIVE);
                    if (row != null) {
                        row.W0(titles[which]);
                    }
                }
                dialog.dismiss();
            }
        });
        dialogBuilder.i0(com.oplus.screenrecorder.setting.R.string.recorder_clean_storage_cancel, null);
        dialogBuilder.Y(true);
        androidx.appcompat.app.b dialog = dialogBuilder.create();
        dialog.show();
        dialogBuilder.y0();
        ListView list = dialog.e();
        if (list != null) {
            list.setItemChecked(checked, true);
        }
    }
}
