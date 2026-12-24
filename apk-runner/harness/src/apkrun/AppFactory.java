package apkrun;

import android.app.Activity;
import android.app.AppComponentFactory;
import android.app.Application;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.ContentProvider;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.util.Log;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.shadows.ShadowLoadedApk;
import org.robolectric.util.reflector.Direct;
import org.robolectric.util.reflector.ForType;

import java.util.Map;
import java.util.WeakHashMap;

import static org.robolectric.util.reflector.Reflector.reflector;

/**
 * An app's own AppComponentFactory (android:appComponentFactory) may build components only once the Application is up:
 * Metro and other DI libraries create a receiver with constructor arguments from the app's object graph. A phone creates
 * a manifest receiver when a broadcast arrives, after Application.onCreate. Robolectric creates every manifest receiver
 * while it installs the app, before onCreate, so the factory threw and the app never started (Burkan: "Couldn't call
 * constructor ... BootReceiver.<init>()", 14 of 14 scenarios, F-Droid corpus 2026-12-21). Here a receiver the app's
 * factory cannot build yet is registered as a stand-in that asks the factory again when a broadcast arrives.
 */
@Implements(className = "android.app.LoadedApk", isInAndroidSdk = false)
public class AppFactory extends ShadowLoadedApk {
    @RealObject private Object realApk;
    private static final Map<AppComponentFactory, AppComponentFactory> WRAPPED = new WeakHashMap<>();

    @Implementation(minSdk = 28)
    protected AppComponentFactory getAppFactory() {
        AppComponentFactory f = reflector(DirectReflector.class, realApk).getAppFactory();
        if (f == null || f.getClass() == AppComponentFactory.class || f instanceof Safe) return f;
        synchronized (WRAPPED) { return WRAPPED.computeIfAbsent(f, Safe::new); }
    }

    /** the app's factory, with instantiateReceiver that never fails at install time */
    static final class Safe extends AppComponentFactory {
        final AppComponentFactory app;
        Safe(AppComponentFactory app) { this.app = app; }

        @Override public ClassLoader instantiateClassLoader(ClassLoader cl, ApplicationInfo ai) { return app.instantiateClassLoader(cl, ai); }
        @Override public Application instantiateApplication(ClassLoader cl, String n) throws InstantiationException, IllegalAccessException, ClassNotFoundException { return app.instantiateApplication(cl, n); }
        @Override public Activity instantiateActivity(ClassLoader cl, String n, Intent i) throws InstantiationException, IllegalAccessException, ClassNotFoundException { return app.instantiateActivity(cl, n, i); }
        @Override public Service instantiateService(ClassLoader cl, String n, Intent i) throws InstantiationException, IllegalAccessException, ClassNotFoundException { return app.instantiateService(cl, n, i); }
        @Override public ContentProvider instantiateProvider(ClassLoader cl, String n) throws InstantiationException, IllegalAccessException, ClassNotFoundException { return app.instantiateProvider(cl, n); }
        @Override public BroadcastReceiver instantiateReceiver(ClassLoader cl, String n, Intent i) throws InstantiationException, IllegalAccessException, ClassNotFoundException {
            try {
                return app.instantiateReceiver(cl, n, i);
            } catch (RuntimeException | LinkageError e) {
                Log.w("apkrun", "the app's AppComponentFactory could not create receiver " + n + " yet (" + e + "); it is created "
                        + "when a broadcast arrives, as on a phone");
                return new Later(app, cl, n);
            }
        }
    }

    /** stands in for a receiver the app's factory could not build at install time; builds it on the first broadcast */
    static final class Later extends BroadcastReceiver {
        final AppComponentFactory app; final ClassLoader cl; final String name;
        Later(AppComponentFactory app, ClassLoader cl, String name) { this.app = app; this.cl = cl; this.name = name; }

        @Override public void onReceive(Context c, Intent in) {
            BroadcastReceiver r;
            try { r = app.instantiateReceiver(cl, name, in); }
            catch (Exception e) { throw new RuntimeException("could not create receiver " + name, e); }
            try { reflector(ReceiverResult.ReceiverReflector.class, r).setPendingResult(reflector(ReceiverResult.ReceiverReflector.class, this).getPendingResult()); } catch (Throwable ignored) { }
            r.onReceive(c, in);
        }
    }

    /** the receiver a phone would create for this broadcast: through the app's AppComponentFactory when it has one */
    static BroadcastReceiver newReceiver(Application app, Class<? extends BroadcastReceiver> cls, Intent in) throws Exception {
        try {
            Object apk = org.robolectric.util.ReflectionHelpers.getField(app, "mLoadedApk");
            if (apk != null) {
                AppComponentFactory f = reflector(LoadedApkReflector.class, apk).getAppFactory();
                if (f != null && f.getClass() != AppComponentFactory.class)
                    return f.instantiateReceiver(cls.getClassLoader(), cls.getName(), in);
            }
        } catch (NoSuchMethodError | RuntimeException | IllegalAccessException | InstantiationException e) { /* plain constructor below */ }
        // a class the conversion left package-private (androidx.tracing's StartupTracingConfigStoreIsEnabledGate in Play
        // Notepad: IllegalAccessException, 2026-12-23): ART instantiates manifest components regardless
        java.lang.reflect.Constructor<? extends BroadcastReceiver> k = cls.getDeclaredConstructor();
        k.setAccessible(true);
        return k.newInstance();
    }

    @ForType(className = "android.app.LoadedApk")
    interface DirectReflector {
        @Direct AppComponentFactory getAppFactory();
    }

    @ForType(className = "android.app.LoadedApk")
    interface LoadedApkReflector {
        AppComponentFactory getAppFactory();
    }
}
