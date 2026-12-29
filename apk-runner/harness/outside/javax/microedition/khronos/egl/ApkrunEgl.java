package javax.microedition.khronos.egl;

import java.lang.reflect.Proxy;
import javax.microedition.khronos.opengles.GL;

/** apkrun: EGL with no GPU behind it, answering like a phone that has one. See EGLContext. */
final class ApkrunEgl implements EGL11 {
    static final class Display extends EGLDisplay { final int id; Display(int id) { this.id = id; } }
    static final class Surface extends EGLSurface {
        final int id, w, h; Surface(int id) { this(id, 1, 1); } Surface(int id, int w, int h) { this.id = id; this.w = w; this.h = h; }
    }
    static final class Config extends EGLConfig { }
    static final class Ctx extends EGLContext {
        final int id; Ctx(int id) { this.id = id; }
        private GL gl;
        @Override public synchronized GL getGL() {
            if (id == 0) return null;
            if (gl == null) gl = (GL) Proxy.newProxyInstance(GL.class.getClassLoader(), new Class<?>[]{
                    javax.microedition.khronos.opengles.GL10.class, javax.microedition.khronos.opengles.GL10Ext.class,
                    javax.microedition.khronos.opengles.GL11.class, javax.microedition.khronos.opengles.GL11Ext.class,
                    javax.microedition.khronos.opengles.GL11ExtensionPack.class}, (p, m, a) -> gl(p, m, a));
            return gl;
        }
    }

    static final String VERSION = "OpenGL ES 3.0 (apkrun, no GPU)", VENDOR = "apkrun", RENDERER = "apkrun software (draws nothing)";

    static Object gl(Object p, java.lang.reflect.Method m, Object[] a) {
        switch (m.getName()) {
            case "glGetString":
                switch ((Integer) a[0]) {
                    case 0x1F00: return VENDOR;
                    case 0x1F01: return RENDERER;
                    case 0x1F02: return VERSION;
                    case 0x1F03: return "";
                    default: return null;
                }
            case "hashCode": return System.identityHashCode(p);
            case "equals": return a != null && a.length == 1 && a[0] == p;
            case "toString": return "apkrun GL";
        }
        Class<?> r = m.getReturnType();
        if (r == boolean.class) return false;
        if (r == int.class) return 0;
        if (r == float.class) return 0f;
        if (r == long.class) return 0L;
        if (r == byte.class) return (byte) 0;
        if (r == short.class) return (short) 0;
        if (r == char.class) return (char) 0;
        if (r == double.class) return 0d;
        return null;
    }

    private static final Display DISPLAY = new Display(1);
    private static final Config CONFIG = new Config();
    private final ThreadLocal<Object[]> current = ThreadLocal.withInitial(() -> new Object[]{EGL10.EGL_NO_DISPLAY, EGL10.EGL_NO_SURFACE, EGL10.EGL_NO_SURFACE, EGL10.EGL_NO_CONTEXT});
    private int next = 2, error = EGL_SUCCESS;

    private boolean ok(EGLDisplay d) { if (d == DISPLAY) { error = EGL_SUCCESS; return true; } error = EGL_BAD_DISPLAY; return false; }

    private static int attr(int[] list, int key, int def) {
        if (list != null) for (int i = 0; i + 1 < list.length && list[i] != EGL_NONE; i += 2) if (list[i] == key) return list[i + 1];
        return def;
    }

