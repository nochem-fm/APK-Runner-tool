package org.robolectric.nativeruntime;
import android.graphics.*;
import java.io.*;
/** Stub so the newer nativeruntime-dist-compat .so (1.0.20) can register against Robolectric 4.16.1. */
public final class BitmapRegionDecoderNatives {
  private BitmapRegionDecoderNatives() {}
  public static native BitmapRegionDecoder nativeNewInstance(byte[] data, int offset, int length);
  public static native BitmapRegionDecoder nativeNewInstance(FileDescriptor fd);
  public static native BitmapRegionDecoder nativeNewInstance(InputStream is, byte[] storage);
  public static native BitmapRegionDecoder nativeNewInstance(long nativeAsset);
  public static native Bitmap nativeDecodeRegion(long lbm, int startX, int startY, int width, int height, BitmapFactory.Options options, long inBitmapHandle, long colorSpaceHandle);
  public static native int nativeGetHeight(long lbm);
  public static native int nativeGetWidth(long lbm);
  public static native void nativeClean(long lbm);
}
