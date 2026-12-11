package com.example.launcher;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.LauncherActivityInfo;
import android.content.pm.LauncherApps;
import android.os.Bundle;
import android.os.Process;
import android.widget.TextView;
import java.util.List;

/** Fails the way a launcher fails when the device has no app list: an empty getActivityList() or a null resolveActivity(). */
public class Home extends Activity {
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        LauncherApps la = (LauncherApps) getSystemService(Context.LAUNCHER_APPS_SERVICE);
        List<LauncherActivityInfo> all = la.getActivityList(null, Process.myUserHandle());
        if (all.isEmpty()) throw new IllegalStateException("LauncherApps.getActivityList is empty");
        Intent own = getPackageManager().getLaunchIntentForPackage(getPackageName());
        LauncherActivityInfo me = la.resolveActivity(own, Process.myUserHandle());
        if (me == null) throw new IllegalStateException("LauncherApps.resolveActivity returned null");
        StringBuilder s = new StringBuilder(all.size() + " apps\n");
        for (LauncherActivityInfo i : all) s.append(i.getLabel()).append(" (").append(i.getComponentName().getShortClassName()).append(")\n");
        if (!la.isActivityEnabled(me.getComponentName(), Process.myUserHandle())) throw new IllegalStateException("own activity not enabled");
        TextView t = new TextView(this);
        t.setText(s);
        setContentView(t);
    }
}
