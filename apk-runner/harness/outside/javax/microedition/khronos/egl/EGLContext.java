package javax.microedition.khronos.egl;

import javax.microedition.khronos.opengles.GL;

/**
 * apkrun: OpenGL ES's EGL classes are outside android.*, and Robolectric never takes javax.* into its sandbox, so an
 * app got the API stub here: "RuntimeException: Stub!" in EGLContext.getEGL (Mupen64Plus asks for the GL version as
 * its screens start; 17 screens, F-Droid corpus 2026-12-29). On a phone the real EGL talks to the GPU. Here it is
 * ApkrunEgl: one display and one RGBA8888 config, contexts and surfaces that draw nothing, and a GL whose glGetString
 * names an OpenGL ES 3.0 renderer, as a phone with a GPU answers. Nothing is drawn.
 */
public abstract class EGLContext {
    private static final EGL EGL_INSTANCE = new ApkrunEgl();

    public EGLContext() { }

    public static EGL getEGL() { return EGL_INSTANCE; }

    public abstract GL getGL();

    /** JarFix points the app's getGL() calls here: the app sees the sandbox's own GL interface (Robolectric takes that
     *  one class in), a different class from the GL of this class's loader, so a direct call fails to link. */
    public static Object apkrunGL(EGLContext c) { return c == null ? null : c.getGL(); }
}
