import java.nio.file.*;
import java.util.*;
import org.objectweb.asm.*;

/**
 * Build helper for samples that imitate R8 output: removes the listed constructors from compiled classes, as R8 does
 * with a constructor that only calls its superclass's, while the calls to them stay (ART resolves them upward).
 * usage: java -cp asm.jar:. StripInit CLASSES_DIR LIST   (LIST lines: com/example/Foo <init>()V)
 */
public class StripInit {
    public static void main(String[] a) throws Exception {
        for (String line : Files.readAllLines(Paths.get(a[1]))) {
            String[] p = line.trim().split("\\s+");
            if (p.length < 2) continue;
            Path f = Paths.get(a[0], p[0] + ".class");
            ClassReader cr = new ClassReader(Files.readAllBytes(f));
            ClassWriter w = new ClassWriter(0);
            cr.accept(new ClassVisitor(Opcodes.ASM9, w) {
                @Override public MethodVisitor visitMethod(int acc, String n, String d, String s, String[] e) {
                    return (n + d).equals(p[1]) ? null : super.visitMethod(acc, n, d, s, e);
                }
            }, 0);
            Files.write(f, w.toByteArray());
            System.out.println("stripped " + p[0] + "." + p[1]);
        }
    }
}
