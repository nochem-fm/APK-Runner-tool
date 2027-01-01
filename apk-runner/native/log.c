/* apkrun --native: Android's liblog.so for the app's libraries; the lines go to jvm-output.txt.
 * They are written to a copy of stderr made when this library loads: gomobile (v2rayNG's libgojni.so) points fd 2 at a
 * pipe and logs what it reads from it, so a line written to stderr came back as a new line, for ever, and the JVM hung. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static int out = -1;
__attribute__((constructor)) static void keep_stderr(void) { out = fcntl(2, F_DUPFD_CLOEXEC, 100); }

static char level(int p) { return p >= 2 && p <= 7 ? "VDIWEF"[p - 2] : '?'; }

int __android_log_write(int prio, const char *tag, const char *msg) {
    return out < 0 ? -1 : dprintf(out, "[native log] %c/%s: %s\n", level(prio), tag ? tag : "", msg ? msg : "");
}
int __android_log_vprint(int prio, const char *tag, const char *fmt, va_list ap) {
    char b[1024];
    vsnprintf(b, sizeof b, fmt, ap);
    return __android_log_write(prio, tag, b);
}
int __android_log_print(int prio, const char *tag, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); int r = __android_log_vprint(prio, tag, fmt, ap); va_end(ap); return r;
}
int __android_log_buf_write(int buf, int prio, const char *tag, const char *msg) { return __android_log_write(prio, tag, msg); }
int __android_log_is_loggable(int prio, const char *tag, int def) { return prio >= 4; }
void __android_log_assert(const char *cond, const char *tag, const char *fmt, ...) {
    char b[1024] = "";
    if (fmt) { va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof b, fmt, ap); va_end(ap); }
    __android_log_print(7, tag, "assertion failed: %s %s", cond ? cond : "", b);
    abort();
}
