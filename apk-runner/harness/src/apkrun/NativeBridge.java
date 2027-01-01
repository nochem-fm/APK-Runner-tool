package apkrun;

import java.io.File;
import java.lang.invoke.MethodType;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/**
 * apkrun --native only: the app's System.loadLibrary / System.load / Runtime.load* calls land here (NativeCalls rewrites
 * them in a copy of app.jar). The .so is opened by an Android (bionic) loader instead of the JVM's, then its JNI_OnLoad
 * runs and its exported Java_* functions are registered.
 *
 * A library that cannot be loaded throws what the JVM throws without --native ("no X in java.library.path"), so the
 * scenario stays SKIP. Every load is one line in the file -Dapkrun.native.log for the report.
 */
public class NativeBridge {
    private static final String DIR = System.getProperty("apkrun.native.libs", "");
    /** library file name -> "" (loaded) or why it was not */
    private static final Map<String, String> DONE = new HashMap<>();
    private static boolean ready;

    private static native long open(String path, String dir);
    private static native String error();
    private static native int onLoad(long handle);
    private static native boolean bind(long handle, Class<?> owner, String name, String desc, String symbol);

    public static void loadLibrary(String name) { load0("lib" + name + ".so", name); }

    /** an absolute path: the app's own folder on a phone; only the file name counts here */
    public static void load(String path) {
        String f = new File(path).getName();
        load0(f, f.replaceAll("^lib|\\.so$", ""));
    }

    public static void loadLibrary(Runtime r, String name) { loadLibrary(name); }

    public static void load(Runtime r, String path) { load(path); }

    private static synchronized void load0(String file, String name) {
        String why = DONE.get(file);
        if (why == null) {
            DONE.put(file, "");   // JNI_OnLoad may ask for the same library again
            try { open(file); why = ""; }
            catch (Throwable t) { why = String.valueOf(t.getMessage() != null ? t.getMessage() : t).replaceAll("\\s+", " "); }
            DONE.put(file, why);
            record((why.isEmpty() ? "loaded " : "failed ") + file + (why.isEmpty() ? "" : ": " + why));
        }
        if (!why.isEmpty()) throw new UnsatisfiedLinkError("no " + name + " in java.library.path (apkrun --native: " + why + ")");
    }

    private static void open(String file) {
        File so = new File(DIR, file);
        if (!so.isFile()) throw new UnsatisfiedLinkError("the APK has no x86_64 " + file);
        if (!ready) { System.load(System.getProperty("apkrun.native.bridge")); ready = true; }
        // written before the load: after a JVM crash the report can say which library was being opened
        record("opening " + file);
        long h = open(so.getPath(), DIR);
        if (h == 0) throw new UnsatisfiedLinkError(error());
        for (Class<?> c : nativeClasses()) bindAll(h, c);
        int v = onLoad(h);
        if (v < 0) throw new UnsatisfiedLinkError("JNI_OnLoad returned " + v);
    }

    /** the app's classes that declare native methods, found by NativeCalls; not initialized here */
    private static List<Class<?>> nativeClasses() {
        List<Class<?>> out = new ArrayList<>();
        try {
            for (String n : Files.readAllLines(Paths.get(System.getProperty("apkrun.native.classes"))))
                try { out.add(Class.forName(n, false, NativeBridge.class.getClassLoader())); } catch (Throwable ignored) { }
        } catch (java.io.IOException ignored) { }
        return out;
    }

    private static void bindAll(long h, Class<?> c) {
        Method[] ms;
        try { ms = c.getDeclaredMethods(); } catch (Throwable t) { return; }   // names a type the app does not have
        for (Method m : ms) {
            if (!Modifier.isNative(m.getModifiers())) continue;
            String d = MethodType.methodType(m.getReturnType(), m.getParameterTypes()).toMethodDescriptorString();
            String s = "Java_" + mangle(c.getName()) + "_" + mangle(m.getName());
            if (!bind(h, c, m.getName(), d, s)) bind(h, c, m.getName(), d, s + "__" + mangle(d.substring(1, d.indexOf(')'))));
        }
    }

    /** JNI name mangling (JNI specification, "Resolving Native Method Names") */
    static String mangle(String s) {
        StringBuilder b = new StringBuilder();
        for (char c : s.toCharArray()) {
            if (c == '.' || c == '/') b.append('_');
            else if (c == '_') b.append("_1");
            else if (c == ';') b.append("_2");
            else if (c == '[') b.append("_3");
            else if (c < 128 && Character.isLetterOrDigit(c)) b.append(c);
            else b.append(String.format("_0%04x", (int) c));
        }
        return b.toString();
    }

    private static void record(String line) {
        try {
            Files.write(Paths.get(System.getProperty("apkrun.native.log")), (line + "\n").getBytes(StandardCharsets.UTF_8),
                    StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        } catch (Exception ignored) { }
    }
}
