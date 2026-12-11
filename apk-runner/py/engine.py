#!/usr/bin/env python3
"""Which apps should go straight to the real emulator: apps whose screens are drawn or run by a native engine
(Flutter, Unity, React Native, ...) or that ship native code for ARM only. Robolectric runs Java/Kotlin code on the
computer's JVM; it cannot run an app's .so files, so for these apps its results say little.

  engine.py APP.apk|.xapk|.apks|.apkm [--github]

Prints JSON {"engine", "reason", "abis", "arm_only", "device_first"}; with --github also writes them as step outputs.
Reads only the file names inside the package (stdlib zipfile), so it takes a second and needs no Java.
"""
import io, json, os, re, sys, zipfile

ENGINES = [   # (engine, library name pattern)
    ("Flutter", r"libflutter\.so"),
    ("Unity", r"lib(unity|il2cpp)\.so"),
    ("Unreal Engine", r"lib(UE4|Unreal)\.so"),
    ("Godot", r"libgodot_android\.so"),
    ("Cocos", r"libcocos[\w-]*\.so"),
    ("React Native", r"lib(reactnativejni|hermes|jscexecutor)\.so"),
    (".NET (Xamarin / MAUI)", r"lib(monodroid|monosgen-2\.0)\.so"),
    ("Qt", r"libQt[56]Core\w*\.so"),
]
ARM = {"armeabi", "armeabi-v7a", "arm64-v8a"}

def names(path):
    """file names in an APK, or in every APK inside a bundle (.xapk/.apks/.apkm)"""
    out = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            out.append(n)
            if n.endswith(".apk"):
                try:
                    with zipfile.ZipFile(io.BytesIO(z.read(n))) as inner: out += inner.namelist()
                except zipfile.BadZipFile: pass
    return out

def classify(files):
    libs = [f for f in files if f.startswith("lib/") and f.endswith(".so") and f.count("/") >= 2]
    abis = sorted({f.split("/")[1] for f in libs})
    base = {os.path.basename(f) for f in libs}
    engine = next((e for e, pat in ENGINES if any(re.fullmatch(pat, b) for b in base)), "")
    arm_only = bool(abis) and set(abis) <= ARM
    if engine:
        reason = (f"{engine} app: its screens are run by native code ({', '.join(sorted(b for b in base if any(re.fullmatch(p, b) for e, p in ENGINES if e == engine)))}), "
                  "which Robolectric cannot run; the real emulator can")
    elif arm_only and len(base) >= 3:
        reason = f"ships {len(base)} native libraries for ARM only ({', '.join(abis)}); the emulator runs them through Android's ARM translation"
    else:
        reason = ""
    return {"engine": engine, "reason": reason, "abis": abis, "arm_only": arm_only, "device_first": bool(reason)}

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    r = classify(names(a[0]))
    print(json.dumps(r, ensure_ascii=False))
    if "--github" in a and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"engine={r['engine']}\ndevice_first={'true' if r['device_first'] else 'false'}\nreason={r['reason']}\n")
