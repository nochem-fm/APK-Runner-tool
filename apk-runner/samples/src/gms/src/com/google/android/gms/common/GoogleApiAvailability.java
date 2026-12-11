package com.google.android.gms.common;
public class GoogleApiAvailability extends GoogleApiAvailabilityLight {
    private static final GoogleApiAvailability I = new GoogleApiAvailability();
    public static GoogleApiAvailability getInstance() { return I; }
}
