"""apkrun dev: build, decompile, modify, rebuild, sign and run Android apps in the sandbox.

One loop:  apkrun dev loop <project>   = build -> run with apkrun (Robolectric or the emulator) -> summary of what failed.
Fix the code, run the same command again.

Two ways to build:
- light (no Gradle, no Android SDK licence): a folder with AndroidManifest.xml, res/, src/ (.java and .kt), optional
  assets/, libs/*.jar, jniLibs/<abi>/*.so. aapt2 + javac + kotlinc + d8 + zipalign + apksig. No AndroidX / .aar.
- gradle: any Android Gradle project (gradlew or build.gradle[.kts]). Needs the Android SDK, whose licence the USER
  must accept: `apkrun dev setup --android-sdk --accept-android-sdk-license` only after they said yes.
An apktool folder (apktool.yml, from `apkrun dev decompile`) is rebuilt with apktool, then aligned and signed.

Every tool comes from a public source with no click-through licence (the deps release of this repository, Google's Maven
repository, Maven Central, JetBrains' GitHub release), pinned by sha256. The Android SDK is the one exception (see above).
"""
import argparse, glob, xml.etree.ElementTree as ET, hashlib, json, os, re, shutil, stat, subprocess, sys, time, urllib.error, urllib.request, zipfile
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import netcheck

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))          # apk-runner/
HOME = os.environ.get("APKRUN_HOME", os.path.join(ROOT, ".apkrun"))
DEPS = os.path.join(HOME, "deps")
DEV = os.environ.get("APKRUN_DEV", os.path.join(HOME, "dev"))
BIN = os.path.join(DEV, "bin")
SDK = os.environ.get("APKRUN_DEV_SDK", os.path.join(DEV, "android-sdk"))   # NOT the emulator's SDK (~/android-sdk)
APKRUN = os.path.join(ROOT, "apkrun")

# name -> (url, sha256, size hint). Versions are pinned; a file that does not match is deleted and setup stops.
R8_VER, KOTLIN_VER, GRADLE_VER, CLT_VER = "9.6.1", "2.5.0", "8.14.3", "17093898"
DOWNLOADS = {
    "r8": (f"https://dl.google.com/dl/android/maven2/com/android/tools/r8/{R8_VER}/r8-{R8_VER}.jar",
           "1067d4bb884a065f7a73119e8adbfecfe260d5c53018a4cb4f2592061cbf62a2", "21 MB"),
    "kotlinc": (f"https://github.com/JetBrains/kotlin/releases/download/v{KOTLIN_VER}/kotlin-compiler-{KOTLIN_VER}.zip",
                "eed3e0c994d7588d27f74e80c5623a97118006d78ed2c5bb756af97903815a27", "91 MB"),
    # pinned, as the others: reading Gradle's .sha256 first failed where services.gradle.org is blocked, before the mirror
    "gradle": (f"https://services.gradle.org/distributions/gradle-{GRADLE_VER}-bin.zip",
               "bd71102213493060956ec229d946beee57158dbd89d0e62b91bca0fa2c5f3531", "135 MB"),
    "cmdline-tools": (f"https://dl.google.com/android/repository/commandlinetools-linux-{CLT_VER}_latest.zip", None, "150 MB"),
}
MIRROR = os.environ.get("APKRUN_DEV_MIRROR", "https://github.com/nochem-fm/APK-Runner-tool/releases/download/devkit-v1")
MIRRORED = ("r8", "kotlinc", "gradle")   # never the Android SDK: its licence is accepted per user through sdkmanager
SDK_PACKAGES = ["platform-tools", "build-tools;35.0.0", "platforms;android-36"]

def log(*a): print(*a, file=sys.stderr, flush=True)

def die(msg, code=2):
    print("apkrun dev: " + msg, file=sys.stderr); sys.exit(code)

def run(cmd, cwd=None, env=None, quiet=False, timeout=3600, secrets=()):
    """Run a command; on failure print its output (without JVM noise) and stop. `secrets` never reach the output."""
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=timeout)
    out = clean((p.stdout or "") + (p.stderr or ""))
    shown = " ".join(os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd))
    for x in secrets:
        if x: out, shown = out.replace(x, "***"), shown.replace(x, "***")
    if p.returncode != 0:
        print(out[-6000:], file=sys.stderr)
        die(f"FAILED ({p.returncode}): {shown[:400]}", 1)
    if out.strip() and not quiet:
        print(out.rstrip()[-3000:], file=sys.stderr)
    return out

def clean(out):
    return "\n".join(l for l in out.splitlines() if not l.startswith("Picked up ") and "sun.misc.Unsafe" not in l
                     and not l.startswith("WARNING: A terminally deprecated") and "--sun-misc-unsafe" not in l)

