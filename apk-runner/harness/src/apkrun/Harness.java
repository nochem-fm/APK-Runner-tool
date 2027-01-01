package apkrun;

import java.util.Arrays;

import android.app.Activity;
import android.app.Application;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.ContentProvider;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Bundle;
import android.os.IInterface;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.ParameterizedRobolectricTestRunner;
import org.robolectric.Robolectric;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.android.controller.ServiceController;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowLog;
import org.robolectric.shadows.ShadowToast;

import java.io.File;
import java.io.IOException;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Generic scenario runner. One Robolectric sandbox (fresh Application) per scenario.
 * Inputs (system properties):
 *   apkrun.scenarios  path to scenarios JSON: {"package":"..","scenarios":[{"name":..,"steps":[{"op":..}]}]}
 *   apkrun.outdir     directory where one result-N.json per scenario is written
 * Never throws out of a scenario: every outcome is written to the result file.
 */
@RunWith(ParameterizedRobolectricTestRunner.class)
@Config(shadows = {StartupProviders.class, LauncherState.class,
        RecordingShadows.Telephony.class, RecordingShadows.Connectivity.class, RecordingShadows.Wifi.class,
        RecordingShadows.LocationMgr.class, RecordingShadows.Bluetooth.class, RecordingShadows.BluetoothMgr.class,
        RecordingShadows.Sensors.class, RecordingShadows.Camera.class, TileShadow.class, OwnServiceBinding.class, ReceiverResult.class, AppFactory.class,
        WebViewParts.class, SaxParser.class})
