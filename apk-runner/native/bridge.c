/* apkrun --native: loads an app's own x86_64 .so files into the host JVM through an external bionic loader
 * (libdl_bio.so from the bionic_translation project, which the user builds; none of its code is here: docs/NATIVE.md).
 * Java side: harness/src/apkrun/NativeBridge.java. Built by py/native_pass.py. */
#define _GNU_SOURCE
#include <jni.h>
#include <jvmti.h>
#include <link.h>
#include <stdlib.h>
#include <string.h>

/* the loader's interface */
extern void *bionic_dlopen(const char *file, int flag);
extern void *bionic_dlsym(void *handle, const char *symbol);
extern const char *bionic_dlerror(void);
extern void dl_parse_library_path(const char *path, char *delim);
extern struct r_debug *_r_debug_ptr;   /* it registers its libraries there for debuggers; the host program must set it */

__attribute__((constructor)) static void set_r_debug(void) { _r_debug_ptr = &_r_debug; }

static jint (JNICALL *jvm_register)(JNIEnv *, jclass, const JNINativeMethod *, jint);

/* ART accepts "!(J)Z" (the old "fast JNI" mark) in RegisterNatives; HotSpot says NoSuchMethodError
 * (androidx.graphics.path, which is in every Compose app) */
static jint JNICALL register_natives(JNIEnv *e, jclass k, const JNINativeMethod *m, jint n) {
    if (n <= 0) return jvm_register(e, k, m, n);
    JNINativeMethod *c = malloc((size_t)n * sizeof *c);
    if (!c) return JNI_ENOMEM;
    for (jint i = 0; i < n; i++) {
        c[i] = m[i];
        if (c[i].signature && c[i].signature[0] == '!') c[i].signature++;
    }
    jint r = jvm_register(e, k, c, n);
    free(c);
    return r;
}

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    jvmtiEnv *t; jniNativeInterface *f;
    if ((*vm)->GetEnv(vm, (void **)&t, JVMTI_VERSION_1_2) == JNI_OK && (*t)->GetJNIFunctionTable(t, &f) == JVMTI_ERROR_NONE) {
        jvm_register = f->RegisterNatives;
        f->RegisterNatives = register_natives;
        (*t)->SetJNIFunctionTable(t, f);
        (*t)->Deallocate(t, (unsigned char *)f);
    }
    return JNI_VERSION_1_8;
}

/* dlopen; 0 when it failed (the reason: error()) */
JNIEXPORT jlong JNICALL Java_apkrun_NativeBridge_open(JNIEnv *e, jclass c, jstring path, jstring dir) {
    const char *p = (*e)->GetStringUTFChars(e, path, 0), *d = (*e)->GetStringUTFChars(e, dir, 0);
    dl_parse_library_path(strdup(d), ":");   /* the loader keeps the string */
    void *h = bionic_dlopen(p, 2 /* RTLD_NOW */);
    (*e)->ReleaseStringUTFChars(e, path, p); (*e)->ReleaseStringUTFChars(e, dir, d);
    return (jlong)(uintptr_t)h;
}

JNIEXPORT jstring JNICALL Java_apkrun_NativeBridge_error(JNIEnv *e, jclass c) {
    const char *m = bionic_dlerror();
    return (*e)->NewStringUTF(e, m ? m : "unknown error");
}

/* the library's JNI_OnLoad, as System.loadLibrary calls it; 0 when it has none */
JNIEXPORT jint JNICALL Java_apkrun_NativeBridge_onLoad(JNIEnv *e, jclass c, jlong h) {
    JavaVM *vm; (*e)->GetJavaVM(e, &vm);
    jint (*f)(JavaVM *, void *) = bionic_dlsym((void *)(uintptr_t)h, "JNI_OnLoad");
    return f ? f(vm, NULL) : 0;
}

/* registers one exported Java_* function; false when the library does not have it */
JNIEXPORT jboolean JNICALL Java_apkrun_NativeBridge_bind(JNIEnv *e, jclass c, jlong h, jclass k, jstring name, jstring sig, jstring sym) {
    const char *y = (*e)->GetStringUTFChars(e, sym, 0);
    void *f = bionic_dlsym((void *)(uintptr_t)h, y);
    (*e)->ReleaseStringUTFChars(e, sym, y);
    if (!f) return JNI_FALSE;
    const char *n = (*e)->GetStringUTFChars(e, name, 0), *s = (*e)->GetStringUTFChars(e, sig, 0);
    JNINativeMethod m = {(char *)n, (char *)s, f};
    jint r = (*e)->RegisterNatives(e, k, &m, 1);
    (*e)->ReleaseStringUTFChars(e, name, n); (*e)->ReleaseStringUTFChars(e, sig, s);
    return r == JNI_OK;
}
