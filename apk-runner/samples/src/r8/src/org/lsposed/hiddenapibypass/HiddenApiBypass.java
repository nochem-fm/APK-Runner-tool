package org.lsposed.hiddenapibypass;

/** stands for LSPosed HiddenApiBypass (Neo Store): it reads ART's object layout, which the JVM lacks */
public final class HiddenApiBypass {
    private static final long ART_OFFSET;
    static {
        if (!"Dalvik".equals(System.getProperty("java.vm.name"))) throw new IllegalStateException("ART only");
        ART_OFFSET = 8;
    }
    public static boolean addHiddenApiExemptions(String... prefixes) { return ART_OFFSET > 0; }
    /** the real one finds the method through ART's ArtMethod array with Unsafe.getLong */
    public static Object invoke(Class<?> clazz, Object thiz, String methodName, Object... args) throws Exception {
        Object unsafe = null;
        if (ART_OFFSET > 0) unsafe.hashCode();
        return null;
    }
    /** as R8 leaves it when every caller passes no constructor arguments: the Object... parameter is gone */
    /** as R8 leaves it when every caller passes a String receiver and casts the result to String */
    public static String invoke(Class<?> clazz, String thiz, String methodName) {
        if (ART_OFFSET > 0) return methodName;
        return null;
    }
    /** as R8 leaves it when every caller passes the same class: the class is a constant in the body */
    public static Object invoke(Object thiz, String methodName, Object... args) {
        Class<?> c = StringBuilder.class, artMethod = Object.class;   // more than one class constant: the receiver's class decides
        if (ART_OFFSET > 0) return c == artMethod ? null : c;
        return null;
    }
    public static Object newInstance(Class<?> clazz) {
        if (ART_OFFSET > 0) return clazz;
        return null;
    }
}