    @Override public boolean eglChooseConfig(EGLDisplay d, int[] attribs, EGLConfig[] configs, int size, int[] num) {
        if (!ok(d)) return false;
        if (attribs == null) { error = EGL_BAD_PARAMETER; return false; }
        int n = configs == null ? 1 : Math.min(1, size);
        if (configs != null && n > 0) configs[0] = CONFIG;
        if (num != null && num.length > 0) num[0] = n;
        return true;
    }
    @Override public boolean eglCopyBuffers(EGLDisplay d, EGLSurface s, Object p) { return ok(d); }
    @Override public synchronized EGLContext eglCreateContext(EGLDisplay d, EGLConfig c, EGLContext share, int[] attribs) {
        return ok(d) && c != null ? new Ctx(next++) : EGL_NO_CONTEXT;
    }
    @Override public synchronized EGLSurface eglCreatePbufferSurface(EGLDisplay d, EGLConfig c, int[] attribs) {
        return ok(d) && c != null ? new Surface(next++, attr(attribs, EGL_WIDTH, 0), attr(attribs, EGL_HEIGHT, 0)) : EGL_NO_SURFACE;
    }
    @Override public synchronized EGLSurface eglCreatePixmapSurface(EGLDisplay d, EGLConfig c, Object p, int[] attribs) {
        return ok(d) && c != null ? new Surface(next++) : EGL_NO_SURFACE;
    }
    @Override public synchronized EGLSurface eglCreateWindowSurface(EGLDisplay d, EGLConfig c, Object w, int[] attribs) {
        return ok(d) && c != null ? new Surface(next++) : EGL_NO_SURFACE;
    }
    @Override public boolean eglDestroyContext(EGLDisplay d, EGLContext c) { return ok(d); }
    @Override public boolean eglDestroySurface(EGLDisplay d, EGLSurface s) { return ok(d); }
    @Override public boolean eglGetConfigAttrib(EGLDisplay d, EGLConfig c, int a, int[] v) {
        if (!ok(d)) return false;
        int r;
        switch (a) {
            case EGL_RED_SIZE: case EGL_GREEN_SIZE: case EGL_BLUE_SIZE: case EGL_ALPHA_SIZE: r = 8; break;
            case EGL_BUFFER_SIZE: r = 32; break;
            case EGL_DEPTH_SIZE: r = 24; break;
            case EGL_STENCIL_SIZE: r = 8; break;
            case EGL_RENDERABLE_TYPE: r = 0x1 | 0x4 | 0x40; break;   // OpenGL ES 1, 2 and 3
            case EGL_SURFACE_TYPE: r = EGL_WINDOW_BIT | EGL_PBUFFER_BIT; break;
            case EGL_CONFIG_ID: r = 1; break;
            case EGL_CONFIG_CAVEAT: r = EGL_NONE; break;
            case EGL_MAX_PBUFFER_WIDTH: case EGL_MAX_PBUFFER_HEIGHT: r = 4096; break;
            default: r = 0;
        }
        if (v != null && v.length > 0) v[0] = r;
        return true;
    }
    @Override public boolean eglGetConfigs(EGLDisplay d, EGLConfig[] configs, int size, int[] num) {
        if (!ok(d)) return false;
        int n = configs == null ? 1 : Math.min(1, size);
        if (configs != null && n > 0) configs[0] = CONFIG;
        if (num != null && num.length > 0) num[0] = n;
        return true;
    }
    @Override public EGLContext eglGetCurrentContext() { return (EGLContext) current.get()[3]; }
    @Override public EGLDisplay eglGetCurrentDisplay() { return (EGLDisplay) current.get()[0]; }
    @Override public EGLSurface eglGetCurrentSurface(int which) { return (EGLSurface) current.get()[which == EGL_READ ? 2 : 1]; }
    @Override public EGLDisplay eglGetDisplay(Object id) { return DISPLAY; }
    @Override public int eglGetError() { int e = error; error = EGL_SUCCESS; return e; }
    @Override public boolean eglInitialize(EGLDisplay d, int[] v) {
        if (!ok(d)) return false;
        if (v != null && v.length >= 2) { v[0] = 1; v[1] = 4; }
        return true;
    }
    @Override public boolean eglMakeCurrent(EGLDisplay d, EGLSurface draw, EGLSurface read, EGLContext c) {
        if (!ok(d) && d != EGL_NO_DISPLAY) return false;
        current.set(new Object[]{d, draw, read, c}); error = EGL_SUCCESS;
        return true;
    }
    @Override public boolean eglQueryContext(EGLDisplay d, EGLContext c, int a, int[] v) {
        if (!ok(d)) return false;
        if (v != null && v.length > 0) v[0] = a == 0x3098 ? 3 : 0;   // EGL_CONTEXT_CLIENT_VERSION
        return true;
    }
    @Override public String eglQueryString(EGLDisplay d, int name) {
        if (!ok(d)) return null;
        switch (name) {
            case EGL_VENDOR: return "apkrun";
            case EGL_VERSION: return "1.4 apkrun";
            case EGL_EXTENSIONS: return "";
            case 0x308D: return "OpenGL_ES";   // EGL_CLIENT_APIS
            default: error = EGL_BAD_PARAMETER; return null;
        }
    }
    @Override public boolean eglQuerySurface(EGLDisplay d, EGLSurface s, int a, int[] v) {
        if (!ok(d)) return false;
        int r = 0;
        if (s instanceof Surface) r = a == EGL_WIDTH ? ((Surface) s).w : a == EGL_HEIGHT ? ((Surface) s).h : 0;
        if (v != null && v.length > 0) v[0] = r;
        return true;
    }
    @Override public boolean eglSwapBuffers(EGLDisplay d, EGLSurface s) { return ok(d); }
    @Override public boolean eglTerminate(EGLDisplay d) { return ok(d); }
    @Override public boolean eglWaitGL() { return true; }
    @Override public boolean eglWaitNative(int engine, Object bind) { return true; }
}
