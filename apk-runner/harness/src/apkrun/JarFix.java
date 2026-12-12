package apkrun;

import java.io.*;
import java.util.*;
import java.util.zip.*;
import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;

/**
 * Post-processes the dex2jar output before it runs.
 *
 *   java apkrun.JarFix out.jar dex2jar.jar enjarify.jar|- runtime1.jar runtime2.jar ...
 *
 * 1. dex2jar bug: R8 emits `new-instance Sub; invoke-direct Super.<init>` (legal on ART, e.g. enum classes
 *    calling Enum.<init> directly). dex2jar writes `new Super`, so the JVM throws InstantiationError: java.lang.Enum
 *    (or silently builds an object of the wrong class). For every METHOD whose NEW types differ from enjarify's
 *    translation of the same method, the enjarify method body is used. Only the body: enjarify drops annotations,
 *    and libraries read them by reflection (androidx.navigation: "No @Navigator.Name annotation found").
 * 2. Classes dex2jar could not translate at all are taken from enjarify.
 * 3. Classes that the runtime already provides (android-all framework, conscrypt, ...) are dropped from the app,
 *    as on a device where the boot class path wins. Without this, an app bundling org.conscrypt kills the JVM
 *    ("RegisterNatives failed for org/conscrypt/NativeCrypto").
 * 4. invoke-static / invoke-direct on an INTERFACE method: dex has no such flag, the JVM wants an
 *    InterfaceMethodref ("IncompatibleClassChangeError: Method ... must be InterfaceMethodref constant", seen with
 *    Jetpack Compose). The `itf` flag of every INVOKESTATIC/INVOKESPECIAL is set from the real owner type.
 * Prints one JSON line with the counts and a few example class names.
 */
public class JarFix {
    static Map<String, byte[]> read(String jar) throws IOException {
        Map<String, byte[]> m = new LinkedHashMap<>();
        try (ZipInputStream z = new ZipInputStream(new BufferedInputStream(new FileInputStream(jar)))) {
            ZipEntry e;
            while ((e = z.getNextEntry()) != null) if (!e.isDirectory()) m.put(e.getName(), z.readAllBytes());
        }
        return m;
    }

    static Set<String> names(String jar) {
        Set<String> s = new HashSet<>();
        try (ZipFile z = new ZipFile(jar)) {
            for (Enumeration<? extends ZipEntry> en = z.entries(); en.hasMoreElements();) {
                String n = en.nextElement().getName();
                if (n.endsWith(".class")) s.add(n);
            }
        } catch (IOException ignored) { }
        return s;
    }

    static ClassNode node(byte[] b) {
        ClassNode cn = new ClassNode();
        new ClassReader(b).accept(cn, ClassReader.SKIP_FRAMES);
        return cn;
    }

