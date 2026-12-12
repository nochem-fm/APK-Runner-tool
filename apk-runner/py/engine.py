#!/usr/bin/env python3
"""Which apps should go straight to the real emulator: apps whose screens are drawn or run by a native engine
(Flutter, Unity, React Native, ...), apps protected by a packer (360 Jiagu, Ijiami, Tencent Legu, Bangcle/SecNeo, ...)
or that ship native code for ARM only. Robolectric runs Java/Kotlin code on the
computer's JVM; it cannot run an app's .so files, so for these apps its results say little.

  engine.py APP.apk|.xapk|.apks|.apkm [--github]

Prints JSON {"engine", "packer", "reason", "abis", "arm_only", "device_first"}; with --github also writes them as step
outputs. Reads the file names inside the package and searches its dex files for the packers' stub classes (stdlib
zipfile), so it takes a second and needs no Java.

A packed app's own code is encrypted inside the APK; a native "shell" library unpacks it in memory when the app starts
(see Gesher's notes on Ijiami/Jiagu: the classes ART gets have their method bodies only after the shell ran). The JVM
cannot run that shell, so Robolectric sees only the stub. apkrun never unpacks or patches it: it says the app is
packed and sends it to the emulator, where the shell runs as on a phone (it may still refuse an emulator: that is the
app's own protection, report it).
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
# (packer, file name pattern): the shell libraries sit in lib/<abi>/ or, for some packers, in assets/
PACKERS = [
    ("360 Jiagu", r"lib(jiagu|jgcge|jgdtc)(_\w+)?\.so"),
    ("Ijiami", r"libexecmain(_x86)?\.so|ijiami\.(dat|ajm)"),   # libexec.so alone is too common a name
    ("Tencent Legu", r"libshell[ax]-[\w.]+\.so|libshell-super\.[\w.]+\.so"),
    ("Bangcle / SecNeo", r"lib(secexe|secmain|SecShell|DexHelper)(-x86|-x86_64)?\.so|bangcle_classes\.jar"),
    ("Alibaba mobisec", r"libmobisec\w*\.so"),
    ("Baidu protect", r"libbaiduprotect\w*\.so"),
    ("NQ shield", r"libnqshield\w*\.so"),
    ("APKProtect", r"libAPKProtect\.so"),
]
# (packer, class descriptor prefix in the stub dex): Jiagu also renames its stub (tramsepwe.eerg.moc.StubApp), the
# library names above catch that case
PACKER_CLASSES = [
    ("360 Jiagu", b"Lcom/stub/StubApp;"), ("360 Jiagu", b"Lcom/qihoo/util/StubApp"),
    ("Ijiami", b"Ls/h/e/l/l/"),
    ("Tencent Legu", b"Lcom/tencent/StubShell/"),
    ("Bangcle / SecNeo", b"Lcom/secneo/apkwrapper/"), ("Bangcle / SecNeo", b"Lcom/bangcle/"),
    ("Baidu protect", b"Lcom/baidu/protect/"),
    ("Alibaba mobisec", b"Lcom/ali/mobisecenhance/"),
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

def dex_markers(path):
    """packer stub class descriptors found in the dex files of an APK or bundle (byte search, no dex parsing needed)"""
    found = set()
    def scan(z):
        for n in z.namelist():
            if re.fullmatch(r"classes\d*\.dex", n):
                data = z.read(n)
                found.update(p for p, c in PACKER_CLASSES if c in data)
            elif n.endswith(".apk"):
                try:
                    with zipfile.ZipFile(io.BytesIO(z.read(n))) as inner: scan(inner)
                except zipfile.BadZipFile: pass
    with zipfile.ZipFile(path) as z: scan(z)
    return sorted(found)

def packer(files, markers=()):
    """(packer name, evidence) or ("", "")"""
    for name, pat in PACKERS:
        hits = sorted({os.path.basename(f) for f in files if re.fullmatch(pat, os.path.basename(f))})
        if hits: return name, ", ".join(hits[:4])
    for name, c in PACKER_CLASSES:
        if name in markers: return name, "stub class " + c.decode()[1:].rstrip(";/").replace("/", ".")
    return "", ""

def classify(files, markers=()):
    pk, evidence = packer(files, markers)
    libs = [f for f in files if f.startswith("lib/") and f.endswith(".so") and f.count("/") >= 2]
    abis = sorted({f.split("/")[1] for f in libs})
    base = {os.path.basename(f) for f in libs}
    engine = next((e for e, pat in ENGINES if any(re.fullmatch(pat, b) for b in base)), "")
    arm_only = bool(abis) and set(abis) <= ARM
    if pk:
        reason = (f"packed with {pk} ({evidence}): the app's real code is encrypted in the APK and a native shell unpacks it "
                  "when the app starts. Robolectric cannot run that shell, so it sees only the stub; apkrun does not unpack or "
                  "bypass it. The emulator runs the shell as a phone does (if the app then refuses the emulator, that is its own "
                  "protection: report it, do not bypass it)")
    elif engine:
        reason = (f"{engine} app: its screens are run by native code ({', '.join(sorted(b for b in base if any(re.fullmatch(p, b) for e, p in ENGINES if e == engine)))}), "
                  "which Robolectric cannot run; the real emulator can")
    elif arm_only and len(base) >= 3:
        reason = f"ships {len(base)} native libraries for ARM only ({', '.join(abis)}); the emulator runs them through Android's ARM translation"
    else:
        reason = ""
    return {"engine": engine, "packer": pk, "reason": reason, "abis": abis, "arm_only": arm_only, "device_first": bool(reason)}

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    r = classify(names(a[0]), dex_markers(a[0]))
    print(json.dumps(r, ensure_ascii=False))
    if "--github" in a and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"engine={r['engine']}\npacker={r['packer']}\ndevice_first={'true' if r['device_first'] else 'false'}\nreason={r['reason']}\n")
