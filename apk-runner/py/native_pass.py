"""apkrun --native (experimental, off by default): run the scenarios that were SKIP [native] once more with the app's own
x86_64 .so files loaded into the JVM through an external Android (bionic) loader. docs/NATIVE.md

The normal run comes first and is never touched: only its SKIP [native] results can change. What the loader cannot do
(a library that does not load, a JVM crash, a hang) leaves the SKIP as it was, with a note that says why.
"""
import glob, os, platform, re, shutil, subprocess, zipfile

ABI = "lib/x86_64/"
LINK = re.compile(r"UnsatisfiedLinkError|java\.library\.path|Could not initialize class|couldn't find DSO to load")
# results of the second run that say nothing about the app
NO_VERDICT = {"native", "jvm_crash", "harness", "hang", "not_run", "app-exit", "harness-reentry", "packed", "react-native"}


def loader(prefix):
    """{"lib_dirs", "share"} of the user's bionic_translation install (APKRUN_BIONIC), or a string: what is wrong"""
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "AMD64"):
        return f"it needs Linux on x86_64 (this is {platform.system()} {platform.machine()})"
    if not prefix: return "APKRUN_BIONIC is not set: the folder where bionic_translation is installed (its meson --prefix)"
    prefix = os.path.abspath(prefix)
    dirs = sorted({os.path.dirname(p) for p in glob.glob(os.path.join(prefix, "lib*", "**", "*.so*"), recursive=True)})
    main = next((d for d in dirs if os.path.exists(os.path.join(d, "libdl_bio.so"))), None)
    if not main: return f"no libdl_bio.so under {prefix}/lib*"
    share = os.path.join(prefix, "share")
    if not glob.glob(os.path.join(share, "bionic_translation", "cfg.d", "*.cfg")): return f"no bionic_translation/cfg.d/*.cfg under {share}"
    if not shutil.which("gcc"): return "gcc is missing (it builds the small JNI bridge)"
    return {"lib_dirs": [main] + [d for d in dirs if d != main], "share": share}


def build(root, home, ld):
    """compile native/*.c into HOME/native; returns the folder. RuntimeError with the compiler's text when it fails"""
    src, out = os.path.join(root, "native"), os.path.join(home, "native")
    bridge, log = os.path.join(out, "libapkrunbridge.so"), os.path.join(out, "liblog.so")
    stamp = os.path.join(out, ".built")
    want = ld["lib_dirs"][0] + " " + " ".join(str(os.path.getmtime(os.path.join(src, f))) for f in ("bridge.c", "log.c"))
    if os.path.exists(stamp) and open(stamp).read() == want: return out
    os.makedirs(out, exist_ok=True)
    jdk = os.path.dirname(os.path.dirname(os.path.realpath(shutil.which("javac"))))
    inc = ["-I" + os.path.join(jdk, "include"), "-I" + os.path.join(jdk, "include", "linux")]
    cmds = [["gcc", "-shared", "-fPIC", "-O1", "-o", log, os.path.join(src, "log.c")],
            ["gcc", "-shared", "-fPIC", "-O1", *inc, "-o", bridge, os.path.join(src, "bridge.c"), "-L" + ld["lib_dirs"][0], "-ldl_bio",
             "-Wl,--allow-shlib-undefined"]]
    for c in cmds:
        p = subprocess.run(c, capture_output=True, text=True)
        if p.returncode: raise RuntimeError("the JNI bridge did not compile:\n" + p.stderr[-1500:])
    # Android's libz.so is the same library under another name
    z = next((p for p in ("/lib/x86_64-linux-gnu/libz.so.1", "/usr/lib64/libz.so.1", "/usr/lib/libz.so.1", "/lib/libz.so.1") if os.path.exists(p)), None)
    if z and not os.path.lexists(os.path.join(out, "libz.so")): os.symlink(z, os.path.join(out, "libz.so"))
    open(stamp, "w").write(want)
    return out


def app_libs(apk, out):
    """unpack the APK's x86_64 libraries into out; their file names"""
    shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    names = []
    with zipfile.ZipFile(apk) as z:
        for n in z.namelist():
            if n.startswith(ABI) and n.endswith(".so") and "/" not in n[len(ABI):]:
                with z.open(n) as i, open(os.path.join(out, n[len(ABI):]), "wb") as o: shutil.copyfileobj(i, o)
                names.append(n[len(ABI):])
    return sorted(names)


def candidates(results):
    return [i for i, r in enumerate(results) if r.get("status") == "SKIP" and r.get("category") == "native"]


def merge(old, new, loads):
    """the result to report for one scenario: old is its SKIP [native], new is the run with the native code"""
    failed = [l[len("failed "):] for l in loads if l.startswith("failed ")]
    st, cat, text = new.get("status"), new.get("category"), new.get("stack") or ""
    if st == "PASS":
        r = dict(new, native="ran")
        r.setdefault("notes", []).append("ran with the app's own x86_64 native code (--native, experimental); without it this scenario is SKIP")
        return r
    if st not in ("FAIL", "WARN") or cat in NO_VERDICT or LINK.search(text):
        why = {"jvm_crash": "the JVM crashed", "hang": "the scenario hung", "not_run": "the time limit was reached",
               "harness-reentry": "the app refuses a second start in one JVM"}.get(cat)
        if not why: why = failed[0][:300] if failed else (next((l for l in text.splitlines() if LINK.search(l)), "") or "no usable result").strip()[:300]
        r = dict(old, native="not run")
        r["notes"] = list(old.get("notes") or []) + [f"--native could not run it either, so it stays SKIP: {why}"]
        return r
    # the loader is a stand-in for Android's: a failure behind it is a hint, not an app verdict
    r = dict(new, native="ran")
    if st == "FAIL":
        r["status"], r["category"] = "WARN", "native-unverified"
        r["stack"] = ("It failed with the app's native code running through a stand-in for Android's loader (--native, experimental), so "
                      "the fault may be the stand-in's. Check it on the emulator.\n") + text
    return r


def prepare(wd, apk, java_cp, root, home, ld):
    """everything execute() needs for a JVM with the bridge, or a string: why this app cannot use it"""
    libs_dir = os.path.join(wd, "native-libs")
    if not app_libs(apk, libs_dir): return "the APK has no x86_64 native libraries (ARM code cannot run here: use the emulator)"
    bridge = build(root, home, ld)
    jar, classes = os.path.join(wd, "app-native.jar"), os.path.join(wd, "native-classes.txt")
    p = subprocess.run(["java", "-Xmx1g", "-cp", java_cp, "apkrun.NativeCalls", os.path.join(wd, "app.jar"), jar + ".tmp", classes], capture_output=True, text=True)
    if p.returncode: raise RuntimeError("apkrun.NativeCalls failed:\n" + p.stderr[-1500:])
    os.replace(jar + ".tmp", jar)
    log = os.path.join(wd, "native-loads.log")
    open(log, "w").close()
    path = [bridge] + ld["lib_dirs"] + [d for d in os.environ.get("LD_LIBRARY_PATH", "").split(":") if d]
    return {"jar": jar, "log": log,
            "java": [f"-Dapkrun.native.bridge={bridge}/libapkrunbridge.so", f"-Dapkrun.native.libs={libs_dir}",
                     f"-Dapkrun.native.classes={classes}", f"-Dapkrun.native.log={log}"],
            "env": {"LD_LIBRARY_PATH": ":".join(path), "LINKER_DIE_AT_RUNTIME": "1",
                    "XDG_DATA_DIRS": ld["share"] + ":" + os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")}}
