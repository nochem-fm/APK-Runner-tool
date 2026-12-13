package apkrun;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.file.Files;

/**
 * `uiautomator dump` and `input ...` without starting a new Java VM for each of them.
 *
 * Both are Java programs: every `adb shell uiautomator dump` or `adb shell input tap` starts app_process (a fresh ART VM)
 * first. Under software CPU emulation (no KVM) that start took about 4 s (measured 2026-12-13, Android 11, TCG): a
 * dump cost ~6 s and a tap ~5 s. This process starts once and then runs Android's own classes for each request, so
 * what they do and print is exactly what the commands do:
 *   dump PATH        com.android.commands.uiautomator.DumpCommand (uiautomator.jar): connect UiAutomation, wait for an
 *                    idle screen, write the XML to PATH, disconnect. Answer: "SRV OK <base64 of the XML>". PATH is
 *                    deleted first, so a dump that fails (screen never idle) never answers with the previous screen.
 *   input ARGS...    com.android.commands.input.Input (input.jar), e.g. `input tap 10 20`. Answer: "SRV OK".
 *   quit
 * Any failure: "SRV FAIL <why>" (the caller then runs the plain adb command).
 *
 *   CLASSPATH=/system/framework/uiautomator.jar:/system/framework/input.jar:/data/local/tmp/wdguard.jar \
 *     app_process /system/bin apkrun.ShellServer
 * Built into wdguard.jar by build_wdguard.sh, together with WatchdogGuard and SetClip.
 */
public class ShellServer {
    static Object make(String cls) throws Exception {
        Constructor<?> k = Class.forName(cls).getDeclaredConstructor();
        k.setAccessible(true);
        return k.newInstance();
    }

    /** the instance method run(String[]) (BaseCommand), or the static main(String[]) */
    static void runCommand(String cls, String[] args) throws Throwable {
        Class<?> c = Class.forName(cls);
        try {
            Method run = c.getMethod("run", String[].class);
            if (!Modifier.isStatic(run.getModifiers())) { run.invoke(make(cls), (Object) args); return; }
        } catch (NoSuchMethodException e) { /* fall through */ }
        c.getMethod("main", String[].class).invoke(null, (Object) args);
    }

    public static void main(String[] a) throws Exception {
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
        System.out.println("SRV READY");
        System.out.flush();
        String line;
        while ((line = in.readLine()) != null) {
            line = line.trim();
            if (line.isEmpty()) continue;
            if (line.equals("quit")) break;
            String[] w = line.split(" +");
            String answer;
            try {
                if (w[0].equals("dump") && w.length == 2) {
                    File f = new File(w[1]);
                    f.delete();
                    runCommand("com.android.commands.uiautomator.DumpCommand", new String[] {w[1]});
                    if (f.exists() && f.length() > 0) {
                        answer = "SRV OK " + android.util.Base64.encodeToString(Files.readAllBytes(f.toPath()), android.util.Base64.NO_WRAP);
                    } else {
                        answer = "SRV FAIL no dump written (screen not idle?)";
                    }
                } else if (w[0].equals("input") && w.length > 1) {
                    String[] args = new String[w.length - 1];
                    System.arraycopy(w, 1, args, 0, args.length);
                    runCommand("com.android.commands.input.Input", args);
                    answer = "SRV OK";
                } else {
                    answer = "SRV FAIL unknown request";
                }
            } catch (Throwable t) {
                Throwable r = t.getCause() != null ? t.getCause() : t;
                answer = "SRV FAIL " + String.valueOf(r).replace('\n', ' ');
            }
            System.out.println(answer);
            System.out.flush();
        }
    }
}