def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def fetch(key, dest):
    url, want, size = DOWNLOADS[key]
    if os.path.exists(dest): return dest
    if want is None:   # Gradle publishes <file>.sha256 next to the file
        if key == "gradle":
            want = urllib.request.urlopen(url + ".sha256", timeout=60).read().decode().split()[0]
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    errors = []
    # the original source first, then the mirror in this repository's release (tools/colab_mirror.py fills it)
    # APKRUN_DEV_MIRROR_FIRST=1: the mirror first (a sandbox where the original hosts hang instead of failing at once).
    # A host that already failed in this run (DNS, proxy, timeout) is not tried again: straight to the mirror.
    urls = [url] + ([f"{MIRROR}/{url.rsplit('/', 1)[1]}"] if key in MIRRORED else [])
    if os.environ.get("APKRUN_DEV_MIRROR_FIRST") and len(urls) > 1: urls.reverse()
    for u in urls:
        if netcheck.is_dead(u) and u != urls[-1]:
            log(f"skip {u.split('/')[2]} for {key}: it did not answer earlier in this run"); errors.append(f"{u}: skipped (host unreachable)"); continue
        log(f"download {key} ({size}) from {u.split('/')[2]} ...")
        try:
            with urllib.request.urlopen(u, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            break
        except Exception as e:
            errors.append(f"{u}: {e}")
            if not isinstance(e, urllib.error.HTTPError): netcheck.mark_dead(u)   # no answer at all, not a 404
            if os.path.exists(tmp): os.remove(tmp)
    else:
        mirror_404 = any(MIRROR in e and "404" in e for e in errors)
        die("cannot download " + key + ":\n  " + "\n  ".join(errors) + "\n  The network of this sandbox blocks the original host"
            + (f", and the mirror release ({MIRROR.rsplit('/', 1)[1]}) does not have the file yet (404). The repository owner fills it "
               "once, from any machine that reaches the original hosts (Google Colab, a Claude Code session): "
               "GITHUB_TOKEN=<token with Contents: write> python3 apk-runner/tools/colab_mirror.py" if mirror_404 else
               ". Mirror the files once with apk-runner/tools/colab_mirror.py (Google Colab)")
            + "; then run setup again. Meanwhile `apkrun smoke` / `apkrun run` work without the dev kit"
            + (", and an APK built elsewhere (samples/src/build_sample.sh builds a Java app with the deps already here) runs the same." if key == "r8" else "."))
    if want and sha256(tmp) != want:
        os.remove(tmp); die(f"{key}: sha256 mismatch for {url} (cut off or changed). Run setup again.")
    os.replace(tmp, dest)
    return dest

# ------------------------------------------------------------------ paths of the tools
def deps_tool(pattern):
    g = sorted(glob.glob(os.path.join(DEPS, pattern)))
    return g[-1] if g else None

def T():
    """Every tool's path (None when not installed)."""
    sdk_bt = sorted(glob.glob(os.path.join(SDK, "build-tools", "*")))
    return {
        "aapt2": deps_tool("tools/aapt2dir/aapt2"),
        "android.jar": deps_tool("android-platforms/android-34.jar"),
        "apktool": deps_tool("tools/apktool_*.jar"),
        "apkeditor": deps_tool("tools/APKEditor-*.jar"),
        "bundletool": deps_tool("tools/bundletool-all-*.jar"),
        "uber-apk-signer": deps_tool("tools/uber-apk-signer-*.jar"),
        "jadx": os.path.join(DEV, "jadx", "bin", "jadx") if os.path.exists(os.path.join(DEV, "jadx", "bin", "jadx")) else None,
        "smali-libs": deps_tool("tools-libs/smali-baksmali-*.jar"),
        "zipalign": os.path.join(DEV, "zipalign", "zipalign") if os.path.exists(os.path.join(DEV, "zipalign", "zipalign")) else None,
        "d8": os.path.join(DEV, f"r8-{R8_VER}.jar") if os.path.exists(os.path.join(DEV, f"r8-{R8_VER}.jar")) else None,
        "kotlinc": os.path.join(DEV, "kotlinc", "bin", "kotlinc") if os.path.exists(os.path.join(DEV, "kotlinc", "bin", "kotlinc")) else None,
        "gradle": gradle_cmd(None, quiet=True),
        "android-sdk": SDK if sdk_bt else None,
        "build-tools": sdk_bt[-1] if sdk_bt else None,
    }

def need(*names):
    t = T()
    miss = [n for n in names if not t.get(n)]
    if miss:
        log(f"missing {', '.join(miss)}: running `apkrun dev setup` first")
        setup(argparse.Namespace(android_sdk=False, accept_android_sdk_license=False, gradle=False, quiet=True))
        t = T(); miss = [n for n in names if not t.get(n)]
        if miss: die("still missing after setup: " + ", ".join(miss))
    return t

def java_env(xmx=None):
    env = dict(os.environ)
    if xmx: env["JAVA_OPTS"] = (env.get("JAVA_OPTS", "") + f" -Xmx{xmx}").strip()
    return env

# ------------------------------------------------------------------ setup
def setup(a):
    os.makedirs(DEV, exist_ok=True)
    if not os.path.exists(os.path.join(DEPS, "tools", ".done")) or not os.path.exists(os.path.join(DEPS, "tools", "aapt2dir", "aapt2")):
        log("deps release (aapt2, apktool, jadx, smali, uber-apk-signer, android.jar): python3 apkrun setup")
        subprocess.run([sys.executable, APKRUN, "setup"], check=True)
    # jadx: Java and Kotlin source from dex (zip in the deps release)
    if not os.path.exists(os.path.join(DEV, "jadx", "bin", "jadx")):
        z = deps_tool("tools/jadx-*.zip")
        zipfile.ZipFile(z).extractall(os.path.join(DEV, "jadx"))
        for f in glob.glob(os.path.join(DEV, "jadx", "bin", "*")): os.chmod(f, 0o755)
    # zipalign: the Linux build of AOSP's zipalign (build-tools 33.0.2) that uber-apk-signer ships inside its jar
    za = os.path.join(DEV, "zipalign")
    if not os.path.exists(os.path.join(za, "zipalign")):
        os.makedirs(za, exist_ok=True)
        with zipfile.ZipFile(T()["uber-apk-signer"]) as zf:
            exe = next(n for n in zf.namelist() if re.fullmatch(r"linux-zipalign-[\d_]+", n))
            lib = next(n for n in zf.namelist() if re.fullmatch(r"binary-lib/linux-lib64-[\d_]+/libc\+\+\.so", n))
            open(os.path.join(za, "zipalign.bin"), "wb").write(zf.read(exe))
            os.makedirs(os.path.join(za, "lib64"), exist_ok=True)
            open(os.path.join(za, "lib64", "libc++.so"), "wb").write(zf.read(lib))
        os.chmod(os.path.join(za, "zipalign.bin"), 0o755)
        write_exec(os.path.join(za, "zipalign"), '#!/bin/sh\nD=$(dirname "$(readlink -f "$0")")\n'
                   'LD_LIBRARY_PATH="$D/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" exec "$D/zipalign.bin" "$@"\n')
    # d8/r8 from Google's Maven repository (BSD-3 / Apache-2, no SDK licence)
    fetch("r8", os.path.join(DEV, f"r8-{R8_VER}.jar"))
    # kotlinc from JetBrains' release (Apache-2)
    if not os.path.exists(os.path.join(DEV, "kotlinc", "bin", "kotlinc")):
        z = fetch("kotlinc", os.path.join(DEV, f"kotlin-compiler-{KOTLIN_VER}.zip"))
        zipfile.ZipFile(z).extractall(DEV); os.remove(z)
        for f in glob.glob(os.path.join(DEV, "kotlinc", "bin", "*")): os.chmod(f, 0o755)
    if getattr(a, "gradle", False) or getattr(a, "android_sdk", False):
        gradle_hosts_warning()
        if not gradle_cmd(None, quiet=True): install_gradle()
    if getattr(a, "android_sdk", False):
        install_sdk(a.accept_android_sdk_license)
    write_wrappers()
    if not getattr(a, "quiet", False):
        status(a)
    return 0

def gradle_hosts_warning():
    """A Gradle build downloads AGP, AndroidX and Material from Google Maven and Maven Central, and the SDK comes from
    dl.google.com: say so at once where the sandbox cannot reach them (the devkit-v1 mirror holds Gradle, not those)."""
    res = netcheck.check(list(netcheck.GRADLE_NEEDS))
    if netcheck.gradle_ok(res) is False:
        miss = ", ".join(h for h, ok in res.items() if not ok)
        log(f"WARNING: this sandbox cannot reach {miss}. Gradle builds need them (the mirror release has Gradle itself, not the "
            "Android SDK or the Maven libraries), so a Gradle build will fail here. Use the light build "
            "(apkrun dev new <dir> --lang kotlin|java) or build with Gradle on GitHub Actions.")
        return False
    return True

def install_gradle():
    z = fetch("gradle", os.path.join(DEV, f"gradle-{GRADLE_VER}-bin.zip"))
    zipfile.ZipFile(z).extractall(DEV); os.remove(z)
    os.chmod(os.path.join(DEV, f"gradle-{GRADLE_VER}", "bin", "gradle"), 0o755)

def install_sdk(accepted):
    """The Android SDK (platform, build-tools, platform-tools) through Google's sdkmanager. Its licence is Google's and
    must be accepted by the user, not by Claude: without --accept-android-sdk-license nothing is installed."""
    clt = os.path.join(SDK, "cmdline-tools", "latest", "bin", "sdkmanager")
    if not accepted:
        lic = sdk_license_text()
        p = os.path.join(DEV, "android-sdk-license.txt"); open(p, "w").write(lic)
        die("The Android SDK (needed for Gradle builds) has Google's licence, which THE USER must accept.\n"
            f"  Licence text: {p}  (also https://developer.android.com/studio/terms)\n"
            "  Ask the user. Only after they agree: apkrun dev setup --android-sdk --accept-android-sdk-license\n"
            "  Without it, the light build (no Gradle) works: apkrun dev build <folder with AndroidManifest.xml>")
    if not os.path.exists(clt):
        z = fetch("cmdline-tools", os.path.join(DEV, "cmdline-tools.zip"))
        tmp = os.path.join(SDK, "cmdline-tools", "_x"); shutil.rmtree(tmp, ignore_errors=True)
        zipfile.ZipFile(z).extractall(tmp); os.remove(z)
        shutil.rmtree(os.path.join(SDK, "cmdline-tools", "latest"), ignore_errors=True)
        os.replace(os.path.join(tmp, "cmdline-tools"), os.path.join(SDK, "cmdline-tools", "latest")); shutil.rmtree(tmp)
        for f in glob.glob(os.path.join(SDK, "cmdline-tools", "latest", "bin", "*")): os.chmod(f, 0o755)
    log("sdkmanager " + " ".join(SDK_PACKAGES) + "  (the user accepted the Android SDK licence)")
    # sdkmanager asks once per licence of the packages being installed; the answers are the user's acceptance
    p = subprocess.run([clt, f"--sdk_root={SDK}"] + SDK_PACKAGES, input="y\n" * 20, capture_output=True, text=True, errors="replace")
    if p.returncode != 0 or not glob.glob(os.path.join(SDK, "build-tools", "*", "apksigner")):
        print(clean(p.stdout + p.stderr)[-4000:], file=sys.stderr); die("sdkmanager failed", 1)

def sdk_license_text():
    try:
        x = urllib.request.urlopen("https://dl.google.com/android/repository/repository2-3.xml", timeout=60).read().decode()
        m = re.search(r'<license id="android-sdk-license"[^>]*>(.*?)</license>', x, re.S)
        return m.group(1).strip() if m else "see https://developer.android.com/studio/terms"
    except Exception:
        return "see https://developer.android.com/studio/terms"

def write_exec(p, text):
    open(p, "w").write(text); os.chmod(p, 0o755)

def write_wrappers():
    """DEV/bin: one command per tool, so `export PATH=$(apkrun dev path):$PATH` gives them all."""
    os.makedirs(BIN, exist_ok=True)
    t = T()
    q = lambda s: "'" + s.replace("'", "'\\''") + "'"
    smali_cp = ":".join(sorted(glob.glob(os.path.join(DEPS, "tools-libs", "*.jar"))))
    w = {
        "aapt2": f'exec {q(t["aapt2"])} "$@"',
        "apktool": f'exec java -jar {q(t["apktool"])} "$@"' if t["apktool"] else None,
        "jadx": f'exec {q(t["jadx"])} "$@"' if t["jadx"] else None,
        "baksmali": f'exec java -cp {q(smali_cp)} com.android.tools.smali.baksmali.Main "$@"',
        "smali": f'exec java -cp {q(smali_cp)} com.android.tools.smali.smali.Main "$@"',
        "d8": f'exec java -Xmx2g -cp {q(t["d8"])} com.android.tools.r8.D8 "$@"' if t["d8"] else None,
        "r8": f'exec java -Xmx2g -cp {q(t["d8"])} com.android.tools.r8.R8 "$@"' if t["d8"] else None,
        "kotlinc": f'exec {q(t["kotlinc"])} "$@"' if t["kotlinc"] else None,
        "zipalign": f'exec {q(t["zipalign"])} "$@"' if t["zipalign"] else None,
        "uber-apk-signer": f'exec java -jar {q(t["uber-apk-signer"])} "$@"',
        "bundletool": f'exec java -jar {q(t["bundletool"])} "$@"' if t["bundletool"] else None,
        "apkeditor": f'exec java -jar {q(t["apkeditor"])} "$@"' if t["apkeditor"] else None,
        "apkrun": f'exec python3 {q(APKRUN)} "$@"',
    }
    if t["build-tools"]:
        for n in ("apksigner", "dexdump", "aapt"):
            if os.path.exists(os.path.join(t["build-tools"], n)): w[n] = f'exec {q(os.path.join(t["build-tools"], n))} "$@"'
        # not adb: the emulator (apkrun android) runs its own adb, and an adb of another version kills that server
        for n in ("apkanalyzer", "sdkmanager", "lint"):
            f = os.path.join(SDK, "cmdline-tools", "latest", "bin", n)
            if os.path.exists(f): w[n] = f'exec {q(f)} --sdk_root={q(SDK)} "$@"' if n == "sdkmanager" else f'exec {q(f)} "$@"'
    if t["gradle"] and os.path.isabs(t["gradle"][0]): w["gradle"] = f'exec {q(t["gradle"][0])} "$@"'
    for n, body in w.items():
        if body: write_exec(os.path.join(BIN, n), "#!/bin/sh\n" + body + "\n")

# ------------------------------------------------------------------ status
def version_of(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60)
        return clean(p.stdout + p.stderr).strip().splitlines()[0][:80]
    except Exception as e:
        return f"? ({e.__class__.__name__})"

def status(a):
    t = T()
    rows = [
        ("java / javac", shutil.which("javac") and version_of(["javac", "-version"]), "JDK on PATH (17+ needed)"),
        ("aapt2", t["aapt2"], "resources (deps release)"),
        ("android.jar", t["android.jar"], "compile against API 34 (deps release; 28..34)"),
        ("d8 / r8", t["d8"], f"r8 {R8_VER}, Google Maven"),
        ("kotlinc", t["kotlinc"] and version_of([t["kotlinc"], "-version"]).replace("info: ", ""), f"Kotlin {KOTLIN_VER}, JetBrains release"),
        ("jadx", t["jadx"], "dex -> Java source (deps release)"),
        ("apktool", t["apktool"], "decode / rebuild resources + smali (deps release)"),
        ("smali / baksmali", t["smali-libs"], "smali 3 (deps release)"),
        ("zipalign", t["zipalign"], "AOSP zipalign 33.0.2 (from uber-apk-signer)"),
        ("signer", t["uber-apk-signer"], "apksig v1+v2+v3 (uber-apk-signer)"),
        ("bundletool", t["bundletool"], ".aab -> .apks (deps release)"),
        ("APKEditor", t["apkeditor"], "merge split APKs (deps release)"),
        ("gradle", t["gradle"] and " ".join(t["gradle"]), "project's gradlew, else gradle on PATH, else `dev setup --gradle`"),
        ("Android SDK", t["android-sdk"], "Gradle builds; `dev setup --android-sdk --accept-android-sdk-license` (USER accepts)"),
        ("build-tools", t["build-tools"], "apksigner / zipalign / d8 from the SDK"),
    ]
    if getattr(a, "json", False):
        print(json.dumps({k: v for k, v, _ in rows}, indent=1)); return 0
    print("ANDROID DEV KIT (apkrun dev)")
    for k, v, why in rows:
        print(f"  {'OK ' if v else '-- '} {k:17} {v if v else 'not installed'}" + ("" if v else f"   [{why}]"))
    print(f"  tools as commands: export PATH={BIN}:$PATH")
    light = all(t[k] for k in ("aapt2", "android.jar", "d8", "zipalign", "uber-apk-signer"))
    print("BUILD light (no Gradle): " + ("READY" if light else "run apkrun dev setup"))
    print("BUILD gradle: " + ("READY" if t["android-sdk"] and t["gradle"] else
                              "needs the Android SDK (licence: ask the user) " + ("" if t["gradle"] else "and Gradle")))
    print("DECOMPILE / REBUILD / SIGN: " + ("READY" if t["jadx"] and t["apktool"] and t["zipalign"] else "run apkrun dev setup"))
    return 0

# ------------------------------------------------------------------ build
def kind_of(p):
    if os.path.isfile(os.path.join(p, "apktool.yml")): return "apktool"
    if any(os.path.exists(os.path.join(p, f)) for f in ("gradlew", "settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts")):
        return "gradle"
    if os.path.isfile(os.path.join(p, "AndroidManifest.xml")): return "light"
    die(f"{p}: not a project I know. Expected one of: gradlew / build.gradle(.kts) (Gradle), AndroidManifest.xml + res/ + src/ "
        "(light build), apktool.yml (a folder from `apkrun dev decompile`)")

def build(a):
    p = os.path.abspath(a.project)
    k = kind_of(p)
    t0 = time.time()
    apk = {"light": build_light, "gradle": build_gradle, "apktool": build_apktool}[k](p, a)
    print(f"BUILD OK ({k}, {time.time() - t0:.0f} s): {apk}  ({os.path.getsize(apk) // 1024} KB)")
    return apk

def build_light(p, a):
    t = need("aapt2", "android.jar", "d8", "zipalign", "uber-apk-signer")
    api = getattr(a, "compile_sdk", None) or 34
    aj = os.path.join(DEPS, "android-platforms", f"android-{api}.jar")
    if not os.path.exists(aj): die(f"no android-{api}.jar; available: " + ", ".join(sorted(os.path.basename(x) for x in glob.glob(os.path.join(DEPS, 'android-platforms', '*.jar')))))
    b = os.path.join(p, "build"); shutil.rmtree(b, ignore_errors=True)
    for d in ("gen", "classes", "kotlin-classes", "dex"): os.makedirs(os.path.join(b, d))
    min_sdk = str(getattr(a, "min_sdk", None) or 24)
    # 1. resources -> base.apk + R.java
    flats = []
    if os.path.isdir(os.path.join(p, "res")):
        run([t["aapt2"], "compile", "--dir", os.path.join(p, "res"), "-o", os.path.join(b, "res.zip")], quiet=True)
        flats = [os.path.join(b, "res.zip")]
    link = [t["aapt2"], "link", "-I", aj, "--manifest", os.path.join(p, "AndroidManifest.xml"), "--java", os.path.join(b, "gen"),
            "--min-sdk-version", min_sdk, "--target-sdk-version", str(getattr(a, "target_sdk", None) or 34), "--auto-add-overlay",
            "-o", os.path.join(b, "base.apk")]
    if os.path.isdir(os.path.join(p, "assets")): link += ["-A", os.path.join(p, "assets")]
    run(link + flats, quiet=True)
    # 2. Kotlin, then Java (Kotlin sees the Java sources; javac sees the Kotlin classes)
    src = [os.path.join(p, "src"), os.path.join(b, "gen")]
    files = lambda ext: [os.path.join(dp, f) for s in src if os.path.isdir(s) for dp, _, fs in os.walk(s) for f in fs if f.endswith(ext)]
    java_src, kt_src = files(".java"), files(".kt")
    libs = sorted(glob.glob(os.path.join(p, "libs", "*.jar")))
    cp = [aj] + libs
    if kt_src:
        kc = need("kotlinc")["kotlinc"]
        stdlib = os.path.join(os.path.dirname(os.path.dirname(kc)), "lib", "kotlin-stdlib.jar")
        run([kc, "-no-jdk", "-no-reflect", "-jvm-target", "1.8", "-classpath", ":".join(cp), "-d", os.path.join(b, "kotlin-classes")]
            + kt_src + java_src, env=java_env("2g"), quiet=True)
        cp += [os.path.join(b, "kotlin-classes"), stdlib]; libs = libs + [stdlib]
    if java_src:
        # -source 8 with android.jar as the boot class path: the code compiles against Android's java.*, not the JDK's.
        # lambda-stubs.jar first: android.jar hides LambdaMetafactory.metafactory, which javac needs for a lambda (d8 desugars it)
        boot = lambda_stubs(aj) + ":" + aj
        run(["javac", "-nowarn", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-bootclasspath", boot, "-cp", ":".join(cp[1:]) or ".",
             "-d", os.path.join(b, "classes")] + java_src, quiet=True)
    jar = os.path.join(b, "app-classes.jar")
    with zipfile.ZipFile(jar, "w") as z:
        for root in (os.path.join(b, "classes"), os.path.join(b, "kotlin-classes")):
            for dp, _, fs in os.walk(root):
                for f in fs:
                    if f.endswith(".class"): z.write(os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), root))
    if not zipfile.ZipFile(jar).namelist(): die("no classes compiled (no .java or .kt under src/?)")
    # 3. dex (d8/r8 desugar lambdas and Java 8+ APIs for min-sdk). With libraries (the Kotlin stdlib, libs/*.jar), R8 drops
    # the library code the app does not use, as Gradle's minify would: every class of the app itself is kept as it is.
    mode = "--release" if getattr(a, "release", False) else "--debug"
    if libs and not getattr(a, "no_shrink", False):
        pkg = ET.parse(os.path.join(p, "AndroidManifest.xml")).getroot().get("package") or ""
        rules = os.path.join(b, "rules.pro")
        run(link[:1] + ["link"] + link[2:] + ["--proguard", os.path.join(b, "aapt-rules.pro")] + flats, quiet=True)   # keeps manifest components, onClick
        open(rules, "w").write("-dontobfuscate\n-dontoptimize\n-keepattributes *\n-ignorewarnings\n"
                               + (f"-keep class {pkg}.** {{ *; }}\n" if pkg else "") + "-keep class * extends android.app.Application { *; }\n")
        run(["java", "-Xmx2g", "-cp", t["d8"], "com.android.tools.r8.R8", mode, "--min-api", min_sdk, "--lib", aj,
             "--pg-conf", rules, "--pg-conf", os.path.join(b, "aapt-rules.pro"), "--output", os.path.join(b, "dex"), jar] + libs, quiet=True)
    else:
        run(["java", "-Xmx2g", "-cp", t["d8"], "com.android.tools.r8.D8", mode, "--min-api", min_sdk, "--lib", aj,
             "--output", os.path.join(b, "dex"), jar] + libs, quiet=True)
    dexes = sorted(glob.glob(os.path.join(b, "dex", "classes*.dex")))
    if not dexes: die("d8 wrote no classes.dex")
    # 4. package: base.apk + dex + native libs (stored, page-aligned by zipalign -p)
    unsigned = os.path.join(b, "unsigned.apk"); shutil.copy(os.path.join(b, "base.apk"), unsigned)
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
        for d in dexes: z.write(d, os.path.basename(d))
        jl = os.path.join(p, "jniLibs")
        for so in glob.glob(os.path.join(jl, "*", "*.so")):
            z.write(so, "lib/" + os.path.relpath(so, jl), compress_type=zipfile.ZIP_STORED)
    name = getattr(a, "out", None) or os.path.join(b, os.path.basename(p.rstrip("/")) + ".apk")
    return align_sign(unsigned, name, a)

