package android.app.future;

import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

/** stands for a class only a newer Android has: the app's own copy fails on this one, as the real ones do */
public abstract class NewerService extends Service {
    static { if (System.getProperty("java.vendor") != null) throw new IllegalStateException("only on a newer Android"); }
    @Override public IBinder onBind(Intent i) { return null; }
}
