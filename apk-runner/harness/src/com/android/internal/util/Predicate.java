package com.android.internal.util;

/**
 * A hidden framework interface that Android 14's framework still has (apps targeting old SDKs may use it) but that
 * Robolectric's android-all jar for API 34 lacks. ACRA 4.x (org.acra.util.IOUtils) implements it, so an app that starts
 * ACRA in attachBaseContext died before any scenario with NoClassDefFoundError (GPS Trailer / com.rareventure.gps2,
 * F-Droid corpus 2026-12-13: 0 of 32, while the emulator opened its main screen). Same shape as the framework's.
 */
public interface Predicate<T> {
    boolean apply(T t);
}
