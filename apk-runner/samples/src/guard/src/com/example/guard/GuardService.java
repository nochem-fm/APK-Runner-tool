package com.example.guard;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

/** foreground service: reads the battery, asks su for the charging limit, tells the screen */
public class GuardService extends Service {
    public static volatile String state = "stopped";
    public static volatile int starts = 0;
    static Runnable listener;

    @Override public void onCreate() {
        super.onCreate();
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        nm.createNotificationChannel(new NotificationChannel("guard", "Guard", NotificationManager.IMPORTANCE_LOW));
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        starts++;
        if (intent != null && "STOP".equals(intent.getAction())) { stopSelf(); return START_NOT_STICKY; }
        startForeground(1, new Notification.Builder(this, "guard").setContentTitle("Guard").setSmallIcon(android.R.drawable.stat_sys_warning).build());
        final String bat = Probe.battery(this);
        state = "running " + bat;
        notifyScreen();
        new Thread(new Runnable() { public void run() {
            String r = Probe.su("cat /sys/class/power_supply/battery/constant_charge_current_max");
            String s;
            if (r.startsWith("exit=0 out=") && r.length() > "exit=0 out=".length()) s = "LIMITED max=" + r.substring("exit=0 out=".length());
            else if (r.startsWith("exit=0")) s = "FAILED no sysfs node";
            else s = "MONITOR ONLY no root";
            state = s + " " + bat;
            new Handler(Looper.getMainLooper()).post(new Runnable() { public void run() { notifyScreen(); } });
        } }, "guard-root").start();
        return START_STICKY;
    }

    static void notifyScreen() { if (listener != null) listener.run(); }

    @Override public void onDestroy() { state = "stopped"; notifyScreen(); super.onDestroy(); }

    @Override public IBinder onBind(Intent intent) { return null; }
}
