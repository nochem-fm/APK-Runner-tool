package com.example.guard;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.BatteryManager;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;

/** what the app reads from the device; called by the service and by `call` steps of scenarios/guard.json */
public class Probe {
    /** "level=41 plugged=1 status=2 current=1620000 temp=315" from the sticky battery Intent and BatteryManager */
    public static String battery(Context c) {
        Intent b = c.registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        BatteryManager bm = (BatteryManager) c.getSystemService(Context.BATTERY_SERVICE);
        int cur = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW);
        if (b == null) return "no battery intent current=" + cur;
        return "level=" + b.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) + " plugged=" + b.getIntExtra(BatteryManager.EXTRA_PLUGGED, -1)
                + " status=" + b.getIntExtra(BatteryManager.EXTRA_STATUS, -1) + " current=" + cur
                + " temp=" + b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, -1) + " charging=" + bm.isCharging();
    }

    /** runs `su -c cmd`; "exit=N out=..." */
    public static String su(String cmd) {
        try {
            Process p = new ProcessBuilder("su", "-c", cmd).redirectErrorStream(true).start();
            String out = read(p);
            return "exit=" + p.waitFor() + " out=" + out;
        } catch (Exception e) { return "error " + e; }
    }

    /** writes a script to su's stdin, as root apps do; "exit=N out=..." */
    public static String suScript(String script) {
        try {
            Process p = new ProcessBuilder("su").redirectErrorStream(true).start();
            OutputStream o = p.getOutputStream();
            try { o.write((script + "\nexit\n").getBytes("UTF-8")); o.close(); } catch (java.io.IOException ignored) { }
            String out = read(p);
            return "exit=" + p.waitFor() + " out=" + out;
        } catch (Exception e) { return "error " + e; }
    }

    static String read(Process p) throws java.io.IOException {
        BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream(), "UTF-8"));
        StringBuilder sb = new StringBuilder(); String l;
        while ((l = r.readLine()) != null) { if (sb.length() > 0) sb.append('|'); sb.append(l); }
        return sb.toString();
    }
}
