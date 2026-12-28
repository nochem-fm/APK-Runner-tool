package apkrun;

import android.app.Service;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.content.pm.ResolveInfo;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.UserHandle;

import org.robolectric.Robolectric;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ServiceController;
import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.util.reflector.Direct;
import org.robolectric.util.reflector.ForType;
import org.robolectric.shadows.ShadowContextImpl;

import java.util.ArrayList;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executor;

/**
 * bindService to one of the app's OWN services, as Android does it: the service is created (BIND_AUTO_CREATE), its
 * onBind runs, and the connection gets onServiceConnected(the service's name, the binder onBind returned) on the main
 * thread; onNullBinding when onBind returned null. unbindService calls onUnbind, and destroys a service that only the
 * binding kept alive.
 * Robolectric itself never runs the service: it calls onServiceConnected(null, null) unless a test set a name and a
 * binder by hand. Apps that cast the binder to their LocalBinder or read the name crashed with a null where a phone
 * passes real objects (F-Droid corpus 2026-12-13..15: 6 results in 5 apps, e.g. dankchat, clock, podcasts).
 * Bindings to other apps' services (Play services, ...) go on to Robolectric unchanged. APKRUN_NO_OWN_BIND=1 turns
 * this off.
 */
@Implements(className = ShadowContextImpl.CLASS_NAME, isInAndroidSdk = false)
public class OwnServiceBinding extends ShadowContextImpl {
    // One class shadows ContextImpl: Robolectric keeps only one shadow per class, and ActivityDisplay (1.1.33), a second
    // ContextImpl shadow listed after this one, had silently replaced it, so own-service binding was off since then.
    @RealObject private Context realContextImpl;

    /** Activity.getDisplay(): see ActivityDisplay */
    @Implementation(minSdk = 30)
    protected android.view.Display getDisplay() {
        try {
            return org.robolectric.util.reflector.Reflector.reflector(ContextImplReflector.class, realContextImpl).getDisplay();
        } catch (UnsupportedOperationException notVisual) {
            android.view.Display d = ActivityDisplay.forActivity(realContextImpl);
            if (d == null) throw notVisual;
            return d;
        }
    }

    @ForType(className = ShadowContextImpl.CLASS_NAME)
    interface ContextImplReflector {
        @Direct android.view.Display getDisplay();
    }
    /** the services running in this app's simulated process (started or bound); Harness uses the same list */
    static final List<ServiceController<? extends Service>> SERVICES = Collections.synchronizedList(new ArrayList<>());
    /** services that run only because something is bound to them (not started with startService) */
    static final Set<ServiceController<? extends Service>> BIND_ONLY = Collections.newSetFromMap(new IdentityHashMap<>());
    private static final Map<ServiceConnection, Object[]> BOUND = Collections.synchronizedMap(new IdentityHashMap<>());
    /** what happened, for the report (Harness reads and clears it) */
    static final List<String> EVENTS = Collections.synchronizedList(new ArrayList<>());

    /** a new process: no service runs yet (called before the providers and Application.onCreate) */
    static void newProcess() {
        SERVICES.clear(); BIND_ONLY.clear(); BOUND.clear(); EVENTS.clear(); UNANSWERED.clear();
    }

    /** something is still bound to it: a phone keeps it running after stopService / stopSelf, until the last unbind */
    static boolean keptByBinding(ServiceController<? extends Service> sc) {
        synchronized (BOUND) { for (Object[] o : BOUND.values()) if (o[0] == sc) { BIND_ONLY.add(sc); return true; } }
        return false;
    }

    /** the service was started (startService) too: unbinding no longer ends it */
    static void started(ServiceController<? extends Service> sc) { BIND_ONLY.remove(sc); }

    @Implementation
    @Override
    protected boolean bindService(Intent intent, ServiceConnection conn, int flags) {
        Boolean own = bindOwn(intent, conn, flags, null);
        return own != null ? own : nobody(intent, conn) ? false : super.bindService(intent, conn, flags);
    }

    @Implementation
    @Override
    protected boolean bindService(Intent intent, int flags, Executor executor, ServiceConnection conn) {
        Boolean own = bindOwn(intent, conn, flags, executor);
        return own != null ? own : nobody(intent, conn) ? false : super.bindService(intent, flags, executor, conn);
    }

    @Implementation
    @Override
    protected boolean bindServiceAsUser(Intent intent, ServiceConnection conn, int flags, UserHandle user) {
        Boolean own = bindOwn(intent, conn, flags, null);
        return own != null ? own : nobody(intent, conn) ? false : super.bindServiceAsUser(intent, conn, flags, user);
    }

    /** API 34's form with BindServiceFlags: Robolectric has no shadow for it, so it went to the real system call */
    @Implementation(minSdk = 34)
    protected boolean bindService(Intent intent, ServiceConnection conn, Context.BindServiceFlags flags) {
        int f;
        try { f = (int) (long) Context.BindServiceFlags.class.getMethod("getValue").invoke(flags); }   // hidden in the SDK stubs
        catch (ReflectiveOperationException e) { f = Context.BIND_AUTO_CREATE; }
        Boolean own = bindOwn(intent, conn, f, null);
        return own != null ? own : nobody(intent, conn) ? false : super.bindService(intent, conn, f);
    }

