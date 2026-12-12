package com.example.webview;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;

/** A bug on purpose: the page's "save" button calls a bridge method that crashes on an empty name. The page is inline
 *  HTML (loadDataWithBaseURL), so the harness reads it from the string the app passed. */
public class InlineActivity extends Activity {
    public static class Store {
        @JavascriptInterface public void save(String name) {
            if (name.isEmpty()) throw new IllegalArgumentException("empty name");
        }
        @JavascriptInterface public int count(int n) { return n + 1; }
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        WebView w = new WebView(this);
        setContentView(w);
        w.getSettings().setJavaScriptEnabled(true);
        w.addJavascriptInterface(new Store(), "Store");
        String html = "<html><body><button onclick=\"Store.save('')\">שמור</button>"
                + "<button onclick=\"Store.count(41)\">ספור</button>"
                + "<button onclick=\"Store.save(document.title)\">שמור כותרת</button></body></html>";
        w.loadDataWithBaseURL("https://example.org/", html, "text/html", "utf-8", null);
    }
}
