package com.oplus.screenrecorder.liveupdate;

import android.content.Context;
import android.graphics.PointF;

import com.oplus.screenrecorder.common.n;
import com.oplus.screenrecorder.floatwindow.view.j;

/**
 * Indicator used in Live alerts mode, picked by FloatViewManager.F() (q1) before the stock choices.
 * It shows no floating window: the promoted recording notification is the indicator. The base class
 * keeps handling the selfie-camera overlay. Unlike the stock Light-Live-Alert indicator (g0), it
 * registers no listener, so nothing accumulates across recordings.
 */
public final class LiveIndicator extends j {
    private static final String TAG = "LiveUpdateIndicator";

    public LiveIndicator(Context context, p9.l dismissListener) {
        super(context, dismissListener);
    }

    @Override
    public n A() {
        return n.c.a(TAG);
    }

    @Override
    public PointF B() {
        return new PointF();
    }

    @Override
    public void C() {
    }

    public void d(boolean forceRemove) {
    }

    public void f() {
    }

    public void h() {
    }

    public void i() {
    }

    public void k() {
    }

    public void o() {
    }

    public void p(long a, long b, boolean c, boolean d) {
    }

    public void q(boolean add) {
    }

    public void r() {
    }

    public void s() {
    }

    public void t(boolean paused) {
    }

    public void u(boolean voipCall) {
    }

    public void w() {
    }
}