LAMBDA_STUB = """package java.lang.invoke;
public final class LambdaMetafactory {
    public static final int FLAG_SERIALIZABLE = 1, FLAG_MARKERS = 2, FLAG_BRIDGES = 4;
    public static CallSite metafactory(MethodHandles.Lookup l, String n, MethodType t, MethodType s, MethodHandle i, MethodType d)
        throws LambdaConversionException { throw new UnsupportedOperationException(); }
    public static CallSite altMetafactory(MethodHandles.Lookup l, String n, MethodType t, Object... a)
        throws LambdaConversionException { throw new UnsupportedOperationException(); }
}
"""

def lambda_stubs(aj):
    """The role of the SDK's core-lambda-stubs.jar, compiled here: only javac reads it, it never goes into the APK."""
    jar = os.path.join(DEV, "lambda-stubs.jar")
    if os.path.exists(jar): return jar
    d = os.path.join(DEV, "lambda-stubs"); shutil.rmtree(d, ignore_errors=True)
    write(os.path.join(d, "src", "java", "lang", "invoke", "LambdaMetafactory.java"), LAMBDA_STUB)
    os.makedirs(os.path.join(d, "classes"))
    run(["javac", "-nowarn", "-source", "8", "-target", "8", "-bootclasspath", aj, "-d", os.path.join(d, "classes"),
         os.path.join(d, "src", "java", "lang", "invoke", "LambdaMetafactory.java")], quiet=True)
    with zipfile.ZipFile(jar + ".tmp", "w") as z:
        z.write(os.path.join(d, "classes", "java", "lang", "invoke", "LambdaMetafactory.class"), "java/lang/invoke/LambdaMetafactory.class")
    os.replace(jar + ".tmp", jar); shutil.rmtree(d)
    return jar