public class Harness {
    // Android's keystore, before any Application exists (an app may open it in attachBaseContext)
    static {
        JvmKeyStore.install();
        // Android's process always has a default uncaught-exception handler (RuntimeInit's KillApplicationHandler); the
        // JVM under JUnit has none. Crash reporters chain to it: ACRA's ErrorReporterImpl took the null with `!!` and
        // threw a bare NullPointerException in attachBaseContext, so the app never started (HardWhere, AndStatus,
        // F-Droid corpus 2026-12-17/28). This one only prints, as the JVM's own default would.
        if (Thread.getDefaultUncaughtExceptionHandler() == null)
            Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
                System.err.println("Uncaught exception in thread " + t.getName() + ":");
                e.printStackTrace();
            });
    }

    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();

    /** VLC 2026-12-11: LibVLC.loadLibraries calls System.exit(1) when its .so cannot load, from a background thread, at a
     *  random point: the JVM died 72 times in one run and 60 scenarios were lost. On a phone System.exit ends only the app's
     *  process; here it would end the test runner. The exit is refused (SecurityException in the app's thread) and printed
     *  as APKRUN_EXIT_BLOCKED so the report says it. Needs -Djava.security.manager=allow (Java 18-23); a JDK without a
     *  SecurityManager keeps the old behaviour (the exit-probe hook still names the caller). */
    @SuppressWarnings("removal")
    private static void blockAppExit() {
        try {
            System.setSecurityManager(new SecurityManager() {
                @Override public void checkPermission(java.security.Permission p) { }
                @Override public void checkPermission(java.security.Permission p, Object ctx) { }
                @Override public void checkExit(int status) {
                    for (StackTraceElement f : Thread.currentThread().getStackTrace())
                        if (f.getClassName().equals("org.junit.runner.JUnitCore") && f.getMethodName().equals("main")) return;
                    StringBuilder b = new StringBuilder("APKRUN_EXIT_BLOCKED System.exit(" + status + ") in thread \"" + Thread.currentThread().getName() + "\":\n");
                    int n = 0;
                    for (StackTraceElement f : Thread.currentThread().getStackTrace()) if (n++ < 20) b.append("\tat ").append(f).append('\n');
                    System.err.print(b); System.err.flush();
                    throw new SecurityException("apkrun: System.exit(" + status + ") by the app was blocked (on a phone it ends the app's process)");
                }
            });
        } catch (Throwable t) {
            System.err.println("apkrun: cannot block System.exit on this JDK (" + t + ")");
        }
    }

    @ParameterizedRobolectricTestRunner.Parameters(name = "{0}")
    public static Collection<Object[]> data() throws Exception {
        // An app that calls System.exit/Runtime.exit ends the whole JVM with no crash report (VLC 2026-12-11: exit code 1
        // in different scenarios each run). JUnitCore.main's own exit at the end is normal; any other caller is printed.
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            for (java.util.Map.Entry<Thread, StackTraceElement[]> t : Thread.getAllStackTraces().entrySet()) {
                StackTraceElement[] st = t.getValue();
                boolean exiting = false, junit = false;
                for (StackTraceElement f : st) {
                    if (f.getClassName().equals("java.lang.Runtime") && (f.getMethodName().equals("exit") || f.getMethodName().equals("halt"))) exiting = true;
                    if (f.getClassName().equals("org.junit.runner.JUnitCore") && f.getMethodName().equals("main")) junit = true;
                }
                if (!exiting || junit) continue;
                StringBuilder b = new StringBuilder("APKRUN_EXIT_CALLER thread \"" + t.getKey().getName() + "\" called System.exit/Runtime.exit:\n");
                int n = 0;
                for (StackTraceElement f : st) if (n++ < 25) b.append("\tat ").append(f).append('\n');
                System.err.print(b); System.err.flush();
            }
        }, "apkrun-exit-probe"));
        blockAppExit();
        String path = System.getProperty("apkrun.scenarios");
        JsonObject root = JsonParser.parseString(new String(Files.readAllBytes(new File(path).toPath()), StandardCharsets.UTF_8)).getAsJsonObject();
        List<Object[]> out = new ArrayList<>();
        int i = 0;
        for (JsonElement e : root.getAsJsonArray("scenarios")) {
            JsonObject sc = e.getAsJsonObject();
            int idx = sc.has("_index") ? sc.get("_index").getAsInt() : i;   // apkrun re-runs a subset after a JVM crash
            i++;
            out.add(new Object[]{sc.get("name").getAsString(), idx, root.get("package").getAsString(), sc.toString()});
        }
        return out;
    }

    private final String name;
    private final int index;
    private final String pkg;
    private final JsonObject scenario;

    public Harness(String name, int index, String pkg, String json) {
        this.name = name;
        this.index = index;
        this.pkg = pkg;
        this.scenario = JsonParser.parseString(json).getAsJsonObject();
    }

    // ---- per-scenario state ----
    private final List<String> events = new ArrayList<>();
    private final List<String> startedActivities = new ArrayList<>();
    private final List<String> startedServices = new ArrayList<>();
    private final List<String> broadcasts = new ArrayList<>();
    private final List<String> toasts = new ArrayList<>();
    private final List<String> screenshots = new ArrayList<>();
    private final List<String> notes = new ArrayList<>();
    /** WebViews seen in this scenario (by identity): what each one loaded. Robolectric's WebView runs no page at all
     *  (no HTML, CSS or JavaScript), so a WebView screen is a WARN to check on the emulator, not a silent PASS. */
    private final java.util.LinkedHashMap<Integer, String> webViews = new java.util.LinkedHashMap<>();
    private final java.util.LinkedHashSet<String> webViewMissing = new java.util.LinkedHashSet<>();
    private final java.util.LinkedHashMap<Integer, android.webkit.WebView> webViewRefs = new java.util.LinkedHashMap<>();
    private final List<String> webViewRun = new ArrayList<>();   // what the WebView drive ran on the app's Java side
    private Throwable webViewCrash;
    private long shellStart = 0;

    /** threads alive when this scenario started; a thread started later belongs to the app's work in this scenario */
    private final java.util.Set<Thread> threadsAtStart = new java.util.HashSet<>(Thread.getAllStackTraces().keySet());

    /** An app often runs `su` on a background thread that is still working when the scenario's last step returns. This
     *  used to sleep 1.5 s after every scenario that had no shell command yet: most apps never run one, so that was 1.5 s
     *  of every scenario (good.apk: 7.5 of 11.4 s; ApiDemos about 12 minutes). Now it waits only while a thread started in
     *  this scenario is still running or sleeping (an idle pool thread is parked and does not count), up to 1.5 s. */
    private String waitShell() throws InterruptedException {
        long until = System.currentTimeMillis() + Long.getLong("apkrun.shellwait", 1500);
        while (true) {
            idle();
            String sh = shellSince();
            if (!sh.isEmpty() || System.currentTimeMillis() >= until || !appThreadBusy()) return sh;
            Thread.sleep(25);
        }
    }

    private boolean appThreadBusy() {
        Thread me = Thread.currentThread();
        for (Map.Entry<Thread, StackTraceElement[]> e : Thread.getAllStackTraces().entrySet()) {
            Thread t = e.getKey();
            if (t == me || threadsAtStart.contains(t) || !t.isAlive()) continue;
            String n = t.getName();
            if (n.startsWith("apkrun-") || n.startsWith("Robolectric") || n.startsWith("Common-Cleaner") || n.startsWith("Attach Listener")) continue;
            Thread.State st = t.getState();
            if (st == Thread.State.RUNNABLE || st == Thread.State.BLOCKED) return true;   // BLOCKED: waiting for a lock, work still to do
            StackTraceElement[] f = e.getValue();
            // Thread.sleep: on JDK 21 the top frame is Thread.beforeSleep / sleep0 / sleepNanos, not sleep itself
            if (st == Thread.State.TIMED_WAITING)
                for (int k = 0; k < Math.min(f.length, 4); k++)
                    if (f[k].getClassName().equals("java.lang.Thread") && f[k].getMethodName().toLowerCase(java.util.Locale.ROOT).contains("sleep")) return true;
            // waiting for a child process (`su`, `sh`): Process.waitFor() parks the thread (WAITING), but the app's work goes on
            for (int k = 0; k < Math.min(f.length, 8); k++)
                if (f[k].getClassName().startsWith("java.lang.ProcessImpl") || f[k].getClassName().startsWith("java.lang.ProcessHandleImpl")) return true;
        }
        return false;
    }

    /** simulated shell commands recorded since this scenario started */
    private String shellSince() {
        String lp = System.getProperty("apkrun.shelllog");
        if (lp == null) return "";
        try {
            byte[] b = Files.readAllBytes(new File(lp).toPath());
            int from = (int) Math.min(shellStart, b.length);
            return new String(b, from, b.length - from, StandardCharsets.UTF_8);
        } catch (Throwable t) { return ""; }
    }
    private final Map<String, Object> extra = new LinkedHashMap<>();
    private ActivityController<? extends Activity> ctl;
    private final List<Intent> startedIntents = new ArrayList<>();
    private Activity activity;
    /** screens under the current one (the app opened the current one from them), top first; see followScreens */
    private final java.util.Deque<ActivityController<? extends Activity>> backStack = new java.util.ArrayDeque<>();
    /** the Intent each followed screen was opened with (for onActivityResult when it closes) */
    private final Map<Activity, Intent> openedWith = new java.util.IdentityHashMap<>();
    /** startedIntents before this index were already followed or belong to a step that does not follow */
    private int followed = 0;
    /** steps after which the screen the app opened is shown, and a screen that finished is closed (as a device does) */
    private static final java.util.Set<String> FOLLOW_OPS = java.util.Set.of("click", "back", "set_text", "wait", "idle",
            "touch", "long_press", "swipe", "type", "enter", "back_press");
    /** the app's running services: one list with OwnServiceBinding, which adds the ones the app binds (it is cleared when
     *  the next Application starts, see StartupProviders) */
    private final List<ServiceController<? extends Service>> services = OwnServiceBinding.SERVICES;
    /** Intents of startService/startForegroundService the app sent and the harness has not run yet (see runStartedServices) */
    private final List<Intent> pendingServices = new ArrayList<>();
    private boolean inServices = false;
    private int startId = 0;
    /** rules of the fake `su` added by sim_su / sim_battery in this scenario (ahead of the run's base rules) */
    private final List<String> suRules = new ArrayList<>();
    private boolean suGrant = false;

    /** Robolectric's getSystemAvailableFeatures() returns null while no feature was registered; a device always returns
     *  an array (Windroid 2026-12-10: `pm.systemAvailableFeatures.firstOrNull{}` -> NPE, its home screen never opened).
     *  Register what any phone has: touchscreen, wifi, both orientations, and the GL ES version entry (name == null).
     *  No Vulkan/camera/telephony: an app that needs them sees a phone without them, and the report says so. */
    private void phoneFeatures(Application app) {
        try {
            org.robolectric.shadows.ShadowPackageManager spm = Shadows.shadowOf(app.getPackageManager());
            if (app.getPackageManager().getSystemAvailableFeatures() != null) return;
            String[] names = {"android.hardware.touchscreen", "android.hardware.touchscreen.multitouch",
                    "android.hardware.wifi", "android.hardware.screen.portrait", "android.hardware.screen.landscape",
                    "android.software.app_widgets", "android.software.home_screen"};
            for (String n : names) {
                android.content.pm.FeatureInfo fi = new android.content.pm.FeatureInfo();
                fi.name = n;
                spm.addSystemAvailableFeature(fi);
                spm.setSystemFeature(n, true);
            }
            android.content.pm.FeatureInfo gl = new android.content.pm.FeatureInfo();
            gl.reqGlEsVersion = 0x30002;   // OpenGL ES 3.2
            spm.addSystemAvailableFeature(gl);
            events.add("NOTE: simulated phone features: touchscreen, wifi, GL ES 3.2; no Vulkan, camera or telephony");
        } catch (Throwable t) {
            events.add("NOTE: could not register phone features: " + t);
        }
    }

    /** Robolectric reports an armeabi-v7a (32-bit) phone. An APK whose native code is only arm64-v8a (or only x86_64)
     *  cannot even be installed there, so the simulated phone is one that can install it: Windroid 2026-12-10 showed
     *  "device not supported: armeabi-v7a" instead of its home screen. Order follows a real device. */
    private void deviceAbis() {
        String p = System.getProperty("apkrun.abis", "");
        java.util.Set<String> apk = new java.util.HashSet<>(Arrays.asList(p.split(",")));
        String[] all, b64, b32;
        if (apk.contains("arm64-v8a") || (!apk.contains("armeabi-v7a") && !apk.contains("armeabi") && !apk.contains("x86") && !apk.contains("x86_64"))) {
            if (!apk.contains("arm64-v8a")) return;   // no native code: keep Robolectric's default
            all = new String[]{"arm64-v8a", "armeabi-v7a", "armeabi"}; b64 = new String[]{"arm64-v8a"}; b32 = new String[]{"armeabi-v7a", "armeabi"};
        } else if (apk.contains("x86_64") && !apk.contains("armeabi-v7a") && !apk.contains("armeabi") && !apk.contains("x86")) {
            all = new String[]{"x86_64", "x86"}; b64 = new String[]{"x86_64"}; b32 = new String[]{"x86"};
        } else {
            return;   // 32-bit ARM or x86 code: Robolectric's armeabi-v7a default can install it
        }
        org.robolectric.shadows.ShadowBuild.setSupportedAbis(all);
        org.robolectric.shadows.ShadowBuild.setSupported64BitAbis(b64);
        org.robolectric.shadows.ShadowBuild.setSupported32BitAbis(b32);
        events.add("NOTE: simulated device ABIs " + String.join(",", all) + " (the APK's native code is " + p + ")");
    }

    /** Which Context.*_SERVICE names give null or throw in Robolectric. With APKRUN_PROBE_SERVICES=1 the list is
     *  written as a NOTE, to see which services an app may miss here (a real phone answers all of them). */
    static List<String> missingServices(Application app) {
        List<String> miss = new ArrayList<>();
        for (java.lang.reflect.Field f : Context.class.getFields()) {
            if (!f.getName().endsWith("_SERVICE") || f.getType() != String.class
                    || !java.lang.reflect.Modifier.isStatic(f.getModifiers())) continue;
            String name;
            try { name = (String) f.get(null); } catch (Throwable t) { continue; }
            try {
                if (app.getSystemService(name) == null) miss.add(name + "=null");
            } catch (Throwable t) {
                miss.add(name + "=" + rootCause(t).getClass().getSimpleName());
            }
        }
        return miss;
    }

    /** Services a phone gives every app but Robolectric answers with null (probed on API 34 with APKRUN_PROBE_SERVICES=1):
     *  getSystemService() then returns null and the app crashes on its first call, which reads as an app bug. Each gets a
     *  binder whose methods answer defaults (0, false, null), so the real manager object exists, as on a phone with
     *  nothing to report. Off with APKRUN_NO_SERVICE_STUBS=1. Not here: services a phone app cannot get either (recovery,
     *  netd, ...), and ones whose manager needs native code here (performance_hint, dream; a stub left them null). */
    static final String[][] SERVICE_STUBS = {
            {"textservices", "com.android.internal.textservice.ITextServicesManager"},
            {"midi", "android.media.midi.IMidiManager"},
            {"consumer_ir", "android.hardware.IConsumerIrService"},
            {"hardware_properties", "android.os.IHardwarePropertiesManager"},
            {"people", "android.app.people.IPeopleManager"},
            {"game", "android.app.IGameManagerService"},
            {"domain_verification", "android.content.pm.verify.domain.IDomainVerificationManager"},
            {"media_metrics", "android.media.metrics.IMediaMetricsManager"},
            {"lights", "android.hardware.lights.ILightsManager"},
            {"netstats", "android.net.INetworkStatsService"},
            {"ethernet", "android.net.IEthernetManager"},
            {"healthconnect", "android.health.connect.aidl.IHealthConnectService"},
            {"grammatical_inflection", "android.app.IGrammaticalInflectionManager"},
    };

    /** A phone has the Play services and Play Store apps. Robolectric has neither, so an app that asks the package manager
     *  for them (version, enabled) took its "no Play services" path. They are registered as installed, enabled apps with
     *  a recent version; their services still answer nothing here. JarFix (fix 8) makes the availability check answer
     *  SUCCESS. Off with APKRUN_NO_GMS_FAKE=1 (a phone without Play services). */
    private void playServices(Application app) {
        if (System.getenv("APKRUN_NO_GMS_FAKE") != null) return;
        boolean uses;
        try { Class.forName("com.google.android.gms.common.GoogleApiAvailabilityLight", false, app.getClassLoader()); uses = true; }
        catch (Throwable t) { uses = false; }
        try {
            org.robolectric.shadows.ShadowPackageManager spm = Shadows.shadowOf(app.getPackageManager());
            String[][] pk = {{"com.google.android.gms", "243934000", "24.39.34 (190400-123456789)"}, {"com.android.vending", "84261310", "42.6.13-31"}};
            for (String[] p : pk) {
                try { app.getPackageManager().getPackageInfo(p[0], 0); continue; } catch (Throwable notInstalled) { }
                android.content.pm.PackageInfo pi = new android.content.pm.PackageInfo();
                pi.packageName = p[0]; pi.versionCode = Integer.parseInt(p[1]); pi.versionName = p[2];
                pi.applicationInfo = new android.content.pm.ApplicationInfo();
                pi.applicationInfo.packageName = p[0]; pi.applicationInfo.enabled = true;
                pi.applicationInfo.flags = android.content.pm.ApplicationInfo.FLAG_SYSTEM | android.content.pm.ApplicationInfo.FLAG_INSTALLED;
                spm.installPackage(pi);
            }
            if (uses) events.add("NOTE: simulated Google Play services 24.39 and Play Store: the availability check answers SUCCESS, "
                    + "but calls into Play services (location, sign-in, push token, ...) get no answer here. The emulator has the real ones.");
        } catch (Throwable t) {
            events.add("NOTE: could not register Play services: " + t);
        }
    }

    /** Fake answers the app really received in this scenario: "service.method" -> calls. A stub answers 0/false/null, so a
     *  PASS that went through one rests on the simulation (Gesher lists the stand-in methods each app called, for the same
     *  reason). Static: the binder registry outlives one Harness instance; cleared once a scenario's result is built (so the
     *  next scenario keeps what its Application.onCreate called). Robolectric's own services add theirs via shadowCall(). */
    static final Map<String, Integer> FAKE_CALLS = Collections.synchronizedMap(new LinkedHashMap<>());

    /** Answers of Robolectric's own simulated services (RecordingShadows) that a sim_telephony / sim_network step of this
     *  scenario set before the app asked: the scenario chose them, so they are not fake from the user's point of view.
     *  SCENARIO_SET holds the "service.method" keys the steps set so far; SCENARIO_CALLS the app's calls to them. */
    static final Set<String> SCENARIO_SET = Collections.synchronizedSet(new java.util.HashSet<>());
    static final Map<String, Integer> SCENARIO_CALLS = Collections.synchronizedMap(new LinkedHashMap<>());

    /** an app call to a method of a Robolectric shadow (see RecordingShadows): fake, unless the scenario set the answer */
    static void shadowCall(String key) {
        (SCENARIO_SET.contains(key) ? SCENARIO_CALLS : FAKE_CALLS).merge(key, 1, Integer::sum);
    }

    @SuppressWarnings("unchecked")
    static <E extends Throwable> E sneaky(Throwable t) throws E { throw (E) t; }

    static List<String> counted(Map<String, Integer> m) {
        List<String> out = new ArrayList<>();
        synchronized (m) { for (Map.Entry<String, Integer> e : m.entrySet()) out.add(e.getKey() + (e.getValue() > 1 ? " x" + e.getValue() : "")); }
        return out;
    }

    static final java.util.concurrent.atomic.AtomicLong SESSION_IDS = new java.util.concurrent.atomic.AtomicLong();

    static IInterface recordingStub(String service, Class<?> iface) {
        java.lang.reflect.InvocationHandler h = (proxy, m, args) -> {
            switch (m.getName()) {
                case "hashCode": if (m.getParameterCount() == 0) return System.identityHashCode(proxy); break;
                case "equals": if (m.getParameterCount() == 1) return proxy == args[0]; break;
                case "toString": if (m.getParameterCount() == 0) return "apkrun stub " + service; break;
                case "asBinder": return null;   // as Robolectric's own null proxy
                default: break;
            }
            FAKE_CALLS.merge(service + "." + m.getName(), 1, Integer::sum);
            Class<?> r = m.getReturnType();
            // media_metrics.getPlaybackSessionId & co: a phone gives a new id; null made PlaybackSession's constructor throw
            // on ExoPlayer's playback thread, which then died, and every later call of the player failed ("sending message
            // to a Looper thread that has died": podcasts, subtracks, F-Droid corpus 2026-12-15)
            if (r == String.class && m.getName().endsWith("SessionId")) return "apkrun-" + SESSION_IDS.incrementAndGet();
            if (!r.isPrimitive() || r == void.class) return null;
            if (r == boolean.class) return false;
            if (r == char.class) return (char) 0;
            if (r == long.class) return 0L;
            if (r == float.class) return 0f;
            if (r == double.class) return 0d;
            if (r == byte.class) return (byte) 0;
            if (r == short.class) return (short) 0;
            return 0;
        };
        return (IInterface) java.lang.reflect.Proxy.newProxyInstance(iface.getClassLoader(), new Class<?>[]{iface}, h);
    }

    static List<String> stubServices() {
        List<String> added = new ArrayList<>();
        if (System.getenv("APKRUN_NO_SERVICE_STUBS") != null) return added;
        try {
            Class<?> ssm = org.robolectric.shadows.ShadowServiceManager.class;
            java.lang.reflect.Field mf = ssm.getDeclaredField("binderServices"); mf.setAccessible(true);
            @SuppressWarnings("unchecked") Map<String, Object> map = (Map<String, Object>) mf.get(null);
            java.lang.reflect.Method add = ssm.getDeclaredMethod("addBinderService", String.class, Class.class, IInterface.class);
            for (String[] sv : SERVICE_STUBS) {
                if (map.containsKey(sv[0])) continue;
                Class<?> iface;
                try { iface = Class.forName(sv[1]); } catch (ClassNotFoundException notOnThisApi) { continue; }
                add.invoke(null, sv[0], iface, recordingStub(sv[0], iface));
                if (map.containsKey(sv[0])) added.add(sv[0]);
            }
        } catch (Throwable t) {
            added.add("(could not add: " + t + ")");
        }
        return added;
    }

    /** Play services client code that bound to the Play services app: here that app is simulated and never answers. */
    static List<String> playServicesBindings() {
        List<String> out = new ArrayList<>();
        try {
            for (Object c : Shadows.shadowOf(RuntimeEnvironment.getApplication()).getBoundServiceConnections()) {
                String n = c.getClass().getName();
                if (n.startsWith("com.google.android.gms.") || n.startsWith("com.google.firebase.")) out.add(n);
            }
        } catch (Throwable ignore) { }
        return out;
    }

    /**
     * An endless animation (a progress spinner, a looping Compose animation) asks for a new frame in every frame. With
     * Robolectric's default (choreographer not paused) each request moves the simulated clock on and runs the next
     * frame at once, so Looper idle() never ran out of work: the scenario "hung" until apkrun stopped the JVM after
     * 180 s (subtracks, sinceus, comfychair: F-Droid corpus 2026-12-13..15; subtracks runs normally on the emulator).
     * This guard watches the main thread: when it has been inside idle() running frame after frame for several
     * seconds while the simulated clock went on by more than 10 s, the choreographer is paused. Frames then run only
     * when the harness lets time pass (frames(), wait, explore), as on a phone where one frame comes every 16 ms.
     * ShadowChoreographer.reset() un-pauses it for the next scenario. APKRUN_NO_FRAME_GUARD=1 turns it off.
     */
    static final class FrameLoopGuard extends Thread {
        private final Thread main;
        volatile boolean done, tripped;
        FrameLoopGuard(Thread main) { super("apkrun-frame-guard"); setDaemon(true); this.main = main; }
        @Override public void run() {
            long firstClock = -1; int hits = 0;
            while (!done) {
                try { Thread.sleep(Long.getLong("apkrun.frameguard.ms", 2000)); } catch (InterruptedException e) { return; }
                if (done) return;
                boolean inIdle = false, inFrame = false;
                for (StackTraceElement f : main.getStackTrace()) {
                    String c = f.getClassName();
                    if (c.equals("org.robolectric.shadows.ShadowPausedLooper") && f.getMethodName().equals("idle")) inIdle = true;
                    if (c.equals("android.view.Choreographer") || c.equals("org.robolectric.shadows.ShadowChoreographer")
                            || c.startsWith("org.robolectric.shadows.ShadowDisplayEventReceiver")) inFrame = true;
                }
                long clock;
                try { clock = android.os.SystemClock.uptimeMillis(); } catch (Throwable t) { return; }
                if (!(inIdle && inFrame)) { hits = 0; firstClock = -1; continue; }
                if (firstClock < 0) firstClock = clock;
                if (++hits >= 3 && clock - firstClock > 10_000) {
                    org.robolectric.shadows.ShadowChoreographer.setPaused(true);
                    tripped = true;
                    return;
                }
            }
        }
    }

    @Test
    public void run() throws Throwable {
        long t0 = System.currentTimeMillis();
        FrameLoopGuard guard = null;
        if (System.getenv("APKRUN_NO_FRAME_GUARD") == null) { guard = new FrameLoopGuard(Thread.currentThread()); guard.start(); }
        String shellLogPath = System.getProperty("apkrun.shelllog");
        // the shell log is NOT truncated per scenario: apps often run `su` on a background thread that finishes after
        // the scenario's last step; truncating made those calls vanish from the report. Each scenario reads from its own offset.
        if (shellLogPath != null) shellStart = new File(shellLogPath).length();
        try { writeSuRules(); } catch (Throwable ignore) { }   // the previous scenario's sim_su rules end with it
        String status = "PASS";
        String category = null;
        String stack = null;
        String failedStep = null;
        int stepNo = 0;
        try {
            Application app = RuntimeEnvironment.getApplication();
            events.add("Application ready: " + app.getClass().getName());
            for (String r : StartupProviders.REPORT) events.add("NOTE: " + r);
            // FAKE_CALLS is NOT cleared here: Application.onCreate already ran (before this method) and its calls to the
            // simulated services belong to this scenario. It is cleared after the previous scenario's result was written.
            phoneFeatures(app);
            deviceAbis();
            defaultBattery();
            playServices(app);
            List<String> stubs = stubServices();
            if (System.getenv("APKRUN_PROBE_SERVICES") != null) events.add("NOTE: services added as empty stubs: " + stubs);
            if (System.getenv("APKRUN_PROBE_SERVICES") != null) events.add("NOTE: services missing here: " + String.join(", ", missingServices(app)));
            StartupProviders.sharedStorage();   // done before Application.onCreate too; again in case a scenario step reset it
            JsonArray steps = scenario.has("steps") ? scenario.getAsJsonArray("steps") : new JsonArray();
            for (JsonElement se : steps) {
                JsonObject st = se.getAsJsonObject();
                stepNo++;
                failedStep = stepNo + ": " + st;
                step(st);
                collect();
                if (FOLLOW_OPS.contains(str(st, "op", "")) && !(scenario.has("follow") && !scenario.get("follow").getAsBoolean())) followScreens();
                followed = startedIntents.size();
            }
            failedStep = null;
        } catch (Throwable t) {
            Throwable root = rootCause(t);
            category = classify(t);
            if ("exception".equals(category) && simulatorLimit(t)) category = "simulator-limit";
            status = "native".equals(category) ? "SKIP" : ("simulator-limit".equals(category) || "app-exit".equals(category)) ? "WARN" : "FAIL";
            stack = trace(t);
            if ("app-exit".equals(category))
                stack = "The app's own crash handler called System.exit after an earlier error (VLC: VlcCrashHandler, exit(10), after its "
                      + "native player could not load). The harness blocks that exit, so the crash shows up as this SecurityException; "
                      + "the original error is in the log lines of this scenario (look for the app's crash-handler tag). Check the flow "
                      + "in the emulator.\n" + stack;
            events.add("ERROR " + t.getClass().getName() + ": " + t.getMessage());
            if (root != t) events.add("ROOT CAUSE " + root.getClass().getName() + ": " + root.getMessage());
            if (liveFailed != null) failedStep = "live command " + liveFailed;
        }
        try { collect(); } catch (Throwable ignore) { }
        if (!live && !webViews.isEmpty() && Boolean.parseBoolean(System.getProperty("apkrun.webviewdrive", "true"))) {
            try { driveWebViews(); } catch (Throwable t) { webViewRun.add("the WebView drive stopped: " + t); }
            try { collect(); } catch (Throwable ignore) { }
        }
        if (!webViews.isEmpty()) {
            StringBuilder w = new StringBuilder();
            if (!webViewMissing.isEmpty()) w.append("The WebView loads a page that is NOT in the APK (on a phone it shows an error page, "
                    + "net::ERR_FILE_NOT_FOUND): ").append(String.join(", ", webViewMissing)).append("\n");
            w.append("WebView page not drawn here: Robolectric's WebView has no HTML, CSS or JavaScript engine. What the app gave its WebView(s):\n");
            for (String d : webViews.values()) w.append("  ").append(d).append("\n");
            if (!webViewRun.isEmpty()) {
                w.append("The app's Java side of the page was run (page-load callbacks, each link through the app's WebViewClient, "
                        + "each JS bridge call written in the page with literal arguments; on a phone bridge methods run on a background "
                        + "thread, here on the main thread):\n");
                for (String r : webViewRun) w.append("  ").append(r).append("\n");
                w.append("Not run: the page's own JavaScript (DOM changes, other scripts) and how it looks. ");
            }
            w.append("Check the page on the emulator (apkrun android run app.apk --explore 25, or the GitHub route): there the "
                    + "real WebView shows it and explore taps its HTML buttons and links.");
            if (webViewCrash != null && !"FAIL".equals(status)) {
                status = "FAIL"; category = "webview-java"; stack = "The app's WebView Java code threw when the page's links or bridge calls were run (in a WebViewClient callback that "
                        + "crashes the app on a phone; in a JS bridge method the page gets a JavaScript error and the button does nothing).\n" + trace(webViewCrash) + "\n" + w;
            }
            else if (!webViewMissing.isEmpty() && !"FAIL".equals(status)) { status = "FAIL"; category = "webview-missing-page"; stack = w.toString(); }
            else if ("PASS".equals(status)) { status = "WARN"; category = "webview"; stack = w.toString(); }
            else stack = (stack != null ? stack + "\n" : "") + w;   // the app's own error stays first
        }
        if (guard != null) {
            guard.done = true; guard.interrupt();
            if (guard.tripped) notes.add("the screen asked for a new frame in every frame without end (an endless animation, e.g. a progress "
                    + "spinner): Robolectric ran those frames back to back and the scenario could not finish. The harness then let frames "
                    + "run only as time passes (as on a phone, one every 16 ms); the steps after it ran normally");
        }
        List<String> fake = counted(FAKE_CALLS);
        List<String> setByScenario = counted(SCENARIO_CALLS);
        FAKE_CALLS.clear(); SCENARIO_CALLS.clear(); SCENARIO_SET.clear();   // the next scenario starts from nothing
        for (String b : playServicesBindings()) fake.add("Play services binding " + b + " (never answered)");

        JsonObject res = new JsonObject();
        res.addProperty("name", name);
        res.addProperty("status", status);
        if (category != null) res.addProperty("category", category);
        if (failedStep != null) res.addProperty("failed_step", failedStep);
        res.addProperty("duration_ms", System.currentTimeMillis() - t0);
        res.add("events", GSON.toJsonTree(events));
        res.add("started_activities", GSON.toJsonTree(startedActivities));
        res.add("started_services", GSON.toJsonTree(startedServices));
        res.add("broadcasts", GSON.toJsonTree(broadcasts));
        res.add("toasts", GSON.toJsonTree(toasts));
        if (!screenshots.isEmpty()) res.add("screenshots", GSON.toJsonTree(screenshots));
        if (!notes.isEmpty()) res.add("notes", GSON.toJsonTree(notes));
        if (!fake.isEmpty()) res.add("fake_answers", GSON.toJsonTree(fake));
        if (!setByScenario.isEmpty()) res.add("scenario_answers", GSON.toJsonTree(setByScenario));
        List<String> logs = new ArrayList<>();
        try {
            for (ShadowLog.LogItem l : ShadowLog.getLogs()) {
                if ("LifecycleMonitor".equals(l.tag)) continue;
                logs.add(level(l.type) + "/" + l.tag + ": " + l.msg + (l.throwable != null ? "  [" + l.throwable + "]" : ""));
            }
        } catch (Throwable ignore) { }
        res.add("logs", GSON.toJsonTree(logs));
        if (shellLogPath != null) {
            try {
                String sh = shellSince();
                if (sh.isEmpty()) sh = waitShell();   // give background `su` threads a moment
                List<String> cmds = new ArrayList<>();
                for (String l : sh.split("\n")) if (!l.isEmpty()) cmds.add(l);
                if (!cmds.isEmpty()) res.add("shell_commands", GSON.toJsonTree(cmds));
            } catch (Throwable ignore) { }
        }
        if (!extra.isEmpty()) res.add("extra", GSON.toJsonTree(extra));
        if (stack != null) res.addProperty("stack", stack);
        File dir = new File(System.getProperty("apkrun.outdir"));
        dir.mkdirs();
        Files.write(new File(dir, "result-" + index + ".json").toPath(), GSON.toJson(res).getBytes(StandardCharsets.UTF_8));
        endProcess();
    }

    /** The scenario is over: on a phone the app's process would end here, with every service in it. Robolectric keeps the
     *  app's classes (and their static state) for the next scenario in this JVM, so a service still running kept what it
     *  registered in statics: Squeezer's media session id was "already in use" when the next scenario created the
     *  service again ("Session ID must be unique", F-Droid corpus 2026-12-15: FAIL in the JVM, PASS alone). The running
     *  services are destroyed (onDestroy releases such registrations); errors here are not part of the result. */
    private void endProcess() {
        for (ServiceController<? extends Service> sc : new ArrayList<>(services)) {
            try { sc.destroy(); idle(); }
            catch (Throwable t) { System.err.println("apkrun: at the end of the scenario, onDestroy of " + sc.get().getClass().getName() + " threw " + t); }
        }
        services.clear();
        OwnServiceBinding.BIND_ONLY.clear();
    }

    // ---------------------------------------------------------------- steps
    private void step(JsonObject st) throws Throwable {
        String op = str(st, "op");
        Application app = RuntimeEnvironment.getApplication();
        // an activity that closed itself in onCreate (launch() destroyed it, as a device would) has no screen to rotate,
        // pause or explore; the smoke steps after the launch used to throw "No activity" from the framework's FragmentManager
        if (activity != null && activity.isDestroyed() && java.util.Set.of("lifecycle_full", "pause", "resume", "stop", "destroy",
                "recreate", "rotate", "set_qualifiers", "back", "screenshot", "explore").contains(op)) {
            events.add("skipped " + op + ": the activity already closed itself");
            return;
        }
        switch (op) {
            case "launch": launch(st, false); break;
            case "launch_main": launch(st, true); break;
            case "lifecycle_full": lifecycleFull(); break;
            case "pause": need().pause(); break;
            case "resume": need().resume(); break;
            case "stop": need().stop(); break;
            case "destroy": need().destroy(); break;
            case "recreate": ctl = cast(need().recreate()); activity = ctl.get(); break;
            case "rotate": {
                org.robolectric.RuntimeEnvironment.setQualifiers("+land");
                need().configurationChange();
                // the controller made a new activity (the app does not handle the change itself): a live session goes on with
                // it. Scenarios keep the old behaviour: their steps after rotate are skipped (smoke's baselines rest on it)
                if (live || scenario.has("recorded")) { sameController(); turnedUnder.addAll(backStack); }
                events.add("rotated to landscape");
                break;
            }
            case "set_qualifiers": {
                org.robolectric.RuntimeEnvironment.setQualifiers(str(st, "value"));
                if (ctl != null) ctl.configurationChange();
                events.add("qualifiers -> " + RuntimeEnvironment.getQualifiers());
                break;
            }
            case "back": activity().onBackPressed(); idle(); break;
            case "idle": idle(); break;
            case "dump_files": {   // print the app's own files (e.g. crash reports it saved and swallowed), path relative to the data dir
                File base = RuntimeEnvironment.getApplication().getFilesDir().getParentFile();
                File d = new File(base, str(st, "path", "files"));
                java.util.Deque<File> q = new java.util.ArrayDeque<>(); q.add(d); int shown = 0;
                while (!q.isEmpty() && shown < 20) {
                    File f = q.poll();
                    if (f.isDirectory()) { File[] l = f.listFiles(); if (l != null) q.addAll(Arrays.asList(l)); continue; }
                    byte[] b = Files.readAllBytes(f.toPath());
                    events.add("file " + base.toPath().relativize(f.toPath()) + " (" + b.length + " bytes):\n"
                        + new String(b, 0, Math.min(b.length, 6000), StandardCharsets.UTF_8));
                    shown++;
                }
                if (shown == 0) events.add("no files under " + d);
                break;
            }
            case "wait": {   // real time passes (background threads, coroutines on Dispatchers.IO) while the main looper keeps running frames
                long until = System.currentTimeMillis() + (st.has("ms") ? st.get("ms").getAsLong() : 2000);
                while (System.currentTimeMillis() < until) { frames(5); Thread.sleep(50); }
                break;
            }
            case "click": {
                View v = findOrNull(st);
                if (v == null) {   // a Jetpack Compose element: run its semantics OnClick, as compose-ui-test does
                    SemHit h = composeFind(st, "OnClick");
                    if (h == null) throw new AssertionError("view not found (Views and Compose): " + st + "\n" + dumpTree());
                    semAction(h.cfg.get("OnClick"));
                    idle(); frames(10);
                    events.add("clicked compose " + h.label());
                    break;
                }
                Boolean was = v instanceof android.widget.Checkable ? ((android.widget.Checkable) v).isChecked() : null;
                if (v instanceof android.widget.EditText && v.isEnabled()) v.requestFocus();   // a finger on a text field gives it the focus
                String via = tap(v);
                if (via == null && !(v instanceof android.widget.EditText)) events.add("click: neither the view nor a view around it has a click handler: " + describe(v));
                idle();
                collect();
                long bg = settleBackground();
                events.add("clicked " + describe(v) + (via != null && !via.isEmpty() ? " -> " + via : "") + (was != null ? " (checked " + was + " -> " + ((android.widget.Checkable) v).isChecked() + ")" : "")
                        + (bg > 0 ? " (waited " + bg + " ms for the app's background work)" : ""));
                break;
            }
            case "set_text": {
                View v = findOrNull(st);
                if (v == null) {   // a Compose TextField: its semantics SetText action, as performTextReplacement does
                    SemHit h = composeFind(st, "SetText");
                    if (h == null) throw new AssertionError("text field not found (Views and Compose): " + st + "\n" + dumpTree());
                    semAction(h.cfg.get("SetText"), annotated(str(st, "value")));
                    idle(); frames(10);
                    events.add("set text on compose " + h.label());
                    break;
                }
                if (!(v instanceof TextView)) throw new AssertionError("set_text: not a TextView: " + describe(v));
                ((TextView) v).setText(str(st, "value"));
                if (v instanceof android.widget.EditText) ((android.widget.EditText) v).setSelection(((TextView) v).length());   // as after typing it
                events.add("set text on " + describe(v));
                break;
            }
            case "assert_text": assertText(st); break;
            case "assert_exists": if (findOrNull(st) == null && composeFind(st, null) == null) find(st); break;
            case "assert_activity_started": assertActivityStarted(st); break;
            case "assert_toast": {
                // A toast that a background thread posts can land a moment after the click's wait ended (on a slow CI
                // runner the thread had already left `su` but not yet posted to the main looper). So when it is not
                // there yet, keep the looper running up to apkrun.toastwait ms (default 1500) before failing.
                String c = str(st, "contains");
                long until = System.currentTimeMillis() + Long.getLong("apkrun.toastwait", 1500);
                boolean ok = false;
                while (true) {
                    collect();
                    for (String s : toasts) if (s.contains(c)) ok = true;
                    if (ok || System.currentTimeMillis() >= until) break;
                    frames(2); Thread.sleep(25); idle();
                }
                if (!ok) throw new AssertionError("no toast containing '" + c + "'; toasts=" + toasts);
                break;
            }
            case "assert_log": {
                String c = str(st, "contains");
                boolean ok = false;
                for (ShadowLog.LogItem l : ShadowLog.getLogs()) if (l.msg != null && l.msg.contains(c)) ok = true;
                if (!ok) throw new AssertionError("no log line containing '" + c + "'");
                break;
            }
            case "start_service": startService(st); break;
            case "bind_system_service": bindSystemService(st); break;
            case "stop_services": for (ServiceController<? extends Service> s : new ArrayList<>(services)) s.destroy(); services.clear(); OwnServiceBinding.BIND_ONLY.clear(); break;
            case "broadcast": broadcast(st); break;
            case "deliver_receiver": deliverReceiver(st); break;
            case "grant": Shadows.shadowOf(app).grantPermissions(str(st, "permission")); break;
            case "provider": provider(st); break;
            case "call": call(st); break;
            case "dump": extra.put("view_tree_" + extra.size(), dumpTree()); break;
            case "sim_telephony": simTelephony(st); break;
            case "sim_network": simNetwork(st); break;
            case "sim_su": simSu(st); break;
            case "sim_battery": simBattery(st); break;
            case "sim_boot": {
                Intent bi = new Intent(Intent.ACTION_BOOT_COMPLETED).setPackage(pkg);
                RuntimeEnvironment.getApplication().sendBroadcast(bi); idle(); events.add("BOOT_COMPLETED broadcast"); break;
            }
            case "assert_shell": {
                String c = str(st, "contains");
                String all = shellSince();
                if (!all.contains(c)) throw new AssertionError("no simulated shell command containing '" + c + "'; recorded=\n" + all);
                break;
            }
            case "screenshot": screenshot(st); break;
            case "explore": explore(st); break;
            case "touch": case "long_press": case "swipe": pointer(op, st); break;
            case "type": typeText(str(st, "value")); break;
            case "enter": enter(); break;
            case "back_press": backPress(); break;
            case "live": live(st); break;
            case "fail": throw new AssertionError(st.has("message") ? str(st, "message") : "explicit fail step");
            default: throw new IllegalArgumentException("unknown op: " + op);
        }
        if (st.has("dump") && st.get("dump").getAsBoolean()) extra.put("view_tree_after_" + op + "_" + extra.size(), dumpTree());
    }

    private void launch(JsonObject st, boolean main) throws Throwable {
        Intent in;
        Class<? extends Activity> cls;
        if (main) {
            Intent q = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(pkg);
            List<ResolveInfo> r = RuntimeEnvironment.getApplication().getPackageManager().queryIntentActivities(q, 0);
            if (r.isEmpty()) throw new IllegalStateException("no launcher activity declared for " + pkg);
            android.content.pm.ActivityInfo ai = r.get(0).activityInfo;
            // the launcher entry may be an <activity-alias> (K-tune: MainActivityOriginal -> MainActivity): load its target
            cls = load(ai.targetActivity != null ? ai.targetActivity : ai.name);
            in = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        } else {
            cls = load(component(str(st, "activity")));
            in = new Intent();
        }
        in.setClassName(RuntimeEnvironment.getApplication(), cls.getName());
        applyExtras(in, st);
        if (st.has("action")) in.setAction(str(st, "action"));
        if (st.has("categories")) for (JsonElement c : st.getAsJsonArray("categories")) in.addCategory(c.getAsString());
        ctl = Robolectric.buildActivity(cls, in);
        activity = ctl.get();
        events.add("launching " + cls.getName());
        ctl.create();
        if (activity.isFinishing() && redirect < 3) {
            // Android skips onStart/onResume of an activity that called finish() in onCreate. Robolectric's controller
            // went on to onResume, where the app touched views it never created: File Manager Pro's MainActivity opens
            // its first-launch onboarding and finishes, then NPE in onResume (2026-12-10). Do what the device does, and
            // follow the screen it opened when that screen is the app's own: that is what the user sees.
            Intent next = Shadows.shadowOf(activity).peekNextStartedActivity();
            ctl.destroy(); idle();
            events.add(cls.getName() + " called finish() in onCreate: onStart/onResume skipped, as on a device");
            if (next != null && next.getComponent() != null && pkg.equals(next.getComponent().getPackageName())) {
                events.add("it opened " + next.getComponent().getClassName() + ": following it (that is the screen the user sees)");
                notes.add("launch redirected: " + cls.getSimpleName() + " -> " + next.getComponent().getShortClassName()
                        + " (first-launch / onboarding / login screen); the steps below ran on that screen");
                redirect++;
                JsonObject st2 = st.deepCopy();
                st2.addProperty("activity", next.getComponent().getClassName());
                launchIntent(st2, next);
                return;
            }
            // no screen of its own to follow (an import/share/shortcut activity that does its work and closes): stop here.
            // Going on to onStart after onDestroy threw NPE "FragmentHostCallback.getHandler() because this.mHost is null"
            // inside the framework (F-Droid corpus 2026-12-12: forkyz ForkyzSettingsImporter, farebot, metajammer).
            notes.add("activity called finish() in onCreate" + (next != null && next.getComponent() != null
                    ? " and opened " + next.getComponent().getClassName() + " (another app's screen: not followed)" : "")
                    + ": it closed itself before it was shown, as on a device (e.g. an import, share or shortcut screen, or a "
                    + "missing extra). Not a simulator crash.");
            return;
        }
        ctl.start();
        ctl.postCreate(null);
        ctl.resume();
        ctl.visible();
        idle();
        events.add("resumed " + cls.getName());
        if (activity.isFinishing() || activity.isDestroyed())
            notes.add("activity called finish() during launch: it closed itself, so its screen is empty. This is the app's own "
                    + "decision (e.g. a device/protection check, missing permission, login or extra), not a simulator crash. "
                    + "Report it as such; do not bypass an app's protection checks.");
    }

    private int redirect = 0;

    private void launchIntent(JsonObject st, Intent in) throws Throwable {
        @SuppressWarnings("unchecked")
        Class<? extends Activity> cls = this.<Activity>load(in.getComponent().getClassName());
        ctl = Robolectric.buildActivity(cls, new Intent(in));
        activity = ctl.get();
        events.add("launching " + cls.getName());
        ctl.create();
        if (activity.isFinishing()) { ctl.destroy(); idle(); events.add(cls.getName() + " also finished in onCreate"); return; }
        ctl.start(); ctl.postCreate(null); ctl.resume(); ctl.visible(); idle();
        events.add("resumed " + cls.getName());
    }

    private void lifecycleFull() {
        ActivityController<? extends Activity> c = need();
        c.pause(); c.stop(); idle();
        events.add("paused+stopped");
        c.restart(); c.start(); c.resume(); idle();
        events.add("restarted+resumed");
        c.pause(); c.stop(); c.destroy(); idle();
        events.add("destroyed");
        ctl = null; activity = null;
    }

    /** A service of this app that the Intent starts, else null (another app's service, or a class that is not a Service). */
    private Class<? extends Service> ownService(Intent in) {
        try {
            String c = null;
            if (in.getComponent() != null) {
                if (!pkg.equals(in.getComponent().getPackageName())) return null;
                c = in.getComponent().getClassName();
            } else {
                List<ResolveInfo> r = RuntimeEnvironment.getApplication().getPackageManager().queryIntentServices(new Intent(in).setPackage(pkg), 0);
                if (r.isEmpty()) return null;
                c = r.get(0).serviceInfo.name;
            }
            Class<?> k = Class.forName(c);
            return Service.class.isAssignableFrom(k) ? k.asSubclass(Service.class) : null;
        } catch (Throwable t) { return null; }
    }

    /**
     * Run the services the app started itself (startService / startForegroundService), as Android does. Robolectric only
     * records such an Intent, so onStartCommand never ran: a "Start" button that starts the app's foreground service
     * did nothing, its second tap read as "no visible effect", and no screen that depends on the service could be
     * reached (ChargeGuard field report, 2026-12-12). Now: a new service is created, an already running one gets
     * onStartCommand again; stopService and stopSelf destroy it. APKRUN_RUN_SERVICES=0 turns this off (record only).
     * A crash in the service fails the step, as it would crash the app's process on a phone.
     */
    private void runStartedServices() {
        if (inServices) return;
        if ("0".equals(System.getenv("APKRUN_RUN_SERVICES"))) { pendingServices.clear(); return; }
        inServices = true;
        try {
            for (int round = 0; round < 20 && !pendingServices.isEmpty(); round++) {
                Intent in = pendingServices.remove(0);
                Class<? extends Service> cls = ownService(in);
                if (cls == null) continue;
                ServiceController<? extends Service> sc = null;
                for (ServiceController<? extends Service> x : services) if (x.get().getClass() == cls) sc = x;
                String what = (sc == null ? "service started by the app: " : "service started again by the app: ") + cls.getName();
                try {
                    if (sc == null) { sc = Robolectric.buildService(cls, in); services.add(sc); sc.create(); }
                    else sc.withIntent(in);
                    OwnServiceBinding.started(sc);
                    sc.startCommand(0, ++startId);
                    idle();
                } catch (Throwable t) {
                    services.remove(sc);
                    throw new RuntimeException("the app started its service " + cls.getName() + " and it crashed: " + rootCause(t), t);
                }
                events.add(what + (in.getAction() != null ? " (" + in.getAction() + ")" : "") + " -> onStartCommand ran");
                collectStarted();
            }
            org.robolectric.shadows.ShadowApplication sa = Shadows.shadowOf(RuntimeEnvironment.getApplication());
            Intent stop;
            while ((stop = sa.getNextStoppedService()) != null) {
                Class<? extends Service> cls = ownService(stop);
                for (ServiceController<? extends Service> x : new ArrayList<>(services))
                    if (cls != null && x.get().getClass() == cls) {
                        if (OwnServiceBinding.keptByBinding(x)) { events.add("stopService " + cls.getName() + ": still bound, so it keeps running until unbound (as on a phone)"); continue; }
                        x.destroy(); services.remove(x); idle(); events.add("service stopped by the app (stopService): " + cls.getName());
                    }
            }
            for (ServiceController<? extends Service> x : new ArrayList<>(services)) {
                try {
                    if (Shadows.shadowOf(x.get()).isStoppedBySelf() && !OwnServiceBinding.keptByBinding(x)) { x.destroy(); services.remove(x); idle(); events.add("service stopped itself (stopSelf): " + x.get().getClass().getName()); }
                } catch (Throwable ignore) { }
            }
        } finally { inServices = false; }
    }

    /** after a tap or click: wait while a thread the app started in this scenario still works (a `su` call, a network
     *  read), up to apkrun.tapwait ms (default 1500), so what it shows (a toast, a text) is reported under the tap that
     *  started it and not under the next one (ChargeGuard: the "root granted" toast of tap #0 was reported for tap #1).
     *  Returns how long it waited (0: nothing was running). */
    private long settleBackground() {
        long t0 = System.currentTimeMillis(), until = t0 + Long.getLong("apkrun.tapwait", 1500);
        boolean waited = false;
        try {
            while (System.currentTimeMillis() < until && appThreadBusy()) { frames(2); Thread.sleep(20); waited = true; }
        } catch (InterruptedException ignore) { }
        idle();
        return waited ? Math.max(1, System.currentTimeMillis() - t0) : 0;
    }

    private void assertActivityStarted(JsonObject st) {
        collect();
        String want = st.has("activity") ? component(str(st, "activity")) : null;
        String action = st.has("action") ? str(st, "action") : null;
        String data = st.has("data_contains") ? str(st, "data_contains") : null;
        if (want == null && action == null && data == null)
            throw new IllegalArgumentException("assert_activity_started needs \"activity\", \"action\" or \"data_contains\" (e.g. "
                    + "{\"op\":\"assert_activity_started\",\"action\":\"android.intent.action.VIEW\",\"data_contains\":\"example.org\"})");
        String shortForm = want == null ? null : want.startsWith(pkg + ".") ? "/." + want.substring(pkg.length() + 1) : want;
        List<String> seen = new ArrayList<>();
        for (int k = 0; k < startedIntents.size(); k++) {
            Intent in = startedIntents.get(k);
            String s = startedActivities.get(k);
            seen.add(s + (in.getDataString() != null && !s.contains(in.getDataString()) ? " data=" + in.getDataString() : ""));
            if (want != null && !(s.contains(want) || s.contains(shortForm)
                    || (in.getComponent() != null && in.getComponent().getClassName().equals(want)))) continue;
            if (action != null && !action.equals(in.getAction())) continue;
            if (data != null && (in.getDataString() == null || !in.getDataString().contains(data))) continue;
            events.add("activity started: " + s);
            return;
        }
        throw new AssertionError("no started activity matches" + (want != null ? " activity=" + want : "") + (action != null ? " action=" + action : "")
                + (data != null ? " data_contains=" + data : "") + "; started=" + seen);
    }

    // ------------------------------------------------------------ fake su: scripted answers
    private static String suLine(String match, String stdout, int exit) {
        if (match == null || match.isEmpty() || match.contains("\t") || match.contains("\n"))
            throw new IllegalArgumentException("sim_su: \"match\" must be a one-line regex, got " + match);
        String o = stdout == null ? "" : stdout.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "").replace("\n", "\\n");
        return match + "\t" + exit + "\t" + o;
    }

    /** this JVM's rule file for the fake su = this scenario's rules first, then the run's (APKRUN_SU, APKRUN_SU_ANSWERS) */
    private void writeSuRules() throws IOException {
        String f = System.getProperty("apkrun.surules"), base = System.getProperty("apkrun.surules.base");
        if (f == null) return;
        StringBuilder sb = new StringBuilder();
        for (String r : suRules) sb.append(r).append('\n');
        if (base != null && new File(base).exists())
            for (String l : Files.readAllLines(new File(base).toPath(), StandardCharsets.UTF_8))
                if (!(suGrant && l.equals("DENY"))) sb.append(l).append('\n');
        Files.write(new File(f).toPath(), sb.toString().getBytes(StandardCharsets.UTF_8));
    }

    /**
     * sim_su: script the fake root shell for this scenario. {"match": "<regex on the command line>", "stdout": "...",
     * "exit": 0} answers a command (`su -c ...` or a line the app writes to su's stdin); the newest rule wins.
     * {"deny": true}: root is refused (su exits 1 with no output); {"grant": true}: root is given again.
     */
    private void simSu(JsonObject st) throws IOException {
        if (System.getProperty("apkrun.surules") == null) throw new IllegalStateException("sim_su: this run has no fake-su rule file (run through apkrun)");
        if (st.has("deny") && st.get("deny").getAsBoolean()) { suRules.remove("DENY"); suRules.add(0, "DENY"); suGrant = false; events.add("su: root will be refused (exit 1, no output)"); }
        else if (st.has("grant") && st.get("grant").getAsBoolean()) { suRules.remove("DENY"); suGrant = true; events.add("su: root is granted"); }
        if (st.has("match")) {
            int ex = st.has("exit") ? st.get("exit").getAsInt() : 0;
            suRules.add(0, suLine(str(st, "match"), st.has("stdout") ? str(st, "stdout") : "", ex));
            events.add("su: commands matching /" + str(st, "match") + "/ answer exit " + ex + (st.has("stdout") ? " with " + str(st, "stdout").length() + " chars" : ""));
        }
        writeSuRules();
    }

    // ------------------------------------------------------------ battery
    /**
     * sim_battery, as on the emulator: {"level": 41, "charging": true, "plugged": "ac|usb|wireless|none", "current_ua": 1620000,
     * "current_avg_ua": ..., "temp": 315 (tenths of a degree C), "voltage": 4180 (mV), "status": 2|"charging"|"discharging"|"full"|"not_charging"}.
     * Sets what an app reads: the sticky ACTION_BATTERY_CHANGED Intent (registerReceiver(null, filter) and receivers of it),
     * BatteryManager.getIntProperty (CAPACITY, CURRENT_NOW, CURRENT_AVERAGE, STATUS) and isCharging(), sends
     * ACTION_POWER_CONNECTED / DISCONNECTED when the charger changes, and the fake shell's `dumpsys battery`.
     * Fields left out keep their last value.
     */
    /** A phone always has the sticky battery Intent; Robolectric has none, so registerReceiver(null, BATTERY_CHANGED)
     *  returned null and BatteryManager.getIntProperty answered Integer.MIN_VALUE. Start every scenario with a battery
     *  at 80%, not charging, 25 C, 3.9 V, -350 mA; sim_battery changes it. */
    private void defaultBattery() {
        try {
            JsonObject d = new JsonObject();
            d.addProperty("level", 80); d.addProperty("plugged", "none"); d.addProperty("temp", 250); d.addProperty("voltage", 3900);
            d.addProperty("current_ua", -350000);
            int before = events.size();
            simBattery(d);
            while (events.size() > before) events.remove(events.size() - 1);
        } catch (Throwable t) { events.add("NOTE: could not set the default battery state: " + rootCause(t)); }
    }

    private void simBattery(JsonObject st) {
        Application app = RuntimeEnvironment.getApplication();
        android.os.BatteryManager bm = (android.os.BatteryManager) app.getSystemService(Context.BATTERY_SERVICE);
        org.robolectric.shadows.ShadowBatteryManager sbm = Shadows.shadowOf(bm);
        Intent prev = app.registerReceiver(null, new android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        int oldPlug = prev != null ? prev.getIntExtra(android.os.BatteryManager.EXTRA_PLUGGED, 0) : 0;
        int level = st.has("level") ? st.get("level").getAsInt() : prev != null ? prev.getIntExtra(android.os.BatteryManager.EXTRA_LEVEL, 80) : 80;
        int plug;
        if (st.has("plugged")) {
            String p = str(st, "plugged").toLowerCase(java.util.Locale.ROOT);
            plug = p.equals("ac") ? android.os.BatteryManager.BATTERY_PLUGGED_AC : p.equals("usb") ? android.os.BatteryManager.BATTERY_PLUGGED_USB
                 : p.equals("wireless") ? android.os.BatteryManager.BATTERY_PLUGGED_WIRELESS : 0;
            if (plug == 0 && !p.equals("none") && !p.equals("unplugged") && !p.isEmpty()) throw new IllegalArgumentException("sim_battery: plugged must be ac, usb, wireless or none, got " + p);
        } else if (st.has("charging")) plug = st.get("charging").getAsBoolean() ? (oldPlug != 0 ? oldPlug : android.os.BatteryManager.BATTERY_PLUGGED_AC) : 0;
        else plug = oldPlug;
        boolean charging = st.has("charging") ? st.get("charging").getAsBoolean() : plug != 0;
        int status;
        if (st.has("status")) {
            JsonElement e = st.get("status");
            String v = e.getAsString().toLowerCase(java.util.Locale.ROOT);
            status = v.matches("\\d+") ? Integer.parseInt(v) : v.equals("charging") ? 2 : v.equals("discharging") ? 3 : v.equals("not_charging") ? 4 : v.equals("full") ? 5 : 1;
        } else status = charging ? (level >= 100 ? android.os.BatteryManager.BATTERY_STATUS_FULL : android.os.BatteryManager.BATTERY_STATUS_CHARGING)
                                 : (plug != 0 ? android.os.BatteryManager.BATTERY_STATUS_NOT_CHARGING : android.os.BatteryManager.BATTERY_STATUS_DISCHARGING);
        int temp = st.has("temp") ? st.get("temp").getAsInt() : prev != null ? prev.getIntExtra(android.os.BatteryManager.EXTRA_TEMPERATURE, 250) : 250;
        int volt = st.has("voltage") ? st.get("voltage").getAsInt() : prev != null ? prev.getIntExtra(android.os.BatteryManager.EXTRA_VOLTAGE, 3900) : 3900;
        sbm.setIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CAPACITY, level);
        sbm.setIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_STATUS, status);
        sbm.setIsCharging(charging);
        if (st.has("current_ua")) {
            sbm.setIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CURRENT_NOW, st.get("current_ua").getAsInt());
            if (!st.has("current_avg_ua")) sbm.setIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CURRENT_AVERAGE, st.get("current_ua").getAsInt());
        }
        if (st.has("current_avg_ua")) sbm.setIntProperty(android.os.BatteryManager.BATTERY_PROPERTY_CURRENT_AVERAGE, st.get("current_avg_ua").getAsInt());
        Intent bi = new Intent(Intent.ACTION_BATTERY_CHANGED);
        bi.putExtra(android.os.BatteryManager.EXTRA_LEVEL, level).putExtra(android.os.BatteryManager.EXTRA_SCALE, 100)
          .putExtra(android.os.BatteryManager.EXTRA_STATUS, status).putExtra(android.os.BatteryManager.EXTRA_PLUGGED, plug)
          .putExtra(android.os.BatteryManager.EXTRA_HEALTH, android.os.BatteryManager.BATTERY_HEALTH_GOOD)
          .putExtra(android.os.BatteryManager.EXTRA_PRESENT, true).putExtra(android.os.BatteryManager.EXTRA_TECHNOLOGY, "Li-ion")
          .putExtra(android.os.BatteryManager.EXTRA_TEMPERATURE, temp).putExtra(android.os.BatteryManager.EXTRA_VOLTAGE, volt);
        app.sendStickyBroadcast(bi);
        if ((oldPlug != 0) != (plug != 0))
            app.sendBroadcast(new Intent(plug != 0 ? Intent.ACTION_POWER_CONNECTED : Intent.ACTION_POWER_DISCONNECTED));
        idle();
        // the fake shell's `dumpsys battery` (also through su) says the same
        suRules.removeIf(r -> r.startsWith("^dumpsys battery\t"));
        String dump = "Current Battery Service state:\n  AC powered: " + (plug == 1) + "\n  USB powered: " + (plug == 2) + "\n  Wireless powered: " + (plug == 4)
                + "\n  status: " + status + "\n  health: 2\n  present: true\n  level: " + level + "\n  scale: 100\n  voltage: " + volt + "\n  temperature: " + temp
                + "\n  technology: Li-ion";
        suRules.add(suLine("^dumpsys battery", dump, 0));
        try { writeSuRules(); } catch (Throwable ignore) { }
        String[] plugName = {"none", "ac", "usb", "?", "wireless"};
        events.add("battery: level " + level + "%, " + (charging ? "charging" : "not charging") + ", plugged " + (plug < plugName.length ? plugName[plug] : String.valueOf(plug))
                + ", status " + status + (st.has("current_ua") ? ", current_now " + st.get("current_ua").getAsInt() + " uA" : "") + ", " + (temp / 10.0) + " C, " + volt + " mV");
    }

    private void startService(JsonObject st) {
        Class<? extends Service> cls = load(component(str(st, "service")));
        Intent in = new Intent(RuntimeEnvironment.getApplication(), cls);
        if (st.has("action")) in.setAction(str(st, "action"));
        applyExtras(in, st);
        ServiceController<? extends Service> sc;
        try {
            cls.getDeclaredConstructor();
            sc = Robolectric.buildService(cls, in);
        } catch (NoSuchMethodException noDefault) {
            // Android makes a service with AppComponentFactory.instantiateService, whose default is the no-argument
            // constructor. A class with none is started only through the app's own factory (Robolectric's buildService
            // never asks it); with no factory, Android cannot start it either (treehouses' GPSService(context), used as
            // a plain object, 2026-12-30): say so, as apkrun reports it (WARN no-default-constructor), not a tool error.
            String fn = RuntimeEnvironment.getApplication().getApplicationInfo().appComponentFactory;
            Service made = null;
            if (fn != null && fn.startsWith(".")) fn = RuntimeEnvironment.getApplication().getPackageName() + fn;
            if (fn != null && !fn.isEmpty()) {
                try {
                    android.app.AppComponentFactory f = (android.app.AppComponentFactory) cls.getClassLoader().loadClass(fn).getDeclaredConstructor().newInstance();
                    made = f.instantiateService(cls.getClassLoader(), cls.getName(), in);
                } catch (Throwable t) {
                    Throwable c = t;
                    while (c != null && !(c instanceof InstantiationException) && !(c instanceof NoSuchMethodException)) c = c.getCause();
                    if (c == null) throw new IllegalStateException("the app's AppComponentFactory " + fn + " could not make " + cls.getName(), t);
                    // the factory fell back to the no-argument constructor, as a phone's would
                }
            }
            if (made == null)
                throw new IllegalStateException("apkrun: no-default-constructor: " + cls.getName() + " has no constructor without arguments"
                        + (fn == null || fn.isEmpty() ? " and the app has no AppComponentFactory" : " and the app's AppComponentFactory does not make it"));
            sc = ServiceController.of(made, in);
        }
        sc.create();
        sc.startCommand(0, 1);
        idle();
        services.add(sc);
        events.add("service started " + cls.getName());
    }

    /**
     * Services the SYSTEM binds, not the app starts: an AccessibilityService (after the user enables it in Settings)
     * and an InputMethodService (a keyboard). Starting them like a normal service skipped their real entry points:
     * GestureAccessibilityService registers a receiver in onServiceConnected, so onDestroy threw "Receiver not
     * registered" (onelauncher, 2026-12-10), and a keyboard's view was never built. This does what the system does:
     * create, then onServiceConnected + a few accessibility events, or onCreateInputView + onStartInputView
     * (the keyboard is rendered to a PNG with --screens).
     */
    private void bindSystemService(JsonObject st) throws Throwable {
        Class<? extends Service> cls = load(component(str(st, "service")));
        String kind = str(st, "kind");
        Intent in = new Intent(RuntimeEnvironment.getApplication(), cls);
        ServiceController<? extends Service> sc = Robolectric.buildService(cls, in);
        sc.create();
        services.add(sc);
        Service svc = sc.get();
        if ("accessibility".equals(kind)) {
            java.lang.reflect.Method m = android.accessibilityservice.AccessibilityService.class.getDeclaredMethod("onServiceConnected");
            m.setAccessible(true);
            m.invoke(svc);
            idle();
            events.add("accessibility service connected (onServiceConnected) " + cls.getName());
            android.accessibilityservice.AccessibilityService as = (android.accessibilityservice.AccessibilityService) svc;
            int[] types = {android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED,
                    android.view.accessibility.AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED,
                    android.view.accessibility.AccessibilityEvent.TYPE_VIEW_CLICKED,
                    android.view.accessibility.AccessibilityEvent.TYPE_NOTIFICATION_STATE_CHANGED};
            String[][] where = {{"com.android.settings", "com.android.settings.Settings"}, {pkg, pkg + ".MainActivity"},
                    {"com.google.android.apps.nexuslauncher", "com.android.launcher3.Launcher"}};
            int n = 0;
            for (String[] w : where) for (int t : types) {
                android.view.accessibility.AccessibilityEvent e = android.view.accessibility.AccessibilityEvent.obtain(t);
                e.setPackageName(w[0]); e.setClassName(w[1]);
                as.onAccessibilityEvent(e); idle(); n++;
            }
            as.onInterrupt();
            events.add(n + " accessibility events delivered (window state/content, click, notification; in Settings, this app, the launcher) + onInterrupt");
            try {
                List<Integer> g = Shadows.shadowOf(as).getGlobalActionsPerformed();
                if (!g.isEmpty()) events.add("NOTE: the service performed global actions " + g + " (1 BACK, 2 HOME, 3 RECENTS, 4 NOTIFICATIONS ...)");
            } catch (Throwable ignore) { }
            notes.add("accessibility: getRootInActiveWindow() is null here (no real windows); the emulator (--a11y) runs the service against real screens");
        } else if ("ime".equals(kind)) {
            android.inputmethodservice.InputMethodService ime = (android.inputmethodservice.InputMethodService) svc;
            View v = ime.onCreateInputView();
            events.add("keyboard view created (onCreateInputView): " + (v == null ? "null" : v.getClass().getName()));
            android.view.inputmethod.EditorInfo ei = new android.view.inputmethod.EditorInfo();
            ei.inputType = android.text.InputType.TYPE_CLASS_TEXT; ei.packageName = "com.android.settings";
            ime.onStartInputView(ei, false);
            idle();
            events.add("onStartInputView (text field)");
            if (v != null && "true".equals(System.getProperty("apkrun.screens"))) {
                int w = 720;
                if (v.getParent() == null) {
                    v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(1280, View.MeasureSpec.AT_MOST));
                    v.layout(0, 0, w, Math.max(1, v.getMeasuredHeight()));
                }
                int h = Math.max(1, v.getHeight());
                android.graphics.Bitmap bmp = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888);
                android.graphics.Canvas c = new android.graphics.Canvas(bmp);
                c.drawColor(android.graphics.Color.WHITE);
                v.draw(c);
                File dir = new File(System.getProperty("apkrun.outdir"), "screens");
                dir.mkdirs();
                File f = new File(dir, index + "-keyboard.png");
                try (java.io.FileOutputStream o = new java.io.FileOutputStream(f)) { bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, o); }
                screenshots.add(f.getName());
                events.add("keyboard screenshot saved " + f.getName() + " (" + w + "x" + h + ")");
            }
            ime.onFinishInputView(false);
        } else if ("tile".equals(kind)) {
            // a Quick Settings tile: the system binds it while the panel shows it (onStartListening .. onStopListening)
            // and calls onClick when the user taps it; onTileAdded once when the user adds it to the panel
            android.service.quicksettings.TileService ts = (android.service.quicksettings.TileService) svc;
            ts.onTileAdded(); idle();
            ts.onStartListening(); idle();
            events.add("tile added and shown (onTileAdded, onStartListening): " + tileState(ts));
            ts.onClick(); idle(); collect();
            events.add("tile tapped (onClick): " + tileState(ts));
            ts.onStopListening(); idle();
            events.add("panel closed (onStopListening)");
        }
    }

    private static String tileState(android.service.quicksettings.TileService ts) {
        android.service.quicksettings.Tile t = ts.getQsTile();
        if (t == null) return "no tile";
        String[] st = {"unavailable", "inactive", "active"};
        int s = t.getState();
        return "label \"" + t.getLabel() + "\", state " + (s >= 0 && s < st.length ? st[s] : String.valueOf(s));
    }

    private void broadcast(JsonObject st) {
        Intent in = new Intent(str(st, "action"));
        if (st.has("package")) in.setPackage(str(st, "package"));
        applyExtras(in, st);
        RuntimeEnvironment.getApplication().sendBroadcast(in);
        idle();
        events.add("broadcast sent " + in.getAction());
    }

    /** Instantiate the receiver class directly and call onReceive (robust, no routing). */
    private void deliverReceiver(JsonObject st) throws Throwable {
        Class<? extends BroadcastReceiver> cls = load(component(str(st, "receiver")));
        Intent in = new Intent(st.has("action") ? str(st, "action") : null);
        applyExtras(in, st);
        // through the app's AppComponentFactory, as a phone does: a DI factory (Metro, Burkan) builds receivers whose
        // constructor takes arguments, and a receiver with no no-arg constructor failed here (2026-12-21)
        BroadcastReceiver r = AppFactory.newReceiver(RuntimeEnvironment.getApplication(), cls, in);
        // the system always hands a receiver a PendingResult before onReceive; without it goAsync() returned null and
        // setResultCode() threw (WorkManager RescheduleReceiver NPE, ProfileInstallReceiver "Call while result is not
        // pending": OgenPlay 2026-12-10). "ordered": true for an ordered broadcast (setResultCode then counts).
        try {
            java.lang.reflect.Method c = org.robolectric.shadows.ShadowBroadcastPendingResult.class.getDeclaredMethod(
                    "create", int.class, String.class, Bundle.class, boolean.class);
            c.setAccessible(true);
            Object pr = c.invoke(null, 0, null, null, st.has("ordered") && st.get("ordered").getAsBoolean());
            java.lang.reflect.Method set = BroadcastReceiver.class.getDeclaredMethod("setPendingResult", BroadcastReceiver.PendingResult.class);
            set.setAccessible(true);
            set.invoke(r, pr);
        } catch (Throwable t) {
            events.add("NOTE: could not attach a PendingResult to the receiver (" + t + "); goAsync() returns null here");
        }
        r.onReceive(RuntimeEnvironment.getApplication(), in);
        idle();
        events.add("receiver " + cls.getName() + " handled " + in.getAction());
    }

    /** telephony: operator, number, sim_state (int), call_state (0 idle,1 ringing,2 offhook) + incoming_number. Also broadcasts PHONE_STATE. */
    private void simTelephony(JsonObject st) {
        android.telephony.TelephonyManager tm = (android.telephony.TelephonyManager) RuntimeEnvironment.getApplication().getSystemService(Context.TELEPHONY_SERVICE);
        org.robolectric.shadows.ShadowTelephonyManager sh = Shadows.shadowOf(tm);
        if (st.has("operator")) { sh.setNetworkOperatorName(str(st, "operator")); SCENARIO_SET.add("telephony.getNetworkOperatorName"); }
        if (st.has("number")) { sh.setLine1Number(str(st, "number")); SCENARIO_SET.add("telephony.getLine1Number"); }
        if (st.has("country")) { sh.setNetworkCountryIso(str(st, "country")); SCENARIO_SET.add("telephony.getNetworkCountryIso"); }
        if (st.has("sim_state")) { sh.setSimState(st.get("sim_state").getAsInt()); SCENARIO_SET.add("telephony.getSimState"); }
        if (st.has("call_state")) {
            SCENARIO_SET.add("telephony.getCallState");
            int cs = st.get("call_state").getAsInt(); String num = str(st, "incoming_number", "");
            sh.setCallState(cs, num);
            Intent i = new Intent(TelephonyManager_ACTION_PHONE_STATE_CHANGED);
            i.putExtra("state", cs == 1 ? "RINGING" : cs == 2 ? "OFFHOOK" : "IDLE");
            if (cs == 1) i.putExtra("incoming_number", num);
            RuntimeEnvironment.getApplication().sendBroadcast(i);
        }
        idle();
        events.add("telephony simulated: " + st);
    }
    private static final String TelephonyManager_ACTION_PHONE_STATE_CHANGED = "android.intent.action.PHONE_STATE";

    /** network: connected (bool), wifi (bool). */
    private void simNetwork(JsonObject st) {
        android.net.ConnectivityManager cm = (android.net.ConnectivityManager) RuntimeEnvironment.getApplication().getSystemService(Context.CONNECTIVITY_SERVICE);
        boolean connected = !st.has("connected") || st.get("connected").getAsBoolean();
        boolean wifi = !st.has("wifi") || st.get("wifi").getAsBoolean();
        org.robolectric.shadows.ShadowConnectivityManager sh = Shadows.shadowOf(cm);
        android.net.NetworkInfo ni = org.robolectric.shadow.api.Shadow.newInstanceOf(android.net.NetworkInfo.class);
        ni = org.robolectric.shadows.ShadowNetworkInfo.newInstance(
                connected ? android.net.NetworkInfo.DetailedState.CONNECTED : android.net.NetworkInfo.DetailedState.DISCONNECTED,
                wifi ? android.net.ConnectivityManager.TYPE_WIFI : android.net.ConnectivityManager.TYPE_MOBILE, 0, true, connected);
        sh.setActiveNetworkInfo(ni);
        // setActiveNetworkInfo also sets the active Network and the NetworkInfo per type; capabilities stay Robolectric's
        SCENARIO_SET.addAll(Arrays.asList("connectivity.getActiveNetworkInfo", "connectivity.getActiveNetwork", "connectivity.getNetworkInfo"));
        events.add("network simulated: connected=" + connected + " wifi=" + wifi + " (no real traffic)");
    }

    /** Real rendering via Robolectric native graphics (needs --screens). Draws the activity decor view into a PNG. */
    /** let frame callbacks run: Jetpack Compose composes and draws on Choreographer frames, which are scheduled
     *  ~16 ms ahead; idle() alone runs only what is due now, so Compose screens were rendered blank (K-tune). */
    private void frames(int n) {
        for (int i = 0; i < n; i++) {
            try { Shadows.shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(16)); } catch (Throwable t) { if (loopError == null) loopError = t; }
        }
    }

    /** the current screen as screenshot() renders it (same size and settling), not saved: the "before" picture of a tap */
    private android.graphics.Bitmap renderNow() {
        frames(40);
        View v = activity().getWindow().getDecorView();
        v.measure(View.MeasureSpec.makeMeasureSpec(720, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(1280, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, 720, 1280);
        android.graphics.Bitmap b = render(v, 720, 1280);
        drawOverlays(b);
        return b;
    }

    private void screenshot(JsonObject st) throws Throwable {
        if (!"true".equals(System.getProperty("apkrun.screens"))) { events.add("screenshot skipped (run with --screens)"); return; }
        frames(st.has("frames") ? st.get("frames").getAsInt() : 40);
        View v = activity().getWindow().getDecorView();
        int w = st.has("width") ? st.get("width").getAsInt() : screenSize()[0], h = st.has("height") ? st.get("height").getAsInt() : screenSize()[1];
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, w, h);
        android.graphics.Bitmap bmp = render(v, w, h);
        int dialogs = drawOverlays(bmp);
        if (dialogs > 0) events.add("screenshot: " + dialogs + " window(s) on top drawn too (dialog / popup)");
        File dir = new File(System.getProperty("apkrun.outdir"), "screens");
        dir.mkdirs();
        String nm = str(st, "name", "shot" + screenshots.size()).replaceAll("[^A-Za-z0-9_.-]", "_");
        File f = new File(dir, index + "-" + nm + ".png");
        try (java.io.FileOutputStream o = new java.io.FileOutputStream(f)) { bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, o); }
        screenshots.add(f.getName());
        events.add("screenshot saved " + f.getName() + " (" + lastRender + ")");
        if (blank(bmp)) events.add("NOTE: screenshot " + f.getName() + " is one plain color: nothing was drawn (" + lastRender + ")");
        else {
            int[] ink = ink(bmp);
            if (ink[0] * 1000L < 5L * ink[2] || ink[1] < 150)
                events.add("NOTE: screenshot " + f.getName() + " is almost empty: " + String.format("%.2f", 100.0 * ink[0] / ink[2])
                        + "% of it differs from the background and " + ink[1] + " pixel(s) look like text or lines (a drawn screen has "
                        + "at least 0.5% and 150). Still loading, waiting for data this simulator does not give, or drawing failed.");
        }
        lastBmp = bmp; lastBmpOwner = activity;
    }

    private android.graphics.Bitmap lastBmp; private Object lastBmpOwner;

    static int lum(int c) { return (299 * ((c >> 16) & 255) + 587 * ((c >> 8) & 255) + 114 * (c & 255)) / 1000; }

    /** {pixels not of the background color, pixels far from the background's luminance (text, lines), all pixels}.
     *  The background is the most common color. Thresholds as Gesher's e2e check of a first frame: a drawn screen has at
     *  least 0.5% non-background pixels and 150 "text" pixels. */
    static int[] ink(android.graphics.Bitmap b) {
        int w = b.getWidth(), h = b.getHeight(); int[] px = new int[w * h];
        b.getPixels(px, 0, w, 0, 0, w, h);
        Map<Integer, Integer> freq = new java.util.HashMap<>();
        for (int i = 0; i < px.length; i += 97) freq.merge(px[i] | 0xff000000, 1, Integer::sum);
        int bg = 0, best = -1;
        for (Map.Entry<Integer, Integer> e : freq.entrySet()) if (e.getValue() > best) { best = e.getValue(); bg = e.getKey(); }
        int lb = lum(bg), other = 0, text = 0;
        for (int c : px) {
            if ((c | 0xff000000) != bg) other++;
            if (Math.abs(lum(c) - lb) > 96) text++;
        }
        return new int[]{other, text, px.length};
    }

    /** pixels whose luminance differs by more than 24 between two renders of the same size, or -1 */
    static int changedPixels(android.graphics.Bitmap a, android.graphics.Bitmap b) {
        if (a == null || b == null || a.getWidth() != b.getWidth() || a.getHeight() != b.getHeight()) return -1;
        int w = a.getWidth(), h = a.getHeight(); int[] pa = new int[w * h], pb = new int[w * h];
        a.getPixels(pa, 0, w, 0, 0, w, h); b.getPixels(pb, 0, w, 0, 0, w, h);
        int n = 0;
        for (int i = 0; i < pa.length; i++) if (Math.abs(lum(pa[i]) - lum(pb[i])) > 24) n++;
        return n;
    }

    private String lastRender = "software";

    /** Jetpack Compose draws through RenderNodes, which a software Canvas skips: its screens came out white (K-tune,
     *  HTransfer 2026-12-10). On Android 12+ Robolectric can render the window the way the GPU does
     *  (HardwareRenderingScreenshot, with -Drobolectric.pixelCopyRenderMode=hardware); fall back to View.draw on a
     *  software Canvas when that is not available or fails. */
    private android.graphics.Bitmap render(View v, int w, int h) { return render(v, w, h, true); }

    private android.graphics.Bitmap render(View v, int w, int h, boolean opaque) {
        bringTextIntoView(v);
        android.graphics.Bitmap bmp = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888);
        if (android.os.Build.VERSION.SDK_INT >= 31) {
            try {
                Class<?> hw = Class.forName("org.robolectric.shadows.HardwareRenderingScreenshot");
                java.lang.reflect.Method can = hw.getDeclaredMethod("canTakeScreenshot", View.class);
                java.lang.reflect.Method take = hw.getDeclaredMethod("takeScreenshot", View.class, android.graphics.Bitmap.class);
                can.setAccessible(true); take.setAccessible(true);
                if ((Boolean) can.invoke(null, v)) {
                    take.invoke(null, v, bmp);
                    if (!blank(bmp)) { lastRender = "hardware"; return bmp; }
                }
            } catch (Throwable t) {
                events.add("NOTE: hardware rendering failed, software screenshot instead: " + rootCause(t));
            }
        }
        bmp.eraseColor(opaque ? android.graphics.Color.WHITE : android.graphics.Color.TRANSPARENT);
        android.graphics.Canvas c = new android.graphics.Canvas(bmp);
        v.draw(c);
        lastRender = "software";
        return bmp;
    }

    /** true when every sampled pixel has the same color */
    static boolean blank(android.graphics.Bitmap b) {
        int first = b.getPixel(0, 0);
        for (int y = 0; y < b.getHeight(); y += 7)
            for (int x = 0; x < b.getWidth(); x += 7)
                if (b.getPixel(x, y) != first) return false;
        return true;
    }

    /** clickable, visible, enabled views in traversal order */
    private void clickables(View v, List<View> out) {
        if (v.getVisibility() != View.VISIBLE) return;
        // a Switch / CheckBox / RadioButton often has only an OnCheckedChangeListener: performClick() toggles it all the same
        // (ChargeGuard: Switch#sw_autostart was never tapped, though the report said every element was tried)
        if (v.isClickable() && v.isEnabled() && (v.hasOnClickListeners() || v instanceof android.widget.Checkable)) out.add(v);
        // the rows of a ListView / GridView: a finger on a row reaches the list's OnItemClickListener, not a click handler of
        // the row, so the rows were not found and explore said "every element found was tried" (notes app 2026-12-13).
        // The first 3 rows: one row of a list is usually the same code path as the others.
        else if (v instanceof android.widget.AdapterView && !(v instanceof android.widget.Spinner) && v.isEnabled()
                && ((android.widget.AdapterView<?>) v).getOnItemClickListener() != null) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0, n = 0; i < g.getChildCount() && n < 3; i++)
                if (g.getChildAt(i).getVisibility() == View.VISIBLE && !g.getChildAt(i).hasOnClickListeners()) { out.add(g.getChildAt(i)); n++; }
        }
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) clickables(g.getChildAt(i), out);
        }
    }

    /** Something explore can tap: a plain View, or a Jetpack Compose semantics node. Compose draws everything in
     *  one AndroidComposeView; its buttons exist only in the semantics tree (what TalkBack and uiautomator read on a
     *  device). In Robolectric the accessibility node provider of that view returned a root without children, so the
     *  tree is read directly (SemanticsOwner) and a tap runs the node's OnClick action, like compose-ui-test's
     *  performSemanticsAction. Not a touch event: gesture-only handlers (pointerInput) are not reached. */
    private static final class Target {
        View view; Object action; String label; String kind = "tap"; float[] rect;
        Target(View v, String l) { view = v; label = l; }
        Target(View host, Object a, String l) { view = host; action = a; label = l; }
        Target(String k, View v, float[] r, String l) { kind = k; view = v; rect = r; label = l; }
        boolean virtual() { return action != null; }
        String full() { return kind.equals("tap") ? label : kind + " " + label; }
    }

    /** taps, then gestures: long press / drag on long-clickable elements, swipes on scrollable containers,
     *  and one horizontal swipe across the screen (pagers, drawers, swipe-only areas). Gestures are real touch
     *  sequences (MotionEvent DOWN/MOVE/UP with the clock advanced), not semantics actions. */
    private List<Target> allTargets() {
        List<Target> out = targets();
        gestureTargets(root(), out);
        View r = root();
        float[] mid = {0, r.getHeight() * 0.35f, r.getWidth(), r.getHeight() * 0.65f};
        out.add(new Target("swipe-left", r, mid, "across the screen"));
        out.add(new Target("swipe-right", r, mid, "across the screen"));
        return out;
    }

    private static float[] rectOf(View v) {
        int[] l = new int[2]; v.getLocationInWindow(l);
        return new float[]{l[0], l[1], l[0] + v.getWidth(), l[1] + v.getHeight()};
    }

    private void gestureTargets(View v, List<Target> out) {
        if (v.getVisibility() != View.VISIBLE || v.getWidth() == 0 || v.getHeight() == 0) return;
        if (v.isLongClickable() && v.isEnabled()) {
            out.add(new Target("long-press", v, rectOf(v), describe(v)));
            out.add(new Target("drag", v, rectOf(v), describe(v)));
        }
        if (v.canScrollVertically(1)) out.add(new Target("swipe-up", v, rectOf(v), describe(v)));
        if (v.canScrollHorizontally(1)) out.add(new Target("swipe-left", v, rectOf(v), describe(v)));
        if (v.canScrollHorizontally(-1)) out.add(new Target("swipe-right", v, rectOf(v), describe(v)));
        if (v.getClass().getName().equals("androidx.compose.ui.platform.AndroidComposeView")) {
            try {
                Object owner = v.getClass().getMethod("getSemanticsOwner").invoke(v);
                Object root = owner.getClass().getMethod("getRootSemanticsNode").invoke(owner);
                int[] off = new int[2]; v.getLocationInWindow(off);
                semGestures(v, root, off, out, 0);
            } catch (Throwable t) { notes.add("explore: could not read Compose gestures: " + rootCause(t)); }
        }
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) gestureTargets(g.getChildAt(i), out);
        }
    }

    private void semGestures(View host, Object node, int[] off, List<Target> out, int depth) throws Exception {
        if (depth > 80) return;
        Object cfg = node.getClass().getMethod("getConfig").invoke(node);
        boolean longc = false, vs = false, hs = false, disabled = false; List<String> own = new ArrayList<>();
        for (Object e : (Iterable<?>) cfg) {
            java.util.Map.Entry<?, ?> en = (java.util.Map.Entry<?, ?>) e;
            String key = String.valueOf(en.getKey().getClass().getMethod("getName").invoke(en.getKey()));
            if (key.equals("OnLongClick")) longc = true;
            else if (key.equals("VerticalScrollAxisRange")) vs = true;
            else if (key.equals("HorizontalScrollAxisRange")) hs = true;
            else if (key.equals("Disabled")) disabled = true;
            else if ((key.equals("Text") || key.equals("ContentDescription")) && en.getValue() instanceof Iterable)
                for (Object x : (Iterable<?>) en.getValue()) if (x != null) own.add(x.toString().trim());
        }
        if ((longc || vs || hs) && !disabled) {
            Object b = node.getClass().getMethod("getBoundsInRoot").invoke(node);
            float l = (Float) b.getClass().getMethod("getLeft").invoke(b), t = (Float) b.getClass().getMethod("getTop").invoke(b);
            float r = (Float) b.getClass().getMethod("getRight").invoke(b), bo = (Float) b.getClass().getMethod("getBottom").invoke(b);
            if (r - l > 1 && bo - t > 1) {
                float[] rect = {off[0] + l, off[1] + t, off[0] + r, off[1] + bo};
                String lab = "compose " + (own.isEmpty() ? "[" + (int) l + "," + (int) t + "][" + (int) r + "," + (int) bo + "]" : "\"" + String.join(" / ", own) + "\"");
                if (lab.length() > 90) lab = lab.substring(0, 90);
                if (longc) { out.add(new Target("long-press", host, rect, lab)); out.add(new Target("drag", host, rect, lab)); }
                if (vs) out.add(new Target("swipe-up", host, rect, lab));
                if (hs) { out.add(new Target("swipe-left", host, rect, lab)); out.add(new Target("swipe-right", host, rect, lab)); }
            }
        }
        for (Object c : (List<?>) node.getClass().getMethod("getChildren").invoke(node)) semGestures(host, c, off, out, depth + 1);
    }

    /** one touch gesture: DOWN at (x1,y1), hold, MOVE in steps to (x2,y2), UP; the looper clock is advanced so
     *  long-press timeouts and fling velocities behave as on a device */
    private void touch(float x1, float y1, float x2, float y2, long holdMs, int steps, long moveMs) {
        touch(null, x1, y1, x2, y2, holdMs, steps, moveMs);
    }

    private void send(View window, android.view.MotionEvent ev) {
        ev.setSource(android.view.InputDevice.SOURCE_TOUCHSCREEN);
        if (window != null) window.dispatchTouchEvent(ev); else activity().dispatchTouchEvent(ev);
        ev.recycle();
    }

    /** window: the root view of a dialog / popup (coordinates relative to it), or null for the activity */
    private void touch(View window, float x1, float y1, float x2, float y2, long holdMs, int steps, long moveMs) {
        long down = android.os.SystemClock.uptimeMillis();
        android.view.MotionEvent ev = android.view.MotionEvent.obtain(down, down, android.view.MotionEvent.ACTION_DOWN, x1, y1, 0);
        send(window, ev);
        for (long h = 0; h < holdMs; h += 16) frames(1);
        for (int i = 1; i <= steps; i++) {
            try { Shadows.shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(Math.max(1, moveMs / steps))); } catch (Throwable ignore) { }
            float f = (float) i / steps;
            long now = android.os.SystemClock.uptimeMillis();
            ev = android.view.MotionEvent.obtain(down, now, android.view.MotionEvent.ACTION_MOVE, x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, 0);
            send(window, ev);
        }
        long up = android.os.SystemClock.uptimeMillis();
        ev = android.view.MotionEvent.obtain(down, up, android.view.MotionEvent.ACTION_UP, x2, y2, 0);
        send(window, ev);
    }

    private void gesture(Target t) {
        float[] r = t.rect; float cx = (r[0] + r[2]) / 2, cy = (r[1] + r[3]) / 2, w = r[2] - r[0], h = r[3] - r[1];
        long lp = android.view.ViewConfiguration.getLongPressTimeout() + 300;
        int H = root().getHeight();
        switch (t.kind) {
            case "long-press": touch(cx, cy, cx, cy, lp, 0, 0); break;
            case "drag": touch(cx, cy, cx, Math.min(H - 1, cy + 300), lp, 12, 400); break;
            case "swipe-up": touch(cx, r[1] + h * 0.8f, cx, r[1] + h * 0.2f, 0, 10, 120); break;
            case "swipe-left": touch(r[0] + w * 0.85f, cy, r[0] + w * 0.15f, cy, 0, 10, 120); break;
            case "swipe-right": touch(r[0] + w * 0.15f, cy, r[0] + w * 0.85f, cy, 0, 10, 120); break;
            default: throw new IllegalStateException("unknown gesture " + t.kind);
        }
    }

    private List<Target> targets() {
        layoutRoot();
        List<View> vs = new ArrayList<>(); clickables(root(), vs);
        List<Target> out = new ArrayList<>();
        for (View v : vs) out.add(new Target(v, v.getParent() instanceof android.widget.AdapterView ? rowLabel(v) : describe(v)));
        composeWalk(root(), out, null);
        return out;
    }

    /** measure + lay out the window at phone size (as screenshot() does): Robolectric's pass left Compose's inner
     *  nodes at 0x0 bounds (Windroid: the \"start\" button had OnClick but empty bounds) */
    private void layoutRoot() {
        View v = root();
        int w = screenSize()[0], h = screenSize()[1];
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, w, h);
        frames(5);
    }

    /** the size screens are laid out and drawn at: 720 x 1280, or 1280 x 720 when the simulated display itself is that
     *  phone turned sideways (`apkrun live` runs on such a display; Robolectric's default one is 320 x 470) */
    private static int[] screenSize() {
        android.util.DisplayMetrics m = RuntimeEnvironment.getApplication().getResources().getDisplayMetrics();
        return m.widthPixels == 1280 && m.heightPixels == 720 ? new int[]{1280, 720} : new int[]{720, 1280};
    }

    /** texts of TextViews and Compose nodes: used to tell whether a tap changed the screen */
    private List<String> screenTexts() {
        layoutRoot();
        List<String> t = new ArrayList<>();
        for (String l : allText(root()).split("\n")) if (!l.isEmpty()) t.add(l);
        composeWalk(root(), null, t);
        return t;
    }

    private void composeWalk(View v, List<Target> out, List<String> texts) {
        if (v.getVisibility() != View.VISIBLE) return;
        if (v.getClass().getName().equals("androidx.compose.ui.platform.AndroidComposeView")) {
            try {
                Object owner = v.getClass().getMethod("getSemanticsOwner").invoke(v);
                // merged tree: a Button's node carries the text of its children (label); unmerged for screen texts
                Object root = owner.getClass().getMethod(out != null ? "getRootSemanticsNode" : "getUnmergedRootSemanticsNode").invoke(owner);
                semNode(v, root, out, texts, 0);
            } catch (Throwable t) { notes.add("explore: could not read the Compose semantics tree: " + rootCause(t)); }
        }
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) composeWalk(g.getChildAt(i), out, texts);
        }
    }

    private void semNode(View host, Object node, List<Target> out, List<String> texts, int depth) throws Exception {
        if (depth > 80) return;
        Object cfg = node.getClass().getMethod("getConfig").invoke(node);
        Object onClick = null; boolean disabled = false; List<String> own = new ArrayList<>();
        for (Object e : (Iterable<?>) cfg) {
            java.util.Map.Entry<?, ?> en = (java.util.Map.Entry<?, ?>) e;
            String key = String.valueOf(en.getKey().getClass().getMethod("getName").invoke(en.getKey()));
            Object val = en.getValue();
            if (key.equals("OnClick")) onClick = val;
            else if (key.equals("Disabled")) disabled = true;
            else if (key.equals("Text") || key.equals("ContentDescription") || key.equals("EditableText")) {
                if (val instanceof Iterable) { for (Object x : (Iterable<?>) val) if (x != null && !x.toString().trim().isEmpty()) own.add(x.toString().trim()); }
                else if (val != null && !val.toString().trim().isEmpty()) own.add(val.toString().trim());
            }
        }
        if (texts != null) texts.addAll(own);
        if (out != null && onClick != null && !disabled) {
            Object b = node.getClass().getMethod("getBoundsInRoot").invoke(node);
            boolean empty = (Boolean) b.getClass().getMethod("isEmpty").invoke(b);
            if (!empty) {
                String l = String.join(" / ", own);
                if (l.length() > 80) l = l.substring(0, 80);
                out.add(new Target(host, onClick, "compose " + (l.isEmpty() ? "(no text) " + b : "\"" + l + "\"")));
            }
        }
        for (Object c : (List<?>) node.getClass().getMethod("getChildren").invoke(node)) semNode(host, c, out, texts, depth + 1);
    }

    private void click(Target t) throws Exception {
        if (!t.kind.equals("tap")) { gesture(t); return; }
        if (!t.virtual()) { tap(t.view); return; }
        Object fn = t.action.getClass().getMethod("getAction").invoke(t.action);   // AccessibilityAction.action: () -> Boolean
        if (fn == null) throw new IllegalStateException("no OnClick action on " + t.label);
        java.lang.reflect.Method inv = null;
        for (java.lang.reflect.Method m : fn.getClass().getMethods()) if (m.getName().equals("invoke") && m.getParameterCount() == 0) { inv = m; break; }
        if (inv == null) throw new IllegalStateException("OnClick action is not a function: " + fn.getClass());
        inv.setAccessible(true);
        try { inv.invoke(fn); } catch (java.lang.reflect.InvocationTargetException e) { throw e.getCause() instanceof Exception ? (Exception) e.getCause() : e; }
    }

    /** an Intent that opens one of this app's own activities (followed by explore), else null */
    private Class<? extends Activity> appActivity(Intent in) {
        try {
            String c = in.getComponent() != null ? in.getComponent().getClassName() : null;
            if (c == null) {
                Intent q = new Intent(in).setPackage(pkg);   // a copy: the report shows the app's own Intent
                List<ResolveInfo> r = RuntimeEnvironment.getApplication().getPackageManager().queryIntentActivities(q, 0);
                if (r.isEmpty()) return null;
                c = r.get(0).activityInfo.targetActivity != null ? r.get(0).activityInfo.targetActivity : r.get(0).activityInfo.name;
            } else if (in.getComponent().getPackageName() != null && !in.getComponent().getPackageName().equals(pkg)) return null;
            return load(c);
        } catch (Throwable t) { return null; }
    }

    /** Robolectric does not start activities by itself: open the one the app asked for, on top of the current one */
    private void openChild(Class<? extends Activity> cls, Intent in) {
        ctl.pause();
        ctl = Robolectric.buildActivity(cls, in);
        activity = ctl.get();
        ctl.create(); ctl.start(); ctl.postCreate(null); ctl.resume(); ctl.visible();
        idle(); frames(20);
    }

    private static final java.util.regex.Pattern BACKISH = java.util.regex.Pattern.compile("(?i)\\bback\\b|navigate up|חזרה|חזור|סגור|close|ביטול|cancel");

    /**
     * Uses the app like a person, screen by screen (like `android run --explore`): taps a not-yet-tapped clickable element of
     * the current screen; follows what happens (a new Compose/View screen, an activity of the app that it opened, a dialog,
     * the activity finishing); presses BACK when a screen has nothing new left; relaunches the activity after a crash or
     * when it finished. A screen is identified by the labels of its clickable elements. Plain Views get performClick();
     * Jetpack Compose buttons run their semantics OnClick action. A crash in a click handler fails the scenario.
     */
    private void explore(JsonObject st) throws Throwable {
        int max = st.has("max") ? st.get("max").getAsInt() : 40;
        boolean shots = "true".equals(System.getProperty("apkrun.screens"));
        // with no "activity": the screen the scenario is on, or the launcher activity (it used to fail with "step is missing
        // 'activity'" after launch_main, notes app 2026-12-13)
        JsonObject from = st.deepCopy();
        if (!from.has("activity")) {
            if (activity == null || activity.isFinishing() || activity.isDestroyed()) launch(from, true);
            from.addProperty("activity", activity.getClass().getName());
        } else launch(from, false);
        frames(20);
        java.util.Deque<ActivityController<? extends Activity>> stack = new java.util.ArrayDeque<>();
        java.util.Set<String> done = new java.util.HashSet<>(), tappedLabels = new java.util.HashSet<>(), screens = new java.util.LinkedHashSet<>();
        List<String> results = new ArrayList<>();
        Throwable firstFail = null; String failedOn = null;
        int taps = 0, backs = 0, relaunches = 0, compose = 0, opened = 0, gestures = 0, rows = 0;
        while (taps < max) {
            if (activity == null || activity.isFinishing() || activity.isDestroyed()) {
                if (!stack.isEmpty()) {   // back to the activity that opened it
                    try { ctl.pause().stop().destroy(); } catch (Throwable ignore) { }
                    ctl = stack.pop(); activity = ctl.get();
                    try { ctl.resume(); } catch (Throwable ignore) { }
                    idle(); frames(20); continue;
                }
                if (++relaunches > 3) break;
                try { if (ctl != null) ctl.pause().stop().destroy(); } catch (Throwable ignore) { }
                launch(from, false); frames(20); continue;
            }
            List<Target> ts;
            try { ts = allTargets(); } catch (Throwable t) { results.add("could not read the screen: " + rootCause(t)); break; }
            List<String> ls = new ArrayList<>();
            for (Target t : ts) if (t.kind.equals("tap")) ls.add(t.label);
            java.util.Collections.sort(ls);
            String sig = activity.getClass().getSimpleName() + ls;   // a screen = its tappable elements
            screens.add(sig);
            List<Target> cand = new ArrayList<>();
            for (Target t : ts) if (!done.contains(sig + "\u0000" + t.full())) cand.add(t);
            List<String> order = Arrays.asList("tap", "long-press", "swipe-up", "swipe-left", "swipe-right", "drag");
            cand.sort((a, b) -> {
                // taps first, then gestures; never-tried elements first; back-like buttons last (they only undo progress)
                int x = Boolean.compare(BACKISH.matcher(a.label).find(), BACKISH.matcher(b.label).find());
                if (x != 0) return x;
                x = Boolean.compare(tappedLabels.contains(a.full()), tappedLabels.contains(b.full()));
                if (x != 0) return x;
                x = Integer.compare(order.indexOf(a.kind), order.indexOf(b.kind));
                if (x != 0) return x;
                return Boolean.compare(a.label.equals("across the screen"), b.label.equals("across the screen"));
            });
            if (cand.isEmpty()) {
                if (++backs > 6) break;
                try { activity.onBackPressed(); } catch (Throwable t) { results.add("BACK -> CRASH " + rootCause(t)); if (firstFail == null) { firstFail = t; failedOn = "BACK"; } }
                idle(); frames(20); collect();
                if (stack.isEmpty() && (activity.isFinishing() || activity.isDestroyed())) break;   // BACK left the app
                continue;
            }
            backs = 0;
            Target tg = cand.get(0);
            done.add(sig + "\u0000" + tg.full()); tappedLabels.add(tg.full());
            if (tg.virtual()) compose++;
            if (tg.view != null && !tg.virtual() && tg.view.getParent() instanceof android.widget.AdapterView) rows++;
            if (!tg.kind.equals("tap")) gestures++;
            int acts = startedIntents.size(), toastsBefore = toasts.size();
            List<String> before = screenTexts();
            java.util.Map<View, Boolean> checkedBefore = checkedStates();
            android.graphics.Bitmap pre = lastBmpOwner == activity ? lastBmp : null;   // this screen's last render, before the tap
            if (shots && pre == null) { try { pre = renderNow(); } catch (Throwable ignore) { } }   // first tap on this screen
            StringBuilder r = new StringBuilder("#" + taps + " " + tg.full() + " -> ");
            taps++;
            try {
                click(tg);
                idle(); frames(20);
                int toastsNow = ShadowToast.shownToastCount();
                collect();                     // runs a service the tap started
                long bg = settleBackground();  // then waits for what the tap and that service started in the background
                collect();
                if (toasts.size() > toastsBefore) r.append("toast \"").append(toasts.get(toasts.size() - 1)).append("\" ")
                        .append(bg > 0 && ShadowToast.shownToastCount() > toastsNow ? "(after " + bg + " ms of the app's background work) " : "");
                for (java.util.Map.Entry<View, Boolean> e : checkedStates().entrySet()) {
                    Boolean was = checkedBefore.get(e.getKey());
                    if (was != null && !was.equals(e.getValue())) r.append("toggled ").append(describe(e.getKey())).append(": checked ").append(was).append(" -> ").append(e.getValue()).append(' ');
                }
                android.app.Dialog d = org.robolectric.shadows.ShadowDialog.getLatestDialog();
                if (d != null && d.isShowing()) { r.append("dialog shown (closed) "); try { d.dismiss(); } catch (Throwable ignore) { } }
                if (startedIntents.size() > acts) {
                    Intent in = startedIntents.get(startedIntents.size() - 1);
                    Class<? extends Activity> cls = appActivity(in);
                    if (cls != null && !activity.isFinishing()) {
                        stack.push(ctl);
                        try { openChild(cls, in); opened++; r.append("opened ").append(cls.getSimpleName()).append(' '); }
                        catch (Throwable t) { r.append("opening ").append(cls.getSimpleName()).append(" CRASHED ").append(rootCause(t)).append(' ');
                            if (firstFail == null) { firstFail = t; failedOn = tg.label + " -> " + cls.getSimpleName(); }
                            ctl = stack.pop(); activity = ctl.get(); }
                    } else if (cls != null) {
                        try { openChild(cls, in); opened++; r.append("replaced by ").append(cls.getSimpleName()).append(' '); }
                        catch (Throwable t) { r.append("opening ").append(cls.getSimpleName()).append(" CRASHED ").append(rootCause(t)).append(' ');
                            if (firstFail == null) { firstFail = t; failedOn = tg.label + " -> " + cls.getSimpleName(); } }
                    } else r.append("started (outside the app, not followed) ").append(in).append(' ');
                } else if (activity.isFinishing()) r.append("activity finished ");
                else {
                    List<String> after = screenTexts();
                    if (!after.equals(before)) {
                        List<String> added = new ArrayList<>(after); added.removeAll(before);
                        String a = String.join(" | ", added);
                        r.append("screen changed").append(a.isEmpty() ? " " : ": " + (a.length() > 160 ? a.substring(0, 160) : a) + " ");
                    }
                }
                if (shots && activity != null && !activity.isFinishing()) {
                    JsonObject sc = new JsonObject(); sc.addProperty("name", "explore-" + short_(st) + "-" + (taps - 1));
                    try { screenshot(sc); } catch (Throwable ignore) { }
                }
                if (r.toString().endsWith("-> ")) {
                    // same text: compare the picture too (a theme, a selection, a color: the emulator backend does the same).
                    // Gesher counts 30 changed pixels as a click's effect on a desktop window; here a text caret alone changes
                    // ~100 (good.apk's EditText), so 0.2% of the screen, as the emulator backend, with 30 as the floor.
                    int ch = (pre != null && lastBmp != pre && lastBmpOwner == activity) ? changedPixels(pre, lastBmp) : -1;
                    if (ch >= 0 && ch >= Math.max(30, lastBmp.getWidth() * lastBmp.getHeight() / 500)) r.append(String.format("same text, but the picture changed (%.1f%% of the screen: e.g. colors, selection, theme)",
                            100.0 * ch / (lastBmp.getWidth() * lastBmp.getHeight())));
                    else r.append("no visible effect");
                }
                results.add(r.toString().trim());
            } catch (Throwable t) {
                results.add(r + "CRASH " + rootCause(t));
                if (firstFail == null) { firstFail = t; failedOn = tg.full(); }
                try { ctl.pause().stop().destroy(); } catch (Throwable ignore) { }
                activity = null; stack.clear();   // relaunch from the start (the done set keeps what was tapped)
            }
        }
        if (taps == 0) {
            String cls = activity != null ? allClasses(root()) : "";
            notes.add("explore: nothing clickable found" + (cls.contains("ComposeView") ? " (Jetpack Compose UI without clickable semantics on this screen)" : ""));
        } else {
            notes.add("explore: " + taps + " action(s) (" + gestures + " gesture(s): long press, drag, swipe) on " + screens.size() + " screen(s)" + (opened > 0 ? ", opened " + opened + " activit" + (opened == 1 ? "y" : "ies") + " of the app" : "")
                    + (compose > 0 ? "; " + compose + " Jetpack Compose element(s) tapped by running their semantics OnClick action (not a touch gesture)" : "")
                    + (rows > 0 ? "; " + rows + " list row(s) tapped through their OnItemClickListener" : "")
                    + (taps >= max ? "; stopped at the limit of " + max + " actions (\"max\")" : "; every element found was tried"));
        }
        extra.put("explore_" + short_(st), results);
        for (String r : results) events.add("explore " + r);
        backStack.clear(); followed = startedIntents.size();   // explore followed its own screens
        if (firstFail != null) throw new AssertionError("explore: tapping " + failedOn + " crashed the app", firstFail);
    }

    /** What a finger on v reaches, as on a device: v when it handles clicks; else the row of a ListView/GridView it is in,
     *  which goes to the list's OnItemClickListener; else the nearest view around it with a click handler (a touch that v
     *  does not take goes to its parent). `click` by text used to call performClick() on the row's TextView, which has no
     *  handler, so the list never heard of it (notes app 2026-12-13). Returns "" when v took it, what ran instead, or null
     *  when nothing handles it (then v.performClick() ran all the same). */
    private String tap(View v) {
        if (v.hasOnClickListeners() || v instanceof android.widget.Checkable) { v.performClick(); return ""; }
        for (View c = v; c != null; c = c.getParent() instanceof View ? (View) c.getParent() : null) {
            if (c.getParent() instanceof android.widget.AdapterView && !(c.getParent() instanceof android.widget.Spinner)) {
                android.widget.AdapterView<?> av = (android.widget.AdapterView<?>) c.getParent();
                if (c.hasOnClickListeners()) { c.performClick(); return describe(c) + " (the row's own click handler)"; }
                int pos = av.getPositionForView(c);
                if (pos != android.widget.AdapterView.INVALID_POSITION && av.getOnItemClickListener() != null) {
                    av.performItemClick(c, pos, av.getItemIdAtPosition(pos));
                    return "row " + pos + " of " + describe(av) + " (its OnItemClickListener)";
                }
            }
            if (c != v && c.isEnabled() && c.hasOnClickListeners()) { c.performClick(); return describe(c) + " (a view around it, as a touch goes to the parent)"; }
        }
        return v.performClick() ? "" : null;
    }

    private String rowLabel(View row) {
        android.widget.AdapterView<?> av = (android.widget.AdapterView<?>) row.getParent();
        String t = allText(row).trim().replace('\n', ' ');
        if (t.length() > 60) t = t.substring(0, 60);
        return "row " + av.getPositionForView(row) + " of " + describe(av) + (t.isEmpty() ? "" : " \"" + t + "\"");
    }

    /** The windows shown on top of the current activity (dialogs, popup menus, bottom sheets), bottom to top, each as
     *  {root view, WindowManager.LayoutParams}. Read from WindowManagerGlobal, the framework's own list of windows. */
    @SuppressWarnings("unchecked")
    private List<Object[]> overlays() {
        List<Object[]> out = new ArrayList<>();
        if (activity == null || activity.isDestroyed()) return out;
        try {
            Object g = Class.forName("android.view.WindowManagerGlobal").getMethod("getInstance").invoke(null);
            java.lang.reflect.Field fv = g.getClass().getDeclaredField("mViews"), fp = g.getClass().getDeclaredField("mParams");
            fv.setAccessible(true); fp.setAccessible(true);
            List<View> views = new ArrayList<>((List<View>) fv.get(g));
            List<android.view.WindowManager.LayoutParams> ps = new ArrayList<>((List<android.view.WindowManager.LayoutParams>) fp.get(g));
            View decor = activity.getWindow().peekDecorView();
            int at = -1;
            for (int i = 0; i < views.size(); i++) if (views.get(i) == decor) at = i;
            if (at < 0) return out;
            for (int i = at + 1; i < views.size() && i < ps.size(); i++) {
                View v = views.get(i); android.view.WindowManager.LayoutParams p = ps.get(i);
                if (v.getVisibility() != View.VISIBLE || p.type == android.view.WindowManager.LayoutParams.TYPE_TOAST
                        || p.type == android.view.WindowManager.LayoutParams.TYPE_BASE_APPLICATION) continue;
                out.add(new Object[]{v, p});
            }
        } catch (Throwable ignore) { }
        return out;
    }

    /** measure and lay out a window on top of the screen; returns where the window manager puts it on a w x h screen */
    private android.graphics.Rect placeOverlay(View v, android.view.WindowManager.LayoutParams p, int w, int h) {
        int ws = p.width >= 0 ? View.MeasureSpec.makeMeasureSpec(Math.min(p.width, w), View.MeasureSpec.EXACTLY)
                : p.width == android.view.ViewGroup.LayoutParams.MATCH_PARENT ? View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY)
                : View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.AT_MOST);
        int hs = p.height >= 0 ? View.MeasureSpec.makeMeasureSpec(Math.min(p.height, h), View.MeasureSpec.EXACTLY)
                : p.height == android.view.ViewGroup.LayoutParams.MATCH_PARENT ? View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY)
                : View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.AT_MOST);
        v.measure(ws, hs);
        int mw = Math.max(1, v.getMeasuredWidth()), mh = Math.max(1, v.getMeasuredHeight());
        v.layout(0, 0, mw, mh);
        frames(5);
        android.graphics.Rect r = new android.graphics.Rect();
        android.view.Gravity.apply(p.gravity == 0 ? android.view.Gravity.CENTER : p.gravity, mw, mh,
                new android.graphics.Rect(0, 0, w, h), p.x, p.y, r, v.getLayoutDirection());
        return r;
    }

    /** draw the windows on top of the screen (dialogs) into bmp, where the window manager puts them: the dim behind, the
     *  size from their LayoutParams, the gravity (a dialog's 0 = centered). A screenshot used to show the screen under an
     *  open AlertDialog as if there were none (notes app 2026-12-13). Returns how many were drawn. */
    private int drawOverlays(android.graphics.Bitmap bmp) {
        List<Object[]> ov = overlays();
        int w = bmp.getWidth(), h = bmp.getHeight(), n = 0;
        android.graphics.Canvas c = new android.graphics.Canvas(bmp);
        for (Object[] o : ov) {
            try {
                View v = (View) o[0]; android.view.WindowManager.LayoutParams p = (android.view.WindowManager.LayoutParams) o[1];
                if ((p.flags & android.view.WindowManager.LayoutParams.FLAG_DIM_BEHIND) != 0)
                    c.drawColor(android.graphics.Color.argb(Math.round(255 * Math.max(0f, Math.min(1f, p.dimAmount))), 0, 0, 0));
                android.graphics.Rect r = placeOverlay(v, p, w, h);
                c.drawBitmap(render(v, r.width(), r.height(), false), r.left, r.top, null);
                n++;
            } catch (Throwable t) { events.add("NOTE: could not draw a window on top of the screen: " + rootCause(t)); }
        }
        return n;
    }

    /** A one-line EditText (singleLine, or an inputType without textMultiLine) lays its text out on a very wide line and
     *  scrolls it into view in onPreDraw. A screenshot draws without that pre-draw pass, so gravity="right" / "end" text
     *  was drawn at the line's left part, not at the right edge (notes app 2026-12-13: title and search field not
     *  right-aligned on the screenshot, though the app was right). Run each TextView's pre-draw pass first, as the device does. */
    private static void bringTextIntoView(View v) {
        if (v.getVisibility() == View.GONE) return;
        if (v instanceof TextView) { try { ((TextView) v).onPreDraw(); } catch (Throwable ignore) { } }
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) bringTextIntoView(((ViewGroup) v).getChildAt(i));
    }

    /**
     * After a step a person does (click, back, typing, waiting): the screen the app opened is shown, and a screen that
     * closed itself is closed, as on a device. Robolectric starts no activity by itself, so a scenario stayed on the old
     * screen after a tap that opened another (a `launch` step was needed), and finish() ran no onPause/onStop/onDestroy
     * (a step `pause` was needed to save a note; notes app 2026-12-13). A scenario with "follow": false keeps the old way.
     *  - an Intent for one of the app's own activities: the current one gets onPause, the new one onCreate..onResume, then
     *    the current one onStop (it stays under it); FLAG_ACTIVITY_CLEAR_TASK / a screen that finished drops it instead.
     *  - the current activity finished (finish(), BACK): onPause, the one under it gets onActivityResult when it asked for
     *    a result, onRestart/onStart/onResume, then onStop/onDestroy of the closed one. Nothing under it: the app closed.
     */
    private void followScreens() throws Throwable {
        for (int round = 0; round < 6; round++) {
            Intent next = null; Class<? extends Activity> cls = null; int also = 0;
            for (int k = followed; k < startedIntents.size(); k++) {
                Class<? extends Activity> c = appActivity(startedIntents.get(k));
                if (c != null) { if (next != null) also++; next = startedIntents.get(k); cls = c; }
            }
            followed = startedIntents.size();
            if (next != null) { openFollowed(cls, next, also); continue; }
            if (activity != null && activity.isFinishing() && !activity.isDestroyed()) { closeFollowed(); continue; }
            return;
        }
    }

    private void openFollowed(Class<? extends Activity> cls, Intent in, int skipped) throws Throwable {
        ActivityController<? extends Activity> prev = ctl;
        Activity pa = activity;
        boolean alive = pa != null && !pa.isDestroyed();
        boolean drop = alive && pa.isFinishing();
        if ((in.getFlags() & Intent.FLAG_ACTIVITY_CLEAR_TASK) != 0) {
            while (!backStack.isEmpty()) { ActivityController<? extends Activity> b = backStack.pop(); try { b.destroy(); } catch (Throwable ignore) { } }
            drop = true;
        }
        if (alive && !pa.isFinishing()) prev.pause();
        events.add("the app opened " + cls.getName() + (skipped > 0 ? " (and " + skipped + " other screen(s) under it, not shown)" : "")
                + ": showing it, as on a device" + (pa != null ? " (" + pa.getClass().getSimpleName() + " " + (drop ? "closes" : "stays under it") + ")" : ""));
        ctl = Robolectric.buildActivity(cls, new Intent(in));
        activity = ctl.get();
        openedWith.put(activity, in);
        try {
            ctl.create();
            if (activity.isFinishing()) {   // closed itself in onCreate: no onStart/onResume, back to the one that opened it
                ctl.destroy(); idle();
                events.add(cls.getName() + " called finish() in onCreate: onStart/onResume skipped, as on a device");
                ctl = prev; activity = pa;
                if (alive && !pa.isFinishing()) { prev.resume(); idle(); }
                return;
            }
            ctl.start(); ctl.postCreate(null); ctl.resume(); ctl.visible(); idle();
        } catch (Throwable t) {
            events.add("opening " + cls.getName() + " crashed");
            throw t;
        }
        events.add("resumed " + cls.getName());
        if (alive) {
            if (drop) { prev.stop().destroy(); idle(); }
            else { prev.stop(); backStack.push(prev); }
        }
    }

    private final java.util.Set<Object> turnedUnder = new java.util.HashSet<>();

    private void turned() {
        android.content.res.Resources r = RuntimeEnvironment.getApplication().getResources();
        ctl.configurationChange(r.getConfiguration(), r.getDisplayMetrics(),
                android.content.pm.ActivityInfo.CONFIG_ORIENTATION | android.content.pm.ActivityInfo.CONFIG_SCREEN_SIZE);
        sameController();
    }

    /** goes on with the activity the controller made in place of the current one (a new one after a configuration change) */
    private void sameController() {
        Intent asked = openedWith.remove(activity);   // it still owes its result to the screen under it
        activity = ctl.get();
        if (asked != null) openedWith.put(activity, asked);
        idle();
    }

    private void closeFollowed() throws Throwable {
        ActivityController<? extends Activity> c = ctl;
        Activity a = activity;
        c.pause(); idle();
        String ev = a.getClass().getSimpleName() + " finished: onPause";
        if (!backStack.isEmpty()) {
            ctl = backStack.pop(); activity = ctl.get();
            boolean stale = turnedUnder.remove(ctl);
            if (stale) turned();   // rotated while it was covered: Android makes it again before it delivers the result
            Intent asked = openedWith.get(a);
            if (asked != null) {
                try {   // only an Intent sent with startActivityForResult has a request code to answer
                    Shadows.shadowOf(activity).receiveResult(asked, Shadows.shadowOf(a).getResultCode(), Shadows.shadowOf(a).getResultIntent());
                    ev += ", onActivityResult(" + Shadows.shadowOf(a).getResultCode() + ") of " + activity.getClass().getSimpleName();
                } catch (Throwable notForResult) { }
            }
            if (!stale) { ctl.restart(); ctl.resume(); }
            idle();
            ev += ", back to " + activity.getClass().getSimpleName() + " (onRestart, onStart, onResume)";
        } else ev += " (no screen of the app under it: the app is closed, as on a device)";
        c.stop(); c.destroy(); idle();
        events.add(ev + ", then onStop and onDestroy of " + a.getClass().getSimpleName());
        openedWith.remove(a);
        if (backStack.isEmpty() && ctl == c) { /* nothing under it: keep the closed activity as the current one */ }
    }

    /** checked state of every visible Checkable view (Switch, CheckBox, RadioButton, ToggleButton, CheckedTextView) */
    private java.util.Map<View, Boolean> checkedStates() {
        java.util.Map<View, Boolean> m = new java.util.IdentityHashMap<>();
        try { checkedWalk(root(), m); } catch (Throwable ignore) { }
        return m;
    }

    private void checkedWalk(View v, java.util.Map<View, Boolean> m) {
        if (v.getVisibility() != View.VISIBLE) return;
        if (v instanceof android.widget.Checkable) m.put(v, ((android.widget.Checkable) v).isChecked());
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) checkedWalk(((ViewGroup) v).getChildAt(i), m);
    }

    private String short_(JsonObject st) {
        String a = str(st, "activity", "main");
        return a.substring(a.lastIndexOf('.') + 1).replaceAll("[^A-Za-z0-9_]", "_");
    }

    private String allClasses(View v) {
        StringBuilder sb = new StringBuilder(v.getClass().getName()).append(' ');
        if (v instanceof ViewGroup) { ViewGroup g = (ViewGroup) v; for (int i = 0; i < g.getChildCount(); i++) sb.append(allClasses(g.getChildAt(i))); }
        return sb.toString();
    }

    private void provider(JsonObject st) {
        Class<? extends ContentProvider> cls = load(component(str(st, "class")));
        // Use the provider's own manifest entry (exported, grantUriPermissions, authorities), as the system does.
        // create(authority) alone gave a default ProviderInfo: FileProvider threw "Provider must grant uri permissions",
        // Shizuku "android:exported must be true" (K-tune 2026-12-10). MATCH_DISABLED_COMPONENTS: a provider declared
        // android:enabled="false" (the app turns it on itself) was not found, got a default ProviderInfo and
        // DocumentsProvider threw "Provider must be exported" (Shelter CrossProfileDocumentsProvider, 2026-12-12).
        android.content.pm.ProviderInfo info = null;
        try {
            info = RuntimeEnvironment.getApplication().getPackageManager().getProviderInfo(
                new android.content.ComponentName(RuntimeEnvironment.getApplication().getPackageName(), cls.getName()),
                android.content.pm.PackageManager.MATCH_DISABLED_COMPONENTS);
        } catch (Throwable ignore) { }
        ContentProvider p = StartupProviders.STARTED.get(cls.getName());
        if (p != null) {
            // Android creates each provider once per process, before Application.onCreate (StartupProviders did). A second
            // onCreate here ran the app's start-up again: androidx WorkManagerInitializer threw "WorkManager is already
            // initialized" (muzei, F-Droid corpus 2026-12-14), a FAIL no phone shows.
            events.add("provider " + cls.getName() + " already started with the app (before Application.onCreate), as on a device: that instance is used");
        } else if (info != null) {
            if (info.authority == null) info.authority = str(st, "authority");
            p = Robolectric.buildContentProvider(cls).create(info).get();
        } else {
            p = Robolectric.buildContentProvider(cls).create(str(st, "authority")).get();
            events.add("provider info not found in the package manager; created with a default ProviderInfo");
        }
        if (!StartupProviders.STARTED.containsKey(cls.getName())) events.add("provider created " + cls.getName());
        if (st.has("query")) {
            android.database.Cursor c = p.query(Uri.parse(str(st, "query")), null, null, null, null);
            events.add("query -> " + (c == null ? "null" : c.getCount() + " rows"));
            if (c != null) c.close();
        }
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private void call(JsonObject st) throws Throwable {
        Class<?> cls = Class.forName(str(st, "class"));
        String m = str(st, "method");
        JsonArray args = st.has("args") ? st.getAsJsonArray("args") : new JsonArray();
        java.lang.reflect.Method pick = null;
        for (java.lang.reflect.Method mm : cls.getDeclaredMethods())
            if (mm.getName().equals(m) && mm.getParameterTypes().length == args.size()) { pick = mm; break; }
        if (pick == null) throw new NoSuchMethodException(cls.getName() + "." + m + "/" + args.size());
        pick.setAccessible(true);
        Class<?>[] pt = pick.getParameterTypes();
        Object[] av = new Object[pt.length];
        for (int i = 0; i < pt.length; i++) av[i] = convert(args.get(i), pt[i]);
        Object target = null;
        if (!java.lang.reflect.Modifier.isStatic(pick.getModifiers())) {
            if ("activity".equals(str(st, "target", "")) ) target = activity();
            else if ("application".equals(str(st, "target", "application"))) target = RuntimeEnvironment.getApplication();
        }
        Object ret = pick.invoke(target, av);
        events.add("called " + cls.getSimpleName() + "." + m + " -> " + ret);
        extra.put("call_" + m, String.valueOf(ret));
        if (st.has("expect") && !String.valueOf(ret).equals(str(st, "expect")))
            throw new AssertionError("call " + m + " returned '" + ret + "', expected '" + str(st, "expect") + "'");
    }

    private Object convert(JsonElement e, Class<?> t) {
        if (t == int.class || t == Integer.class) return e.getAsInt();
        if (t == long.class || t == Long.class) return e.getAsLong();
        if (t == boolean.class || t == Boolean.class) return e.getAsBoolean();
        if (t == double.class || t == Double.class) return e.getAsDouble();
        if (t == float.class || t == Float.class) return e.getAsFloat();
        if (t == String.class) return e.getAsString();
        if (Context.class.isAssignableFrom(t)) return RuntimeEnvironment.getApplication();
        throw new IllegalArgumentException("unsupported arg type " + t);
    }

    // ---------------------------------------------------------------- helpers
    private void assertText(JsonObject st) {
        String actual;
        if (st.has("id") || st.has("text") || st.has("desc")) {
            View v = findOrNull(st);
            SemHit h = v == null ? composeFind(st, null) : null;
            if (v == null && h == null) v = find(st);   // throws with the tree
            actual = h != null ? h.text() : v instanceof TextView ? String.valueOf(((TextView) v).getText()) : String.valueOf(v.getContentDescription());
        } else {
            layoutRoot();
            List<String> t = new ArrayList<>(); composeWalk(root(), null, t);
            actual = allText(root()) + (t.isEmpty() ? "" : "\n" + String.join("\n", t));
        }
        if (st.has("equals") && !actual.equals(str(st, "equals")))
            throw new AssertionError("text is '" + actual + "', expected equals '" + str(st, "equals") + "'");
        if (st.has("contains") && !actual.contains(str(st, "contains")))
            throw new AssertionError("text '" + actual + "' does not contain '" + str(st, "contains") + "'");
        if (st.has("regex") && !actual.matches(str(st, "regex")))
            throw new AssertionError("text '" + actual + "' does not match /" + str(st, "regex") + "/");
    }

    private View root() { return activity().getWindow().getDecorView(); }

    private View find(JsonObject st) {
        View root = root();
        View found = null;
        // a dialog or popup on top of the screen first (its buttons are what a finger reaches), then the screen
        List<View> roots = new ArrayList<>();
        List<Object[]> ov = overlays();
        for (int i = ov.size() - 1; i >= 0; i--) roots.add((View) ov.get(i)[0]);
        roots.add(root);
        if (st.has("id")) {
            int id = idOf(str(st, "id"));
            for (View r : roots) if (found == null) found = r.findViewById(id);
        } else {
            // the best match, not the first: the exact text before a text that only contains it, and a view that handles
            // a tap before one that does not ("Delete" found the dialog's message "Delete this item?" before its button)
            List<View> all = new ArrayList<>();
            for (View r : roots) searchAll(r, st, all);
            int best = -1;
            for (View v : all) {
                String t = st.has("text") ? String.valueOf(((TextView) v).getText()) : String.valueOf(v.getContentDescription());
                int score = (t.trim().equals(str(st, st.has("text") ? "text" : "desc").trim()) ? 2 : 0) + (v.hasOnClickListeners() ? 1 : 0) + (v.isShown() ? 4 : 0);
                if (score > best) { best = score; found = v; }
            }
        }
        if (found == null) throw new AssertionError("view not found: " + st + "\n" + dumpTree());
        return found;
    }

    private void searchAll(View v, JsonObject st, List<View> out) {
        View m = searchSelf(v, st);
        if (m != null) out.add(m);
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) searchAll(((ViewGroup) v).getChildAt(i), st, out);
    }

    private View searchSelf(View v, JsonObject st) {
        if (st.has("text")) return v instanceof TextView && String.valueOf(((TextView) v).getText()).contains(str(st, "text")) ? v : null;
        if (st.has("desc")) return v.getContentDescription() != null && v.getContentDescription().toString().contains(str(st, "desc")) ? v : null;
        return null;
    }

    private View findOrNull(JsonObject st) {
        try { return find(st); } catch (AssertionError e) { return null; } catch (RuntimeException e) { return null; }
    }

    /** a Jetpack Compose semantics node that a scenario step names: text (contained in its Text or EditableText),
     *  desc (ContentDescription) or id (its testTag, which is also its resource id on a device when
     *  testTagsAsResourceId is on). The merged tree is searched, so a Button carries the text of its label and is
     *  found before the label itself. need = a semantics action the node must have (OnClick, SetText) or null. */
    private static final class SemHit {
        View host; java.util.Map<String, Object> cfg = new java.util.LinkedHashMap<>(); List<String> texts = new ArrayList<>(); String tag;
        String text() { return String.join(" ", texts); }
        String label() { return "\"" + (texts.isEmpty() ? (tag != null ? "tag " + tag : "?") : text()) + "\""; }
    }

    private SemHit composeFind(JsonObject st, String need) {
        layoutRoot();
        List<SemHit> all = new ArrayList<>();
        composeNodes(root(), all);
        for (SemHit h : all) {
            if (need != null && !h.cfg.containsKey(need)) continue;
            if (st.has("id") && !str(st, "id").replace("@+id/", "").replace("@id/", "").equals(h.tag)) continue;
            if (st.has("text") && !h.text().contains(str(st, "text"))) continue;
            if (st.has("desc")) {
                Object d = h.cfg.get("ContentDescription");
                if (d == null || !String.valueOf(d).contains(str(st, "desc"))) continue;
            }
            if (st.has("id") || st.has("text") || st.has("desc")) return h;
        }
        return null;
    }

    private void composeNodes(View v, List<SemHit> out) {
        if (v.getVisibility() != View.VISIBLE) return;
        if (v.getClass().getName().equals("androidx.compose.ui.platform.AndroidComposeView")) {
            try {
                Object owner = v.getClass().getMethod("getSemanticsOwner").invoke(v);
                semCollect(v, owner.getClass().getMethod("getRootSemanticsNode").invoke(owner), out, 0);
            } catch (Throwable t) { notes.add("scenario: could not read the Compose semantics tree: " + rootCause(t)); }
        }
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) composeNodes(g.getChildAt(i), out);
        }
    }

    private void semCollect(View host, Object node, List<SemHit> out, int depth) throws Exception {
        if (depth > 80) return;
        SemHit h = new SemHit(); h.host = host;
        for (Object e : (Iterable<?>) node.getClass().getMethod("getConfig").invoke(node)) {
            java.util.Map.Entry<?, ?> en = (java.util.Map.Entry<?, ?>) e;
            String key = String.valueOf(en.getKey().getClass().getMethod("getName").invoke(en.getKey()));
            Object val = en.getValue();
            h.cfg.put(key, val);
            if (key.equals("TestTag")) h.tag = String.valueOf(val);
            if (key.equals("Text") || key.equals("EditableText")) {
                if (val instanceof Iterable) { for (Object x : (Iterable<?>) val) if (x != null) h.texts.add(x.toString()); }
                else if (val != null) h.texts.add(val.toString());
            }
        }
        if (!h.cfg.isEmpty()) out.add(h);
        for (Object c : (List<?>) node.getClass().getMethod("getChildren").invoke(node)) semCollect(host, c, out, depth + 1);
    }

    /** run a semantics AccessibilityAction (its `action` is a Kotlin function) with the given arguments */
    private void semAction(Object accessibilityAction, Object... args) throws Exception {
        Object fn = accessibilityAction.getClass().getMethod("getAction").invoke(accessibilityAction);
        if (fn == null) throw new AssertionError("the Compose element has no action to run");
        for (java.lang.reflect.Method m : fn.getClass().getMethods()) {
            if (!m.getName().equals("invoke") || m.getParameterCount() != args.length) continue;
            m.setAccessible(true);
            try { m.invoke(fn, args); return; }
            catch (java.lang.reflect.InvocationTargetException e) { throw e.getCause() instanceof Exception ? (Exception) e.getCause() : e; }
        }
        throw new AssertionError("the Compose action takes another number of arguments than " + args.length);
    }

    /** androidx.compose.ui.text.AnnotatedString(text) by reflection: its constructors differ between Compose versions */
    private Object annotated(String text) throws Exception {
        Class<?> c = Class.forName("androidx.compose.ui.text.AnnotatedString", true, activity().getClassLoader());
        for (java.lang.reflect.Constructor<?> k : c.getConstructors()) {
            Class<?>[] p = k.getParameterTypes();
            if (p.length == 1 && p[0] == String.class) return k.newInstance(text);
        }
        for (java.lang.reflect.Constructor<?> k : c.getDeclaredConstructors()) {
            Class<?>[] p = k.getParameterTypes();
            if (p.length >= 1 && p[0] == String.class) {
                Object[] a = new Object[p.length]; a[0] = text;
                for (int i = 1; i < p.length; i++) {
                    if (p[i] == List.class) a[i] = java.util.Collections.emptyList();
                    else if (p[i] == int.class) a[i] = 0;   // Kotlin default-argument mask: none left to defaults (lists are given)
                }
                k.setAccessible(true);
                try { return k.newInstance(a); } catch (Throwable t) { /* try the next */ }
            }
        }
        throw new AssertionError("cannot build AnnotatedString for SetText");
    }

    private int idOf(String s) {
        if (s.startsWith("0x")) return (int) Long.parseLong(s.substring(2), 16);
        String n = s.replace("@+id/", "").replace("@id/", "");
        int id = RuntimeEnvironment.getApplication().getResources().getIdentifier(n, "id", pkg);
        if (id == 0) throw new AssertionError("no such id: " + s);
        return id;
    }

    private String describe(View v) {
        String idn = "";
        try { if (v.getId() != View.NO_ID) idn = "#" + v.getResources().getResourceEntryName(v.getId()); } catch (Throwable ignore) { idn = "#" + v.getId(); }
        String t = v instanceof TextView ? " \"" + ((TextView) v).getText() + "\"" : "";
        return v.getClass().getSimpleName() + idn + t;
    }

    private String dumpTree() {
        if (activity == null) return "(no activity)";
        StringBuilder sb = new StringBuilder();
        dump(root(), 0, sb);
        for (Object[] o : overlays()) { sb.append("--- window on top (dialog / popup) ---\n"); dump((View) o[0], 0, sb); }
        return sb.toString();
    }

    private void dump(View v, int depth, StringBuilder sb) {
        for (int i = 0; i < depth; i++) sb.append("  ");
        sb.append(describe(v));
        if (v.getVisibility() != View.VISIBLE) sb.append(" [").append(v.getVisibility() == View.GONE ? "GONE" : "INVISIBLE").append("]");
        if (v.isClickable()) sb.append(" [clickable]");
        if (!v.isEnabled()) sb.append(" [disabled]");
        if (v.getContentDescription() != null) sb.append(" desc=\"").append(v.getContentDescription()).append("\"");
        sb.append('\n');
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) dump(g.getChildAt(i), depth + 1, sb);
        }
    }

    private String allText(View v) {
        StringBuilder sb = new StringBuilder();
        if (v instanceof TextView) sb.append(((TextView) v).getText()).append('\n');
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) sb.append(allText(g.getChildAt(i)));
        }
        return sb.toString();
    }

    private void scanWebViews() {
        if (activity == null) return;
        View r;
        try { r = activity.getWindow().getDecorView(); } catch (Throwable t) { return; }
        List<android.webkit.WebView> ws = new ArrayList<>();
        findWebViews(r, ws);
        for (android.webkit.WebView w : ws) {
            webViews.put(System.identityHashCode(w), describeWebView(w));
            webViewRefs.putIfAbsent(System.identityHashCode(w), w);
        }
    }

    private static void findWebViews(View v, List<android.webkit.WebView> out) {
        if (v instanceof android.webkit.WebView) { out.add((android.webkit.WebView) v); return; }
        if (v instanceof ViewGroup) { ViewGroup g = (ViewGroup) v; for (int i = 0; i < g.getChildCount(); i++) findWebViews(g.getChildAt(i), out); }
    }

    private String describeWebView(android.webkit.WebView w) {
        org.robolectric.shadows.ShadowWebView sw = Shadows.shadowOf(w);
        StringBuilder d = new StringBuilder("WebView");
        try { if (w.getId() != View.NO_ID) d.append(" @id/").append(w.getResources().getResourceEntryName(w.getId())); } catch (Throwable ignore) { }
        d.append(" in ").append(activity.getClass().getSimpleName()).append(": ");
        String url = sw.getLastLoadedUrl();
        org.robolectric.shadows.ShadowWebView.LoadDataWithBaseURL lb = sw.getLastLoadDataWithBaseURL();
        org.robolectric.shadows.ShadowWebView.LoadData ld = sw.getLastLoadData();
        if (url != null) {
            d.append("loadUrl(").append(clip(url, 160)).append(")");
            if (url.startsWith("http://") || url.startsWith("https://")) d.append(" [web page: not fetched here]");
            String miss = missingLocalPage(url);
            if (miss != null) { webViewMissing.add(url); d.append(" [MISSING: ").append(miss).append("]"); }
        } else if (lb != null) {
            d.append("loadDataWithBaseURL(base ").append(clip(String.valueOf(lb.baseUrl), 100)).append(", ")
             .append(lb.data == null ? 0 : lb.data.length()).append(" chars of ").append(lb.mimeType).append(")");
        } else if (ld != null) {
            d.append("loadData(").append(ld.data == null ? 0 : ld.data.length()).append(" chars of ").append(ld.mimeType).append(")");
        } else d.append("nothing loaded yet");
        try { d.append("; JavaScript ").append(w.getSettings().getJavaScriptEnabled() ? "on" : "off"); } catch (Throwable ignore) { }
        try {
            java.lang.reflect.Field f = org.robolectric.shadows.ShadowWebView.class.getDeclaredField("javascriptInterfaces");
            f.setAccessible(true);
            @SuppressWarnings("unchecked") Map<String, Object> js = (Map<String, Object>) f.get(sw);
            for (Map.Entry<String, Object> e : new java.util.TreeMap<>(js).entrySet()) {
                List<String> ms = new ArrayList<>();
                for (java.lang.reflect.Method m : e.getValue().getClass().getMethods())
                    if (m.isAnnotationPresent(android.webkit.JavascriptInterface.class)) {
                        StringBuilder sig = new StringBuilder(m.getName()).append("(");
                        Class<?>[] pt = m.getParameterTypes();
                        for (int i = 0; i < pt.length; i++) sig.append(i > 0 ? ", " : "").append(pt[i].getSimpleName());
                        ms.add(sig.append(")").toString());
                    }
                java.util.Collections.sort(ms);
                d.append("; JS bridge ").append(e.getKey()).append(" (").append(e.getValue().getClass().getName()).append("): ")
                 .append(ms.isEmpty() ? "no @JavascriptInterface method" : String.join(", ", ms));
            }
        } catch (Throwable t) { d.append("; JS bridges unreadable (").append(t.getClass().getSimpleName()).append(")"); }
        android.webkit.WebViewClient c = sw.getWebViewClient();
        if (c != null && c.getClass() != android.webkit.WebViewClient.class) d.append("; WebViewClient ").append(c.getClass().getName());
        android.webkit.WebChromeClient cc = sw.getWebChromeClient();
        if (cc != null && cc.getClass() != android.webkit.WebChromeClient.class) d.append("; WebChromeClient ").append(cc.getClass().getName());
        return d.toString();
    }

    /** a file:///android_asset/ or file:///android_res/ page the APK does not have, else null */
    private String missingLocalPage(String url) {
        String u = url.replaceAll("[?#].*$", "");
        try { u = java.net.URLDecoder.decode(u, "UTF-8"); } catch (Throwable ignore) { }
        if (u.startsWith("file:///android_asset/")) {
            String path = u.substring("file:///android_asset/".length());
            try (java.io.InputStream in = activity.getAssets().open(path)) { return null; }
            catch (Throwable t) { return "assets/" + path + " is not in the APK"; }
        }
        return null;
    }

    private interface Act { void run() throws Throwable; }

    /** run app code and say what it did: new toasts, started activities, a title change; a crash is kept for the report */
    private String effects(Act a) {
        int t0 = ShadowToast.shownToastCount(), s0 = startedIntents.size();
        CharSequence title0 = activity != null ? activity.getTitle() : null;
        String err = null;
        try { a.run(); } catch (Throwable t) {
            Throwable r = t instanceof java.lang.reflect.InvocationTargetException && t.getCause() != null ? t.getCause() : t;
            if (webViewCrash == null) webViewCrash = r;
            err = "CRASH " + r.getClass().getName() + ": " + r.getMessage();
        }
        try { idle(); collect(); } catch (Throwable ignore) { }
        List<String> out = new ArrayList<>();
        if (err != null) out.add(err);
        int dt = ShadowToast.shownToastCount() - t0;
        if (dt > 0) out.add("toast '" + ShadowToast.getTextOfLatestToast() + "'" + (dt > 1 ? " (+" + (dt - 1) + " more)" : ""));
        for (int k = s0; k < startedIntents.size(); k++) out.add("started " + startedActivities.get(k));
        CharSequence title1 = activity != null ? activity.getTitle() : null;
        if (title1 != null && !String.valueOf(title1).equals(String.valueOf(title0))) out.add("title -> '" + title1 + "'");
        return out.isEmpty() ? "no visible effect" : String.join(", ", out);
    }

    /** the page's HTML when the harness can read it: an APK asset, or the string the app passed to loadData */
    private String pageHtml(String url, String data, String encoding) {
        if (data != null) {
            if ("base64".equalsIgnoreCase(encoding)) {
                try { return new String(java.util.Base64.getDecoder().decode(data.trim()), StandardCharsets.UTF_8); } catch (Throwable t) { return data; }
            }
            return data;
        }
        if (url == null) return null;
        String u = url.replaceAll("[?#].*$", "");
        try { u = java.net.URLDecoder.decode(u, "UTF-8"); } catch (Throwable ignore) { }
        if (!u.startsWith("file:///android_asset/")) return null;
        try (java.io.InputStream in = activity.getAssets().open(u.substring("file:///android_asset/".length()))) {
            java.io.ByteArrayOutputStream b = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[8192]; int n;
            while ((n = in.read(buf)) > 0 && b.size() < 2_000_000) b.write(buf, 0, n);
            return new String(b.toByteArray(), StandardCharsets.UTF_8);
        } catch (Throwable t) { return null; }
    }

    private static String unentity(String s) {
        return s.replace("&quot;", "\"").replace("&#39;", "'").replace("&apos;", "'").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&");
    }

    /** JS literal arguments ('a', "b", 3, 2.5, true, null); null when an argument is code (a variable, a call) */
    private static List<String> jsLiterals(String args) {
        List<String> out = new ArrayList<>();
        String a = args.trim();
        if (a.isEmpty()) return out;
        int i = 0;
        while (i < a.length()) {
            while (i < a.length() && Character.isWhitespace(a.charAt(i))) i++;
            if (i >= a.length()) return null;
            char c = a.charAt(i);
            if (c == '\'' || c == '"') {
                StringBuilder v = new StringBuilder(); i++;
                while (i < a.length() && a.charAt(i) != c) {
                    char x = a.charAt(i);
                    if (x == '\\' && i + 1 < a.length()) { char e = a.charAt(++i); v.append(e == 'n' ? '\n' : e == 't' ? '\t' : e); }
                    else v.append(x);
                    i++;
                }
                if (i >= a.length()) return null;
                i++;
                out.add("s" + v);
            } else {
                int j = i;
                while (j < a.length() && a.charAt(j) != ',') j++;
                String tok = a.substring(i, j).trim();
                if (tok.matches("-?\\d+(\\.\\d+)?|true|false|null")) out.add("l" + tok); else return null;
                i = j;
            }
            while (i < a.length() && Character.isWhitespace(a.charAt(i))) i++;
            if (i < a.length()) { if (a.charAt(i) != ',') return null; i++; }
        }
        return out;
    }

    private static Object jsArg(String lit, Class<?> t) {
        String v = lit.substring(1);
        boolean str = lit.charAt(0) == 's';
        if (!str && v.equals("null")) return t.isPrimitive() ? null : null;
        if (t == String.class || t == CharSequence.class || t == Object.class) return v;
        if (str) {   // the JS bridge converts a string to a number argument as NaN/0; keep it simple: only matching types
            if (t == boolean.class || t == Boolean.class) return !v.isEmpty();
            return null;
        }
        try {
            if (t == int.class || t == Integer.class) return (int) Double.parseDouble(v);
            if (t == long.class || t == Long.class) return (long) Double.parseDouble(v);
            if (t == double.class || t == Double.class) return Double.parseDouble(v);
            if (t == float.class || t == Float.class) return (float) Double.parseDouble(v);
            if (t == short.class || t == Short.class) return (short) Double.parseDouble(v);
            if (t == byte.class || t == Byte.class) return (byte) Double.parseDouble(v);
            if (t == boolean.class || t == Boolean.class) return Boolean.parseBoolean(v);
        } catch (Throwable ignore) { }
        return null;
    }

    private static final java.util.regex.Pattern HREF = java.util.regex.Pattern.compile("<a\\s[^>]*?href\\s*=\\s*([\"'])(.*?)\\1", java.util.regex.Pattern.CASE_INSENSITIVE | java.util.regex.Pattern.DOTALL);
    private static final java.util.regex.Pattern PAGE_TITLE = java.util.regex.Pattern.compile("<title[^>]*>(.*?)</title>", java.util.regex.Pattern.CASE_INSENSITIVE | java.util.regex.Pattern.DOTALL);

    /** Option 2 of the WebView support: run the app's Java side of each WebView page. Robolectric has no web engine, so the
     *  page itself is not drawn and its own JavaScript does not run; what the app wrote in Java does: the page-load
     *  callbacks of its WebViewClient / WebChromeClient, its shouldOverrideUrlLoading for each link of the page, and its
     *  @JavascriptInterface methods for each bridge call written in the page with literal arguments. Local pages that a
     *  link opens in the WebView are followed (up to apkrun.webviewpages, default 5). */
    private void driveWebViews() {
        int maxPages = Integer.getInteger("apkrun.webviewpages", 5), maxLinks = 12, maxCalls = 20;
        for (android.webkit.WebView w : new ArrayList<>(webViewRefs.values())) {
            org.robolectric.shadows.ShadowWebView sw = Shadows.shadowOf(w);
            android.webkit.WebViewClient client = sw.getWebViewClient();
            android.webkit.WebChromeClient chrome = sw.getWebChromeClient();
            boolean js = true;
            try { js = w.getSettings().getJavaScriptEnabled(); } catch (Throwable ignore) { }
            Map<String, Object> bridges = new java.util.TreeMap<>();
            try {
                java.lang.reflect.Field f = org.robolectric.shadows.ShadowWebView.class.getDeclaredField("javascriptInterfaces");
                f.setAccessible(true);
                @SuppressWarnings("unchecked") Map<String, Object> m = (Map<String, Object>) f.get(sw);
                bridges.putAll(m);
            } catch (Throwable ignore) { }

            String url = sw.getLastLoadedUrl(), html;
            org.robolectric.shadows.ShadowWebView.LoadDataWithBaseURL lb = sw.getLastLoadDataWithBaseURL();
            org.robolectric.shadows.ShadowWebView.LoadData ld = sw.getLastLoadData();
            if (url != null) html = pageHtml(url, null, null);
            else if (lb != null) { url = lb.baseUrl; html = pageHtml(null, lb.data, lb.encoding); }
            else if (ld != null) { html = pageHtml(null, ld.data, ld.encoding); }
            else { webViewRun.add("nothing loaded: nothing to run"); continue; }

            java.util.ArrayDeque<String[]> queue = new java.util.ArrayDeque<>();   // {url, html}
            queue.add(new String[]{url, html});
            java.util.Set<String> seenPages = new java.util.HashSet<>(), seenLinks = new java.util.HashSet<>(), seenCalls = new java.util.HashSet<>();
            int pages = 0, links = 0, calls = 0;
            while (!queue.isEmpty() && pages < maxPages) {
                String[] pg = queue.poll();
                final String pu = pg[0];
                String ph = pg[1];
                if (pu != null && !seenPages.add(pu)) continue;
                pages++;
                String name = pu != null ? clip(pu, 120) : "the inline HTML";
                if (ph == null) {
                    if (pu != null && (pu.startsWith("http://") || pu.startsWith("https://"))) webViewRun.add("page " + name + ": a web page, not fetched here (its links and bridge calls are unknown)");
                    else if (pu != null && missingLocalPage(pu) != null) webViewRun.add("page " + name + ": not in the APK");
                    else webViewRun.add("page " + name + ": its HTML is not readable here");
                }
                if (client != null && client.getClass() != android.webkit.WebViewClient.class && pu != null && (ph != null || missingLocalPage(pu) == null)) {
                    String eff = effects(() -> { client.onPageStarted(w, pu, null); client.onPageFinished(w, pu); });
                    java.util.regex.Matcher tt = ph == null ? null : PAGE_TITLE.matcher(ph);
                    if (tt != null && tt.find() && eff.contains("title -> '" + pu + "'"))
                        eff += " (Robolectric's WebView.getTitle() gives the URL; on a phone it is the page's <title> '" + clip(unentity(tt.group(1).trim()), 60) + "')";
                    webViewRun.add("page " + name + ": onPageStarted/onPageFinished -> " + eff);
                }
                if (ph == null) continue;
                java.util.regex.Matcher tm = PAGE_TITLE.matcher(ph);
                if (tm.find() && chrome != null && chrome.getClass() != android.webkit.WebChromeClient.class) {
                    final String t = unentity(tm.group(1).trim());
                    webViewRun.add("page " + name + ": onReceivedTitle('" + clip(t, 60) + "') -> " + effects(() -> chrome.onReceivedTitle(w, t)));
                }
                // links: what a tap does on the Java side
                java.util.regex.Matcher m = HREF.matcher(ph);
                while (m.find() && links < maxLinks) {
                    String href = unentity(m.group(2).trim());
                    if (href.isEmpty() || href.startsWith("#")) continue;
                    if (href.toLowerCase(java.util.Locale.ROOT).startsWith("javascript:")) {
                        if (seenLinks.add(href)) webViewRun.add("link " + clip(href, 80) + ": JavaScript, see the bridge calls");
                        continue;
                    }
                    String abs;
                    try { abs = pu != null ? new java.net.URI(pu.replace(" ", "%20")).resolve(href.replace(" ", "%20")).toString() : href; }
                    catch (Throwable t) { abs = href; }
                    if (abs.startsWith("file:/") && !abs.startsWith("file:///")) abs = "file:///" + abs.substring("file:/".length());   // URI.resolve drops the empty host
                    try { abs = java.net.URLDecoder.decode(abs.replace("+", "%2B"), "UTF-8"); } catch (Throwable ignore) { }
                    if (!seenLinks.add(abs)) continue;
                    links++;
                    final String target = abs;
                    final boolean[] handled = {false};
                    String eff = client == null ? "no WebViewClient: Android opens it in the browser app" : effects(() -> {
                        if (android.os.Build.VERSION.SDK_INT >= 24) handled[0] = client.shouldOverrideUrlLoading(w, webRequest(target));
                        else handled[0] = client.shouldOverrideUrlLoading(w, target);
                    });
                    String line = "link " + clip(target, 100) + ": ";
                    if (client == null) { webViewRun.add(line + eff); continue; }
                    if (handled[0]) { webViewRun.add(line + "shouldOverrideUrlLoading -> true (the app handles it): " + eff); continue; }
                    line += "shouldOverrideUrlLoading -> false (the WebView loads it)";
                    if (!"no visible effect".equals(eff)) line += ": " + eff;
                    String miss = missingLocalPage(target);
                    if (miss != null) { webViewMissing.add(target); line += " [MISSING: " + miss + "]"; }
                    else if (target.startsWith("file:///android_asset/")) { if (seenPages.contains(target)) line += "; already run above"; else { queue.add(new String[]{target, pageHtml(target, null, null)}); line += "; followed"; } }
                    else if (target.startsWith("http://") || target.startsWith("https://")) line += "; a web page, not fetched here";
                    webViewRun.add(line);
                }
                // JS bridge calls written in the page with literal arguments
                if (bridges.isEmpty()) continue;
                String code = unentity(ph);
                for (Map.Entry<String, Object> b : bridges.entrySet()) {
                    java.util.regex.Matcher cm = java.util.regex.Pattern.compile("(?<![\\w.$])" + java.util.regex.Pattern.quote(b.getKey()) + "\\s*\\.\\s*(\\w+)\\s*\\(([^()]*)\\)").matcher(code);
                    while (cm.find() && calls < maxCalls) {
                        String call = b.getKey() + "." + cm.group(1) + "(" + cm.group(2).trim() + ")";
                        if (!seenCalls.add(call)) continue;
                        calls++;
                        if (!js) { webViewRun.add("bridge " + clip(call, 100) + ": not called (JavaScript is off, a phone would not run it either)"); continue; }
                        List<String> lits = jsLiterals(cm.group(2));
                        if (lits == null) { webViewRun.add("bridge " + clip(call, 100) + ": not called (an argument is JavaScript code, not a literal)"); continue; }
                        java.lang.reflect.Method target = null;
                        for (java.lang.reflect.Method mm : b.getValue().getClass().getMethods())
                            if (mm.getName().equals(cm.group(1)) && mm.getParameterCount() == lits.size() && mm.isAnnotationPresent(android.webkit.JavascriptInterface.class)) target = mm;
                        if (target == null) { webViewRun.add("bridge " + clip(call, 100) + ": no @JavascriptInterface method " + cm.group(1) + " with " + lits.size() + " argument(s) (on a phone the page gets a JavaScript error)"); continue; }
                        Object[] args = new Object[lits.size()];
                        Class<?>[] pt = target.getParameterTypes();
                        boolean ok = true;
                        for (int k = 0; k < args.length; k++) { args[k] = jsArg(lits.get(k), pt[k]); if (args[k] == null && pt[k].isPrimitive()) ok = false; }
                        if (!ok) { webViewRun.add("bridge " + clip(call, 100) + ": not called (an argument does not fit " + target + ")"); continue; }
                        final java.lang.reflect.Method fm = target;
                        final Object recv = b.getValue();
                        final Object[] ret = {null};
                        String eff = effects(() -> { fm.setAccessible(true); ret[0] = fm.invoke(recv, args); })
                                .replace("CRASH ", "EXCEPTION (on a phone the page gets it as a JavaScript error; the app does not crash) ");
                        String r = fm.getReturnType() == void.class ? "" : "returned " + (ret[0] instanceof String ? "'" + clip((String) ret[0], 80) + "'" : String.valueOf(ret[0])) + "; ";
                        webViewRun.add("bridge " + clip(call, 100) + ": " + r + eff);
                    }
                }
            }
            if (!queue.isEmpty()) webViewRun.add("stopped after " + maxPages + " page(s) (-Dapkrun.webviewpages)");
        }
        webViewRefs.clear();
    }

    private static android.webkit.WebResourceRequest webRequest(String url) {
        final android.net.Uri u = android.net.Uri.parse(url);
        return new android.webkit.WebResourceRequest() {
            public android.net.Uri getUrl() { return u; }
            public boolean isForMainFrame() { return true; }
            public boolean isRedirect() { return false; }
            public boolean hasGesture() { return true; }
            public String getMethod() { return "GET"; }
            public Map<String, String> getRequestHeaders() { return new java.util.HashMap<>(); }
        };
    }

    private static String clip(String s, int n) { return s.length() <= n ? s : s.substring(0, n) + "..."; }

    private void collect() {
        try { scanWebViews(); } catch (Throwable ignore) { }
        Application app = RuntimeEnvironment.getApplication();
        org.robolectric.shadows.ShadowApplication sa = Shadows.shadowOf(app);
        Intent i;
        while ((i = sa.getNextStartedActivity()) != null) { startedActivities.add(String.valueOf(i)); startedIntents.add(i); }
        while ((i = sa.getNextStartedService()) != null) { startedServices.add(String.valueOf(i)); pendingServices.add(i); }
        for (Intent b : sa.getBroadcastIntents()) {
            String s = String.valueOf(b);
            if (!broadcasts.contains(s)) broadcasts.add(s);
        }
        synchronized (OwnServiceBinding.EVENTS) { events.addAll(OwnServiceBinding.EVENTS); OwnServiceBinding.EVENTS.clear(); }
        int n = ShadowToast.shownToastCount();
        if (n > 0) {
            String t = ShadowToast.getTextOfLatestToast();
            if (t != null && !toasts.contains(t)) toasts.add(t);
        }
        runStartedServices();
    }

    /** what the services that just ran started in turn (activities, more services), without running them recursively */
    private void collectStarted() {
        org.robolectric.shadows.ShadowApplication sa = Shadows.shadowOf(RuntimeEnvironment.getApplication());
        Intent i;
        while ((i = sa.getNextStartedActivity()) != null) { startedActivities.add(String.valueOf(i)); startedIntents.add(i); }
        while ((i = sa.getNextStartedService()) != null) { startedServices.add(String.valueOf(i)); pendingServices.add(i); }
    }

    private void idle() {
        try { Shadows.shadowOf(Looper.getMainLooper()).idle(); } catch (Throwable t) { if (loopError == null) loopError = t; }
    }

    /** the first exception a message on the main looper threw since it was last cleared (idle() and frames() go on after it) */
    private Throwable loopError;

    private ActivityController<? extends Activity> need() {
        if (ctl == null) throw new IllegalStateException("no activity launched yet (use launch / launch_main first)");
        return ctl;
    }

    private Activity activity() {
        if (activity == null) throw new IllegalStateException("no activity launched yet (use launch / launch_main first)");
        return activity;
    }

    @SuppressWarnings("unchecked")
    private ActivityController<? extends Activity> cast(Object o) { return (ActivityController<? extends Activity>) o; }

    @SuppressWarnings("unchecked")
    private <T> Class<T> load(String n) {
        try { return (Class<T>) Class.forName(n); }
        catch (ClassNotFoundException e) { throw new IllegalStateException("class not found in app code: " + n, e); }
    }

    private String component(String n) { return n.startsWith(".") ? pkg + n : n; }

    private void applyExtras(Intent in, JsonObject st) {
        if (!st.has("extras")) return;
        Bundle b = new Bundle();
        for (Map.Entry<String, JsonElement> e : st.getAsJsonObject("extras").entrySet()) {
            JsonElement v = e.getValue();
            if (v.isJsonPrimitive()) {
                if (v.getAsJsonPrimitive().isBoolean()) b.putBoolean(e.getKey(), v.getAsBoolean());
                else if (v.getAsJsonPrimitive().isNumber()) {
                    double d = v.getAsDouble();
                    if (d == Math.rint(d)) b.putInt(e.getKey(), (int) d); else b.putDouble(e.getKey(), d);
                } else b.putString(e.getKey(), v.getAsString());
            }
        }
        in.putExtras(b);
    }

    private static String str(JsonObject o, String k) {
        if (!o.has(k)) throw new IllegalArgumentException("step is missing '" + k + "': " + o);
        return o.get(k).getAsString();
    }

    private static String str(JsonObject o, String k, String def) { return o.has(k) ? o.get(k).getAsString() : def; }

    private static String level(int t) {
        switch (t) { case 2: return "V"; case 3: return "D"; case 4: return "I"; case 5: return "W"; case 6: return "E"; case 7: return "A"; default: return "?"; }
    }

    private static Throwable rootCause(Throwable t) {
        Throwable r = t; int guard = 0;
        while (r.getCause() != null && r.getCause() != r && guard++ < 30) r = r.getCause();
        return r;
    }

    /** native = depends on a .so / JNI that cannot run on the host JVM. */
    private static String classify(Throwable t) {
        // checked first: explore wraps a crash in an AssertionError ("tapping X -> Y crashed the app")
        for (Throwable c = t; c != null; c = c.getCause()) {
            if (c instanceof SecurityException && String.valueOf(c.getMessage()).startsWith("apkrun: System.exit")) return "app-exit";
            // Robolectric's bindService calls onServiceConnected(null, null) unless a test sets them; a phone passes a real name and binder
            // (VLC DebugLogService: "Parameter specified as non-null is null: method ...onServiceConnected, parameter service")
            if (c instanceof NullPointerException && String.valueOf(c.getMessage()).matches("(?s).*onServiceConnected.*parameter (name|componentName|service|binder|iBinder).*"))
                return "simulator-limit";
        }
        for (Throwable c = t; c != null; c = c.getCause()) {
            if (c instanceof UnsatisfiedLinkError) return "native";
            String m = String.valueOf(c.getMessage());
            if (c instanceof AssertionError) return "assertion";
            if (c instanceof ClassNotFoundException || c instanceof NoClassDefFoundError) { if (m.contains("android/") || m.contains("androidx/")) continue; }
        }
        for (Throwable c = t; c != null; c = c.getCause()) if (c instanceof AssertionError) return "assertion";
        return "exception";
    }

    /** Failure that is probably Robolectric's fault, not the app's: no app frame on the stack, or a shadow/android-internal crash. */
    private boolean simulatorLimit(Throwable t) {
        for (Throwable c = t; c != null; c = c.getCause()) {
            StackTraceElement[] st = c.getStackTrace();
            boolean app = false;
            for (StackTraceElement e : st) if (e.getClassName().startsWith(pkg)) { app = true; break; }
            String top = st.length > 0 ? st[0].getClassName() : "";
            boolean shadow = false;
            for (StackTraceElement e : st) if (e.getClassName().startsWith("org.robolectric.shadows.Shadow") || e.getClassName().startsWith("org.robolectric.shadow.api")) { shadow = true; break; }
            if (c.getCause() == null || c.getCause() == c) {
                if (!app && (top.startsWith("android.") || top.startsWith("org.robolectric.") || top.startsWith("com.android.") || top.startsWith("java."))
                        && !(c instanceof IllegalStateException && String.valueOf(c.getMessage()).contains("class not found in app code"))) return true;
                if (shadow && (c instanceof ClassCastException || c instanceof ArrayIndexOutOfBoundsException || c instanceof UnsupportedOperationException)) return true;
                if (c instanceof ArrayIndexOutOfBoundsException && top.startsWith("android.os.Environment")) return true;
            }
        }
        return false;
    }

    private static String trace(Throwable t) {
        StringWriter sw = new StringWriter();
        t.printStackTrace(new PrintWriter(sw));
        String s = sw.toString();
        String[] lines = s.split("\n");
        StringBuilder sb = new StringBuilder();
        int kept = 0;
        for (String l : lines) {
            boolean noise = l.contains("org.robolectric.") || l.contains("org.junit.") || l.contains("java.base/jdk.internal.reflect") || l.contains("java.lang.reflect.Method.invoke") || l.contains("sun.reflect.");
            if (noise && !l.startsWith("Caused by") && kept > 6) continue;
            sb.append(l).append('\n');
            if (++kept > 80) { sb.append("  ... truncated\n"); break; }
        }
        return sb.toString();
    }

    // ---------------------------------------------------------------- live session (apkrun live, py/live.py)
    private boolean live = false;
    private String liveFailed;
    private JsonArray recorded = new JsonArray();
    private List<Elem> lastScreen;

    /** one thing a person sees or can touch on the screen, in screenshot coordinates */
    private static final class Elem {
        android.graphics.Rect r; String kind, label = "", id = "", state = ""; boolean tap;
        String key() { return label + state; }
        String line(int n) {
            return "@" + n + " " + kind + (label.isEmpty() ? "" : " \"" + clip(label, 100) + "\"") + (id.isEmpty() ? "" : " id:" + id)
                    + (tap ? " [tap]" : "") + state + " (" + r.centerX() + "," + r.centerY() + ")";
        }
    }

    /** the elements of the top window when it is modal (a dialog), else of every window from the top down */
    private List<Elem> elements() {
        List<Elem> out = new ArrayList<>();
        if (activity == null || activity.isDestroyed()) return out;
        layoutRoot();
        List<Object[]> ov = overlays();
        for (int i = ov.size() - 1; i >= 0; i--) {
            android.view.WindowManager.LayoutParams p = (android.view.WindowManager.LayoutParams) ov.get(i)[1];
            android.graphics.Rect r = placeOverlay((View) ov.get(i)[0], p, screenSize()[0], screenSize()[1]);
            elements((View) ov.get(i)[0], r.left, r.top, false, out);
            if (modal(p)) return out;
        }
        elements(root(), 0, 0, false, out);
        return out;
    }

    private static boolean modal(android.view.WindowManager.LayoutParams p) {
        return (p.flags & (android.view.WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL | android.view.WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                | android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)) == 0;
    }

    private void elements(View v, int dx, int dy, boolean named, List<Elem> out) {
        if (v.getVisibility() != View.VISIBLE) return;
        android.graphics.Rect r = new android.graphics.Rect();
        boolean seen = v.getGlobalVisibleRect(r) && !r.isEmpty();
        r.offset(dx, dy);
        if (v.getClass().getName().equals("androidx.compose.ui.platform.AndroidComposeView")) {
            try {
                Object owner = v.getClass().getMethod("getSemanticsOwner").invoke(v);
                int[] off = new int[2]; v.getLocationInWindow(off);
                composeElements(owner.getClass().getMethod("getRootSemanticsNode").invoke(owner), off[0] + dx, off[1] + dy, out, 0);
            } catch (Throwable t) { notes.add("live: could not read the Compose semantics tree: " + rootCause(t)); }
        } else if (seen) {
            boolean row = v.getParent() instanceof android.widget.AdapterView && !(v.getParent() instanceof android.widget.Spinner)
                    && ((android.widget.AdapterView<?>) v.getParent()).getOnItemClickListener() != null;
            boolean tap = v.isEnabled() && (v.isClickable() || v.isLongClickable() || row);
            String own = v instanceof TextView ? String.valueOf(((TextView) v).getText()) : "";
            if (own.trim().isEmpty() && v instanceof TextView && ((TextView) v).getHint() != null) own = "hint: " + ((TextView) v).getHint();
            if (own.trim().isEmpty() && v.getContentDescription() != null) own = v.getContentDescription().toString();
            boolean field = v instanceof android.widget.EditText, web = v instanceof android.webkit.WebView;
            if (tap || field || web || (!own.trim().isEmpty() && !named)) {
                Elem e = new Elem();
                e.r = r; e.tap = tap; e.kind = v.getClass().getSimpleName().isEmpty() ? "View" : v.getClass().getSimpleName();
                String l = own.trim().isEmpty() && v instanceof ViewGroup && !web ? shownText(v) : own;
                e.label = l.trim().replaceAll("\\s*\n\\s*", " / ");
                try { if (v.getId() != View.NO_ID) e.id = v.getResources().getResourceEntryName(v.getId()); } catch (Throwable ignore) { }
                if (v instanceof android.widget.Checkable) e.state += ((android.widget.Checkable) v).isChecked() ? " [checked]" : " [not checked]";
                if (!v.isEnabled()) e.state += " [disabled]";
                if (v.isFocused() && field) e.state += " [focus]";
                if (web) e.state += " [page not drawn here]";
                // a plain clickable box with no name that only holds other elements (a root layout) says nothing
                if (!(e.label.isEmpty() && e.id.isEmpty() && v instanceof ViewGroup && ((ViewGroup) v).getChildCount() > 0)) out.add(e);
                if (tap && !e.label.isEmpty()) named = true;
            }
        }
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) elements(((ViewGroup) v).getChildAt(i), dx, dy, named, out);
    }

    private String shownText(View v) {
        if (v.getVisibility() != View.VISIBLE) return "";
        if (v instanceof TextView) return ((TextView) v).getText() + "\n";
        StringBuilder b = new StringBuilder();
        if (v instanceof ViewGroup) for (int i = 0; i < ((ViewGroup) v).getChildCount(); i++) b.append(shownText(((ViewGroup) v).getChildAt(i)));
        return b.toString();
    }

    private void composeElements(Object node, int dx, int dy, List<Elem> out, int depth) throws Exception {
        if (depth > 80) return;
        Elem e = new Elem(); e.kind = "compose"; List<String> t = new ArrayList<>(); boolean field = false;
        for (Object o : (Iterable<?>) node.getClass().getMethod("getConfig").invoke(node)) {
            java.util.Map.Entry<?, ?> en = (java.util.Map.Entry<?, ?>) o;
            String k = String.valueOf(en.getKey().getClass().getMethod("getName").invoke(en.getKey())); Object val = en.getValue();
            if (k.equals("OnClick")) e.tap = true;
            else if (k.equals("SetText")) field = true;
            else if (k.equals("TestTag")) e.id = String.valueOf(val);
            else if (k.equals("Disabled")) e.state += " [disabled]";
            else if (k.equals("ToggleableState")) e.state += " [" + val + "]";
            else if (k.equals("Selected") && Boolean.TRUE.equals(val)) e.state += " [selected]";
            else if (k.equals("Focused") && Boolean.TRUE.equals(val)) e.state += " [focus]";
            else if (k.equals("Text") || k.equals("ContentDescription") || k.equals("EditableText")) {
                if (val instanceof Iterable) { for (Object x : (Iterable<?>) val) if (x != null) t.add(x.toString().trim()); }
                else if (val != null) t.add(val.toString().trim());
            }
        }
        t.removeIf(String::isEmpty);
        e.label = String.join(" / ", t).replace('\n', ' ');
        if (field) e.kind = "compose field"; else e.state = e.state.replace(" [focus]", "");
        if (e.tap || field || !e.label.isEmpty()) {
            Object b = node.getClass().getMethod("getBoundsInRoot").invoke(node);
            int[] q = new int[4]; String[] g = {"getLeft", "getTop", "getRight", "getBottom"};
            for (int i = 0; i < 4; i++) q[i] = Math.round((Float) b.getClass().getMethod(g[i]).invoke(b));
            e.r = new android.graphics.Rect(q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy);
            if (!e.r.isEmpty()) out.add(e);
        }
        for (Object c : (List<?>) node.getClass().getMethod("getChildren").invoke(node)) composeElements(c, dx, dy, out, depth + 1);
    }

    /** touch / long_press at "x","y", at the element "find" names, or (live) at "node" = @n of the last screen list; swipe
     *  from "x","y" to "x2","y2". A real touch sequence (MotionEvents) sent to the window under the finger. An exception of
     *  the app's handler, which the looper runs after the finger is up, fails the step: on a phone it ends the app. */
    private void pointer(String op, JsonObject st) throws Throwable {
        if (st.has("node") || st.has("find")) {
            List<Elem> now = elements(); Elem hit = null;
            if (st.has("node")) {
                int n = st.get("node").getAsInt();
                if (lastScreen == null || n < 1 || n > lastScreen.size()) throw new AssertionError("no element @" + n + ": list the screen first");
                Elem was = lastScreen.get(n - 1);
                for (Elem e : now) if (hit == null && e.key().equals(was.key()) && e.id.equals(was.id) && e.r.equals(was.r)) hit = e;
                if (hit == null) throw new AssertionError("the screen changed since it was listed: @" + n + " (" + was.label + ") is not there any more. List it again");
            } else {
                String f = str(st, "find");
                for (Elem e : now) if (hit == null && e.label.equals(f)) hit = e;
                for (Elem e : now) if (hit == null && e.label.contains(f)) hit = e;
                if (hit == null) throw new AssertionError("nothing on the screen is named \"" + f + "\"");
            }
            st.remove("node"); st.remove("find");   // recorded as the place that was touched
            st.addProperty("x", hit.r.centerX()); st.addProperty("y", hit.r.centerY());
        } else layoutRoot();
        if (st.has("dir")) {   // the finger crosses half of the screen's height, or most of its width
            String d = str(st, "dir"); int w = screenSize()[0], h = screenSize()[1];
            int[] q = d.equals("up") ? new int[]{w / 2, h * 3 / 4, w / 2, h / 4} : d.equals("down") ? new int[]{w / 2, h / 4, w / 2, h * 3 / 4}
                    : d.equals("left") ? new int[]{w * 6 / 7, h / 2, w / 7, h / 2} : new int[]{w / 7, h / 2, w * 6 / 7, h / 2};
            st.remove("dir"); st.addProperty("x", q[0]); st.addProperty("y", q[1]); st.addProperty("x2", q[2]); st.addProperty("y2", q[3]);
        }
        float x = st.get("x").getAsFloat(), y = st.get("y").getAsFloat();
        float x2 = st.has("x2") ? st.get("x2").getAsFloat() : x, y2 = st.has("y2") ? st.get("y2").getAsFloat() : y;
        if (x < 0 || y < 0 || x >= screenSize()[0] || y >= screenSize()[1])
            throw new AssertionError("(" + x + "," + y + ") is outside the screen (" + screenSize()[0] + " x " + screenSize()[1] + ")");
        View win = null; int ox = 0, oy = 0;
        List<Object[]> ov = overlays();
        for (int i = ov.size() - 1; i >= 0 && win == null; i--) {
            android.view.WindowManager.LayoutParams p = (android.view.WindowManager.LayoutParams) ov.get(i)[1];
            if ((p.flags & android.view.WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE) != 0) continue;
            android.graphics.Rect r = placeOverlay((View) ov.get(i)[0], p, screenSize()[0], screenSize()[1]);
            if (r.contains((int) x, (int) y) || modal(p)) { win = (View) ov.get(i)[0]; ox = r.left; oy = r.top; }
        }
        loopError = null;
        long hold = op.equals("long_press") ? android.view.ViewConfiguration.getLongPressTimeout() + 300 : 0;
        boolean move = op.equals("swipe");
        touch(win, x - ox, y - oy, x2 - ox, y2 - oy, hold, move ? 12 : 0, move ? (st.has("ms") ? st.get("ms").getAsLong() : 150) : 0);
        events.add(op + " at " + Math.round(x) + "," + Math.round(y) + (move ? " to " + Math.round(x2) + "," + Math.round(y2) : "") + (win != null ? " (on the window on top)" : ""));
        settleInput();
    }

    private void settleInput() throws Throwable {
        idle(); frames(20); collect(); settleBackground(); collect();
        if (loopError != null) { Throwable t = loopError; loopError = null; throw t; }
    }

    private View topWindow() {
        List<Object[]> ov = overlays();
        for (int i = ov.size() - 1; i >= 0; i--)
            if ((((android.view.WindowManager.LayoutParams) ov.get(i)[1]).flags & android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE) == 0) return (View) ov.get(i)[0];
        return root();
    }

    private SemHit composeFocus() {
        List<SemHit> all = new ArrayList<>(); composeNodes(topWindow(), all);
        for (SemHit h : all) if (Boolean.TRUE.equals(h.cfg.get("Focused")) && h.cfg.containsKey("SetText")) return h;
        return null;
    }

    /** types into the field that has the focus, as a keyboard commits text (InputConnection): after what is there, or in
     *  place of the selection. A Compose field gets its semantics SetText action with the old text and the new. */
    private void typeText(String text) throws Throwable {
        loopError = null;
        SemHit h = composeFocus();
        if (h != null) {
            Object old = h.cfg.get("EditableText");
            semAction(h.cfg.get("SetText"), annotated((old == null ? "" : old.toString()) + text));
            events.add("typed into a compose field");
        } else {
            View f = topWindow().findFocus();
            android.view.inputmethod.InputConnection ic = f == null ? null : f.onCreateInputConnection(new android.view.inputmethod.EditorInfo());
            if (ic == null) throw new AssertionError("no text field has the focus: tap a field first");
            ic.commitText(text, 1);
            events.add("typed into " + describe(f));
        }
        settleInput();
    }

    /** the keyboard's action key (Done, Search, Next ...); a new line in a multi-line field */
    private void enter() throws Throwable {
        loopError = null;
        SemHit h = composeFocus();
        if (h != null) {
            Object a = h.cfg.containsKey("OnImeAction") ? h.cfg.get("OnImeAction") : h.cfg.get("PerformImeAction");
            if (a == null) throw new AssertionError("this Compose field has no keyboard action");
            semAction(a); events.add("keyboard action of a compose field");
        } else {
            View f = topWindow().findFocus();
            if (!(f instanceof TextView)) throw new AssertionError("no text field has the focus: tap a field first");
            TextView t = (TextView) f;
            if ((t.getInputType() & android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0) { typeText("\n"); return; }
            int act = t.getImeOptions() & android.view.inputmethod.EditorInfo.IME_MASK_ACTION;
            t.onEditorAction(act == 0 ? android.view.inputmethod.EditorInfo.IME_ACTION_DONE : act);
            events.add("keyboard action on " + describe(f));
        }
        settleInput();
    }

    /** BACK as the system sends it: to the dialog or popup on top when there is one, else to the activity */
    private void backPress() throws Throwable {
        loopError = null;
        View top = topWindow();
        if (top == root()) { activity().onBackPressed(); events.add("BACK"); }
        else {
            android.app.Dialog d = org.robolectric.shadows.ShadowDialog.getLatestDialog();
            if (d != null && d.isShowing() && d.getWindow() != null && d.getWindow().peekDecorView() == top) d.onBackPressed();
            else for (int a : new int[]{android.view.KeyEvent.ACTION_DOWN, android.view.KeyEvent.ACTION_UP})
                top.dispatchKeyEvent(new android.view.KeyEvent(a, android.view.KeyEvent.KEYCODE_BACK));
            events.add("BACK, to the window on top");
        }
        settleInput();
    }

    private static void put(File f, String text) throws IOException {   // whole or not at all: the other side polls for it
        File t = new File(f.getPath() + ".tmp");
        Files.write(t.toPath(), text.getBytes(StandardCharsets.UTF_8));
        Files.move(t.toPath(), f.toPath(), java.nio.file.StandardCopyOption.ATOMIC_MOVE);
    }

    /** true when the command itself was wrong (nothing of that name, a failed assert, a bad value), not the app: the
     *  exception was made by this class, or by the JDK / gson when called from it */
    private static boolean commandError(Throwable t) {
        for (StackTraceElement f : t.getStackTrace()) {
            String c = f.getClassName();
            if (c.equals("apkrun.Harness")) return true;
            if (!c.startsWith("java.") && !c.startsWith("jdk.") && !c.startsWith("sun.") && !c.startsWith("com.google.gson.")) return false;
        }
        return false;
    }

    private boolean appClosed() { return activity == null || activity.isDestroyed() || activity.isFinishing(); }

    /** Keeps the app open and runs one command at a time: DIR/cmd-N.json (a scenario step, or op screen / log / quit) is
     *  answered in DIR/reply-N.json. The app's clock stands still between commands (its background threads do run). Ends on
     *  quit, after "idle_minutes" without a command, or when the app crashes, as its process would. What was done is kept
     *  in DIR/recorded.json as the steps of a scenario. */
    private void live(JsonObject st) throws Throwable {
        File dir = new File(str(st, "dir")), ready = new File(dir, "ready");
        if (ready.exists()) throw new AssertionError("the JVM of the live session ended in the middle of it (see jvm-output.txt)");
        long limit = (st.has("idle_minutes") ? st.get("idle_minutes").getAsLong() : 30) * 60_000L;
        live = true;
        collect(); followScreens();
        put(ready, activity == null ? "" : activity.getClass().getName());
        long last = System.currentTimeMillis();
        for (int n = 1; ; n++) {
            File f = new File(dir, "cmd-" + n + ".json");
            while (!f.exists()) {
                if (System.currentTimeMillis() - last > limit) { notes.add("live: closed after " + limit / 60_000 + " minutes without a command"); return; }
                Thread.sleep(15);
            }
            long t0 = System.currentTimeMillis();
            JsonObject cmd = JsonParser.parseString(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8)).getAsJsonObject();
            String op = str(cmd, "op", "");
            JsonObject rep = new JsonObject();
            if (op.equals("quit")) { rep.addProperty("ok", true); put(new File(dir, "reply-" + n + ".json"), GSON.toJson(rep)); return; }
            int e0 = events.size(), shots = screenshots.size(), toastsBefore = ShadowToast.shownToastCount(), notes0 = notes.size();
            List<String> before = keys();
            Throwable crash = null; boolean ok = true;
            loopError = null;
            try {
                if (op.equals("screen")) { lastScreen = elements(); JsonArray a = new JsonArray(); int i = 1; for (Elem e : lastScreen) a.add(e.line(i++)); rep.add("screen", a); }
                else if (op.equals("log")) rep.add("log", GSON.toJsonTree(logLines(str(cmd, "contains", ""), 40)));
                else {
                    if (appClosed() && !op.startsWith("launch")) throw new AssertionError("the app is closed: open it again first (open)");
                    String asked = cmd.toString();
                    if (op.equals("click") || op.equals("set_text")) reachable(cmd);
                    try { step(cmd); } catch (Throwable t) { liveFailed = asked; throw t; }
                    collect();
                    if (FOLLOW_OPS.contains(op) || op.startsWith("launch")) followScreens();
                    followed = startedIntents.size();
                    recorded.add(cmd);
                    put(new File(dir, "recorded.json"), GSON.toJson(recorded));
                }
            } catch (Throwable t) {
                ok = false;
                if (commandError(t)) { rep.addProperty("error", clip(String.valueOf(t.getMessage()), 3000)); liveFailed = null; }
                else if (String.valueOf(t.getMessage()).startsWith("apkrun: System.exit(")) {   // the app ended itself: not a crash
                    notes.add("live: the app called System.exit, which ends its process on a phone; the session ended there");
                    liveFailed = null; ok = true; recorded.add(cmd); rep.addProperty("exit", trace(t));
                    put(new File(dir, "recorded.json"), GSON.toJson(recorded));
                } else { crash = t; rep.addProperty("crash", trace(t)); }
            }
            rep.addProperty("ok", ok);
            if (crash == null) {
                if (loopError != null) rep.addProperty("loop_error", clip(trace(loopError), 2000));
                loopError = null;
                List<String> after = keys(), added = new ArrayList<>(after), gone = new ArrayList<>(before);
                for (String k : before) added.remove(k);
                for (String k : after) gone.remove(k);
                rep.add("appeared", GSON.toJsonTree(added)); rep.add("gone", GSON.toJsonTree(gone));
                if (!rep.has("exit")) rep.addProperty("activity", appClosed() ? null : activity.getClass().getName());
            }
            if (ShadowToast.shownToastCount() > toastsBefore) rep.addProperty("toast", String.valueOf(ShadowToast.getTextOfLatestToast()));
            rep.add("events", GSON.toJsonTree(events.subList(e0, events.size())));
            rep.add("notes", GSON.toJsonTree(notes.subList(notes0, notes.size())));
            if (screenshots.size() > shots) rep.addProperty("shot", new File(new File(System.getProperty("apkrun.outdir"), "screens"), screenshots.get(screenshots.size() - 1)).getPath());
            last = System.currentTimeMillis();
            rep.addProperty("ms", last - t0);
            put(new File(dir, "reply-" + n + ".json"), GSON.toJson(rep));
            if (crash != null) throw crash;
            if (rep.has("exit")) return;
        }
    }

    /** a scenario's click finds views behind an open dialog too; a finger does not reach them */
    private void reachable(JsonObject cmd) {
        View v = findOrNull(cmd), top = topWindow();
        if (v != null && top != root() && v.getRootView() != top) for (Object[] o : overlays())
            if (o[0] == top && modal((android.view.WindowManager.LayoutParams) o[1]))
                throw new AssertionError(describe(v) + " is behind the open dialog: answer or close the dialog first (back)");
    }

    private List<String> keys() {
        List<String> k = new ArrayList<>();
        try { for (Elem e : elements()) if (!e.key().trim().isEmpty()) k.add(e.key()); } catch (Throwable ignore) { }
        return k;
    }

    private List<String> logLines(String contains, int max) {
        List<String> l = new ArrayList<>();
        for (ShadowLog.LogItem i : ShadowLog.getLogs()) {
            String s = level(i.type) + "/" + i.tag + ": " + i.msg + (i.throwable != null ? "  [" + i.throwable + "]" : "");
            if (!"LifecycleMonitor".equals(i.tag) && s.contains(contains)) l.add(clip(s, 400));
        }
        return l.subList(Math.max(0, l.size() - max), l.size());
    }
}
