package apkrun;

import android.app.Application;
import android.app.Instrumentation;
import android.content.ContentProvider;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.ProviderInfo;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.shadows.ShadowContentResolver;
import org.robolectric.shadows.ShadowInstrumentation;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * Android starts an app in this order: Application.attachBaseContext -> install the manifest's ContentProviders
 * (by initOrder, highest first) -> Application.onCreate. Robolectric skips the providers, so everything that
 * initialises itself from a provider was missing when onCreate ran: androidx.startup (WorkManager, ProcessLifecycle,
 * Emoji2), Firebase, FileProvider-based setups. OgenPlay 1.3 (2026-12-10) then failed all 26 checks with
 * "WorkManager is not initialized properly". This shadow restores the device order.
 * A provider that throws is reported (on a phone that would crash the app at start) and the start continues,
 * so the rest of the app can still be checked.
 */
@Implements(Instrumentation.class)
public class StartupProviders extends ShadowInstrumentation {
    /** what happened during the last application start; read by Harness into the report */
    public static final List<String> REPORT = new ArrayList<>();
    /** the providers this start created, by class name: a scenario that opens one uses this instance (one per process) */
    public static final java.util.Map<String, ContentProvider> STARTED = new java.util.HashMap<>();

    @Implementation
    protected void callApplicationOnCreate(Application app) {
        REPORT.clear(); STARTED.clear();
        try { org.robolectric.shadows.ShadowChoreographer.setPaused(false); } catch (Throwable ignored) { }   // Harness.FrameLoopGuard may have paused it
        OwnServiceBinding.newProcess();   // a new process: none of the app's services runs yet
        sharedStorage();
        newProcessSingletons(app);
        installProviders(app);
        app.onCreate();   // what Instrumentation.callApplicationOnCreate does on a device
    }

    /** Library singletons that a phone builds once per process, kept in static fields. The sandbox's classes (and so
     *  their statics) are shared by every scenario of one JVM, so the second scenario found WorkManager already set up
     *  with the first scenario's Context and its WorkManagerInitializer threw "WorkManager is already initialized"
     *  (muzei, F-Droid corpus 2026-12-14). Each start clears them, as a new process would. */
    static final String[][] PROCESS_SINGLETONS = {
        {"androidx.work.impl.WorkManagerImpl", "androidx.work.impl.WorkManagerImpl"},
    };

    static void newProcessSingletons(Application app) {
        for (String[] s : PROCESS_SINGLETONS) {
            try {
                Class<?> c = Class.forName(s[0], false, app.getClassLoader()), t = Class.forName(s[1], false, app.getClassLoader());
                for (java.lang.reflect.Field f : c.getDeclaredFields()) {
                    int m = f.getModifiers();
                    if (!java.lang.reflect.Modifier.isStatic(m) || java.lang.reflect.Modifier.isFinal(m) || !t.isAssignableFrom(f.getType())) continue;
                    f.setAccessible(true);
                    f.set(null, null);
                }
            } catch (Throwable notThere) { }
        }
    }

    /** A phone always has primary shared storage (/sdcard); Robolectric has none, so Environment.isExternalStorageManager()
     *  threw ArrayIndexOutOfBounds inside android.os.Environment (VLC 2026-12-11, SecondaryActivity: a tool limit read as a
     *  crash). This used to be set only when the scenario began, after Application.onCreate: SD Maid SE checks its storage
     *  permission from a coroutine its Application starts, and every scenario failed at start-up (F-Droid corpus 2026-12-13). */
    static void sharedStorage() {
        try {
            if (!android.os.Environment.MEDIA_MOUNTED.equals(android.os.Environment.getExternalStorageState()))
                org.robolectric.shadows.ShadowEnvironment.setExternalStorageState(android.os.Environment.MEDIA_MOUNTED);
            // ShadowEnvironment.reset() empties its list of volumes after each scenario; add /sdcard once per start
            boolean have = false;
            try {
                java.lang.reflect.Field f = org.robolectric.shadows.ShadowEnvironment.class.getDeclaredField("externalDirs");
                f.setAccessible(true);
                have = !((java.util.List<?>) f.get(null)).isEmpty();
            } catch (Throwable unknown) { }
            if (!have) org.robolectric.shadows.ShadowEnvironment.addExternalDir("sdcard");
        } catch (Throwable ignored) { }
    }

    static void installProviders(Application app) {
        ProviderInfo[] infos;
        try {
            PackageInfo pi = app.getPackageManager().getPackageInfo(app.getPackageName(),
                    PackageManager.GET_PROVIDERS | PackageManager.GET_META_DATA);
            infos = pi.providers;
        } catch (Throwable t) {
            REPORT.add("WARN: could not list the manifest's content providers (" + t + "); started without them, as plain Robolectric does");
            return;
        }
        if (infos == null || infos.length == 0) return;
        ProviderInfo[] sorted = infos.clone();
        Arrays.sort(sorted, (a, b) -> Integer.compare(b.initOrder, a.initOrder));
        String mainProc = app.getApplicationInfo().processName != null ? app.getApplicationInfo().processName : app.getPackageName();
        List<String> ok = new ArrayList<>();
        for (ProviderInfo info : sorted) {
            if (!info.enabled) continue;
            if (info.processName != null && !info.processName.equals(mainProc)) {
                REPORT.add("provider " + info.name + " runs in process " + info.processName + ": not started (only the main process is simulated)");
                continue;
            }
            try {
                Class<?> cls = Class.forName(info.name, false, app.getClassLoader());
                ContentProvider p = (ContentProvider) cls.getDeclaredConstructor().newInstance();
                p.attachInfo(app, info);   // calls onCreate, like ActivityThread.installProvider
                if (info.authority != null)
                    for (String auth : info.authority.split(";")) ShadowContentResolver.registerProviderInternal(auth, p);
                STARTED.put(info.name, p);
                ok.add(info.name.substring(info.name.lastIndexOf('.') + 1));
            } catch (Throwable t) {
                Throwable r = t;
                while (r.getCause() != null && r.getCause() != r) r = r.getCause();
                REPORT.add("WARN: content provider " + info.name + " threw while starting (before Application.onCreate): " + r
                        + ". On a phone this crashes the app at launch, unless it is a simulator limit (e.g. Google Play services).");
            }
        }
        if (!ok.isEmpty()) REPORT.add("content providers started before Application.onCreate, as on a device: " + String.join(", ", ok));
    }
}