def gradle_cmd(p, quiet=False):
    if p and os.path.exists(os.path.join(p, "gradlew")):
        os.chmod(os.path.join(p, "gradlew"), os.stat(os.path.join(p, "gradlew")).st_mode | stat.S_IXUSR)
        return [os.path.join(p, "gradlew")]
    # no wrapper: Gradle GRADLE_VER (what the template's AGP needs; another major version, e.g. Gradle 9 on GitHub runners,
    # does not run AGP 8): the one on PATH when it is that version, else our own copy
    own = os.path.join(DEV, f"gradle-{GRADLE_VER}", "bin", "gradle")
    if os.path.exists(own): return [own]
    g = shutil.which("gradle")
    if g and os.path.realpath(g).split(os.sep)[-3:-2] == [f"gradle-{GRADLE_VER}"]: return [g]   # /opt/gradle-8.14.3/bin/gradle
    if g and not quiet:
        p_ = subprocess.run([g, "--version"], capture_output=True, text=True, errors="replace")
        if f"Gradle {GRADLE_VER}" in p_.stdout: return [g]
    return None

def find_sdk(p):
    for v in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(v) and os.path.isdir(os.path.join(os.environ[v], "platforms")): return os.environ[v]
    lp = os.path.join(p, "local.properties")
    if os.path.exists(lp):
        m = re.search(r"^sdk\.dir\s*=\s*(.+)$", open(lp).read(), re.M)
        if m and os.path.isdir(m.group(1).strip()): return m.group(1).strip()
    return SDK if os.path.isdir(os.path.join(SDK, "platforms")) else None

