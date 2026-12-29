package apkrun;

import android.graphics.Bitmap;
import android.graphics.ColorSpace;
import android.util.DisplayMetrics;

/**
 * Framework calls that Robolectric's legacy graphics mode does not shadow, so they reach a native method that returns
 * null. JarFix 12 points the app's calls here. Under native graphics (--screens) the real method runs.
 */
public final class FrameworkJvm {
    private FrameworkJvm() { }

    static boolean nativeGraphics() {
        try {
            return org.robolectric.config.ConfigurationRegistry.get(org.robolectric.annotation.GraphicsMode.Mode.class)
                    == org.robolectric.annotation.GraphicsMode.Mode.NATIVE;
        } catch (Throwable t) {
            return Boolean.getBoolean("apkrun.screens");
        }
    }

    /** Compose's ImageBitmap (Api26Bitmap) calls this overload; the legacy shadow covers the one without a ColorSpace,
     *  so the bitmap is made there (a legacy bitmap has no real colour space either). app.brix, 2026-12-29. */
    public static Bitmap createBitmap(DisplayMetrics display, int width, int height, Bitmap.Config config, boolean hasAlpha,
                                      ColorSpace colorSpace) {
        if (nativeGraphics()) return Bitmap.createBitmap(display, width, height, config, hasAlpha, colorSpace);
        if (config == Bitmap.Config.HARDWARE) throw new IllegalArgumentException("can't create mutable bitmap with Config.HARDWARE");
        if (colorSpace == null && config != Bitmap.Config.ALPHA_8) throw new IllegalArgumentException("can't create bitmap without a color space");
        return Bitmap.createBitmap(display, width, height, config, hasAlpha);
    }
}