    /** sorted list of the types of all NEW instructions in a method */
    static List<String> news(MethodNode m) {
        List<String> l = new ArrayList<>();
        for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext())
            if (i.getOpcode() == Opcodes.NEW) l.add(((TypeInsnNode) i).desc);
        Collections.sort(l);
        return l;
    }

    /** returns patched class bytes, or null when nothing differs */
    static byte[] merge(byte[] d2jBytes, byte[] enjBytes) {
        ClassNode d = node(d2jBytes), e = node(enjBytes);
        Map<String, MethodNode> em = new HashMap<>();
        for (MethodNode m : e.methods) em.put(m.name + m.desc, m);
        int n = 0;
        for (MethodNode m : d.methods) {
            MethodNode o = em.get(m.name + m.desc);
            if (o == null || o.instructions.size() == 0 || news(m).equals(news(o))) continue;
            m.instructions = o.instructions; m.tryCatchBlocks = o.tryCatchBlocks;
            m.maxStack = o.maxStack; m.maxLocals = o.maxLocals; m.localVariables = null;
            m.visibleLocalVariableAnnotations = null; m.invisibleLocalVariableAnnotations = null;
            m.visibleTypeAnnotations = null; m.invisibleTypeAnnotations = null;
            n++;
        }
        if (n == 0) return null;
        ClassWriter w = new ClassWriter(0);
        d.accept(w);
        return w.toByteArray();
    }

    static String js(List<String> l) {
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < l.size() && i < 8; i++) sb.append(i > 0 ? "," : "").append('"').append(l.get(i).replace("\"", "")).append('"');
        return sb.append(']').toString();
    }

    public static void main(String[] a) throws Exception {
        String out = a[0];
        Map<String, byte[]> d2j = read(a[1]);
        Map<String, byte[]> enj = a[2].equals("-") || !new File(a[2]).exists() ? Collections.emptyMap() : read(a[2]);
        Set<String> runtime = new HashSet<>();
        for (int i = 3; i < a.length; i++) runtime.addAll(names(a[i]));

        List<String> replaced = new ArrayList<>(), added = new ArrayList<>(), dropped = new ArrayList<>();
        Map<String, byte[]> res = new LinkedHashMap<>();
        for (Map.Entry<String, byte[]> e : d2j.entrySet()) {
            String n = e.getKey(); byte[] b = e.getValue();
            if (n.endsWith(".class")) {
                if (runtime.contains(n)) { dropped.add(n); continue; }
                byte[] o = enj.get(n);
                if (o != null) {
                    try {
                        byte[] m = merge(b, o);
                        if (m != null) { b = m; replaced.add(n); }
                    } catch (Throwable t) { /* keep dex2jar's class */ }
                }
            }
            res.put(n, b);
        }
        for (Map.Entry<String, byte[]> e : enj.entrySet()) {
            String n = e.getKey();
            if (n.endsWith(".class") && !res.containsKey(n) && !runtime.contains(n)) { res.put(n, e.getValue()); added.add(n); }
        }
        // pass 4: fix the interface flag of invokestatic/invokespecial
        Map<String, Boolean> itfCache = new HashMap<>();
        List<ZipFile> rtZips = new ArrayList<>();
        for (int i = 3; i < a.length; i++) try { rtZips.add(new ZipFile(a[i])); } catch (IOException ignored) { }
        java.util.function.Function<String, Boolean> isItf = owner -> itfCache.computeIfAbsent(owner, o -> {
            try {
                byte[] cb = res.get(o + ".class");
                if (cb == null) for (ZipFile z : rtZips) {
                    ZipEntry ze = z.getEntry(o + ".class");
                    if (ze != null) { try (InputStream in = z.getInputStream(ze)) { cb = in.readAllBytes(); } break; }
                }
                if (cb == null) try (InputStream in = ClassLoader.getSystemResourceAsStream(o + ".class")) { if (in != null) cb = in.readAllBytes(); }
                if (cb == null) return null;
                return (new ClassReader(cb).getAccess() & Opcodes.ACC_INTERFACE) != 0;
            } catch (Throwable t) { return null; }
        });
        List<String> itfFixed = new ArrayList<>(), versionBumped = new ArrayList<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            if (!e.getKey().endsWith(".class")) continue;
            try {
                ClassNode cn = node(e.getValue()); int n = 0;
                for (MethodNode m : cn.methods)
                    for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                        int op = i.getOpcode();
                        if (op != Opcodes.INVOKESTATIC && op != Opcodes.INVOKESPECIAL) continue;
                        MethodInsnNode mi = (MethodInsnNode) i;
                        if (mi.owner.startsWith("[")) continue;
                        Boolean itf = isItf.apply(mi.owner);
                        if (itf != null && itf != mi.itf) { mi.itf = itf; n++; }
                    }
                // 5. static/private methods in an interface, and invokestatic/invokespecial of an interface method,
                //    are only legal from class version 52 (Java 8). dex2jar writes older versions: the JVM threw
                //    "VerifyError: Illegal static method resolve$default in interface ..." (format check, also with
                //    verification off). K-tune's App caught it in its own crash recovery and showed an empty screen.
                boolean needs8 = n > 0;
                if ((cn.access & Opcodes.ACC_INTERFACE) != 0)
                    for (MethodNode m : cn.methods)
                        if (!m.name.equals("<clinit>") && (m.access & (Opcodes.ACC_STATIC | Opcodes.ACC_PRIVATE)) != 0) needs8 = true;
                if (!needs8)
                    outer:
                    for (MethodNode m : cn.methods)
                        for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext())
                            if ((i.getOpcode() == Opcodes.INVOKESTATIC || i.getOpcode() == Opcodes.INVOKESPECIAL) && ((MethodInsnNode) i).itf) { needs8 = true; break outer; }
                boolean bump = needs8 && (cn.version & 0xFFFF) < Opcodes.V1_8;
                if (bump) { cn.version = Opcodes.V1_8; versionBumped.add(e.getKey()); }
                if (n > 0 || bump) {
                    ClassWriter w = new ClassWriter(0); cn.accept(w);
                    e.setValue(w.toByteArray());
                    if (n > 0) itfFixed.add(e.getKey());
                }
            } catch (Throwable t) { /* keep as is */ }
        }
        for (ZipFile z : rtZips) z.close();
        // 6. R8 puts API-model outlines and other synthetics into whatever package it likes, also kotlin.*
        //    (MemoraX 1.9.2: kotlin.io.path.PathTreeWalk$$ExternalSyntheticApiModelOutline0, called with an Activity).
        //    Robolectric never loads kotlin.* inside its sandbox, so that class saw the plain android.app.Activity
        //    while the app saw the sandbox's: "LinkageError: loader constraint violation" on every screen. Real
        //    kotlin-stdlib never references android.*, so an app class under kotlin/ that does is moved to
        //    apkrun_relocated/kotlin/... and every reference is rewritten. On a device it is one class loader: no effect.
        Map<String, String> moved = new HashMap<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            String n = e.getKey();
            // only R8 synthetics ($$ExternalSynthetic..., $$Lambda...): real stdlib classes (kotlin/Pair) can contain the
            // text "android/" after R8 merging, and moving them broke Nova Launcher (2026-12-10)
            if (!n.startsWith("kotlin/") || !n.endsWith(".class") || !n.contains("$$")) continue;
            if (new String(e.getValue(), java.nio.charset.StandardCharsets.ISO_8859_1).contains("android/")) {
                String in = n.substring(0, n.length() - 6);
                moved.put(in, "apkrun_relocated/" + in);
            }
        }
        // 6b. With an obfuscated stdlib the same split appears without android/: kotlin.LazyKt (loaded outside the
        //    sandbox) creates the renamed SynchronizedLazyImpl d70.d, so d70.d is loaded once outside and once inside
        //    ("loader constraint violation ... d70.d", Nova Launcher 2026-12-11, every scenario failed). If a kotlin/
        //    class references an app class outside kotlin/, the whole kotlin/ tree is moved into the sandbox.
        final Set<String> outside = new HashSet<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            String n = e.getKey();
            if (!n.startsWith("kotlin/") || !n.endsWith(".class") || !outside.isEmpty()) continue;
            try {
                new ClassReader(e.getValue()).accept(new org.objectweb.asm.commons.ClassRemapper(new ClassWriter(0),
                    new org.objectweb.asm.commons.Remapper() {
                        @Override public String map(String t) {
                            if (!t.startsWith("kotlin/") && !t.startsWith("java") && res.containsKey(t + ".class")) outside.add(t);
                            return t;
                        }
                    }), 0);
            } catch (Throwable t) { /* ignore */ }
        }
        if (!outside.isEmpty()) {
            for (String n : res.keySet())
                if (n.startsWith("kotlin/") && n.endsWith(".class")) {
                    String in = n.substring(0, n.length() - 6);
                    moved.put(in, "apkrun_relocated/" + in);
                }
        }
        if (!moved.isEmpty()) {
            org.objectweb.asm.commons.SimpleRemapper rm = new org.objectweb.asm.commons.SimpleRemapper(moved);
            Map<String, byte[]> res2 = new LinkedHashMap<>();
            for (Map.Entry<String, byte[]> e : res.entrySet()) {
                String n = e.getKey(); byte[] b = e.getValue();
                if (n.endsWith(".class")) {
                    try {
                        ClassReader cr = new ClassReader(b);
                        ClassWriter w = new ClassWriter(0);
                        cr.accept(new org.objectweb.asm.commons.ClassRemapper(w, rm), 0);
                        b = w.toByteArray();
                        String in = n.substring(0, n.length() - 6);
                        if (moved.containsKey(in)) n = moved.get(in) + ".class";
                    } catch (Throwable t) { /* keep as is */ }
                }
                res2.put(n, b);
            }
            res.clear(); res.putAll(res2);
        }
        // 8. Google Play services: its availability check looks for the Play services app and Google's signature on it,
        //    which no simulator has, so every app that needs Play services took its "please install Play services" path
        //    (or crashed on it) although a phone has them. The check now answers SUCCESS (0) unless the environment
        //    variable APKRUN_NO_GMS_FAKE is set at run time; the original code runs then. Only unobfuscated class names.
        List<String> gmsFixed = new ArrayList<>();
        for (String cls : new String[]{"com/google/android/gms/common/GoogleApiAvailability", "com/google/android/gms/common/GoogleApiAvailabilityLight",
                "com/google/android/gms/common/GooglePlayServicesUtil", "com/google/android/gms/common/GooglePlayServicesUtilLight"}) {
            byte[] b = res.get(cls + ".class");
            if (b == null) continue;
            try {
                ClassNode cn = node(b); boolean changed = false;
                for (MethodNode m : cn.methods) {
                    if (!m.name.equals("isGooglePlayServicesAvailable") || !m.desc.startsWith("(Landroid/content/Context;")
                            || !m.desc.endsWith(")I") || m.instructions.size() == 0) continue;
                    InsnList pre = new InsnList(); LabelNode orig = new LabelNode();
                    pre.add(new LdcInsnNode("APKRUN_NO_GMS_FAKE"));
                    pre.add(new MethodInsnNode(Opcodes.INVOKESTATIC, "java/lang/System", "getenv", "(Ljava/lang/String;)Ljava/lang/String;", false));
                    pre.add(new JumpInsnNode(Opcodes.IFNONNULL, orig));
                    pre.add(new InsnNode(Opcodes.ICONST_0)); pre.add(new InsnNode(Opcodes.IRETURN));
                    pre.add(orig);
                    m.instructions.insert(pre); m.maxStack = Math.max(m.maxStack, 1); changed = true;
                }
                if (changed) { ClassWriter w = new ClassWriter(0); cn.accept(w); res.put(cls + ".class", w.toByteArray()); gmsFixed.add(cls); }
            } catch (Throwable t) { /* keep as is */ }
        }
        // 7. max stack: dex2jar sometimes declares a max stack smaller than a block of the method needs (Compose's
        //    DerivedSnapshotState.currentRecord: NEW, DUP + 3 args with maxStack=3). With -Xverify:none the JVM does
        //    not reject the class but aborts the whole process later ("Internal Error (generateOopMap.cpp) Illegal
        //    class file ... in method currentRecord"; 2 of 40 ogenplay.com apps, 2026-12-10). ASM's COMPUTE_MAXS
        //    did not see that block, so each method is run through ASM's Analyzer and its max stack is raised until
        //    the analysis passes (143 methods in one 24k-class app, ~4 s).
        List<String> maxFixed = new ArrayList<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            if (!e.getKey().endsWith(".class")) continue;
            try {
                ClassNode cn = node(e.getValue()); boolean changed = false;
                for (MethodNode m : cn.methods) {
                    if (m.instructions.size() == 0) continue;
                    for (int k = 0; k < 64; k++) {
                        org.objectweb.asm.tree.analysis.Analyzer<org.objectweb.asm.tree.analysis.BasicValue> an =
                            new org.objectweb.asm.tree.analysis.Analyzer<>(new org.objectweb.asm.tree.analysis.BasicInterpreter());
                        try { an.analyze(cn.name, m); }
                        catch (org.objectweb.asm.tree.analysis.AnalyzerException x) {
                            if (x.getMessage() == null || !x.getMessage().contains("Insufficient maximum stack size")) break;
                            m.maxStack++; changed = true; continue;
                        }
                        // ASM's Frame keeps a long/double in ONE stack entry, the JVM counts TWO slots: the analysis passed
                        // with maxStack 6 while Nova's d80.a.run() needs 8 (2026-12-11: GC "Illegal class file ... in method
                        // run", the JVM aborted at every app start). Raise maxStack to the real depth in slots.
                        int need = 0;
                        for (org.objectweb.asm.tree.analysis.Frame<org.objectweb.asm.tree.analysis.BasicValue> f : an.getFrames()) {
                            if (f == null) continue;
                            int d = 0;
                            for (int j = 0; j < f.getStackSize(); j++) d += Math.max(1, f.getStack(j).getSize());
                            need = Math.max(need, d);
                        }
                        if (need > m.maxStack) { m.maxStack = need; changed = true; }
                        break;
                    }
                }
                if (changed) {
                    ClassWriter w = new ClassWriter(0); cn.accept(w);
                    e.setValue(w.toByteArray()); maxFixed.add(e.getKey());
                }
            } catch (Throwable t) { /* keep as is */ }
        }
        try (ZipOutputStream z = new ZipOutputStream(new BufferedOutputStream(new FileOutputStream(out)))) {
            for (Map.Entry<String, byte[]> e : res.entrySet()) {
                z.putNextEntry(new ZipEntry(e.getKey())); z.write(e.getValue()); z.closeEntry();
            }
        }
        System.out.println("{\"replaced_from_enjarify\":" + replaced.size() + ",\"replaced_examples\":" + js(replaced)
                + ",\"added_from_enjarify\":" + added.size() + ",\"added_examples\":" + js(added)
                + ",\"dropped_runtime_duplicates\":" + dropped.size() + ",\"dropped_examples\":" + js(dropped)
                + ",\"interface_call_fixed\":" + itfFixed.size() + ",\"interface_call_examples\":" + js(itfFixed)
                + ",\"version_bumped\":" + versionBumped.size() + ",\"version_examples\":" + js(versionBumped)
                + ",\"max_stack_fixed\":" + maxFixed.size() + ",\"max_stack_examples\":" + js(maxFixed)
                + ",\"relocated_from_kotlin\":" + moved.size() + ",\"relocated_examples\":" + js(new ArrayList<>(moved.keySet()))
                + ",\"play_services_check\":" + gmsFixed.size()
                + ",\"enjarify_used\":" + !enj.isEmpty() + "}");
    }
}
