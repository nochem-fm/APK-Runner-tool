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
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Generic scenario runner. One Robolectric sandbox (fresh Application) per scenario.
 * Inputs (system properties):
 *   apkrun.scenarios  path to scenarios JSON: {"package":"..","scenarios":[{"name":..,"steps":[{"op":..}]}]}
 *   apkrun.outdir     directory where one result-N.json per scenario is written
 * Never throws out of a scenario: every outcome is written to the result file.
 */
@RunWith(ParameterizedRobolectricTestRunner.class)
@Config(shadows = {StartupProviders.class})
public class Harness {
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().disableHtmlEscaping().create();

    @ParameterizedRobolectricTestRunner.Parameters(name = "{0}")
    public static Collection<Object[]> data() throws Exception {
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
    private long shellStart = 0;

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
    private Activity activity;
    private final List<ServiceController<? extends Service>> services = new ArrayList<>();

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

    @Test
    public void run() throws Throwable {
        long t0 = System.currentTimeMillis();
        String shellLogPath = System.getProperty("apkrun.shelllog");
        // the shell log is NOT truncated per scenario: apps often run `su` on a background thread that finishes after
        // the scenario's last step; truncating made those calls vanish from the report. Each scenario reads from its own offset.
        if (shellLogPath != null) shellStart = new File(shellLogPath).length();
        String status = "PASS";
        String category = null;
        String stack = null;
        String failedStep = null;
        int stepNo = 0;
        try {
            Application app = RuntimeEnvironment.getApplication();
            events.add("Application ready: " + app.getClass().getName());
            for (String r : StartupProviders.REPORT) events.add("NOTE: " + r);
            phoneFeatures(app);
            deviceAbis();
            JsonArray steps = scenario.has("steps") ? scenario.getAsJsonArray("steps") : new JsonArray();
            for (JsonElement se : steps) {
                JsonObject st = se.getAsJsonObject();
                stepNo++;
                failedStep = stepNo + ": " + st;
                step(st);
                collect();
            }
            failedStep = null;
        } catch (Throwable t) {
            Throwable root = rootCause(t);
            category = classify(t);
            if ("exception".equals(category) && simulatorLimit(t)) category = "simulator-limit";
            status = "native".equals(category) ? "SKIP" : "simulator-limit".equals(category) ? "WARN" : "FAIL";
            stack = trace(t);
            events.add("ERROR " + t.getClass().getName() + ": " + t.getMessage());
            if (root != t) events.add("ROOT CAUSE " + root.getClass().getName() + ": " + root.getMessage());
        }
        try { collect(); } catch (Throwable ignore) { }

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
                if (sh.isEmpty()) { Thread.sleep(1500); idle(); sh = shellSince(); }   // give background `su` threads a moment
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
    }

    // ---------------------------------------------------------------- steps
    private void step(JsonObject st) throws Throwable {
        String op = str(st, "op");
        Application app = RuntimeEnvironment.getApplication();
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
                View v = find(st);
                if (!v.performClick()) events.add("click: view has no click handler: " + describe(v));
                idle();
                events.add("clicked " + describe(v));
                break;
            }
            case "set_text": {
                View v = find(st);
                if (!(v instanceof TextView)) throw new AssertionError("set_text: not a TextView: " + describe(v));
                ((TextView) v).setText(str(st, "value"));
                events.add("set text on " + describe(v));
                break;
            }
            case "assert_text": assertText(st); break;
            case "assert_exists": find(st); break;
            case "assert_activity_started": {
                String want = component(str(st, "activity"));
                collect();
                boolean ok = false;
                String shortForm = want.startsWith(pkg + ".") ? "/." + want.substring(pkg.length() + 1) : want;
                for (String s : startedActivities) if (s.contains(want) || s.contains(shortForm)) ok = true;
                if (!ok) throw new AssertionError("activity not started: " + want + "; started=" + startedActivities);
                break;
            }
            case "assert_toast": {
                collect();
                String c = str(st, "contains");
                boolean ok = false;
                for (String s : toasts) if (s.contains(c)) ok = true;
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
            case "stop_services": for (ServiceController<? extends Service> s : services) s.destroy(); services.clear(); break;
            case "broadcast": broadcast(st); break;
            case "deliver_receiver": deliverReceiver(st); break;
            case "grant": Shadows.shadowOf(app).grantPermissions(str(st, "permission")); break;
            case "provider": provider(st); break;
            case "call": call(st); break;
            case "dump": extra.put("view_tree_" + extra.size(), dumpTree()); break;
            case "sim_telephony": simTelephony(st); break;
            case "sim_network": simNetwork(st); break;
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

    private void startService(JsonObject st) {
        Class<? extends Service> cls = load(component(str(st, "service")));
        Intent in = new Intent(RuntimeEnvironment.getApplication(), cls);
        if (st.has("action")) in.setAction(str(st, "action"));
        applyExtras(in, st);
        ServiceController<? extends Service> sc = Robolectric.buildService(cls, in);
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
        }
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
        BroadcastReceiver r = cls.getDeclaredConstructor().newInstance();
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
        if (st.has("operator")) sh.setNetworkOperatorName(str(st, "operator"));
        if (st.has("number")) sh.setLine1Number(str(st, "number"));
        if (st.has("country")) sh.setNetworkCountryIso(str(st, "country"));
        if (st.has("sim_state")) sh.setSimState(st.get("sim_state").getAsInt());
        if (st.has("call_state")) {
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
        events.add("network simulated: connected=" + connected + " wifi=" + wifi + " (no real traffic)");
    }

    /** Real rendering via Robolectric native graphics (needs --screens). Draws the activity decor view into a PNG. */
    /** let frame callbacks run: Jetpack Compose composes and draws on Choreographer frames, which are scheduled
     *  ~16 ms ahead; idle() alone runs only what is due now, so Compose screens were rendered blank (K-tune). */
    private void frames(int n) {
        for (int i = 0; i < n; i++) {
            try { Shadows.shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(16)); } catch (Throwable ignore) { }
        }
    }

    private void screenshot(JsonObject st) throws Throwable {
        if (!"true".equals(System.getProperty("apkrun.screens"))) { events.add("screenshot skipped (run with --screens)"); return; }
        frames(st.has("frames") ? st.get("frames").getAsInt() : 40);
        View v = activity().getWindow().getDecorView();
        int w = st.has("width") ? st.get("width").getAsInt() : 720, h = st.has("height") ? st.get("height").getAsInt() : 1280;
        v.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, w, h);
        android.graphics.Bitmap bmp = android.graphics.Bitmap.createBitmap(w, h, android.graphics.Bitmap.Config.ARGB_8888);
        android.graphics.Canvas c = new android.graphics.Canvas(bmp);
        c.drawColor(android.graphics.Color.WHITE);
        v.draw(c);
        File dir = new File(System.getProperty("apkrun.outdir"), "screens");
        dir.mkdirs();
        String nm = str(st, "name", "shot" + screenshots.size()).replaceAll("[^A-Za-z0-9_.-]", "_");
        File f = new File(dir, index + "-" + nm + ".png");
        try (java.io.FileOutputStream o = new java.io.FileOutputStream(f)) { bmp.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, o); }
        screenshots.add(f.getName());
        events.add("screenshot saved " + f.getName());
    }

    /** clickable, visible, enabled views in traversal order */
    private void clickables(View v, List<View> out) {
        if (v.getVisibility() != View.VISIBLE) return;
        if (v.isClickable() && v.isEnabled() && v.hasOnClickListeners()) out.add(v);
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) clickables(g.getChildAt(i), out);
        }
    }

    /**
     * Taps every clickable view of an activity once, each on a FRESH launch of the activity, and records what happened
     * (started activity, toast, dialog, nothing, crash). A crash in a click handler fails the scenario (it is app code).
     * Compose UIs have no clickable Views (one AndroidComposeView): reported, not failed.
     */
    private void explore(JsonObject st) throws Throwable {
        int max = st.has("max") ? st.get("max").getAsInt() : 12;
        boolean shots = "true".equals(System.getProperty("apkrun.screens"));
        launch(st, false);
        List<View> first = new ArrayList<>();
        clickables(root(), first);
        int n = Math.min(first.size(), max);
        List<String> labels = new ArrayList<>();
        for (View v : first) labels.add(describe(v));
        if (first.isEmpty()) {
            String cls = allClasses(root());
            notes.add("explore: no clickable Views found" + (cls.contains("ComposeView") ? " (Jetpack Compose UI: its buttons are not Views; use a scenario with `call`)" : ""));
            return;
        }
        if (first.size() > max) notes.add("explore: " + first.size() + " clickable views, only the first " + max + " tapped (\"max\" raises it)");
        List<String> results = new ArrayList<>();
        Throwable firstFail = null; String failedOn = null;
        for (int i = 0; i < n; i++) {
            if (i > 0) { try { ctl.pause().stop().destroy(); } catch (Throwable ignore) { } launch(st, false); }
            List<View> now = new ArrayList<>();
            clickables(root(), now);
            if (i >= now.size()) { results.add("#" + i + " " + labels.get(i) + " -> not present after relaunch"); continue; }
            View v = now.get(i);
            String label = describe(v);
            int acts = startedActivities.size(), toastsBefore = toasts.size();
            try {
                v.performClick();
                idle();
                collect();
                StringBuilder r = new StringBuilder("#" + i + " " + label + " -> ");
                if (startedActivities.size() > acts) r.append("started ").append(startedActivities.get(startedActivities.size() - 1)).append(' ');
                if (toasts.size() > toastsBefore) r.append("toast \"").append(toasts.get(toasts.size() - 1)).append("\" ");
                android.app.Dialog d = org.robolectric.shadows.ShadowDialog.getLatestDialog();
                if (d != null && d.isShowing()) { r.append("dialog shown "); try { d.dismiss(); } catch (Throwable ignore) { } }
                if (activity.isFinishing()) r.append("activity finished ");
                if (r.toString().endsWith("-> ")) r.append("no visible effect");
                results.add(r.toString().trim());
                if (shots && activity != null && !activity.isFinishing()) {
                    JsonObject sc = new JsonObject(); sc.addProperty("name", "explore-" + short_(st) + "-" + i);
                    try { screenshot(sc); } catch (Throwable ignore) { }
                }
            } catch (Throwable t) {
                results.add("#" + i + " " + label + " -> CRASH " + rootCause(t));
                if (firstFail == null) { firstFail = t; failedOn = label; }
            }
        }
        extra.put("explore_" + short_(st), results);
        for (String r : results) events.add("explore " + r);
        if (firstFail != null) throw new AssertionError("explore: tapping " + failedOn + " crashed the app", firstFail);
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
        // Shizuku "android:exported must be true" (K-tune 2026-12-10).
        android.content.pm.ProviderInfo info = null;
        try {
            info = RuntimeEnvironment.getApplication().getPackageManager().getProviderInfo(
                new android.content.ComponentName(RuntimeEnvironment.getApplication().getPackageName(), cls.getName()), 0);
        } catch (Throwable ignore) { }
        ContentProvider p;
        if (info != null) {
            if (info.authority == null) info.authority = str(st, "authority");
            p = Robolectric.buildContentProvider(cls).create(info).get();
        } else {
            p = Robolectric.buildContentProvider(cls).create(str(st, "authority")).get();
            events.add("provider info not found in the package manager; created with a default ProviderInfo");
        }
        events.add("provider created " + cls.getName());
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
            View v = find(st);
            actual = v instanceof TextView ? String.valueOf(((TextView) v).getText()) : String.valueOf(v.getContentDescription());
        } else {
            actual = allText(root());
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
        if (st.has("id")) {
            int id = idOf(str(st, "id"));
            found = root.findViewById(id);
        } else {
            found = search(root, st);
        }
        if (found == null) throw new AssertionError("view not found: " + st + "\n" + dumpTree());
        return found;
    }

    private View search(View v, JsonObject st) {
        boolean ok = true;
        if (st.has("text")) ok = v instanceof TextView && String.valueOf(((TextView) v).getText()).contains(str(st, "text"));
        else if (st.has("desc")) ok = v.getContentDescription() != null && v.getContentDescription().toString().contains(str(st, "desc"));
        if (ok && (st.has("text") || st.has("desc"))) return v;
        if (v instanceof ViewGroup) {
            ViewGroup g = (ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) {
                View r = search(g.getChildAt(i), st);
                if (r != null) return r;
            }
        }
        return null;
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

    private void collect() {
        Application app = RuntimeEnvironment.getApplication();
        org.robolectric.shadows.ShadowApplication sa = Shadows.shadowOf(app);
        Intent i;
        while ((i = sa.getNextStartedActivity()) != null) startedActivities.add(String.valueOf(i));
        while ((i = sa.getNextStartedService()) != null) startedServices.add(String.valueOf(i));
        for (Intent b : sa.getBroadcastIntents()) {
            String s = String.valueOf(b);
            if (!broadcasts.contains(s)) broadcasts.add(s);
        }
        int n = ShadowToast.shownToastCount();
        if (n > 0) {
            String t = ShadowToast.getTextOfLatestToast();
            if (t != null && !toasts.contains(t)) toasts.add(t);
        }
    }

    private void idle() {
        try { Shadows.shadowOf(Looper.getMainLooper()).idle(); } catch (Throwable ignore) { }
    }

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
}
