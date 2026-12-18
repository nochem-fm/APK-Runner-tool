package apkrun;

import android.content.ClipData;
import android.os.IBinder;
import java.lang.reflect.Method;

/**
 * Puts text on the emulator's clipboard, so `apkrun android run --scenarios` can type any text (Hebrew too) into a
 * field: it taps the field, sets the clipboard and sends KEYCODE_PASTE. `adb shell input text` only types ASCII.
 *
 * Runs inside the emulator as the shell user:
 *   CLASSPATH=/data/local/tmp/wdguard.jar app_process /system/bin apkrun.SetClip <base64 of the UTF-8 text>
 * The text comes in base64 so the shell never changes quotes, spaces or non-ASCII letters.
 * IClipboard is a hidden interface, so it is reached by reflection; the number of parameters of setPrimaryClip
 * differs by Android version (28: 2, 29-30: 3, 31-33: 4, 34+: 5) and is matched here.
 * Built into wdguard.jar by build_wdguard.sh, together with WatchdogGuard.
 */
public class SetClip {
    public static void main(String[] args) throws Exception {
        String text = new String(android.util.Base64.decode(args.length > 0 ? args[0] : "", 0), "UTF-8");
        IBinder b = (IBinder) Class.forName("android.os.ServiceManager").getMethod("getService", String.class).invoke(null, "clipboard");
        Object cb = Class.forName("android.content.IClipboard$Stub").getMethod("asInterface", IBinder.class).invoke(null, b);
        ClipData clip = ClipData.newPlainText("apkrun", text);
        for (Method m : cb.getClass().getMethods()) {
            if (!m.getName().equals("setPrimaryClip")) continue;
            int n = m.getParameterTypes().length;
            if (n == 2) m.invoke(cb, clip, "com.android.shell");
            else if (n == 3) m.invoke(cb, clip, "com.android.shell", 0);
            else if (n == 4) m.invoke(cb, clip, "com.android.shell", null, 0);
            else if (n == 5) m.invoke(cb, clip, "com.android.shell", null, 0, 0);
            else continue;
            System.out.println("CLIP_SET " + text.length());
            return;
        }
        System.out.println("CLIP_FAILED no setPrimaryClip with 2-5 parameters");
        System.exit(1);
    }
}