def build_gradle(p, a):
    sdk = find_sdk(p)
    if not sdk:
        die("a Gradle Android build needs the Android SDK, and nothing is installed.\n"
            "  Its licence is Google's: ASK THE USER. After their yes: apkrun dev setup --android-sdk --accept-android-sdk-license\n"
            "  No SDK: build the code with the light build instead (a folder with AndroidManifest.xml, res/, src/).")
    g = gradle_cmd(p)
    if not g:
        install_gradle(); g = gradle_cmd(p)
    lp = os.path.join(p, "local.properties")
    if not os.path.exists(lp):
        open(lp, "w").write(f"sdk.dir={sdk}\n"); log(f"wrote {lp} (sdk.dir={sdk})")
    aab = getattr(a, "aab", False)
    task = getattr(a, "task", None) or (("bundle" if aab else "assemble") + ("Release" if getattr(a, "release", False) else "Debug"))
    aab = aab or task.split(":")[-1].startswith("bundle")
    env = dict(os.environ, ANDROID_HOME=sdk, ANDROID_SDK_ROOT=sdk)
    t0 = time.time()
    log(f"gradle {task} in {p} ...")
    cmd = g + ["-p", p, task, "--console=plain", "--stacktrace"] + (getattr(a, "gradle_args", None) or [])
    proc = subprocess.run(cmd, cwd=p, env=env, capture_output=True, text=True, errors="replace")
    out = clean(proc.stdout + proc.stderr)
    open(os.path.join(p, "build-gradle.log") if os.access(p, os.W_OK) else os.devnull, "w").write(out)
    if proc.returncode != 0:
        # "^\s*> " keeps Gradle's indented cause chain too (which library, from which address, and the
        # network error), not only its one-line summary.
        errs = [l for l in out.splitlines() if re.search(r"^e: |error:|FAILURE|What went wrong|^\s*> ", l)]
        print("\n".join(errs[:60]) or out[-5000:], file=sys.stderr)
        die(f"gradle {task} FAILED (full log: {p}/build-gradle.log)", 1)
    if aab:
        return aab_to_apk(p, task, a)
    # our own signed copies (-signed.apk) are outputs of an earlier round, never the build's
    apks = [f for f in glob.glob(os.path.join(p, "**", "build", "outputs", "apk", "**", "*.apk"), recursive=True)
            if not f.endswith("-signed.apk")]
    # an up-to-date build keeps the old file: take the newest APK of this build type (debug/release from the task name)
    bt = "release" if "release" in task.lower() else "debug" if "debug" in task.lower() else ""
    apks = [f for f in apks if not bt or f"{os.sep}{bt}{os.sep}" in f] or apks
    if not apks: die(f"gradle {task} succeeded but wrote no APK under */build/outputs/apk/ (an .aab task? use assemble*)")
    apk = max(apks, key=os.path.getmtime)
    if "unsigned" in os.path.basename(apk):    # a release build with no signingConfig: align + sign with the debug key
        return align_sign(apk, apk.replace("-unsigned", "-signed"), a)
    if getattr(a, "out", None): shutil.copy(apk, a.out); apk = os.path.abspath(a.out)
    return apk

