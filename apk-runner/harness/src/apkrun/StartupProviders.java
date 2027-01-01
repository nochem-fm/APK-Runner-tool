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
        JvmKeyStore.install();
        systemPackages(app);
        phoneHardware(app);
        installTimePermissions(app);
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
        // androidx.startup remembers which initializers already ran (AppInitializer.sInstance.mInitialized). With
        // WorkManager cleared above but AppInitializer kept, the next start's InitializationProvider skipped
        // WorkManagerInitializer as "done" and WorkManager stayed uninitialised: "WorkManager is not initialized properly"
        // in a later scenario, PASS when run alone (5 apps, F-Droid corpus 2026-12-16/17, e.g. cifsdocumentsprovider, jtx)
        {"androidx.startup.AppInitializer", "androidx.startup.AppInitializer"},
        // Koin's global context lives as long as the process: the next start's KoinInitializer (or startKoin) threw
        // "A Koin Application has already been started" (F-Droid client com.machiav3lli.fdroid, 2026-12-27: FLAKY)
        {"org.koin.core.context.GlobalContext", "org.koin.core.Koin"},
        {"org.koin.core.context.GlobalContext", "org.koin.core.KoinApplication"},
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

    /** Packages every phone has that Robolectric does not list. "android" (the framework itself): OkHttp-based code read
     *  its version with getPackageInfo("android") and got NameNotFoundException (LearnTube's player service, F-Droid corpus
     *  2026-12-16). The WebView provider: WebView.getCurrentWebViewPackage() returned null, so Capacitor's
     *  isMinimumWebViewInstalled threw NullPointerException on versionName and no Capacitor app could open its screen
     *  (hkTransport, 2026-12-17). Both are registered as installed system packages, as on a phone. */
    static void systemPackages(Application app) {
        try {
            PackageManager pm = app.getPackageManager();
            org.robolectric.shadows.ShadowPackageManager spm = org.robolectric.shadow.api.Shadow.extract(pm);
            String[][] pk = {{"android", String.valueOf(android.os.Build.VERSION.SDK_INT), android.os.Build.VERSION.RELEASE},
                             {"com.google.android.webview", "677813500", "131.0.6778.135"}};
            for (String[] p : pk) {
                PackageInfo pi;
                try { pi = pm.getPackageInfo(p[0], 0); }
                catch (Throwable notInstalled) {
                    pi = new PackageInfo();
                    pi.packageName = p[0]; pi.versionCode = Integer.parseInt(p[1]); pi.versionName = p[2];
                    pi.applicationInfo = new android.content.pm.ApplicationInfo();
                    pi.applicationInfo.packageName = p[0]; pi.applicationInfo.enabled = true;
                    pi.applicationInfo.flags = android.content.pm.ApplicationInfo.FLAG_SYSTEM | android.content.pm.ApplicationInfo.FLAG_INSTALLED;
                    // a phone's packages are signed: media apps compare a caller's signature with the platform's
                    // (UAMP's PackageValidator, Retro Music: "Platform signature not found", 2026-12-28). One made-up
                    // certificate per package: it matches nothing real, as no app's certificate is the platform's.
                    pi.signatures = new android.content.pm.Signature[]{new android.content.pm.Signature(
                            ("apkrun-fake-certificate-" + p[0]).getBytes(java.nio.charset.StandardCharsets.UTF_8))};
                    spm.installPackage(pi);
                }
                if (p[0].equals("com.google.android.webview") && android.os.Build.VERSION.SDK_INT >= 26) {
                    try { if (android.webkit.WebView.getCurrentWebViewPackage() == null) org.robolectric.shadows.ShadowWebView.setCurrentWebViewPackage(pi); }
                    catch (Throwable ignored) { }
                }
            }
        } catch (Throwable ignored) { }
    }

    /** Permissions a phone grants when it installs the app, without asking: the "normal" ones it requests (INTERNET), and
     *  the ones it declares itself with protection "normal" or "signature". Robolectric granted none, and androidx's
     *  ContextCompat.registerReceiver, which guards a receiver with the app's own DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION
     *  below Android 13, threw in onResume (NoNonsense Notes on API 28 and 30, 2027-01-01). Permissions the user must
     *  allow (CAMERA) stay refused until the scenario's `grant` step. */
    static void installTimePermissions(Application app) {
        try {
            PackageInfo pi = app.getPackageManager().getPackageInfo(app.getPackageName(), PackageManager.GET_PERMISSIONS);
            if (pi.requestedPermissions == null) return;
            java.util.Set<String> free = systemNormalPermissions();
            if (pi.permissions != null) for (android.content.pm.PermissionInfo p : pi.permissions) {
                int base = p.protectionLevel & android.content.pm.PermissionInfo.PROTECTION_MASK_BASE;
                if (base == android.content.pm.PermissionInfo.PROTECTION_NORMAL || base == android.content.pm.PermissionInfo.PROTECTION_SIGNATURE) free.add(p.name);
            }
            List<String> grant = new ArrayList<>(Arrays.asList(pi.requestedPermissions));
            grant.retainAll(free);
            org.robolectric.Shadows.shadowOf(app).grantPermissions(grant.toArray(new String[0]));
        } catch (Throwable t) { REPORT.add("NOTE: the permissions a phone grants at install time could not be granted here (" + t + ")"); }
    }

    /** the "normal" permissions of this Android version, from the framework's own manifest */
    private static java.util.Set<String> systemNormalPermissions() throws Exception {
        java.util.Set<String> out = new java.util.HashSet<>();
        String ns = "http://schemas.android.com/apk/res/android";
        try (android.content.res.XmlResourceParser x = android.content.res.Resources.getSystem().getAssets().openXmlResourceParser("AndroidManifest.xml")) {
            for (int e = x.next(); e != org.xmlpull.v1.XmlPullParser.END_DOCUMENT; e = x.next())
                if (e == org.xmlpull.v1.XmlPullParser.START_TAG && x.getName().equals("permission")
                        && (x.getAttributeIntValue(ns, "protectionLevel", 0) & android.content.pm.PermissionInfo.PROTECTION_MASK_BASE) == 0)
                    out.add(x.getAttributeValue(ns, "name"));
        }
        return out;
    }

    /** What every phone has and Robolectric leaves empty (F-Droid corpus 2026-12-30):
     *  - a native library directory: ApplicationInfo.nativeLibraryDir was null, and SoLoader (React Native, Fresco) does
     *    new File(nativeLibraryDir) in Application.onCreate: NullPointerException, so the app never started
     *    (com.rootmyandroid). An empty directory: the app's own .so files are ARM code the JVM cannot load anyway, which
     *    apkrun reports as SKIP native when the app loads one.
     *  - cameras: getCameraIdList() and Camera.getNumberOfCameras() were empty, and a camera or flashlight app reads
     *    element 0 (vectorcamera, flashlighttiramisu: ArrayIndexOutOfBounds). A back camera with a flash and a front one,
     *    as on most phones; frames are not simulated. */
    static void phoneHardware(Application app) {
        try {
            android.content.pm.ApplicationInfo ai = app.getApplicationInfo();
            if (ai.nativeLibraryDir == null) {
                java.io.File lib = new java.io.File(app.getFilesDir().getParentFile(), "apkrun-lib");
                lib.mkdirs();
                ai.nativeLibraryDir = lib.getAbsolutePath();
                try {
                    PackageInfo pi = org.robolectric.shadow.api.Shadow.<org.robolectric.shadows.ShadowPackageManager>extract(app.getPackageManager())
                            .getInternalMutablePackageInfo(app.getPackageName());
                    if (pi != null && pi.applicationInfo != null && pi.applicationInfo.nativeLibraryDir == null) pi.applicationInfo.nativeLibraryDir = ai.nativeLibraryDir;
                } catch (Throwable ignored) { }
            }
        } catch (Throwable ignored) { }
        try {
            android.hardware.camera2.CameraManager cm = app.getSystemService(android.hardware.camera2.CameraManager.class);
            org.robolectric.shadows.ShadowCameraManager scm = org.robolectric.shadow.api.Shadow.extract(cm);
            if (cm.getCameraIdList().length == 0) {
                int[][] cams = {{android.hardware.camera2.CameraCharacteristics.LENS_FACING_BACK, 90, 1},
                                {android.hardware.camera2.CameraCharacteristics.LENS_FACING_FRONT, 270, 0}};
                for (int i = 0; i < cams.length; i++) {
                    android.hardware.camera2.CameraCharacteristics cc = org.robolectric.shadows.ShadowCameraCharacteristics.newCameraCharacteristics();
                    org.robolectric.shadows.ShadowCameraCharacteristics sc = org.robolectric.shadow.api.Shadow.extract(cc);
                    sc.set(android.hardware.camera2.CameraCharacteristics.LENS_FACING, cams[i][0]);
                    sc.set(android.hardware.camera2.CameraCharacteristics.SENSOR_ORIENTATION, cams[i][1]);
                    sc.set(android.hardware.camera2.CameraCharacteristics.FLASH_INFO_AVAILABLE, cams[i][2] == 1);
                    sc.set(android.hardware.camera2.CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL,
                            android.hardware.camera2.CameraMetadata.INFO_SUPPORTED_HARDWARE_LEVEL_FULL);
                    scm.addCamera(String.valueOf(i), cc);
                }
            }
        } catch (Throwable ignored) { }
        try {
            if (android.hardware.Camera.getNumberOfCameras() == 0) {
                for (int i = 0; i < 2; i++) {
                    android.hardware.Camera.CameraInfo ci = new android.hardware.Camera.CameraInfo();
                    ci.facing = i == 0 ? android.hardware.Camera.CameraInfo.CAMERA_FACING_BACK : android.hardware.Camera.CameraInfo.CAMERA_FACING_FRONT;
                    ci.orientation = i == 0 ? 90 : 270;
                    org.robolectric.shadows.ShadowCamera.addCameraInfo(i, ci);
                }
            }
        } catch (Throwable ignored) { }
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
