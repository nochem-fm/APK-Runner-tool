package com.example.sim;
import android.content.Context;
public class Probe {
  public static String root() throws Exception {
    Process p = Runtime.getRuntime().exec(new String[]{"su","-c","id"});
    java.io.BufferedReader r = new java.io.BufferedReader(new java.io.InputStreamReader(p.getInputStream()));
    String l = r.readLine(); p.waitFor(); return l;
  }
  public static String dangerous() throws Exception {
    Process p = Runtime.getRuntime().exec(new String[]{"su","-c","iptables -A OUTPUT -m owner --uid-owner 10123 -j DROP"}); p.waitFor(); return "exit="+p.exitValue();
  }
  public static String telephony(Context c) {
    android.telephony.TelephonyManager t=(android.telephony.TelephonyManager)c.getSystemService(Context.TELEPHONY_SERVICE);
    return t.getNetworkOperatorName()+"|"+t.getLine1Number();
  }
  public static String online(Context c) {
    android.net.ConnectivityManager cm=(android.net.ConnectivityManager)c.getSystemService(Context.CONNECTIVITY_SERVICE);
    android.net.NetworkInfo n=cm.getActiveNetworkInfo(); return n!=null && n.isConnected() ? "online:type"+n.getType() : "offline";
  }
  public static String ir(Context c) {
    android.hardware.ConsumerIrManager ir=(android.hardware.ConsumerIrManager)c.getSystemService(Context.CONSUMER_IR_SERVICE);
    return "ir="+ir.hasIrEmitter();
  }
  /** no sim_* step sets these: Robolectric's own simulation answers (the report lists them as FAKE ANSWERS) */
  public static String device(Context c) {
    android.telephony.TelephonyManager t=(android.telephony.TelephonyManager)c.getSystemService(Context.TELEPHONY_SERVICE);
    android.location.LocationManager lm=(android.location.LocationManager)c.getSystemService(Context.LOCATION_SERVICE);
    return "sim="+t.getSimState()+" gps="+lm.getLastKnownLocation(android.location.LocationManager.GPS_PROVIDER);
  }
}
