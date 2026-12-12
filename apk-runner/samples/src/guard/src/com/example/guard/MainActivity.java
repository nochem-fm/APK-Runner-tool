package com.example.guard;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.widget.CompoundButton;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    int limit = 1000;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setContentView(R.layout.main);
        final TextView status = findViewById(R.id.status);
        final TextView auto = findViewById(R.id.auto_state);
        final TextView lim = findViewById(R.id.limit_value);
        GuardService.listener = new Runnable() { public void run() { status.setText(GuardService.state); } };
        status.setText(GuardService.state);
        // only an OnCheckedChangeListener, no OnClickListener (field report 5.1)
        ((Switch) findViewById(R.id.sw_autostart)).setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            public void onCheckedChanged(CompoundButton v, boolean on) { auto.setText(on ? "autostart on" : "autostart off"); }
        });
        // starts the foreground service; the screen changes only when the service runs (5.2)
        findViewById(R.id.btn_start).setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { startForegroundService(new Intent(MainActivity.this, GuardService.class)); }
        });
        // the toast comes from a background thread after `su` answered (5.5)
        findViewById(R.id.btn_root).setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                new Thread(new Runnable() { public void run() {
                    try { Thread.sleep(300); } catch (InterruptedException ignored) { }
                    String r = Probe.su("id");
                    final String msg = r.contains("uid=0") ? "root granted" : "root denied";
                    runOnUiThread(new Runnable() { public void run() { Toast.makeText(MainActivity.this, msg, Toast.LENGTH_SHORT).show(); } });
                } }, "root-check").start();
            }
        });
        findViewById(R.id.btn_minus).setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { limit -= 100; lim.setText(limit + " mA"); }
        });
        // a link to the browser (5.8)
        findViewById(R.id.btn_link).setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.org/forum/guard"))); }
        });
    }

    @Override protected void onDestroy() { GuardService.listener = null; super.onDestroy(); }
}