def aab_to_apk(p, task, a):
    """bundle* task -> the .aab, then bundletool's universal APK (every split merged) aligned and signed, to run it."""
    bt = "release" if "release" in task.lower() else "debug"
    aabs = [f for f in glob.glob(os.path.join(p, "**", "build", "outputs", "bundle", "**", "*.aab"), recursive=True)
            if f"{os.sep}{bt}{os.sep}" in f]
    if not aabs: die(f"gradle {task} wrote no .aab under */build/outputs/bundle/")
    aab = max(aabs, key=os.path.getmtime)
    t = need("bundletool", "zipalign", "uber-apk-signer")
    out = os.path.join(os.path.dirname(aab), "apkrun"); shutil.rmtree(out, ignore_errors=True); os.makedirs(out)
    apks = os.path.join(out, "universal.apks")
    run(["java", "-jar", t["bundletool"], "build-apks", "--bundle", aab, "--output", apks, "--mode", "universal"], quiet=True)
    with zipfile.ZipFile(apks) as z: open(os.path.join(out, "universal-unsigned.apk"), "wb").write(z.read("universal.apk"))
    log(f"AAB: {aab} -> bundletool universal APK (the Play Store would instead serve per-device splits from the .aab)")
    return align_sign(os.path.join(out, "universal-unsigned.apk"), getattr(a, "out", None) or os.path.join(out, "universal.apk"), a)

def warm(a):
    """Build each Gradle template once, so AppCompat, Material 3, ConstraintLayout, Compose and Kotlin are in Gradle's cache:
    a new project's first build then downloads nothing (and works with --gradle-args --offline)."""
    import devkit_templates as TPL
    if not find_sdk(DEV): die("dev warm needs the Android SDK (apkrun dev setup --android-sdk; the user accepts the licence)")
    base = os.path.join(DEV, "warm")
    for ui, lang in (("views", "kotlin"), ("compose", "kotlin")):
        d = os.path.join(base, f"{ui}-{lang}")
        if not os.path.isdir(d): TPL.create(d, f"com.apkrun.warm.{ui}", f"warm-{ui}", ui, lang)
        t0 = time.time()
        build_gradle(d, argparse.Namespace(task=f"assembleDebug", release=False, aab=False, out=None, gradle_args=None, ks=None))
        print(f"WARM {ui}/{lang}: {time.time() - t0:.0f} s")
    print("Gradle cache ready: " + ", ".join(f"{k} {v}" for k, v in TPL.VERSIONS.items()))
    return 0

def build_apktool(p, a):
    t = need("apktool", "zipalign", "uber-apk-signer")
    b = os.path.join(p, "build-apkrun"); os.makedirs(b, exist_ok=True)
    unsigned = os.path.join(b, "unsigned.apk")
    run(["java", "-jar", t["apktool"], "b", "-p", os.path.join(DEV, "apktool-framework"), p, "-o", unsigned, "-f"], quiet=True)
    base = os.path.basename(p.rstrip("/"))
    if base == "apktool": base = os.path.basename(os.path.dirname(p.rstrip("/")))
    name = getattr(a, "out", None) or os.path.join(b, base + "-rebuilt.apk")
    return align_sign(unsigned, name, a)

# ------------------------------------------------------------------ align + sign
def align_sign(src, dest, a):
    """zipalign -p 4 (uncompressed data on 4-byte boundaries, .so on pages), then sign v1+v2+v3 and verify both."""
    t = need("zipalign", "uber-apk-signer")
    dest = os.path.abspath(dest); os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".aligned.tmp"
    run([t["zipalign"], "-f", "-p", "4", src, tmp], quiet=True)
    os.replace(tmp, dest)
    cmd = ["java", "-jar", t["uber-apk-signer"], "-a", dest, "--overwrite", "--allowResign", "--skipZipAlign"]
    ks = getattr(a, "ks", None); pw = None
    if ks:
        pw = os.environ.get(getattr(a, "ks_pass_env", None) or "APKRUN_KS_PASS")
        if not pw: die("--ks needs the keystore password in an environment variable (default APKRUN_KS_PASS; never on the command line)")
        cmd += ["--ks", ks, "--ksAlias", a.ks_alias or "key0", "--ksPass", pw, "--ksKeyPass", os.environ.get("APKRUN_KS_KEY_PASS", pw)]
    secrets = (pw, os.environ.get("APKRUN_KS_KEY_PASS")) if ks else ()
    run(cmd, quiet=True, secrets=secrets)
    v = subprocess.run(["java", "-jar", t["uber-apk-signer"], "-a", dest, "-y"], capture_output=True, text=True, errors="replace")
    if v.returncode != 0 or "VERIFY" not in v.stdout: die("signature verification failed:\n" + clean(v.stdout + v.stderr)[-2000:])
    chk = subprocess.run([t["zipalign"], "-c", "-p", "4", dest], capture_output=True, text=True)
    if chk.returncode != 0: die("zipalign check failed after signing:\n" + chk.stdout[-2000:])
    signer = "your key" if ks else "the debug key of uber-apk-signer (same key in every session: updates install over each other)"
    log(f"aligned (zipalign -p 4, checked) and signed v1+v2+v3 with {signer}")
    return dest

def sign(a):
    src = os.path.abspath(a.apk)
    dest = a.out or re.sub(r"\.apk$", "", src) + "-signed.apk"
    print("SIGNED:", align_sign(src, dest, a)); return 0

