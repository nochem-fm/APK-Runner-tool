package com.google.firebase;
/** Stand-in: like the real FirebaseApp when its init provider and Play services gave it nothing. */
public class FirebaseApp {
    public static FirebaseApp getInstance() { throw new IllegalStateException("Default FirebaseApp is not initialized in this process com.example.gms."); }
}
