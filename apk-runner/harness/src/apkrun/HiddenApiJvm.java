package apkrun;

import java.lang.reflect.*;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/**
 * What LSPosed HiddenApiBypass does on a phone, done with plain reflection: the library reaches Android's hidden
 * methods by reading ART's own objects through Unsafe, which the JVM does not have (Neo Store 2026-12-12: its
 * Application called HiddenApiBypass.invoke and died with "Unsafe.getLong ... is null"). Robolectric's Android has
 * the hidden methods as ordinary ones, and the JVM has no hidden-API limits, so reflection gets the same result.
 * JarFix (pass 8b) makes each of the app's HiddenApiBypass methods that has a twin here call it.
 */
public final class HiddenApiJvm {
    private HiddenApiJvm() {}

    static boolean fits(Class<?>[] ps, Object[] args) {
        if (ps.length != (args == null ? 0 : args.length)) return false;
        for (int i = 0; i < ps.length; i++) {
            Object a = args[i];
            Class<?> p = ps[i];
            if (a == null) { if (p.isPrimitive()) return false; continue; }
            if (p.isPrimitive()) p = box(p);
            if (!p.isInstance(a)) return false;
        }
        return true;
    }

    static Class<?> box(Class<?> p) {
        if (p == int.class) return Integer.class; if (p == long.class) return Long.class;
        if (p == boolean.class) return Boolean.class; if (p == byte.class) return Byte.class;
        if (p == char.class) return Character.class; if (p == short.class) return Short.class;
        if (p == float.class) return Float.class; if (p == double.class) return Double.class;
        return Void.class;
    }

    /** the receiver's class, for an invoke whose class argument R8 removed (Object.class when there is no receiver) */
    public static Class<?> classOf(Object thiz) { return thiz == null ? Object.class : thiz.getClass(); }

    public static Object invoke(Class<?> clazz, Object thiz, String methodName, Object... args)
            throws NoSuchMethodException, InvocationTargetException, IllegalAccessException {
        // VMRuntime.setHiddenApiExemptions and friends: the JVM has no hidden-API limits, so there is nothing to lift
        if (methodName != null && methodName.endsWith("HiddenApiExemptions")) return null;
        for (Class<?> c = clazz; c != null; c = c.getSuperclass())
            for (Method m : c.getDeclaredMethods())
                if (m.getName().equals(methodName) && Modifier.isStatic(m.getModifiers()) == (thiz == null)
                        && fits(m.getParameterTypes(), args)) {
                    m.setAccessible(true);
                    return m.invoke(thiz, args);
                }
        throw new NoSuchMethodException(clazz.getName() + "." + methodName);
    }

    public static Object newInstance(Class<?> clazz, Object... initargs)
            throws NoSuchMethodException, InvocationTargetException, IllegalAccessException, InstantiationException {
        for (Constructor<?> k : clazz.getDeclaredConstructors())
            if (fits(k.getParameterTypes(), initargs)) { k.setAccessible(true); return k.newInstance(initargs); }
        throw new NoSuchMethodException(clazz.getName() + ".<init>");
    }

    public static List<Executable> getDeclaredMethods(Class<?> clazz) {
        List<Executable> l = new ArrayList<>(Arrays.asList(clazz.getDeclaredMethods()));
        l.addAll(Arrays.asList(clazz.getDeclaredConstructors()));
        return l;
    }

    public static Method getDeclaredMethod(Class<?> clazz, String methodName, Class<?>... parameterTypes) throws NoSuchMethodException {
        Method m = clazz.getDeclaredMethod(methodName, parameterTypes); m.setAccessible(true); return m;
    }

    public static Constructor<?> getDeclaredConstructor(Class<?> clazz, Class<?>... parameterTypes) throws NoSuchMethodException {
        Constructor<?> k = clazz.getDeclaredConstructor(parameterTypes); k.setAccessible(true); return k;
    }

    static List<Field> fields(Class<?> clazz, boolean statics) {
        List<Field> l = new ArrayList<>();
        for (Field f : clazz.getDeclaredFields()) if (Modifier.isStatic(f.getModifiers()) == statics) l.add(f);
        return l;
    }
    public static List<Field> getInstanceFields(Class<?> clazz) { return fields(clazz, false); }
    public static List<Field> getStaticFields(Class<?> clazz) { return fields(clazz, true); }
}