def verify(a):
    t = need("zipalign", "uber-apk-signer")
    z = subprocess.run([t["zipalign"], "-c", "-p", "4", a.apk], capture_output=True, text=True)
    s = subprocess.run(["java", "-jar", t["uber-apk-signer"], "-a", a.apk, "-y", "--verbose"], capture_output=True, text=True, errors="replace")
    sig = [l.strip() for l in clean(s.stdout + s.stderr).splitlines() if re.search(r"VERIFY|scheme|Subject|SHA256|ERROR", l)]
    print("zipalign -c -p 4:", "OK" if z.returncode == 0 else "NOT ALIGNED")
    print("\n".join(sig[:20]))
    return 0 if z.returncode == 0 and s.returncode == 0 else 1

# ------------------------------------------------------------------ decompile
def decompile(a):
    t = need("apktool", "jadx")
    apk = os.path.abspath(a.apk)
    out = os.path.abspath(a.out or os.path.join("apkrun-decompiled", re.sub(r"\.(apk|xapk|apks|apkm)$", "", os.path.basename(apk))))
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    if not a.no_smali:
        # apktool: decoded AndroidManifest.xml + res/ + smali/ ; `apkrun dev build <out>/apktool` rebuilds it
        run(["java", "-jar", t["apktool"], "d", "-p", os.path.join(DEV, "apktool-framework"), "-f", apk, "-o", os.path.join(out, "apktool")]
            + (["--no-res"] if a.no_res else []), quiet=True)
        log(f"apktool: {out}/apktool  (smali/, res/, AndroidManifest.xml; rebuild: apkrun dev build {out}/apktool)")
    if not a.no_java:
        env = java_env(); env["JADX_OPTS"] = f"-Xmx{a.xmx}"
        cmd = [t["jadx"], "-d", os.path.join(out, "java"), "--no-res", "--show-bad-code", "-j", str(os.cpu_count() or 2)]
        if a.deobf: cmd.append("--deobf")
        p = subprocess.run(cmd + [apk], env=env, capture_output=True, text=True, errors="replace")
        errs = re.search(r"finished with errors, count: (\d+)", p.stdout + p.stderr)
        if p.returncode not in (0, 1) or not os.path.isdir(os.path.join(out, "java", "sources")):
            print(clean(p.stdout + p.stderr)[-3000:], file=sys.stderr); die("jadx failed", 1)
        n = sum(len(fs) for _, _, fs in os.walk(os.path.join(out, "java", "sources")))
        log(f"jadx: {out}/java/sources  ({n} files" + (f"; {errs.group(1)} methods jadx could not decompile cleanly: marked in the code" if errs else "") + ")")
    print(f"DECOMPILED ({time.time() - t0:.0f} s): {out}")
    print(f"  Java (read-only view, to understand the code): {out}/java/sources")
    print(f"  smali + resources (edit these, then rebuild):  {out}/apktool")
    print(f"  rebuild + align + sign: apkrun dev build {out}/apktool    loop: apkrun dev loop {out}/apktool")
    return 0

def baksmali(a):
    smali_cp = ":".join(sorted(glob.glob(os.path.join(need("smali-libs") and DEPS, "tools-libs", "*.jar"))))
    out = os.path.abspath(a.out or os.path.splitext(os.path.basename(a.input))[0] + "-smali")
    run(["java", "-cp", smali_cp, "com.android.tools.smali.baksmali.Main", "d", a.input, "-o", out], quiet=True)
    print("SMALI:", out); return 0

def smali(a):
    smali_cp = ":".join(sorted(glob.glob(os.path.join(need("smali-libs") and DEPS, "tools-libs", "*.jar"))))
    out = os.path.abspath(a.out or "classes.dex")
    run(["java", "-cp", smali_cp, "com.android.tools.smali.smali.Main", "a", a.input, "-o", out, "--api", str(a.api)], quiet=True)
    print("DEX:", out); return 0

# ------------------------------------------------------------------ new project
def new(a):
    import devkit_templates as TPL
    d = os.path.abspath(a.dir)
    if os.path.exists(d) and os.listdir(d): die(f"{d} exists and is not empty")
    if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", a.package): die("--package must look like com.example.app")
    ui = a.ui or ("views" if a.gradle else "light")
    if ui != "light" and not T()["android-sdk"]: gradle_hosts_warning()
    try: what = TPL.create(d, a.package, a.name or os.path.basename(d), ui, a.lang)
    except ValueError as e: die(str(e))
    print(f"NEW {what} project: {d}\n  next: apkrun dev loop {d} --scenarios {d}/scenarios.json"
          + ("\n  needs the Android SDK (Gradle)" if ui != "light" and not T()["android-sdk"] else ""))
    return 0

def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w", encoding="utf-8").write(text)

