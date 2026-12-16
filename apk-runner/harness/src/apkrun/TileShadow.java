package apkrun;

import android.app.PendingIntent;
import android.content.Intent;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.shadow.api.Shadow;
import org.robolectric.shadows.ShadowService;

/**
 * Robolectric's ShadowTileService is not a ShadowService, while Service's own shadowed methods (onDestroy, stopSelf,
 * startForeground) cast the shadow to ShadowService. Every Quick Settings tile therefore crashed when it was closed:
 * "ClassCastException: Cannot cast ShadowTileService to ShadowService" in TileService.onDestroy (F-Droid corpus
 * 2026-12-13..15: 14 results in 7 apps, e.g. clipboardcleaner, powerapp). This shadow is a ShadowService with the same
 * tile behaviour as Robolectric's: a tile object to update, unlockAndRun runs at once (the phone is unlocked),
 * startActivityAndCollapse starts the activity. On a phone the system's Quick Settings panel holds the tile.
 */
@Implements(value = TileService.class, minSdk = 24)
public class TileShadow extends ShadowService {
    @RealObject private TileService realTile;
    private Tile tile;
    private boolean locked;

    @Implementation
    protected final Tile getQsTile() {
        if (tile == null) {
            tile = Shadow.newInstanceOf(Tile.class);
            // the system fills a new tile from the manifest (the service's label), state inactive
            tile.setState(Tile.STATE_INACTIVE);
            CharSequence label = null;
            android.content.pm.PackageManager pm = null;
            try {
                pm = realTile.getApplicationContext().getPackageManager();
                android.content.pm.ServiceInfo si = pm.getServiceInfo(new android.content.ComponentName(realTile.getApplicationContext().getPackageName(), realTile.getClass().getName()), 0);
                label = si.loadLabel(pm);
            } catch (Throwable ignored) { }
            // a service without its own label shows the app's, as on a phone
            if ((label == null || label.length() == 0) && pm != null)
                try { label = pm.getApplicationLabel(realTile.getApplicationContext().getApplicationInfo()); } catch (Throwable ignored) { }
            tile.setLabel(label);
        }
        return tile;
    }

    @Implementation
    protected final void unlockAndRun(Runnable r) {
        locked = false;
        if (r != null) r.run();
    }

    @Implementation
    protected void startActivityAndCollapse(Intent intent) {
        realTile.startActivity(intent);
    }

    /** API 34: the PendingIntent form; the system sends it. Here it is sent the same way an app sends one. */
    @Implementation(minSdk = 34)
    protected void startActivityAndCollapse(PendingIntent pi) {
        try { pi.send(); } catch (PendingIntent.CanceledException ignored) { }
    }

    @Implementation
    protected boolean isLocked() { return locked; }

    /** a phone without a secure lock screen (the system answers this through IQSService, which is null here) */
    @Implementation
    protected boolean isSecure() { return false; }

    public void setLocked(boolean l) { locked = l; }
}
