package com.example.gms;
public class MainActivity extends android.app.Activity {
    protected void onCreate(android.os.Bundle b) {
        super.onCreate(b); setContentView(R.layout.main);
        int r = com.google.android.gms.common.GoogleApiAvailability.getInstance().isGooglePlayServicesAvailable(this);
        String v;
        try { v = "" + getPackageManager().getPackageInfo("com.google.android.gms", 0).versionCode; } catch (Exception e) { v = "none"; }
        ((android.widget.TextView) findViewById(R.id.status)).setText(r == 0 ? "Play services ready " + v : "Play services missing (" + r + ")");
    }
}
