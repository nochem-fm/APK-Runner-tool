package apkrun;

import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;

/**
 * Keeps system_server alive under slow software emulation (no KVM).
 *
 * Android's Watchdog kills system_server when its main thread is blocked for 60 s ("Blocked in handler on main
 * thread"). On a TCG-emulated CPU that happens during normal boot, so the framework restarts in a loop and apps
 * cannot be installed. Before killing, Watchdog asks the registered IActivityController (the hook `monkey` uses);
 * answering >= 0 to systemNotResponding() means "keep waiting". This controller does exactly that and answers
 * every other callback with the default behaviour (activities may start, crashes are handled normally). ANRs of the
 * app under test (package written to /data/local/tmp/wdguard.target) are handled normally; ANRs of other processes
 * are waited out without a dialog (logged as ANR_DEFERRED), because the dialog would cover the app.
 *
 * Runs inside the emulator:  CLASSPATH=/data/local/tmp/wdguard.jar app_process /system/bin apkrun.WatchdogGuard
 * It re-registers when system_server restarts and prints one line per event (read by apkrun).
 * Build: javac -source 8 -target 8 -cp android.jar WatchdogGuard.java ; d2j-jar2dex ; zip classes.dex into wdguard.jar
 * Transaction codes verified against IActivityController$Stub of the API 30 image.
 */
public class WatchdogGuard extends Binder {
    static final String DESCRIPTOR = "android.app.IActivityController";

    WatchdogGuard() { attachInterface(null, DESCRIPTOR); }

    @Override
    protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) {
        if (code < 1 || code > 6) {
            try { return super.onTransact(code, data, reply, flags); } catch (Exception e) { return false; }
        }
        data.enforceInterface(DESCRIPTOR);
        int answer;
        switch (code) {
            case 1:                         // activityStarting -> allow
            case 2:                         // activityResuming -> allow
            case 3: answer = 1; break;      // appCrashed -> true = normal crash handling
            case 4:                         // appEarlyNotResponding
            case 5: {                       // appNotResponding
                // The app under test (package in TARGET_FILE): 0 = normal ANR handling, so a real ANR is reported.
                // Any other process (SystemUI, launcher, Google apps...): 1 = keep waiting without the "isn't
                // responding" dialog. Under TCG they are slow all the time and the dialog would cover the app.
                String proc = "";
                try { proc = data.readString(); } catch (Exception ignored) { }
                String target = target();
                boolean isTarget = target.length() > 0 && proc != null && proc.startsWith(target);
                answer = isTarget ? 0 : 1;
                if (code == 5) {
                    System.out.println((isTarget ? "ANR_TARGET " : "ANR_DEFERRED ") + System.currentTimeMillis() + " " + proc);
                    System.out.flush();
                }
                break;
            }
            default:                        // 6: systemNotResponding -> keep waiting instead of killing system_server
                String msg = "";
                try { msg = data.readString(); } catch (Exception ignored) { }
                System.out.println("WATCHDOG_DEFERRED " + System.currentTimeMillis() + " " + msg);
                System.out.flush();
                answer = 1;
        }
        if (reply != null) { reply.writeNoException(); reply.writeInt(answer); }
        return true;
    }

    static final String TARGET_FILE = "/data/local/tmp/wdguard.target";

    static String target() {
        try (java.io.BufferedReader r = new java.io.BufferedReader(new java.io.FileReader(TARGET_FILE))) {
            String l = r.readLine();
            return l == null ? "" : l.trim();
        } catch (Exception e) { return ""; }
    }

    static IBinder activityService() throws Exception {
        return (IBinder) Class.forName("android.os.ServiceManager").getMethod("getService", String.class).invoke(null, "activity");
    }

    static void register(IBinder am, WatchdogGuard g) throws Exception {
        Object ams = Class.forName("android.app.IActivityManager$Stub").getMethod("asInterface", IBinder.class).invoke(null, am);
        Class<?> ic = Class.forName("android.app.IActivityController");
        Object ctl = Class.forName("android.app.IActivityController$Stub").getMethod("asInterface", IBinder.class).invoke(null, g);
        ams.getClass().getMethod("setActivityController", ic, boolean.class).invoke(ams, ctl, false);
    }

    public static void main(String[] a) throws Exception {
        WatchdogGuard g = new WatchdogGuard();
        IBinder last = null;
        System.out.println("GUARD_STARTED " + System.currentTimeMillis());
        System.out.flush();
        while (true) {
            try {
                IBinder am = activityService();
                if (am != null && (am != last || !am.isBinderAlive())) {
                    register(am, g);
                    last = am;
                    System.out.println("GUARD_REGISTERED " + System.currentTimeMillis());
                    System.out.flush();
                }
            } catch (Throwable t) {
                last = null;   // activity manager not ready yet / restarting: retry
            }
            Thread.sleep(2000);
        }
    }
}
