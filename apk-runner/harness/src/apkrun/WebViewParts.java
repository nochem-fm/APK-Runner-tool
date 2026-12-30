package apkrun;

import android.webkit.ServiceWorkerClient;
import android.webkit.ServiceWorkerController;
import android.webkit.ServiceWorkerWebSettings;
import android.webkit.WebSettings;
import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;

/**
 * ServiceWorkerController.getInstance() asks WebViewFactory for the WebView provider, which Robolectric does not have:
 * UnsupportedOperationException. Robolectric's ShadowWebView covers the WebView itself, not this. Capacitor apps call it
 * first thing in onCreate (app.solyto, dev.margani.ghest: both open on the emulator, F-Droid corpus 2026-12-30). Here a
 * controller keeps the settings and the client as a phone would; no service worker runs.
 */
@Implements(value = ServiceWorkerController.class, minSdk = 24)
public class WebViewParts {
    private static final ServiceWorkerController INSTANCE = new Controller();

    @Implementation
    protected static ServiceWorkerController getInstance() { return INSTANCE; }

    static final class Controller extends ServiceWorkerController {
        private final Settings settings = new Settings();
        volatile ServiceWorkerClient client;
        @Override public ServiceWorkerWebSettings getServiceWorkerWebSettings() { return settings; }
        @Override public void setServiceWorkerClient(ServiceWorkerClient c) { client = c; }
    }

    static final class Settings extends ServiceWorkerWebSettings {
        private int cacheMode = WebSettings.LOAD_DEFAULT;
        private boolean contentAccess = true, fileAccess = false, blockNetwork = false;
        @Override public void setCacheMode(int m) { cacheMode = m; }
        @Override public int getCacheMode() { return cacheMode; }
        @Override public void setAllowContentAccess(boolean b) { contentAccess = b; }
        @Override public boolean getAllowContentAccess() { return contentAccess; }
        @Override public void setAllowFileAccess(boolean b) { fileAccess = b; }
        @Override public boolean getAllowFileAccess() { return fileAccess; }
        @Override public void setBlockNetworkLoads(boolean b) { blockNetwork = b; }
        @Override public boolean getBlockNetworkLoads() { return blockNetwork; }
    }
}
