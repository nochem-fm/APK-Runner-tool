package com.example.webview;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebView;

/** A bug on purpose: the help page it loads is not in the APK (a phone shows net::ERR_FILE_NOT_FOUND). */
public class HelpActivity extends Activity {
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        WebView w = new WebView(this);
        setContentView(w);
        w.loadUrl("file:///android_asset/help.html");
    }
}
