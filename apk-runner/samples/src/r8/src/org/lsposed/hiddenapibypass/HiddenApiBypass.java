package org.lsposed.hiddenapibypass;

/** stands for LSPosed HiddenApiBypass (Neo Store): its static initialiser reads ART's object layout, which the JVM lacks */
public final class HiddenApiBypass {
    private static final long ART_OFFSET;
    static {
        if (!"Dalvik".equals(System.getProperty("java.vm.name"))) throw new IllegalStateException("ART only");
        ART_OFFSET = 8;
    }
    public static boolean addHiddenApiExemptions(String... prefixes) { return ART_OFFSET > 0; }
}
