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
@Config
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
    private final List<Intent> startedIntents = new ArrayList<>();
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
        Activity a = activity();
        long down = android.os.SystemClock.uptimeMillis();
        android.view.MotionEvent ev = android.view.MotionEvent.obtain(down, down, android.view.MotionEvent.ACTION_DOWN, x1, y1, 0);
        ev.setSource(android.view.InputDevice.SOURCE_TOUCHSCREEN); a.dispatchTouchEvent(ev); ev.recycle();
        for (long h = 0; h < holdMs; h += 16) frames(1);
        for (int i = 1; i <= steps; i++) {
            try { Shadows.shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(Math.max(1, moveMs / steps))); } catch (Throwable ignore) { }
            float f = (float) i / steps;
            long now = android.os.SystemClock.uptimeMillis();
            ev = android.view.MotionEvent.obtain(down, now, android.view.MotionEvent.ACTION_MOVE, x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, 0);
            ev.setSource(android.view.InputDevice.SOURCE_TOUCHSCREEN); a.dispatchTouchEvent(ev); ev.recycle();
        }
        long up = android.os.SystemClock.uptimeMillis();
        ev = android.view.MotionEvent.obtain(down, up, android.view.MotionEvent.ACTION_UP, x2, y2, 0);
        ev.setSource(android.view.InputDevice.SOURCE_TOUCHSCREEN); a.dispatchTouchEvent(ev); ev.recycle();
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
        for (View v : vs) out.add(new Target(v, describe(v)));
        composeWalk(root(), out, null);
        return out;
    }

    /** measure + lay out the window at phone size (as screenshot() does): Robolectric's pass left Compose's inner
     *  nodes at 0x0 bounds (Windroid: the \"start\" button had OnClick but empty bounds) */
    private void layoutRoot() {
        View v = root();
        v.measure(View.MeasureSpec.makeMeasureSpec(720, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(1280, View.MeasureSpec.EXACTLY));
        v.layout(0, 0, 720, 1280);
        frames(5);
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
        if (!t.virtual()) { t.view.performClick(); return; }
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
        launch(st, false);
        frames(20);
        java.util.Deque<ActivityController<? extends Activity>> stack = new java.util.ArrayDeque<>();
        java.util.Set<String> done = new java.util.HashSet<>(), tappedLabels = new java.util.HashSet<>(), screens = new java.util.LinkedHashSet<>();
        List<String> results = new ArrayList<>();
        Throwable firstFail = null; String failedOn = null;
        int taps = 0, backs = 0, relaunches = 0, compose = 0, opened = 0, gestures = 0;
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
                launch(st, false); frames(20); continue;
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
            if (!tg.kind.equals("tap")) gestures++;
            int acts = startedIntents.size(), toastsBefore = toasts.size();
            List<String> before = screenTexts();
            StringBuilder r = new StringBuilder("#" + taps + " " + tg.full() + " -> ");
            taps++;
            try {
                click(tg);
                idle(); frames(20); collect();
                if (toasts.size() > toastsBefore) r.append("toast \"").append(toasts.get(toasts.size() - 1)).append("\" ");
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
                if (r.toString().endsWith("-> ")) r.append("no visible effect");
                results.add(r.toString().trim());
                if (shots && activity != null && !activity.isFinishing()) {
                    JsonObject sc = new JsonObject(); sc.addProperty("name", "explore-" + short_(st) + "-" + (taps - 1));
                    try { screenshot(sc); } catch (Throwable ignore) { }
                }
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
                    + (taps >= max ? "; stopped at the limit of " + max + " actions (\"max\")" : "; every element found was tried"));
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
        while ((i = sa.getNextStartedActivity()) != null) { startedActivities.add(String.valueOf(i)); startedIntents.add(i); }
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
