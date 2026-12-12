package com.google.android.gms.common;
/** Stand-in with the real library's names: Play services app installed (else SERVICE_MISSING 1) and signed by Google (else SERVICE_INVALID 9). */
public class GoogleApiAvailabilityLight {
    public int isGooglePlayServicesAvailable(android.content.Context c) { return isGooglePlayServicesAvailable(c, 12451000); }
    public int isGooglePlayServicesAvailable(android.content.Context c, int min) {
        try { c.getPackageManager().getPackageInfo("com.google.android.gms", 64); } catch (Exception e) { return 1; }
        return 9;   // the simulator's package carries no Google signature
    }
}
