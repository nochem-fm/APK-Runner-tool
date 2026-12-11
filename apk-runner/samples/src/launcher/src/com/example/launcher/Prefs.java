package com.example.launcher;

import android.app.Activity;
import android.os.Bundle;
import android.widget.TextView;

public class Prefs extends Activity {
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        TextView t = new TextView(this);
        t.setText("settings");
        setContentView(t);
    }
}
