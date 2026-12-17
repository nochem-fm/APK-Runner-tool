package apkrun;

import android.content.Context;
import android.view.Display;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.shadows.ShadowContextImpl;
import org.robolectric.util.reflector.Direct;
import org.robolectric.util.reflector.ForType;

import static org.robolectric.util.reflector.Reflector.reflector;

/**
 * On a phone an Activity's base context is created for its window (ContextImpl.createActivityContext) and so is
 * "associated with a display": Activity.getDisplay() returns the screen's display. Robolectric gives activities the
 * Application's own ContextImpl, which is not, so getDisplay() threw "Tried to obtain display from a Context not
 * associated with one" (Sky Map's MainActivity.onCreate, F-Droid corpus 2026-12-17: every launch failed).
 * Since that ContextImpl is shared, the caller can't be told apart by the context itself: while an Activity callback
 * is on the stack the default display is returned; anywhere else it throws as on a phone (Android 12+ throws for the
 * Application context too, so that stays an app bug).
 */
@Implements(className = ShadowContextImpl.CLASS_NAME, isInAndroidSdk = false)
public class ActivityDisplay extends ShadowContextImpl {
    @RealObject private Context realContextImpl;

    @Implementation(minSdk = 30)
    protected Display getDisplay() {
        try {
            return reflector(ContextImplReflector.class, realContextImpl).getDisplay();
        } catch (UnsupportedOperationException notVisual) {
            if (!insideActivity()) throw notVisual;
            android.hardware.display.DisplayManager dm = (android.hardware.display.DisplayManager)
                    realContextImpl.getSystemService(Context.DISPLAY_SERVICE);
            Display d = dm != null ? dm.getDisplay(Display.DEFAULT_DISPLAY) : null;
            if (d == null) throw notVisual;
            return d;
        }
    }

    /** True while an android.app.Activity method (performCreate, onResume, a click dispatched to its window...) runs. */
    static boolean insideActivity() {
        for (StackTraceElement e : new Throwable().getStackTrace()) {
            String c = e.getClassName();
            if (c.equals("android.app.Activity") || c.equals("org.robolectric.android.controller.ActivityController")) return true;
        }
        return false;
    }

    @ForType(className = ShadowContextImpl.CLASS_NAME)
    interface ContextImplReflector {
        @Direct Display getDisplay();
    }
}
