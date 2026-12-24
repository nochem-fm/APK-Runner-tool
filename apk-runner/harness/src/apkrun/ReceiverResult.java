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
        ReceiverReflector rr = reflector(ReceiverReflector.class, real);
        if (rr.getPendingResult() == null) {
            Throwable why = null;
            BroadcastReceiver.PendingResult pr = null;
            try {
                java.lang.reflect.Method c = org.robolectric.shadows.ShadowBroadcastPendingResult.class.getDeclaredMethod(
                        "create", int.class, String.class, Bundle.class, boolean.class);
                c.setAccessible(true);
                pr = (BroadcastReceiver.PendingResult) c.invoke(null, 0, null, null, false);
            } catch (Throwable t) { why = t; }
            if (pr == null) {
                // the framework's own constructor (API 34: code, data, extras, type, ordered, sticky, token, user, flags);
                // TYPE_UNREGISTERED (2) so finish() reports to no one
                try {
                    pr = org.robolectric.util.ReflectionHelpers.callConstructor(BroadcastReceiver.PendingResult.class,
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(int.class, 0),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(String.class, null),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(Bundle.class, null),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(int.class, 2),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(boolean.class, false),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(boolean.class, false),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(android.os.IBinder.class, null),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(int.class, 0),
                            org.robolectric.util.ReflectionHelpers.ClassParameter.from(int.class, 0));
                } catch (Throwable t) { if (why == null) why = t; }
            }
            if (pr != null) {
                try { rr.setPendingResult(pr); } catch (Throwable t) { why = t; }
            }
            if (rr.getPendingResult() == null)
                throw new IllegalStateException("Call while result is not pending (the harness could not attach a PendingResult to "
                        + real.getClass().getName() + ": " + causes(why) + ")", why);
            Log.w("apkrun", real.getClass().getName() + " set a broadcast result with no PendingResult attached; the harness "
                    + "attached one (a phone always provides it before onReceive)");
            return;   // the real check only logs for a non-ordered result
        }
        rr.checkSynchronousHint();
    }

    /** the chain of causes with each one's first frame: an InvocationTargetException alone said nothing (Lotus) */
    static String causes(Throwable t) {
        StringBuilder b = new StringBuilder();
        for (int k = 0; t != null && k < 5; k++, t = t.getCause()) {
            if (b.length() > 0) b.append(" <- ");
            b.append(t);
            StackTraceElement[] st = t.getStackTrace();
            if (st.length > 0) b.append(" at ").append(st[0]);
        }
        return b.toString();
    }

    @ForType(BroadcastReceiver.class)
    interface ReceiverReflector {
        @Direct void checkSynchronousHint();
        void setPendingResult(BroadcastReceiver.PendingResult r);
        BroadcastReceiver.PendingResult getPendingResult();
    }
}
