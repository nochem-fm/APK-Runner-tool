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
 *
 *   java apkrun.JarFix --graft out.jar harness-lib.jar app.jar
 *
 * builds a copy of a library the harness must put before the app (guava, gson) with the members the app's copy of
 * each class has and the harness's lacks (R8 merges classes into library classes): see graft().
 */
public class JarFix {
    /** declared constructor descriptors and the superclass of a class, from the app or from the runtime */
    static final class Shape { String sup; Set<String> inits = new HashSet<>(); }

    static Shape shape(byte[] b) {
        Shape s = new Shape();
        ClassReader cr = new ClassReader(b); s.sup = cr.getSuperName();
        cr.accept(new ClassVisitor(Opcodes.ASM9) {
            @Override public MethodVisitor visitMethod(int acc, String name, String desc, String sig, String[] ex) {
                if (name.equals("<init>")) s.inits.add(desc);
                return null;
            }
        }, ClassReader.SKIP_CODE | ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        return s;
    }

    static List<String> addMissingConstructors(Map<String, byte[]> res, List<ZipFile> rt) throws IOException {
        Map<String, Shape> app = new HashMap<>(), other = new HashMap<>();
        Map<String, Set<String>> wanted = new HashMap<>();   // class -> constructor descriptors called on it
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            String n = e.getKey();
            if (!n.endsWith(".class")) continue;
            try {
                ClassReader cr = new ClassReader(e.getValue());
                app.put(n.substring(0, n.length() - 6), shape(e.getValue()));
                cr.accept(new ClassVisitor(Opcodes.ASM9) {
                    @Override public MethodVisitor visitMethod(int acc, String name, String desc, String sig, String[] ex) {
                        return new MethodVisitor(Opcodes.ASM9) {
                            @Override public void visitMethodInsn(int op, String owner, String mn, String md, boolean itf) {
                                if (op == Opcodes.INVOKESPECIAL && mn.equals("<init>") && !owner.startsWith("["))
                                    wanted.computeIfAbsent(owner, k -> new HashSet<>()).add(md);
                            }
                        };
                    }
                }, ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
            } catch (Throwable t) { /* unreadable class: leave it */ }
        }
        java.util.function.Function<String, Shape> outside = c -> other.computeIfAbsent(c, o -> {
            try {
                for (ZipFile z : rt) {
                    ZipEntry ze = z.getEntry(o + ".class");
                    if (ze != null) try (InputStream in = z.getInputStream(ze)) { return shape(in.readAllBytes()); }
                }
                try (InputStream in = ClassLoader.getSystemResourceAsStream(o + ".class")) { if (in != null) return shape(in.readAllBytes()); }
            } catch (Throwable t) { }
            return null;
        });
        java.util.function.Function<String, Shape> look = c -> app.containsKey(c) ? app.get(c) : outside.apply(c);
        Map<String, List<String[]>> add = new TreeMap<>();   // app class -> [desc, target owner]
        for (Map.Entry<String, Set<String>> w : wanted.entrySet()) {
            if (!app.containsKey(w.getKey())) continue;
            for (String desc : w.getValue()) {
                // the chain of app classes without this constructor, up to the first class that has it
                List<String> chain = new ArrayList<>(); String c = w.getKey(); Shape s = look.apply(c); String target = null;
                for (int k = 0; s != null && k < 64; k++) {
                    if (s.inits.contains(desc)) { target = c; break; }
                    if (!app.containsKey(c)) {   // a runtime class without it: ART resolves further up, so do we
                        String up = s.sup; Shape us = up == null ? null : look.apply(up);
                        while (us != null && !us.inits.contains(desc)) { up = us.sup; us = up == null ? null : look.apply(up); }
                        target = us != null ? up : null; break;
                    }
                    chain.add(c); c = s.sup; s = c == null ? null : look.apply(c);
                }
                if (target == null || chain.isEmpty()) continue;
                // each class in the chain gets a constructor that calls its superclass's (the last one calls the target)
                for (int k = chain.size() - 1; k >= 0; k--) {
                    String cls = chain.get(k), callee = k == chain.size() - 1 ? target : chain.get(k + 1);
                    if (app.get(cls).inits.add(desc)) add.computeIfAbsent(cls, x -> new ArrayList<>()).add(new String[]{desc, callee});
                }
            }
        }
        List<String> done = new ArrayList<>();
        for (Map.Entry<String, List<String[]>> a : add.entrySet()) {
            String key = a.getKey() + ".class";
            ClassNode cn = node(res.get(key));
            for (String[] dc : a.getValue()) {
                MethodNode f = new MethodNode(Opcodes.ACC_PUBLIC | Opcodes.ACC_SYNTHETIC, "<init>", dc[0], null, null);
                f.instructions.add(new VarInsnNode(Opcodes.ALOAD, 0));
                int slot = 1;
                for (Type t : Type.getArgumentTypes(dc[0])) { f.instructions.add(new VarInsnNode(t.getOpcode(Opcodes.ILOAD), slot)); slot += t.getSize(); }
                f.instructions.add(new MethodInsnNode(Opcodes.INVOKESPECIAL, dc[1], "<init>", dc[0], false));
                f.instructions.add(new InsnNode(Opcodes.RETURN));
                f.maxLocals = slot; f.maxStack = slot;
                cn.methods.add(f);
            }
            ClassWriter w = new ClassWriter(0); cn.accept(w);
            res.put(key, w.toByteArray()); done.add(key);
        }
        return done;
    }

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

    /**
     * R8 merges small classes into others (horizontal class merging), also into library classes the app bundles:
     * Walmobile's com.google.common.base.Joiner got a constructor (String, byte) and the fields of the classes merged
     * into it. The harness must put its own guava first (the test runner needs it), so the app's Joiner was hidden
     * and kotlinx StateFlowKt.<clinit> died with NoSuchMethodError Joiner.<init>(String, byte): Application.onCreate
     * failed and so did every screen (2026-12-12). This copy of the library adds to the harness's classes exactly the
     * members that the app's code uses and the harness's copy lacks (and what those members use in turn), taken from
     * the app's copy, never final. Adding every extra member broke the runner itself: an app method R8 had made final
     * was overridden by the harness's own subclass (IncompatibleClassChangeError, ImmutableList$Itr, Keep it up).
     * A static field added this way is set by the app's static initialiser, run after the harness's in try/catch.
     */
    /** the twin whose descriptor this is, when only one twin has it (getDeclaredMethods and the field lists share theirs) */
    static String twinByDesc(String desc) {
        String found = null;
        for (String t : JVM_TWINS) { int p = t.indexOf('(');
            if (t.substring(p).equals(desc)) { if (found != null) return null; found = t.substring(0, p); } }
        return found;
    }

    /** a HiddenApiBypass that R8 renamed: its static initialiser takes sun.misc.Unsafe, and it holds the library's strings */
    static boolean obfuscatedBypass(byte[] b) {
        if (b.length > 64 * 1024 || !contains(b, "sun/misc/Unsafe") || !(contains(b, "HiddenApiBypass") || contains(b, "setHiddenApiExemptions"))) return false;
        try {
            ClassNode cn = node(b);
            for (MethodNode m : cn.methods) {
                if (!m.name.equals("<clinit>")) continue;
                boolean unsafe = false, tag = false;
                for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                    if (i instanceof LdcInsnNode) { Object c = ((LdcInsnNode) i).cst;
                        if (c instanceof Type && ((Type) c).getInternalName().equals("sun/misc/Unsafe")) unsafe = true;
                        if ("HiddenApiBypass".equals(c) || "setHiddenApiExemptions".equals(c)) tag = true; }
                    if (i instanceof FieldInsnNode && ((FieldInsnNode) i).desc.equals("Lsun/misc/Unsafe;")) unsafe = true;
                }
                return unsafe && tag;
            }
        } catch (Throwable t) { /* not one */ }
        return false;
    }

