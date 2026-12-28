package android.util;

/**
 * android.util.Log for code that runs OUTSIDE Robolectric's sandbox, where only the API stub (android-34.jar) exists
 * and every method throws "RuntimeException: Stub!". A JDK service can load an app class with the system class loader:
 * MAXS hands java.util.logging a Handler that calls Log.println, LogManager loads it outside the sandbox and the app
 * never started (MAXS ContactsRead and Bluetooth, F-Droid corpus 2026-12-17/27). Inside the sandbox Robolectric's own
 * Log is used; this class comes before the stub on the class path only. It writes to stderr, as a log line.
 */
public final class Log {
    public static final int VERBOSE = 2, DEBUG = 3, INFO = 4, WARN = 5, ERROR = 6, ASSERT = 7;
    private static final String L = "VVVDIWEA";
    private Log() { }

    public static int println(int priority, String tag, String msg) {
        char p = priority >= 0 && priority < L.length() ? L.charAt(priority) : '?';
        System.err.println(p + "/" + tag + ": " + msg);
        return msg == null ? 0 : msg.length();
    }
    private static int p(int pr, String tag, String msg, Throwable tr) {
        return println(pr, tag, tr == null ? msg : msg + "\n" + getStackTraceString(tr));
    }
    public static int v(String t, String m) { return p(VERBOSE, t, m, null); }
    public static int v(String t, String m, Throwable e) { return p(VERBOSE, t, m, e); }
    public static int d(String t, String m) { return p(DEBUG, t, m, null); }
    public static int d(String t, String m, Throwable e) { return p(DEBUG, t, m, e); }
    public static int i(String t, String m) { return p(INFO, t, m, null); }
    public static int i(String t, String m, Throwable e) { return p(INFO, t, m, e); }
    public static int w(String t, String m) { return p(WARN, t, m, null); }
    public static int w(String t, String m, Throwable e) { return p(WARN, t, m, e); }
    public static int w(String t, Throwable e) { return p(WARN, t, "", e); }
    public static int e(String t, String m) { return p(ERROR, t, m, null); }
    public static int e(String t, String m, Throwable e) { return p(ERROR, t, m, e); }
    public static int wtf(String t, String m) { return p(ASSERT, t, m, null); }
    public static int wtf(String t, Throwable e) { return p(ASSERT, t, "", e); }
    public static int wtf(String t, String m, Throwable e) { return p(ASSERT, t, m, e); }
    public static boolean isLoggable(String tag, int level) { return level >= INFO; }
    public static String getStackTraceString(Throwable tr) {
        if (tr == null) return "";
        java.io.StringWriter sw = new java.io.StringWriter();
        tr.printStackTrace(new java.io.PrintWriter(sw));
        return sw.toString();
    }
}
