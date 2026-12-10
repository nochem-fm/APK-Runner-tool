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

    @Implementation
    protected void callApplicationOnCreate(Application app) {
        REPORT.clear();
        installProviders(app);
        app.onCreate();   // what Instrumentation.callApplicationOnCreate does on a device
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
