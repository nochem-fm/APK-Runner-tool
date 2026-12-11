package apkrun;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.ApplicationInfo;
import android.content.pm.LauncherActivityInfo;
import android.content.pm.LauncherApps;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.UserHandle;

import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.shadows.ShadowLauncherApps;

import java.lang.reflect.Constructor;
import java.util.ArrayList;
import java.util.List;

/**
 * A phone's LauncherApps knows every app with a launcher icon. Robolectric's knows only what a test added by hand, so
 * a home-screen app saw an empty app list and a null resolveActivity(): Nova Launcher 9.0.6 (2026-12-11) failed 10
 * screens with a null LauncherActivityInfo. When nothing was added by hand, answer from the PackageManager, which
 * knows the app under test from its manifest. Hand-added entries still win, so nothing changes for code that used them.
 */
@Implements(LauncherApps.class)
public class LauncherState extends ShadowLauncherApps {

    private static PackageManager pm() { return RuntimeEnvironment.getApplication().getPackageManager(); }

    @Implementation
    @Override
    protected List<LauncherActivityInfo> getActivityList(String packageName, UserHandle user) {
        List<LauncherActivityInfo> added = super.getActivityList(packageName, user);
        if (added != null && !added.isEmpty()) return added;
        Intent main = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        if (packageName != null) main.setPackage(packageName);
        List<LauncherActivityInfo> out = new ArrayList<>();
        for (ResolveInfo ri : pm().queryIntentActivities(main, 0)) {
            LauncherActivityInfo i = make(ri.activityInfo, user);
            if (i != null) out.add(i);
        }
        return out;
    }

    @Implementation
    protected LauncherActivityInfo resolveActivity(Intent intent, UserHandle user) {
        ActivityInfo ai = null;
        try {
            ResolveInfo ri = pm().resolveActivity(intent, 0);
            if (ri != null) ai = ri.activityInfo;
            if (ai == null && intent.getComponent() != null) ai = pm().getActivityInfo(intent.getComponent(), 0);
        } catch (Throwable ignored) { }
        return ai == null ? null : make(ai, user);
    }

    @Implementation
    @Override
    protected boolean isActivityEnabled(ComponentName component, UserHandle user) {
        if (super.isActivityEnabled(component, user)) return true;
        try { return pm().getActivityInfo(component, 0).isEnabled(); } catch (Throwable t) { return false; }
    }

    @Implementation
    @Override
    protected boolean isPackageEnabled(String packageName, UserHandle user) {
        if (super.isPackageEnabled(packageName, user)) return true;
        try { return pm().getApplicationInfo(packageName, 0).enabled; } catch (Throwable t) { return false; }
    }

    @Implementation
    @Override
    protected ApplicationInfo getApplicationInfo(String packageName, int flags, UserHandle user) throws PackageManager.NameNotFoundException {
        try { return super.getApplicationInfo(packageName, flags, user); }
        catch (PackageManager.NameNotFoundException e) { return pm().getApplicationInfo(packageName, flags); }
    }

    /** LauncherActivityInfo has no public constructor, and its hidden one changed in Android 12 (S). */
    static LauncherActivityInfo make(ActivityInfo ai, UserHandle user) {
        Context ctx = RuntimeEnvironment.getApplication();
        try {
            Constructor<LauncherActivityInfo> c = LauncherActivityInfo.class.getDeclaredConstructor(Context.class, ActivityInfo.class, UserHandle.class);
            c.setAccessible(true);
            return c.newInstance(ctx, ai, user);   // up to Android 11
        } catch (NoSuchMethodException ignored) {
        } catch (Throwable t) { return null; }
        try {
            Class<?> internal = Class.forName("android.content.pm.LauncherActivityInfoInternal");
            Class<?> states = Class.forName("android.content.pm.IncrementalStatesInfo");
            Object st = states.getConstructor(boolean.class, float.class, long.class).newInstance(false, 1f, 0L);
            Object in = null;
            for (Constructor<?> k : internal.getConstructors()) {
                Class<?>[] p = k.getParameterTypes();
                if (p.length == 3 && p[0] == ActivityInfo.class) in = k.newInstance(ai, st, user);
                else if (p.length == 4 && p[0] == ActivityInfo.class && p[3] == boolean.class) in = k.newInstance(ai, st, user, false);
                if (in != null) break;
            }
            if (in == null) return null;
            Constructor<LauncherActivityInfo> c = LauncherActivityInfo.class.getDeclaredConstructor(Context.class, internal);
            c.setAccessible(true);
            return c.newInstance(ctx, in);
        } catch (Throwable t) { return null; }
    }
}
