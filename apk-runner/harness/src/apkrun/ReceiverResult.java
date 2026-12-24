package apkrun;

import android.content.BroadcastReceiver;
import android.os.Bundle;
import android.util.Log;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.shadows.ShadowBroadcastReceiver;
import org.robolectric.util.reflector.Direct;
import org.robolectric.util.reflector.ForType;

import static org.robolectric.util.reflector.Reflector.reflector;

/**
 * A receiver that sets a result (setResultCode, setResultData...) needs the PendingResult the system hands it before
 * onReceive. The harness attaches one when it delivers a receiver itself, yet ProfileInstallReceiver still threw "Call
 * while result is not pending" in Lotus (F-Droid corpus 2026-12-22), from a path the harness does not see. Here a
 * receiver with no PendingResult at that moment gets a plain (not ordered) one, as a phone always provides, and the
 * log says so. A result set after goAsync() is an app bug on a phone too; it is let through and logged the same way.
 */
@Implements(BroadcastReceiver.class)
public class ReceiverResult extends ShadowBroadcastReceiver {
    @RealObject private BroadcastReceiver real;

    @Implementation
    protected void checkSynchronousHint() {
        if (reflector(ReceiverReflector.class, real).getPendingResult() == null) {
            try {
                java.lang.reflect.Method c = org.robolectric.shadows.ShadowBroadcastPendingResult.class.getDeclaredMethod(
                        "create", int.class, String.class, Bundle.class, boolean.class);
                c.setAccessible(true);
                reflector(ReceiverReflector.class, real).setPendingResult((BroadcastReceiver.PendingResult) c.invoke(null, 0, null, null, false));
                Log.w("apkrun", real.getClass().getName() + " set a broadcast result with no PendingResult attached; the harness "
                        + "attached one (a phone always provides it before onReceive)");
            } catch (Throwable t) { /* leave it to the real check */ }
        }
        reflector(ReceiverReflector.class, real).checkSynchronousHint();
    }

    @ForType(BroadcastReceiver.class)
    interface ReceiverReflector {
        @Direct void checkSynchronousHint();
        void setPendingResult(BroadcastReceiver.PendingResult r);
        BroadcastReceiver.PendingResult getPendingResult();
    }
}
