package com.example.gms;
public class PushActivity extends android.app.Activity {
    protected void onCreate(android.os.Bundle b) { super.onCreate(b); setContentView(R.layout.main); com.google.firebase.FirebaseApp.getInstance(); }
}
