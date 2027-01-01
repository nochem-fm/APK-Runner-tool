package apkrun;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import org.objectweb.asm.*;

/**
 * apkrun --native: java apkrun.NativeCalls app.jar out.jar classes.txt
 * Copies app.jar with every System/Runtime load and loadLibrary call pointed at NativeBridge, and lists the classes that
 * declare native methods. A class ASM cannot read is copied as it is.
 */
public class NativeCalls {
    public static void main(String[] a) throws Exception {
        int[] calls = {0};
        Set<String> natives = new TreeSet<>();
        try (ZipFile z = new ZipFile(a[0]); ZipOutputStream o = new ZipOutputStream(new BufferedOutputStream(new FileOutputStream(a[1])))) {
            o.setLevel(1);
            for (ZipEntry e : Collections.list(z.entries())) {
                if (e.isDirectory()) continue;
                byte[] b = z.getInputStream(e).readAllBytes();
                if (e.getName().endsWith(".class")) b = rewrite(b, calls, natives);
                o.putNextEntry(new ZipEntry(e.getName())); o.write(b); o.closeEntry();
            }
        }
        Files.write(Paths.get(a[2]), natives);
        System.out.println("rewrote " + calls[0] + " library load call(s), " + natives.size() + " class(es) with native methods");
    }

    static byte[] rewrite(byte[] in, int[] calls, Set<String> natives) {
        try {
            int before = calls[0];
            ClassReader r = new ClassReader(in); ClassWriter w = new ClassWriter(r, 0);
            r.accept(new ClassVisitor(Opcodes.ASM9, w) {
                @Override public MethodVisitor visitMethod(int acc, String name, String desc, String sig, String[] ex) {
                    if ((acc & Opcodes.ACC_NATIVE) != 0) natives.add(r.getClassName().replace('/', '.'));
                    return new MethodVisitor(Opcodes.ASM9, super.visitMethod(acc, name, desc, sig, ex)) {
                        @Override public void visitMethodInsn(int op, String owner, String n, String d, boolean itf) {
                            boolean load = (n.equals("load") || n.equals("loadLibrary")) && d.equals("(Ljava/lang/String;)V");
                            if (load && op == Opcodes.INVOKESTATIC && owner.equals("java/lang/System")) {
                                calls[0]++; super.visitMethodInsn(op, "apkrun/NativeBridge", n, d, false);
                            } else if (load && op == Opcodes.INVOKEVIRTUAL && owner.equals("java/lang/Runtime")) {
                                calls[0]++; super.visitMethodInsn(Opcodes.INVOKESTATIC, "apkrun/NativeBridge", n, "(Ljava/lang/Runtime;Ljava/lang/String;)V", false);
                            } else super.visitMethodInsn(op, owner, n, d, itf);
                        }
                    };
                }
            }, 0);
            return calls[0] == before ? in : w.toByteArray();
        } catch (RuntimeException e) { return in; }
    }
}