    @Implementation
    @Override
    protected void unbindService(ServiceConnection conn) {
        if (UNANSWERED.remove(conn)) return;   // bindService returned false: nothing to undo
        Object[] b = BOUND.remove(conn);
        if (b == null) { super.unbindService(conn); return; }
        @SuppressWarnings("unchecked") ServiceController<? extends Service> sc = (ServiceController<? extends Service>) b[0];
        if (sc == null) return;   // bound without BIND_AUTO_CREATE to a service that never ran
        synchronized (BOUND) { for (Object[] o : BOUND.values()) if (o[0] == sc) return; }   // still bound by another connection
        try { sc.get().onUnbind((Intent) b[1]); } catch (Throwable t) { EVENTS.add("ERROR in onUnbind of " + sc.get().getClass().getName() + ": " + t); }
        if (BIND_ONLY.remove(sc)) {
            SERVICES.remove(sc);
            sc.destroy();
            EVENTS.add("service unbound and destroyed (nothing else kept it running): " + sc.get().getClass().getName());
        }
    }

    /** connections whose bindService found no service (returned false) */
    private static final Set<ServiceConnection> UNANSWERED = Collections.newSetFromMap(new IdentityHashMap<>());

    /**
     * A binding to another app's service that no installed package provides. A phone's bindService returns false and
     * never calls the connection; Robolectric returned true and called onServiceConnected(null, null), so code that
     * reads the ComponentName crashed (fr.kanis.foldio's MainActivity: NPE on getPackageName, 2026-12-27; it opens on
     * the emulator).
     */
    private static boolean nobody(Intent intent, ServiceConnection conn) {
        if (intent == null || conn == null || System.getenv("APKRUN_NO_OWN_BIND") != null) return false;
        try {
            android.content.pm.PackageManager pm = RuntimeEnvironment.getApplication().getPackageManager();
            boolean none;
            if (intent.getComponent() != null) {
                try { pm.getServiceInfo(intent.getComponent(), android.content.pm.PackageManager.MATCH_DISABLED_COMPONENTS); none = false; }
                catch (android.content.pm.PackageManager.NameNotFoundException e) { none = true; }
            } else {
                List<ResolveInfo> r = pm.queryIntentServices(intent, 0);
                none = r == null || r.isEmpty();
            }
            if (!none) return false;
            UNANSWERED.add(conn);
            EVENTS.add("bindService to " + (intent.getComponent() != null ? intent.getComponent().flattenToShortString()
                    : (intent.getPackage() != null ? intent.getPackage() + " " : "") + intent.getAction())
                    + ": no installed app provides it, so (as on a phone) bindService returned false and no connection comes");
            return true;
        } catch (Throwable t) { return false; }
    }

    /** null: not one of this app's services (Robolectric's own handling goes on) */
    private Boolean bindOwn(Intent intent, ServiceConnection conn, int flags, Executor executor) {
        if (intent == null || conn == null || System.getenv("APKRUN_NO_OWN_BIND") != null) return null;
        Class<? extends Service> cls = ownService(intent);
        if (cls == null) return null;
        String pkg = RuntimeEnvironment.getApplication().getPackageName();
        ComponentName cn = new ComponentName(pkg, cls.getName());
        if (running(cls) == null && (flags & Context.BIND_AUTO_CREATE) == 0) {
            // a phone connects only once something starts the service; nothing does here
            EVENTS.add("bindService to " + cls.getName() + " without BIND_AUTO_CREATE: the service is not running, so (as on a phone) no connection yet");
            BOUND.put(conn, new Object[]{null, intent});
            return true;
        }
        // as on a phone, bindService only asks: the service is created, bound and connected later on the main thread.
        // Doing it inside bindService runs the service's onCreate inside the caller (LittleRelay: a Hilt singleton
        // binds in its constructor and the service injects that same singleton: "Scoped provider was invoked recursively").
        Object[] entry = new Object[]{null, new Intent(intent)};
        BOUND.put(conn, entry);
        Intent copy = new Intent(intent);
        Runnable connect = () -> {
            if (BOUND.get(conn) != entry) return;   // unbound before it connected
            ServiceController<? extends Service> sc = running(cls);
            if (sc == null) {
                sc = Robolectric.buildService(cls, new Intent(copy));
                SERVICES.add(sc); BIND_ONLY.add(sc);
                entry[0] = sc;
                sc.create();
            }
            entry[0] = sc;
            IBinder binder = sc.get().onBind(new Intent(copy));
            EVENTS.add("service bound by the app: " + cls.getName() + " -> onBind returned " + (binder == null ? "null (onNullBinding)" : binder.getClass().getName()));
            Runnable deliver = binder == null ? () -> conn.onNullBinding(cn) : () -> conn.onServiceConnected(cn, binder);
            if (executor != null) executor.execute(deliver); else deliver.run();
        };
        new Handler(Looper.getMainLooper()).post(connect);
        return true;
    }

    private static ServiceController<? extends Service> running(Class<? extends Service> cls) {
        ServiceController<? extends Service> sc = null;
        synchronized (SERVICES) { for (ServiceController<? extends Service> x : SERVICES) if (x.get().getClass() == cls) sc = x; }
        return sc;
    }

    static Class<? extends Service> ownService(Intent in) {
        try {
            Context app = RuntimeEnvironment.getApplication();
            String pkg = app.getPackageName(), c;
            if (in.getComponent() != null) {
                if (!pkg.equals(in.getComponent().getPackageName())) return null;
                c = in.getComponent().getClassName();
            } else {
                if (in.getPackage() != null && !pkg.equals(in.getPackage())) return null;
                List<ResolveInfo> r = app.getPackageManager().queryIntentServices(new Intent(in).setPackage(pkg), 0);
                if (r == null || r.isEmpty()) return null;
                c = r.get(0).serviceInfo.name;
            }
            Class<?> k = Class.forName(c, false, app.getClassLoader());
            return Service.class.isAssignableFrom(k) ? k.asSubclass(Service.class) : null;
        } catch (Throwable t) { return null; }
    }
}