    static boolean contains(byte[] b, String s) {
        byte[] n = s.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        outer: for (int i = 0; i + n.length <= b.length; i++) { for (int j = 0; j < n.length; j++) if (b[i + j] != n[j]) continue outer; return true; }
        return false;
    }

    /** name+descriptor of each method apkrun.HiddenApiJvm has: the HiddenApiBypass methods it stands in for */
    static final Set<String> JVM_TWINS = new HashSet<>(Arrays.asList(
        "invoke(Ljava/lang/Class;Ljava/lang/Object;Ljava/lang/String;[Ljava/lang/Object;)Ljava/lang/Object;",
        "newInstance(Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;",
        "getDeclaredMethods(Ljava/lang/Class;)Ljava/util/List;",
        "getDeclaredMethod(Ljava/lang/Class;Ljava/lang/String;[Ljava/lang/Class;)Ljava/lang/reflect/Method;",
        "getDeclaredConstructor(Ljava/lang/Class;[Ljava/lang/Class;)Ljava/lang/reflect/Constructor;",
        "getInstanceFields(Ljava/lang/Class;)Ljava/util/List;",
        "getStaticFields(Ljava/lang/Class;)Ljava/util/List;"));

    /**
     * HiddenApiBypass.invoke / newInstance whose parameters R8 changed (it drops a parameter every caller passes as
     * null, or reorders): find the class, the name, the receiver and the argument array by type and call the twin.
     */
    static boolean adaptTwin(MethodNode m) {
        Type[] at = Type.getArgumentTypes(m.desc); Type rt = Type.getReturnType(m.desc);
        int cls = -1, name = -1, thiz = -1, arr = -1, slot = 0;
        int[] slots = new int[at.length];
        for (int i = 0; i < at.length; i++) {
            slots[i] = slot; slot += at[i].getSize();
            String d = at[i].getDescriptor();
            if (d.equals("Ljava/lang/Class;") && cls < 0) cls = i;
            else if (d.equals("Ljava/lang/String;") && name >= 0 && thiz < 0 && m.name.equals("invoke")) { thiz = name; name = i; }   // (receiver narrowed to String, name)
            else if (d.equals("Ljava/lang/String;") && name < 0 && m.name.equals("invoke")) name = i;
            else if (d.equals("[Ljava/lang/Object;") && arr < 0) arr = i;
            // the receiver: R8 narrows Object to the one type every caller passes
            else if (at[i].getSort() == Type.OBJECT && thiz < 0 && m.name.equals("invoke")) thiz = i;
            else return false;
        }
        // R8 moves an argument every caller passes as the same constant into the body (constant propagation): then
        // the body loads it itself, and the one class or name constant there is the one the callers passed
        Type ldcCls = null; String ldcName = null; int nCls = 0, nName = 0;
        for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext())
            if (i instanceof LdcInsnNode) { Object c = ((LdcInsnNode) i).cst;
                if (c instanceof Type && ((Type) c).getSort() == Type.OBJECT) { ldcCls = (Type) c; nCls++; }
                else if (c instanceof String) { ldcName = (String) c; nName++; } }
        // with several class constants in the body, the receiver's own class (R8 inlined setHiddenApiExemptions into the
        // app, so its one call is invoke(VMRuntime.class, runtime, ...) with the class gone: Neo Store)
        boolean clsFromThiz = cls < 0 && nCls != 1 && thiz >= 0;
        if (cls < 0 && nCls != 1 && !clsFromThiz) return false;
        if (m.name.equals("invoke") && name < 0 && nName != 1) return false;
        if (rt.getSort() != Type.VOID && rt.getSort() != Type.OBJECT && rt.getSort() != Type.ARRAY) return false;
        InsnList l = new InsnList();
        if (cls >= 0) l.add(new VarInsnNode(Opcodes.ALOAD, slots[cls]));
        else if (clsFromThiz) { l.add(new VarInsnNode(Opcodes.ALOAD, slots[thiz]));
            l.add(new MethodInsnNode(Opcodes.INVOKESTATIC, "apkrun/HiddenApiJvm", "classOf", "(Ljava/lang/Object;)Ljava/lang/Class;", false)); }
        else l.add(new LdcInsnNode(ldcCls));
        if (m.name.equals("invoke")) {
            l.add(thiz < 0 ? new InsnNode(Opcodes.ACONST_NULL) : new VarInsnNode(Opcodes.ALOAD, slots[thiz]));
            l.add(name >= 0 ? new VarInsnNode(Opcodes.ALOAD, slots[name]) : new LdcInsnNode(ldcName));
        }
        if (arr < 0) { l.add(new InsnNode(Opcodes.ICONST_0)); l.add(new TypeInsnNode(Opcodes.ANEWARRAY, "java/lang/Object")); }
        else l.add(new VarInsnNode(Opcodes.ALOAD, slots[arr]));
        l.add(new MethodInsnNode(Opcodes.INVOKESTATIC, "apkrun/HiddenApiJvm", m.name, m.name.equals("invoke")
            ? "(Ljava/lang/Class;Ljava/lang/Object;Ljava/lang/String;[Ljava/lang/Object;)Ljava/lang/Object;"
            : "(Ljava/lang/Class;[Ljava/lang/Object;)Ljava/lang/Object;", false));
        if (rt.getSort() == Type.VOID) { l.add(new InsnNode(Opcodes.POP)); l.add(new InsnNode(Opcodes.RETURN)); }
        else {   // R8 narrows the Object result too, when every caller casts it
            if (!rt.getDescriptor().equals("Ljava/lang/Object;")) l.add(new TypeInsnNode(Opcodes.CHECKCAST, rt.getInternalName()));
            l.add(new InsnNode(Opcodes.ARETURN));
        }
        m.instructions.clear(); m.tryCatchBlocks.clear(); m.localVariables = null;
        m.instructions.add(l); m.maxStack = 4; m.maxLocals = Math.max(m.maxLocals, slot);
        return true;
    }

    /** Make the harness's member public when the app's copy of it is (R8 opened it), so the app's calls can reach it. */
    static boolean widenMember(ClassNode h, ClassNode p, String[] r) {
        if (h == null || p == null) return false;
        int pa = -1;
        if (r[3].equals("f")) { for (FieldNode f : p.fields) if (f.name.equals(r[1]) && f.desc.equals(r[2])) pa = f.access; }
        else for (MethodNode m : p.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2])) pa = m.access;
        if (pa < 0 || (pa & Opcodes.ACC_PUBLIC) == 0) return false;
        int mask = Opcodes.ACC_PRIVATE | Opcodes.ACC_PROTECTED;
        if (r[3].equals("f")) { for (FieldNode f : h.fields) if (f.name.equals(r[1]) && f.desc.equals(r[2]) && (f.access & Opcodes.ACC_PUBLIC) == 0) { f.access = (f.access & ~mask) | Opcodes.ACC_PUBLIC; return true; } }
        else for (MethodNode m : h.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2]) && (m.access & Opcodes.ACC_PUBLIC) == 0) {
            // a private STATIC method too (SD Maid SE 2026-12-13: Dagger code calls guava's ImmutableSet.construct, which
            // R8 opened in the app's copy: IllegalAccessError in Application.onCreate, 0 of 28). Static calls are
            // invokestatic either way; a private instance method stays private (opening it would make it overridable).
            if (m.name.equals("<init>") || (m.access & Opcodes.ACC_PRIVATE) == 0 || (m.access & Opcodes.ACC_STATIC) != 0) {
                m.access = (m.access & ~mask) | Opcodes.ACC_PUBLIC; return true; } }
        return false;
    }

    static int graft(String out, String lib, String appJar) throws IOException {
        Map<String, byte[]> l = read(lib);
        Map<String, ClassNode> hc = new HashMap<>(), ac = new HashMap<>();
        Set<String> changed = new TreeSet<>();
        try (ZipFile app = new ZipFile(appJar)) {
            java.util.function.Function<String, ClassNode> H = n -> hc.computeIfAbsent(n, k -> {
                byte[] b = l.get(k + ".class"); return b == null ? null : node(b); });
            java.util.function.Function<String, ClassNode> A = n -> ac.computeIfAbsent(n, k -> {
                try { ZipEntry ze = app.getEntry(k + ".class"); if (ze == null) return null;
                      try (InputStream in = app.getInputStream(ze)) { return node(in.readAllBytes()); } } catch (IOException x) { return null; } });
            // does the class (or a superclass) in this jar declare the member?
            java.util.function.BiFunction<java.util.function.Function<String, ClassNode>, String[], String> where = (J, r) -> {
                String c = r[0];
                for (int k = 0; c != null && k < 32; k++) {
                    ClassNode cn = J.apply(c); if (cn == null) return null;
                    if (r[3].equals("f")) { for (FieldNode f : cn.fields) if (f.name.equals(r[1]) && f.desc.equals(r[2])) return c; }
                    else for (MethodNode m : cn.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2])) return c;
                    for (String i : cn.interfaces) { ClassNode in = J.apply(i);
                        if (in != null && !r[3].equals("f")) for (MethodNode m : in.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2])) return i; }
                    if (r[1].equals("<init>")) return null;   // constructors are not inherited
                    c = cn.superName;
                }
                return null;
            };
            Deque<String[]> todo = new ArrayDeque<>();   // {owner, name, desc, "m"|"f"}
            Set<String> used = new TreeSet<>();          // library classes the app's code names
            java.util.function.Consumer<MethodNode> scan = m -> {
                for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                    if (i instanceof MethodInsnNode) { MethodInsnNode mi = (MethodInsnNode) i;
                        if (l.containsKey(mi.owner + ".class")) { todo.add(new String[]{mi.owner, mi.name, mi.desc, "m"}); used.add(mi.owner); } }
                    else if (i instanceof FieldInsnNode) { FieldInsnNode fi = (FieldInsnNode) i;
                        if (l.containsKey(fi.owner + ".class")) { todo.add(new String[]{fi.owner, fi.name, fi.desc, "f"}); used.add(fi.owner); } }
                    else if (i instanceof TypeInsnNode) { String t = ((TypeInsnNode) i).desc;
                        if (l.containsKey(t + ".class")) used.add(t); }
                }
            };
            // the app's own code (every class the harness's copy does not replace) is where the uses start
            for (Enumeration<? extends ZipEntry> en = app.entries(); en.hasMoreElements();) {
                String n = en.nextElement().getName();
                if (!n.endsWith(".class") || l.containsKey(n)) continue;
                ClassNode cn = A.apply(n.substring(0, n.length() - 6)); if (cn == null) continue;
                for (MethodNode m : cn.methods) scan.accept(m);
                if (cn.superName != null && l.containsKey(cn.superName + ".class")) used.add(cn.superName);
                for (String i : cn.interfaces) if (l.containsKey(i + ".class")) used.add(i);
                ac.remove(cn.name);   // keep memory flat: app classes are scanned once
            }
            Set<String> seen = new HashSet<>();
            Set<String> clinitFor = new HashSet<>();
            while (!todo.isEmpty()) {
                String[] r = todo.poll();
                if (!seen.add(String.join(" ", r))) continue;
                String hd0 = where.apply(H, r);
                if (hd0 != null) {                                  // the harness's copy has it: is it as open as the app's?
                    String ad = where.apply(A, r);
                    if (ad != null && ad.equals(hd0) && widenMember(H.apply(hd0), A.apply(ad), r)) changed.add(hd0);
                    continue;
                }
                String d = where.apply(A, r);                       // the app's copy: which class declares it
                if (d == null || H.apply(d) == null) continue;      // nowhere, or inherited from the JDK
                ClassNode h = H.apply(d), p = A.apply(d);
                if (r[3].equals("f")) {
                    for (FieldNode f : p.fields) if (f.name.equals(r[1]) && f.desc.equals(r[2])) {
                        f.access &= ~Opcodes.ACC_FINAL; h.fields.add(f);
                        if ((f.access & Opcodes.ACC_STATIC) != 0) clinitFor.add(d);
                    }
                } else {
                    for (MethodNode m : p.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2])) {
                        m.access &= ~Opcodes.ACC_FINAL; h.methods.add(m); scan.accept(m);
                    }
                }
                changed.add(d);
            }
            for (String d : clinitFor) {
                ClassNode h = H.apply(d), p = A.apply(d);
                MethodNode appInit = null;
                for (MethodNode m : p.methods) if (m.name.equals("<clinit>")) appInit = m;
                if (appInit == null) continue;
                boolean itf = (h.access & Opcodes.ACC_INTERFACE) != 0;
                appInit.name = "apkrun$appClinit"; appInit.access = Opcodes.ACC_PRIVATE | Opcodes.ACC_STATIC | Opcodes.ACC_SYNTHETIC;
                h.methods.add(appInit); scan.accept(appInit);
                MethodNode safe = new MethodNode(Opcodes.ACC_PRIVATE | Opcodes.ACC_STATIC | Opcodes.ACC_SYNTHETIC, "apkrun$appClinitSafe", "()V", null, null);
                LabelNode s0 = new LabelNode(), s1 = new LabelNode(), hd = new LabelNode(), end = new LabelNode();
                safe.instructions.add(s0);
                safe.instructions.add(new MethodInsnNode(Opcodes.INVOKESTATIC, h.name, "apkrun$appClinit", "()V", itf));
                safe.instructions.add(s1); safe.instructions.add(new JumpInsnNode(Opcodes.GOTO, end));
                safe.instructions.add(hd); safe.instructions.add(new InsnNode(Opcodes.POP));
                safe.instructions.add(end); safe.instructions.add(new InsnNode(Opcodes.RETURN));
                safe.tryCatchBlocks.add(new TryCatchBlockNode(s0, s1, hd, "java/lang/Throwable"));
                safe.maxStack = 1; safe.maxLocals = 0;
                h.methods.add(safe);
                MethodNode cl = null;
                for (MethodNode m : h.methods) if (m.name.equals("<clinit>")) cl = m;
                if (cl == null) { cl = new MethodNode(Opcodes.ACC_STATIC, "<clinit>", "()V", null, null); cl.instructions.add(new InsnNode(Opcodes.RETURN)); h.methods.add(cl); }
                for (AbstractInsnNode i = cl.instructions.getFirst(); i != null; i = i.getNext())
                    if (i.getOpcode() == Opcodes.RETURN) cl.instructions.insertBefore(i, new MethodInsnNode(Opcodes.INVOKESTATIC, h.name, "apkrun$appClinitSafe", "()V", itf));
                cl.maxStack = Math.max(cl.maxStack, 1);
            }
            // the closure may have pulled in more (fields used by an app clinit)
            while (!todo.isEmpty()) {
                String[] r = todo.poll();
                if (!seen.add(String.join(" ", r)) || where.apply(H, r) != null) continue;
                String d = where.apply(A, r);
                if (d == null || H.apply(d) == null) continue;
                ClassNode h = H.apply(d), p = A.apply(d);
                if (r[3].equals("f")) { for (FieldNode f : p.fields) if (f.name.equals(r[1]) && f.desc.equals(r[2])) { f.access &= ~Opcodes.ACC_FINAL; h.fields.add(f); } }
                else for (MethodNode m : p.methods) if (m.name.equals(r[1]) && m.desc.equals(r[2])) { m.access &= ~Opcodes.ACC_FINAL; h.methods.add(m); scan.accept(m); }
                changed.add(d);
            }
            // R8 (allowaccessmodification) makes library classes public when it merges into them or moves code
            // next to them: okhttp3.ConnectionPool implemented guava's package-private Splitter$Strategy, and the
            // harness's copy failed with IllegalAccessError (wa_logger, 2026-12-12). Open what the app's copy opens.
            for (String d : used) {
                ClassNode h = H.apply(d), p = A.apply(d);
                if (h == null || p == null || (h.access & Opcodes.ACC_PUBLIC) != 0 || (p.access & Opcodes.ACC_PUBLIC) == 0) continue;
                h.access = (h.access & ~(Opcodes.ACC_PRIVATE | Opcodes.ACC_PROTECTED)) | Opcodes.ACC_PUBLIC;
                for (InnerClassNode ic : h.innerClasses)
                    if (ic.name.equals(d)) ic.access = (ic.access & ~(Opcodes.ACC_PRIVATE | Opcodes.ACC_PROTECTED)) | Opcodes.ACC_PUBLIC;
                changed.add(d);
            }
        }
        for (String d : changed) {
            ClassNode h = hc.get(d);
            // the app's methods carry no stack map frames (dex2jar output); verification is off when apps run
            ClassWriter w = new ClassWriter(0); h.accept(w);
            l.put(d + ".class", w.toByteArray());
        }
        try (ZipOutputStream z = new ZipOutputStream(new BufferedOutputStream(new FileOutputStream(out)))) {
            for (Map.Entry<String, byte[]> e : l.entrySet()) { z.putNextEntry(new ZipEntry(e.getKey())); z.write(e.getValue()); z.closeEntry(); }
        }
        return changed.size();
    }

    public static void main(String[] a) throws Exception {
        if (a.length == 4 && a[0].equals("--graft")) { System.out.println("{\"grafted\":" + graft(a[1], a[2], a[3]) + "}"); return; }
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
        List<String> itfFixed = new ArrayList<>(), versionBumped = new ArrayList<>(), superItf = new ArrayList<>();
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
                        // 5c. invokespecial of an interface's default method is legal on the JVM only when that interface
                        //    is a DIRECT superinterface of the class. R8 retargets `super.m()` to the interface that
                        //    declares the default when the superclass does not (Compose's UiApplier.onEndChanges calls
                        //    Applier.onEndChanges, Applier being AbstractApplier's interface): ART accepts it, the JVM
                        //    throws IncompatibleClassChangeError "is in an indirect superinterface" (cloudsound, every
                        //    Compose screen). The class already implements it through its superclass, so it is declared
                        //    again directly: nothing else changes.
                        if (op == Opcodes.INVOKESPECIAL && Boolean.TRUE.equals(itf) && !mi.name.equals("<init>")
                                && (cn.access & Opcodes.ACC_INTERFACE) == 0 && !mi.owner.equals(cn.name)
                                && !cn.interfaces.contains(mi.owner)) { cn.interfaces.add(mi.owner); n++; superItf.add(cn.name + " +" + mi.owner); }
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
        // 9. R8 removes a constructor that only calls the superclass's (a Kotlin `object`, a subclass of
        //    androidx FileProvider) and leaves `invoke-direct Sub.<init>()`: ART resolves it to the superclass's
        //    constructor, the JVM does not ("NoSuchMethodError: w.g: method 'void <init>()' not found", Shelter
        //    2026-12-12: every screen). The missing constructor is added back: it passes its arguments to the
        //    nearest superclass that declares one, as ART does.
        List<String> ctorAdded = new ArrayList<>();
        try { ctorAdded = addMissingConstructors(res, rtZips); } catch (Throwable t) { /* keep as is */ }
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
        // 10. MultiDex: on Android 5+ (ART) the runtime loads every classes*.dex itself and MultiDex.install does nothing
        //    ("VM has multidex support, MultiDex support library is disabled"). On the JVM it reads java.vm.version
        //    ("21.0.x" is not Dalvik's "2.1.0" form), decides the VM cannot, and patches the class loader's dex path list:
        //    "MultiDex installation failed (Field pathList not found in class ...SdkSandboxClassLoader)" in
        //    attachBaseContext, so the app never started (legacyphotoframe, dsbdirect: F-Droid corpus 2026-12-13/14).
        //    All the app's classes are in one jar here, as on ART: install returns at once. Only unobfuscated names.
        List<String> multidexOff = new ArrayList<>();
        for (String cls : new String[]{"androidx/multidex/MultiDex", "android/support/multidex/MultiDex"}) {
            byte[] b = res.get(cls + ".class");
            if (b == null) continue;
            try {
                ClassNode cn = node(b); boolean changed = false;
                for (MethodNode m : cn.methods) {
                    if (!m.name.equals("install") || !m.desc.equals("(Landroid/content/Context;)V") || (m.access & Opcodes.ACC_STATIC) == 0) continue;
                    m.instructions.clear(); m.tryCatchBlocks.clear(); m.localVariables = null;
                    m.instructions.add(new InsnNode(Opcodes.RETURN)); m.maxStack = 0; changed = true;
                }
                if (changed) { ClassWriter w = new ClassWriter(0); cn.accept(w); res.put(cls + ".class", w.toByteArray()); multidexOff.add(cls); }
            } catch (Throwable t) { /* keep as is */ }
        }
        // 8b. LSPosed HiddenApiBypass lifts Android's hidden-API limits by writing into ART's own objects through
        //    Unsafe. On the JVM its static initialiser fails, and the app's Application.onCreate with it (Neo Store
        //    2026-12-12: 0 of 16; the emulator runs it). The JVM has no such limits, so here its initialiser does
        //    nothing and add/set/clearHiddenApiExemptions answer true, as they do on a phone after the bypass; invoke,
        //    newInstance, getDeclaredMethods and the rest call apkrun.HiddenApiJvm, which does the same by reflection
        //    (Neo Store's Application calls HiddenApiBypass.invoke).
        List<String> bypassFixed = new ArrayList<>(), bypassLeft = new ArrayList<>();
        //    R8 renames the class and its methods when the app keeps no rule for it (Blocker: class d62, its static
        //    initialiser fails on Unsafe.getUnsafe and BlockerApplication with it; 0 of 21 on 2026-12-15, the emulator
        //    runs it). That class is found by what it holds: a static initialiser that takes sun.misc.Unsafe and the
        //    library's own strings ("HiddenApiBypass" log tag, setHiddenApiExemptions). Its methods are then told by
        //    descriptor: static (String...)Z / ()Z are the exemption calls, and a descriptor only one twin has is that twin.
        List<String> bypassClasses = new ArrayList<>();
        if (res.containsKey("org/lsposed/hiddenapibypass/HiddenApiBypass.class")) bypassClasses.add("org/lsposed/hiddenapibypass/HiddenApiBypass");
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            String k = e.getKey();
            if (!k.endsWith(".class") || k.startsWith("org/lsposed/hiddenapibypass/") || k.startsWith("apkrun/")) continue;
            if (obfuscatedBypass(e.getValue())) bypassClasses.add(k.substring(0, k.length() - 6));
        }
        for (String bypassCls : bypassClasses) {
        boolean renamed = !bypassCls.equals("org/lsposed/hiddenapibypass/HiddenApiBypass");
        byte[] hb = res.get(bypassCls + ".class");
        int before = bypassFixed.size();
        Map<String, String> origName = new HashMap<>();
        if (hb != null) try {
            ClassNode cn = node(hb);
            for (MethodNode m : cn.methods) {
                if (renamed && (m.access & Opcodes.ACC_STATIC) != 0 && !m.name.startsWith("<")) {
                    String twin = twinByDesc(m.desc), was = m.name;
                    if (twin != null) m.name = twin;   // the twin's own name, so the code below treats it as one
                    else if (m.desc.equals("([Ljava/lang/String;)Z") || m.desc.equals("()Z")) m.name = m.name + "$HiddenApiExemptions";
                    if (!m.name.equals(was)) { origName.put(m.name + m.desc, was + " (" + twin + ")"); origName.put(m.name, was + " (" + (twin == null ? "setHiddenApiExemptions" : twin) + ")"); }
                }
                boolean init = m.name.equals("<clinit>");
                boolean ex = m.name.endsWith("HiddenApiExemptions") && m.desc.endsWith(")Z") && (m.access & Opcodes.ACC_STATIC) != 0;
                if (!renamed && !init && !ex && (m.access & Opcodes.ACC_STATIC) != 0 && !JVM_TWINS.contains(m.name + m.desc)
                        && (m.name.equals("invoke") || m.name.equals("newInstance")) && adaptTwin(m)) {
                    bypassFixed.add(m.name + m.desc); continue;   // R8 changed the parameters (dropped an unused one, ...)
                }
                if (!init && !ex && (m.access & Opcodes.ACC_STATIC) != 0 && JVM_TWINS.contains(m.name + m.desc)) {
                    // invoke, newInstance, getDeclaredMethods ...: the same thing with plain reflection (HiddenApiJvm)
                    m.instructions.clear(); m.tryCatchBlocks.clear(); m.localVariables = null;
                    Type[] at = Type.getArgumentTypes(m.desc); int slot = 0;
                    for (Type t : at) { m.instructions.add(new VarInsnNode(t.getOpcode(Opcodes.ILOAD), slot)); slot += t.getSize(); }
                    m.instructions.add(new MethodInsnNode(Opcodes.INVOKESTATIC, "apkrun/HiddenApiJvm", m.name, m.desc, false));
                    m.instructions.add(new InsnNode(Type.getReturnType(m.desc).getOpcode(Opcodes.IRETURN)));
                    m.maxStack = Math.max(slot, 2); m.maxLocals = Math.max(m.maxLocals, slot);
                    bypassFixed.add(m.name + m.desc);
                    continue;
                }
                if (!init && !ex) continue;
                m.instructions.clear(); m.tryCatchBlocks.clear(); m.localVariables = null;
                if (ex) m.instructions.add(new InsnNode(Opcodes.ICONST_1));
                m.instructions.add(new InsnNode(ex ? Opcodes.IRETURN : Opcodes.RETURN));
                m.maxStack = 1;
                bypassFixed.add(m.name);
            }
            for (MethodNode m : cn.methods)
                if ((m.access & Opcodes.ACC_STATIC) != 0 && !m.name.startsWith("<") && !bypassFixed.contains(m.name) && !bypassFixed.contains(m.name + m.desc))
                    bypassLeft.add(m.name + m.desc);
            if (bypassFixed.size() > before) {
                if (renamed) {   // back to the app's own method names: the app's callers use them
                    ClassNode orig = node(hb);
                    for (int i = 0; i < cn.methods.size(); i++) cn.methods.get(i).name = orig.methods.get(i).name;
                    for (int i = before; i < bypassFixed.size(); i++) bypassFixed.set(i, bypassCls.replace('/', '.') + "." + origName.getOrDefault(bypassFixed.get(i), bypassFixed.get(i)));
                }
                ClassWriter w = new ClassWriter(0); cn.accept(w); res.put(bypassCls + ".class", w.toByteArray());
            }
        } catch (Throwable t) { while (bypassFixed.size() > before) bypassFixed.remove(bypassFixed.size() - 1); }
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
        // 11. Android 15/16 classes: an app built for API 35+ names classes the API 34 framework here does not have
        //    (Activity.onNewIntent(Intent, ComponentCaller), CompanionDeviceService.onDevicePresenceEvent(DevicePresenceEvent)).
        //    It calls them only on newer phones, but the JVM resolves every type in a method's signature as soon as anything
        //    lists the class's methods: getDeclaredMethods threw NoClassDefFoundError android/app/ComponentCaller (Translate
        //    You's rotate scenario, F-Droid corpus 2026-12-17) and a class extending a missing one could not load at all.
        //    An empty stand-in of each such android.* class is added: an interface if the app implements it or calls it
        //    through invokeinterface, else a class with the constructors the app calls (each throws, as code that only runs
        //    on a newer phone should never get there).
        List<String> stubbed = new ArrayList<>();
        try {
            Set<String> refs = new TreeSet<>(), itfUse = new HashSet<>();
            Map<String, Set<String>> ctors = new HashMap<>();
            for (Map.Entry<String, byte[]> e : res.entrySet()) {
                if (!e.getKey().endsWith(".class")) continue;
                try {
                    ClassNode cn = node(e.getValue());
                    if (cn.interfaces != null) itfUse.addAll(cn.interfaces);
                    for (MethodNode m : cn.methods)
                        for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                            if (!(i instanceof MethodInsnNode)) continue;
                            MethodInsnNode mi = (MethodInsnNode) i;
                            if (mi.getOpcode() == Opcodes.INVOKEINTERFACE || (mi.itf && mi.getOpcode() == Opcodes.INVOKESTATIC)) itfUse.add(mi.owner);
                            if (mi.getOpcode() == Opcodes.INVOKESPECIAL && mi.name.equals("<init>"))
                                ctors.computeIfAbsent(mi.owner, k -> new TreeSet<>()).add(mi.desc);
                        }
                    new ClassReader(e.getValue()).accept(new org.objectweb.asm.commons.ClassRemapper(new ClassNode(),
                            new org.objectweb.asm.commons.Remapper() {
                                @Override public String map(String n) { if (n.startsWith("android/")) refs.add(n); return n; }
                            }), 0);
                } catch (Throwable t) { /* skip this class */ }
            }
            for (String n : refs) {
                String f = n + ".class";
                if (res.containsKey(f) || runtime.contains(f) || stubbed.size() >= 200) continue;
                if (ClassLoader.getSystemResource(f) != null) continue;
                boolean itf = itfUse.contains(n);
                ClassWriter w = new ClassWriter(ClassWriter.COMPUTE_MAXS);
                w.visit(Opcodes.V1_8, Opcodes.ACC_PUBLIC | (itf ? Opcodes.ACC_INTERFACE | Opcodes.ACC_ABSTRACT : 0), n, null,
                        "java/lang/Object", null);
                if (!itf) {
                    Set<String> ds = new TreeSet<>(ctors.getOrDefault(n, Collections.emptySet())); ds.add("()V");
                    for (String d : ds) {
                        org.objectweb.asm.MethodVisitor mv = w.visitMethod(d.equals("()V") ? Opcodes.ACC_PROTECTED : Opcodes.ACC_PUBLIC, "<init>", d, null, null);
                        mv.visitCode();
                        mv.visitVarInsn(Opcodes.ALOAD, 0);
                        mv.visitMethodInsn(Opcodes.INVOKESPECIAL, "java/lang/Object", "<init>", "()V", false);
                        mv.visitTypeInsn(Opcodes.NEW, "java/lang/UnsupportedOperationException");
                        mv.visitInsn(Opcodes.DUP);
                        mv.visitLdcInsn(n.replace('/', '.') + " is newer than the Android framework this tool runs (API 34)");
                        mv.visitMethodInsn(Opcodes.INVOKESPECIAL, "java/lang/UnsupportedOperationException", "<init>", "(Ljava/lang/String;)V", false);
                        mv.visitInsn(Opcodes.ATHROW);
                        mv.visitMaxs(0, 0); mv.visitEnd();
                    }
                }
                w.visitEnd();
                res.put(f, w.toByteArray()); stubbed.add(n);
            }
        } catch (Throwable t) { /* no stand-ins */ }
        // 12. Methods Android's libcore adds to java.* that the JVM lacks: the calls go to apkrun.LibcoreJvm
        //    (InetAddress.parseNumericAddress: NoSuchMethodError in net.stargw.fok's VPN service, 2026-12-27).
        //    Also framework calls that Robolectric's legacy graphics leaves to a native method that returns null: the calls
        //    go to apkrun.FrameworkJvm (Bitmap.createBitmap(DisplayMetrics, w, h, Config, hasAlpha, ColorSpace), which
        //    Compose's ImageBitmap uses: NullPointerException "bm is null" in app.brix, 2026-12-29).
        String[][] libcore = {
            {"java/net/InetAddress", "parseNumericAddress", "(Ljava/lang/String;)Ljava/net/InetAddress;", "apkrun/LibcoreJvm"},
            {"java/net/InetAddress", "isNumeric", "(Ljava/lang/String;)Z", "apkrun/LibcoreJvm"},
            {"android/graphics/Bitmap", "createBitmap",
             "(Landroid/util/DisplayMetrics;IILandroid/graphics/Bitmap$Config;ZLandroid/graphics/ColorSpace;)Landroid/graphics/Bitmap;",
             "apkrun/FrameworkJvm"},
        };
        List<String> libcoreFixed = new ArrayList<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            if (!e.getKey().endsWith(".class")) continue;
            boolean any = false;
            for (String[] lc : libcore) any |= contains(e.getValue(), lc[0]) && contains(e.getValue(), lc[1]);
            if (!any) continue;
            try {
                ClassNode cn = node(e.getValue()); boolean changed = false;
                for (MethodNode m : cn.methods)
                    for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                        if (!(i instanceof MethodInsnNode) || i.getOpcode() != Opcodes.INVOKESTATIC) continue;
                        MethodInsnNode mi = (MethodInsnNode) i;
                        for (String[] lc : libcore)
                            if (mi.owner.equals(lc[0]) && mi.name.equals(lc[1]) && mi.desc.equals(lc[2])) {
                                mi.owner = lc[3]; mi.itf = false; changed = true;
                            }
                    }
                if (changed) { ClassWriter w = new ClassWriter(0); cn.accept(w); e.setValue(w.toByteArray()); libcoreFixed.add(e.getKey()); }
            } catch (Throwable t) { /* keep as is */ }
        }
        // 13. EGLContext.getGL(): EGL runs outside the sandbox (harness/outside, javax.* never enters it), but Robolectric
        //    takes the one interface javax.microedition.khronos.opengles.GL in, so the app's call names a GL its class
        //    loader sees differently from EGLContext's and fails to link. The call goes to EGLContext.apkrunGL, which
        //    returns Object, when the app casts the result at once (to GL10/GL11, as every app does).
        List<String> eglFixed = new ArrayList<>();
        for (Map.Entry<String, byte[]> e : res.entrySet()) {
            if (!e.getKey().endsWith(".class") || !contains(e.getValue(), "javax/microedition/khronos/egl/EGLContext")) continue;
            try {
                ClassNode cn = node(e.getValue()); boolean changed = false;
                for (MethodNode m : cn.methods)
                    for (AbstractInsnNode i = m.instructions.getFirst(); i != null; i = i.getNext()) {
                        if (!(i instanceof MethodInsnNode) || i.getOpcode() != Opcodes.INVOKEVIRTUAL) continue;
                        MethodInsnNode mi = (MethodInsnNode) i;
                        if (!mi.name.equals("getGL") || !mi.desc.equals("()Ljavax/microedition/khronos/opengles/GL;")) continue;
                        AbstractInsnNode nx = i.getNext();
                        while (nx != null && nx.getOpcode() < 0) nx = nx.getNext();   // labels, line numbers
                        if (nx == null || nx.getOpcode() != Opcodes.CHECKCAST) continue;
                        mi.setOpcode(Opcodes.INVOKESTATIC); mi.owner = "javax/microedition/khronos/egl/EGLContext";
                        mi.name = "apkrunGL"; mi.desc = "(Ljavax/microedition/khronos/egl/EGLContext;)Ljava/lang/Object;"; mi.itf = false;
                        changed = true;
                    }
                if (changed) { ClassWriter w = new ClassWriter(0); cn.accept(w); e.setValue(w.toByteArray()); eglFixed.add(e.getKey()); }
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
                + ",\"super_interface_added\":" + superItf.size() + ",\"super_interface_examples\":" + js(superItf)
                + ",\"interface_call_fixed\":" + itfFixed.size() + ",\"interface_call_examples\":" + js(itfFixed)
                + ",\"version_bumped\":" + versionBumped.size() + ",\"version_examples\":" + js(versionBumped)
                + ",\"max_stack_fixed\":" + maxFixed.size() + ",\"max_stack_examples\":" + js(maxFixed)
                + ",\"relocated_from_kotlin\":" + moved.size() + ",\"relocated_examples\":" + js(new ArrayList<>(moved.keySet()))
                + ",\"play_services_check\":" + gmsFixed.size() + ",\"multidex_disabled\":" + js(multidexOff)
                + ",\"hidden_api_bypass\":" + !bypassFixed.isEmpty() + ",\"hidden_api_methods\":" + js(bypassFixed) + ",\"hidden_api_left\":" + js(bypassLeft)
                + ",\"constructors_added\":" + ctorAdded.size() + ",\"constructor_examples\":" + js(ctorAdded)
                + ",\"newer_framework_stubs\":" + js(stubbed)
                + ",\"libcore_calls\":" + js(libcoreFixed) + ",\"egl_getgl\":" + js(eglFixed)
                + ",\"enjarify_used\":" + !enj.isEmpty() + "}");
    }
}
