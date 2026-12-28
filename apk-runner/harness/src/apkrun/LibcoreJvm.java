package apkrun;

import java.net.InetAddress;
import java.util.regex.Pattern;

/**
 * Methods Android's libcore adds to java.* classes that the JVM does not have. JarFix 12 points the app's calls here.
 * InetAddress.parseNumericAddress (hidden on Android, used by apps for years): the firewall app NetGuard-style
 * net.stargw.fok crashed in its VPN service with NoSuchMethodError (F-Droid corpus 2026-12-27).
 */
public final class LibcoreJvm {
    private LibcoreJvm() { }

    private static final Pattern V4 = Pattern.compile("(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)(\\.(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)){3}");
    private static final Pattern V6 = Pattern.compile("[0-9A-Fa-f:.]+(%[\\w.]+)?");

    /** Android: "Returns true if the string is a valid numeric IPv4 or IPv6 address" */
    public static boolean isNumeric(String s) {
        if (s == null || s.isEmpty()) return false;
        if (V4.matcher(s).matches()) return true;
        return s.indexOf(':') >= 0 && V6.matcher(s).matches();
    }

    /** Android: parses a numeric address without any name lookup; IllegalArgumentException otherwise */
    public static InetAddress parseNumericAddress(String s) {
        String a = s != null && s.startsWith("[") && s.endsWith("]") && s.indexOf(':') >= 0 ? s.substring(1, s.length() - 1) : s;
        if (!isNumeric(a)) throw new IllegalArgumentException("Not a numeric address: " + s);
        try { return InetAddress.getByName(a); }
        catch (java.net.UnknownHostException e) { throw new IllegalArgumentException("Not a numeric address: " + s, e); }
    }
}