# ------------------------------------------------------------------ the loop
def loop(a):
    """build -> run with apkrun -> short summary. Fix, then run the same command again."""
    t0 = time.time()
    apk = build(a)
    tb = time.time() - t0
    pp = os.path.abspath(a.project).rstrip("/")
    base = os.path.basename(pp)
    if base == "apktool": base = os.path.basename(os.path.dirname(pp)) + "-mod"   # apkrun-decompiled/<app>/apktool
    name = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    out = os.path.abspath(a.report or os.path.join("apkrun-report", name))
    if a.emulator:
        cmd = [sys.executable, APKRUN, "android", "run", apk, "--out", out, "--explore", str(a.explore_taps)]
        if a.scenarios: cmd += ["--scenarios", a.scenarios]
    elif a.scenarios:
        cmd = [sys.executable, APKRUN, "run", apk, a.scenarios, "--out", out]
    else:
        cmd = [sys.executable, APKRUN, "smoke", apk, "--out", out] + (["--explore"] if a.explore else [])
    if not a.emulator:
        if a.locale: cmd += ["--locale", a.locale]
        if a.screens or a.explore: cmd.append("--screens")
    cmd += a.extra or []
    log("run: " + " ".join(os.path.basename(c) if i < 2 else c for i, c in enumerate(cmd)))
    t1 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    tr = time.time() - t1
    text = p.stdout + p.stderr
    open(os.path.join(out, "loop-run.log") if os.path.isdir(out) else os.devnull, "w").write(text)
    res = [l for l in text.splitlines() if l.startswith(("RESULT:", "ANDROID RESULT", "RESULT "))]
    print("=" * 70)
    print(f"LOOP  build {tb:.0f} s  run {tr:.0f} s  apk {apk}")
    print(res[-1] if res else ("(no RESULT line; last output:)\n" + clean(text)[-2500:]))
    fails = summarize(out)
    hist = os.path.join(out, "loop-history.txt")
    if os.path.isdir(out):
        with open(hist, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {res[-1] if res else 'no result'}  build={tb:.0f}s run={tr:.0f}s\n")
        print(f"report: {out}/report.txt   history: {hist}")
    print("NEXT: fix the code, then run the same `apkrun dev loop` command again." if fails or p.returncode else
          "NEXT: all passed. Read the report and look at the screenshots before you say it works.")
    return p.returncode

def summarize(out):
    rj = os.path.join(out, "report.json")
    if not os.path.exists(rj): return 0
    rep = json.load(open(rj, encoding="utf-8"))
    bad = [r for r in rep.get("results", []) if r.get("status") in ("FAIL", "WARN")]
    for r in bad[:8]:
        st = r.get("stack") or ""
        if isinstance(st, list): st = "\n".join(st)
        st = str(st).strip().splitlines()
        own = [l for l in st if rep.get("package", "~") in l][:3]          # the app's own frames: where to fix
        print(f"  {r['status']}: {r.get('name', '?')}" + (f" [{r['category']}]" if r.get("category") else ""))
        if r.get("failed_step"): print("      step " + str(r["failed_step"])[:200])
        if st: print("      " + st[0].strip()[:300])
        for l in own: print("      " + l.strip()[:200])
        for l in (r.get("logs") or [])[-2:]: print("      log " + str(l)[:200])
    if len(bad) > 8: print(f"  ... {len(bad) - 8} more in report.txt")
    return sum(r.get("status") == "FAIL" for r in bad)

# ------------------------------------------------------------------ CLI
def main(argv):
    ap = argparse.ArgumentParser(prog="apkrun dev", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="dcmd", required=True)
    s = sp.add_parser("setup", help="install the build / reverse-engineering tools (no licence to accept); --android-sdk for Gradle")
    s.add_argument("--android-sdk", action="store_true", help="also the Android SDK (Gradle builds). Google's licence: ask the user first")
    s.add_argument("--accept-android-sdk-license", action="store_true", help="the USER accepted the Android SDK licence (never on your own)")
    s.add_argument("--gradle", action="store_true", help=f"also Gradle {GRADLE_VER} when there is none on PATH")
    sp.add_parser("warm", help="fill Gradle's cache with AppCompat, Material 3, ConstraintLayout, Compose (builds the templates once)")
    st = sp.add_parser("status", help="what is installed"); st.add_argument("--json", action="store_true")
    sp.add_parser("path", help="print the folder of the tool commands (export PATH=$(apkrun dev path):$PATH)")

    def build_opts(p):
        p.add_argument("project", help="Gradle project, light project (AndroidManifest.xml + res/ + src/), or apktool folder")
        p.add_argument("--out", default=None, help="where to write the APK")
        p.add_argument("--release", action="store_true", help="release build (light: d8 --release; Gradle: assembleRelease, signed with the debug key if unsigned)")
        p.add_argument("--task", default=None, help="Gradle task (default assembleDebug)")
        p.add_argument("--aab", action="store_true", help="Gradle: build the App Bundle (bundleDebug/bundleRelease), then a universal APK from it with bundletool, to run")
        p.add_argument("--gradle-args", nargs=argparse.REMAINDER, default=None, help="passed to Gradle as is (must be last)")
        p.add_argument("--no-shrink", action="store_true", help="light build: dex the whole Kotlin stdlib / libs/*.jar (default: R8 drops the "
                       "library code the app does not use; the app's own classes are always kept)")
        p.add_argument("--min-sdk", type=int, default=None, help="light build (default 24)")
        p.add_argument("--target-sdk", type=int, default=None, help="light build (default 34)")
        p.add_argument("--compile-sdk", type=int, default=None, help="light build: android-N.jar, 28..34 (default 34)")
        p.add_argument("--ks", default=None, help="sign with this keystore (password in $APKRUN_KS_PASS) instead of the debug key")
        p.add_argument("--ks-alias", default=None); p.add_argument("--ks-pass-env", default=None, help="name of the variable that holds the password")
    b = sp.add_parser("build", help="build an APK (aligned + signed)"); build_opts(b)
    lp = sp.add_parser("loop", help="build, then run it with apkrun and summarize. Fix, run again"); build_opts(lp)
    lp.add_argument("--explore", action="store_true", help="Robolectric: tap every button, screen by screen (implies --screens)")
    lp.add_argument("--screens", action="store_true"); lp.add_argument("--locale", default=None)
    lp.add_argument("--scenarios", default=None, metavar="FILE.json", help="run this scenario file instead of the smoke test")
    lp.add_argument("--emulator", action="store_true", help="run on the emulator (apkrun android run; boot it first)")
    lp.add_argument("--explore-taps", type=int, default=10, help="emulator: taps for --explore (default 10)")
    lp.add_argument("--report", default=None, help="report folder (default apkrun-report/<project name>)")
    lp.add_argument("--extra", nargs=argparse.REMAINDER, default=None, help="more arguments for apkrun smoke/run/android run (must be last)")
    d = sp.add_parser("decompile", help="APK -> Java source (jadx) + smali and resources (apktool)")
    d.add_argument("apk"); d.add_argument("--out", default=None, help="default apkrun-decompiled/<name>")
    d.add_argument("--no-java", action="store_true"); d.add_argument("--no-smali", action="store_true")
    d.add_argument("--no-res", action="store_true", help="apktool: keep resources.arsc as is (faster rebuild, resources cannot be edited)")
    d.add_argument("--deobf", action="store_true", help="jadx: rename obfuscated names (a.a.b) to readable unique ones")
    d.add_argument("--xmx", default="3g")
    sg = sp.add_parser("sign", help="zipalign + sign an APK (debug key, or --ks)"); sg.add_argument("apk"); sg.add_argument("--out", default=None)
    sg.add_argument("--ks", default=None); sg.add_argument("--ks-alias", default=None); sg.add_argument("--ks-pass-env", default=None)
    sp.add_parser("verify", help="is the APK aligned and signed? (zipalign -c, apksig)").add_argument("apk")
    bs = sp.add_parser("baksmali", help="APK or .dex -> smali folder"); bs.add_argument("input"); bs.add_argument("--out", default=None)
    sm = sp.add_parser("smali", help="smali folder -> classes.dex"); sm.add_argument("input"); sm.add_argument("--out", default=None); sm.add_argument("--api", type=int, default=24)
    nw = sp.add_parser("new", help="create a small project to start from")
    nw.add_argument("dir"); nw.add_argument("--package", default="com.example.app"); nw.add_argument("--name", default=None)
    nw.add_argument("--lang", choices=("kotlin", "java"), default="kotlin")
    nw.add_argument("--ui", choices=("light", "views", "compose"), default=None, help="light = plain android.*, no Gradle (default); "
                    "views = Gradle + AndroidX + Material 3 widgets; compose = Gradle + Jetpack Compose + Material 3 (Kotlin)")
    nw.add_argument("--gradle", action="store_true", help="same as --ui views")
    a = ap.parse_args(argv)
    if a.dcmd == "path":
        if not os.path.isdir(BIN): write_wrappers()
        print(BIN); return 0
    if a.dcmd == "build": build(a); return 0
    return {"setup": setup, "status": status, "loop": loop, "decompile": decompile, "sign": sign, "verify": verify,
            "baksmali": baksmali, "smali": smali, "new": new, "warm": warm}[a.dcmd](a)
