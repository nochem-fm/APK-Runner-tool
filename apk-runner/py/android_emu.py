#!/usr/bin/env python3
"""apkrun android backend: run an APK on a REAL Android system image (Google emulator, software CPU emulation).

Works without KVM, but is SLOW (measured 2026-12-13 in a free Claude chat, 1 CPU, 3.9 GB: BOOTED after 6.7 min, ~3.2 GB of
RAM used; installing and using an app there was not measured. Older images took 20-60+ min). Designed for the sandbox rules:
 - a tool call lives max 300 s and kills background jobs -> the emulator is started detached (setsid) and
   `boot --wait N` is resumable: call it again until it reports BOOTED.
 - nothing is claimed unless it ran: every check records what was executed.
Stdlib only.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request

SDK = os.environ.get("APKRUN_ANDROID_SDK", os.path.expanduser("~/android-sdk"))
# Android version of the emulator: 30 (Android 11, the default; its SDK comes from this project's release, so it works in
# a sandbox) or 34 (Android 14; installed with the Android SDK's sdkmanager, as on GitHub runners, and needs KVM).
API = int(os.environ.get("APKRUN_EMU_API", "30"))
ANDROID_NAME = {30: "Android 11", 31: "Android 12", 33: "Android 13", 34: "Android 14", 35: "Android 15"}.get(API, f"API {API}")
AVD_NAME = "apkrun" if API == 30 else f"apkrun{API}"
RAM = "2048" if API == 30 else "3072"   # Android 14 swaps itself to death in 2 GB
AVD_DIR = os.path.expanduser(f"~/.android/avd/{AVD_NAME}.avd")
STATE = os.path.expanduser("~/.apkrun-android.json")
ADB = os.path.join(SDK, "platform-tools", "adb")
EMU = os.path.join(SDK, "emulator", "emulator")
_TOOL = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
VERSION = open(os.path.join(_TOOL, "VERSION")).read().strip()
REPORT_SCHEMA = 1   # same report.json schema number as apkrun's Robolectric reports
GUARD_JAR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "android", "wdguard.jar")
GUARD_LOG = "/data/local/tmp/wdguard.log"
SHIM_DIR = os.path.expanduser("~/.apkrun-shim")
SHIM_SO = os.path.join(SHIM_DIR, "libncpu.so")
# System image: "default" (plain AOSP Android, no Google apps: the default since 1.1.22) or "google_apis" (adds Google Play
# services, Chrome and Google apps; no Play Store). APKRUN_EMU_IMAGE / --image picks one; without it an SDK that already holds
# only the google_apis image (set up from android-v1 before 1.1.22) keeps using it.
IMAGE_TAGS = ("default", "google_apis")
TAG_ASKED = os.environ.get("APKRUN_EMU_IMAGE", "").strip()
if TAG_ASKED and TAG_ASKED not in IMAGE_TAGS:
    sys.exit(f"APKRUN_EMU_IMAGE={TAG_ASKED}: use one of {', '.join(IMAGE_TAGS)}")
def _img(tag): return f"system-images/android-{API}/{tag}/x86_64"
def _pick_tag():
    if TAG_ASKED: return TAG_ASKED
    for t in IMAGE_TAGS:
        if os.path.isdir(os.path.join(SDK, _img(t))): return t
    return "default"
TAG = _pick_tag()
IMG = _img(TAG)
# Android 11 (API 30) comes from this project's own GitHub release, so it works in a sandbox that cannot reach Google:
# android-v2 holds the default image, android-v1 the google_apis one (kept unchanged for older versions of apkrun).
RELEASE_BASE = "https://github.com/nochem-fm/APK-Runner-tool/releases/download/"
RELEASES = {"default": RELEASE_BASE + "android-v2", "google_apis": RELEASE_BASE + "android-v1"}
RELEASE = os.environ.get("APKRUN_ANDROID_RELEASE") or RELEASES[TAG]

ARM_ABIS = ("arm64_v8a", "armeabi_v7a", "armeabi")
ARM_HINT = ("the app has only ARM native code (.so), and this default AOSP image has no ARM translation (only x86_64/x86 apps "
            "run on it). Run it on the google_apis image, which translates ARM: `apkrun android setup --image google_apis`, "
            "then boot/run with --image google_apis (GitHub: emulator-image: google_apis).")

def image_for(apk):
    """the image an APK needs: google_apis when its native code is ARM only (ARM translation), else default"""
    import bundle
    return "google_apis" if bundle.needs_arm_translation(apk) else "default"

def image_for_cmd(a):
    t = image_for(a.apk); print(t)
    if t == "google_apis": log("ARM-only native code: this app needs the google_apis image (ARM translation)")
    return 0

def has_arm_translation():
    """google_apis x86_64 images carry Google's ARM translation (libndk_translation); the default AOSP ones do not
    (ro.product.cpu.abilist = x86_64,x86 on API 30, x86_64 on API 34; an arm64-only APK: INSTALL_FAILED_NO_MATCHING_ABIS)."""
    return TAG == "google_apis"

def image_label():
    return "default AOSP image, no Google apps" if TAG == "default" else "google_apis image: Play services, no Play Store"

def set_tag(tag):
    global TAG, IMG, RELEASE
    TAG, IMG = tag, _img(tag)
    RELEASE = os.environ.get("APKRUN_ANDROID_RELEASE") or RELEASES[tag]
APT_LIBS = "libpulse0 libnss3 libx11-6 libxcb1 libgl1 libasound2t64 libxkbcommon0 libxdamage1 libxcomposite1 libxrandr2 libxfixes3 libxext6 libdbus-1-3 libtcmalloc-minimal4t64 libbsd0"

SHIM_C = r'''#define _GNU_SOURCE
#include <unistd.h>
#include <dlfcn.h>
long sysconf(int n){static long(*r)(int);if(!r)r=dlsym(RTLD_NEXT,"sysconf");
 if(n==_SC_NPROCESSORS_ONLN||n==_SC_NPROCESSORS_CONF)return 2;return r(n);}
int get_nprocs(void){return 2;} int get_nprocs_conf(void){return 2;}
'''

NOT_TESTED = ["real GPU/video performance (software rendering, ~10-50x slower than a phone)", "real speed of arm64/armv7 native code (image is x86_64: ARM .so files run through Android's ARM translation, on top of software emulation)",
              "real telephony/Bluetooth/NFC hardware", "Google Play Store (no image here has it)", f"anything the app does only on a different Android version than API {API}"]
def not_tested():
    if TAG == "default":
        return [n for n in NOT_TESTED if not n.startswith("real speed of arm64")] + [
            "apps with only ARM native code (.so): the default image has no ARM translation, they do not install; `--image google_apis` runs them",
            "anything that needs Google Play services, Google sign-in or Chrome (the default image has none: Play "
            "services checks answer 'missing'; `--image google_apis` has them)"]
    return NOT_TESTED

def log(*a): print(*a, file=sys.stderr, flush=True)
def sh(cmd, timeout=60, env=None, shell=False):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, shell=shell)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"

def adb(*args, timeout=30):
    if args and args[0] == "shell":
        # `input tap|swipe|keyevent|motionevent` with plain arguments: one request to the shell server (srv) instead of
        # a new Java VM per call; anything else (several commands, `input text`, ...) goes to adb as before
        cmd = " ".join(args[1:])
        if INPUT_RE.fullmatch(cmd):
            o = srv(cmd, timeout=timeout + 30)
            if o is not None and o is not False: return 0, ""
    return sh([ADB] + list(args), timeout=timeout)

def app_pid(pkg, events_args=None):
    """The app's main process id, or ''. `pidof` alone said "the app process never appeared" for an app whose main screen
    was shown and resumed (rootmyandroid on the google_apis image, ARM-only through translation, F-Droid corpus
    2026-12-14; a later relaunch on the same device passed). So when pidof finds nothing (or does not answer in time
    under load) `ps -A` is asked too, and, with events_args (the logcat command for the events buffer), the system's
    own am_proc_start / am_proc_died records for the package."""
    rc, o = adb("shell", "pidof", pkg, timeout=30)
    if o.strip().split() and o.strip().split()[0].isdigit(): return o.strip().split()[0]
    rc, o = adb("shell", "ps -A -o PID,NAME,ARGS 2>/dev/null || ps -A", timeout=30)
    for l in o.splitlines()[1:]:
        f = l.split()
        if len(f) >= 2 and f[0].isdigit() and pkg in (f[1:3] + f[-1:]): return f[0]
    if events_args:
        ev = adb(*events_args, timeout=60)[1]
        died = set(re.findall(r"am_proc_died: \[\d+,(\d+)," + re.escape(pkg) + r"[,\]]", ev))
        live = [x for x in proc_starts(ev, pkg) if x not in died]
        if live and adb("shell", f"[ -d /proc/{live[-1]} ] && echo yes", timeout=30)[1].strip() == "yes": return live[-1]
    return ""

def proc_starts(ev, pkg):
    """pids of the app's main process that the system started (am_proc_start in the events log), oldest first"""
    return re.findall(r"am_proc_start: \[\d+,(\d+),\d+," + re.escape(pkg) + r",", ev)

def proc_end(ev, pkg):
    """the system's record of how the app's process ended (am_proc_died / am_kill), or ''"""
    ls = [l.strip() for l in ev.splitlines() if re.search(r"am_(proc_died|kill)\s*: \[[^\]]*," + re.escape(pkg) + r"[,\]]", l)]
    return ls[-1][-200:] if ls else ""

def load_state():
    try: return json.load(open(STATE))
    except Exception: return {}
def save_state(s): json.dump(s, open(STATE, "w"))

def host_report():
    cpus = os.cpu_count() or 1
    free = shutil.disk_usage(os.path.expanduser("~")).free / 2**30
    mem = 0
    try: mem = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1)) / 2**20
    except Exception: pass
    return {"cpus": cpus, "ram_gb": round(mem, 1), "free_disk_gb": round(free, 1), "kvm": os.path.exists("/dev/kvm")}

# ------------------------------------------------------------------ setup
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 22), b""): h.update(ch)
    return h.hexdigest()

def fetch(name, dest):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{RELEASE}/{name}", timeout=120) as r, open(dest, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 22)
            return
        except Exception as e:
            log(f"  retry {name}: {e}"); time.sleep(3)
    sys.exit(f"download failed: {name} (network blocked? give the user the release link to upload)")

def fetch_manifest():
    """the release's android-manifest.json, or None when the release does not exist (HTTP 404)"""
    import urllib.error
    for attempt in range(3):
        try:
            with urllib.request.urlopen(f"{RELEASE}/android-manifest.json", timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            log(f"  retry android-manifest.json: {e}"); time.sleep(3)
        except Exception as e:
            log(f"  retry android-manifest.json: {e}"); time.sleep(3)
    sys.exit(f"download failed: {RELEASE}/android-manifest.json (network blocked? give the user the release link to upload)")

def sdkmanager():
    for d in (SDK, os.environ.get("ANDROID_HOME", ""), os.environ.get("ANDROID_SDK_ROOT", "")):
        for sub in ("cmdline-tools/latest/bin/sdkmanager", "tools/bin/sdkmanager"):
            if d and os.path.exists(os.path.join(d, sub)): return os.path.join(d, sub)
    return shutil.which("sdkmanager")

def setup_sdkmanager():
    """API other than 30: the image comes from Google through the Android SDK's own sdkmanager (GitHub runners have it,
    with the SDK licences already accepted by the runner image). apkrun does not accept licences for you."""
    sm = sdkmanager()
    if not sm:
        sys.exit(f"APKRUN_EMU_API={API} needs the Android SDK's sdkmanager (GitHub runners have it; set APKRUN_ANDROID_SDK="
                 "$ANDROID_HOME). In a sandbox without it, use the default Android 11 (API 30), which comes from this project's release.")
    pk = ["platform-tools", "emulator", IMG.replace("/", ";")]
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(sm))))   # <root>/cmdline-tools/latest/bin/sdkmanager
    lic = os.path.join(root, "licenses")
    if os.path.realpath(root) != os.path.realpath(SDK) and os.path.isdir(lic) and not os.path.isdir(os.path.join(SDK, "licenses")):
        # the licences this machine's SDK already accepted (GitHub runner images ship them); apkrun accepts none itself
        os.makedirs(SDK, exist_ok=True); shutil.copytree(lic, os.path.join(SDK, "licenses")); log("using the SDK licences accepted in", root)
    log("sdkmanager", " ".join(pk))
    rc, out = sh([sm, f"--sdk_root={SDK}", "--install"] + pk, timeout=1500)
    if rc or not os.path.isdir(os.path.join(SDK, IMG)):
        sys.exit("sdkmanager could not install " + " ".join(pk) + (" (are the SDK licences accepted on this machine?)" if "licen" in out.lower() else "")
                 + ":\n" + out[-1500:])

def setup(a=None):
    h = host_report(); log("host:", h)
    def have(): return os.path.exists(EMU) and os.path.exists(ADB) and os.path.isdir(os.path.join(SDK, IMG))
    if API != 30 and not have():
        if not h["kvm"]: log(f"WARNING: {ANDROID_NAME} (API {API}) is only practical with KVM; without it the boot can take hours.")
        setup_sdkmanager()
    if have():
        log("SDK already present:", SDK, f"({TAG} image)")
    else:
        if h["free_disk_gb"] < 6.5: sys.exit(f"need ~6.5 GB free disk, have {h['free_disk_gb']} GB")
        man = fetch_manifest()
        if man is None and TAG == "default" and not os.environ.get("APKRUN_ANDROID_RELEASE"):
            # android-v2 (the default image) is not uploaded yet: Google's sdkmanager where there is one (GitHub runners),
            # else the google_apis image of android-v1, unless the user asked for the default image by name
            if sdkmanager():
                log("android-v2 is not published yet: installing the default image with this machine's sdkmanager")
                setup_sdkmanager()
            elif not TAG_ASKED:
                log("android-v2 (default image) is not published yet: using android-v1 (google_apis image)")
                set_tag("google_apis")
                man = fetch_manifest()
        if not have() and man is None:
            sys.exit(f"no Android release at {RELEASE} (the {TAG} image). Ask the user to publish it (see docs/ANDROID_RELEASE.md), "
                     "or use `--image google_apis` (release android-v1).")
    if not have():
        tmp = os.path.expanduser("~/apkrun-android-dl"); os.makedirs(tmp, exist_ok=True); os.makedirs(SDK, exist_ok=True)
        if man.get("image_type") and man["image_type"] != TAG:
            sys.exit(f"{RELEASE} holds the {man['image_type']} image, not {TAG}")
        groups = {}
        def get(f):
            dest = os.path.join(tmp, f["name"]); log("download", f["name"], f"{f['bytes']/1e6:.0f} MB")
            if not (os.path.exists(dest) and sha256(dest) == f["sha256"]):
                fetch(f["name"], dest)
                if sha256(dest) != f["sha256"]: sys.exit("sha256 mismatch: " + f["name"])
        # the parts come down 4 at a time (one stream from the release host is slower than the runner's network)
        import concurrent.futures
        files = [f for f in man["files"] if f["name"] != "android-manifest.json"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for _ in ex.map(get, files): pass
        for f in files:
            groups.setdefault(f["name"].split(".tar.gz.part")[0], []).append(os.path.join(tmp, f["name"]))
        for g, parts in groups.items():
            log("extract", g)
            rc, out = sh("cat " + " ".join(sorted(parts)) + f" | tar -xz -C '{SDK}'", timeout=280, shell=True)
            if rc: sys.exit("extract failed: " + out)
            for p in parts: os.remove(p)       # free disk: the emulator needs the space
        shutil.rmtree(tmp, ignore_errors=True)
        # drop unused emulator binaries (arm/i386) to save disk
        d = os.path.join(SDK, "emulator", "qemu", "linux-x86_64")
        for n in os.listdir(d):
            if "x86_64" not in n: os.remove(os.path.join(d, n))
    if os.geteuid() == 0:
        sh("apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq " + APT_LIBS, timeout=280, shell=True)
    fetch_data_template(); make_avd(); make_shim()
    print("android setup OK. Next: apkrun android boot --wait 240   (repeat until BOOTED)")
    return 0

def make_avd():
    os.makedirs(AVD_DIR, exist_ok=True)
    open(os.path.expanduser(f"~/.android/avd/{AVD_NAME}.ini"), "w").write(f"avd.ini.encoding=UTF-8\npath={AVD_DIR}\ntarget=android-{API}\n")
    open(os.path.join(AVD_DIR, "config.ini"), "w").write(
        f"AvdId={AVD_NAME}\nPlayStore.enabled=false\nabi.type=x86_64\navd.ini.encoding=UTF-8\nhw.cpu.arch=x86_64\nhw.cpu.ncore=2\nhw.ramSize={RAM}\n"
        "hw.lcd.width=720\nhw.lcd.height=1280\nhw.lcd.density=320\nhw.gpu.enabled=yes\nhw.gpu.mode=swiftshader_indirect\nhw.keyboard=yes\nhw.sdCard=no\n"
        f"disk.dataPartition.size=6442450944\nimage.sysdir.1={IMG}/\ntag.id={TAG}\ntag.display={'Google APIs' if TAG == 'google_apis' else 'Default Android System Image'}\nshowDeviceFrame=no\n")
    reset_userdata()

def kvm_usable():
    return os.access("/dev/kvm", os.R_OK | os.W_OK)

def emulator_makes_userdata():
    if API != 30: return True   # the pre-made /data image below is only known to work on Android 11
    return _makes_userdata_30()

def _makes_userdata_30():
    """With KVM and enough disk the emulator builds /data itself on the first boot (-wipe-data), as Android Studio does.
    The pre-made ext4 image below does NOT work with KVM: Android 11 then takes the "mount existing /data" path, finds no
    metadata-encryption key and never mounts /data (vold: "No key found", cryptfs mountFstab failed, zygote restart loop).
    Measured on GitHub runners 2026-12-11: pre-made image + KVM never booted (16 min); -wipe-data + KVM booted in ~40 s.
    Without KVM (software CPU) the pre-made image keeps working, and saves the 7.4 GB the emulator wants for its own."""
    return kvm_usable() and shutil.disk_usage(os.path.expanduser("~")).free / 2**30 >= 8

def reset_userdata(use_template=True):
    """Pre-made SPARSE 6 GB ext4 /data. The emulator would otherwise refuse to start with <7.4 GB free disk;
    a raw 1 MB template has no filesystem and Android then never mounts /data (verified: system_server never started).
    With KVM and enough disk no image is made: boot() passes -wipe-data instead (see emulator_makes_userdata)."""
    for n in os.listdir(AVD_DIR):
        if n.startswith(("userdata-qemu", "cache.img", "encryptionkey.img")) or n.endswith(".lock"): os.remove(os.path.join(AVD_DIR, n))
    if emulator_makes_userdata(): return
    t = data_template() if use_template else None
    if t and not kvm_usable():
        for f in DATA_FILES:
            rc, out = sh(["cp", "--sparse=always", os.path.join(t, f), os.path.join(AVD_DIR, f)], timeout=120)
            if rc: log("WARNING: copying the warm /data template failed, making an empty /data instead:", out); break
        else:
            log("/data: the warm template (state after a first boot; see `apkrun android make-data`)"); return
        for f in DATA_FILES:
            if os.path.exists(os.path.join(AVD_DIR, f)): os.remove(os.path.join(AVD_DIR, f))
    if kvm_usable():
        log("WARNING: KVM but less than 8 GB free disk: using the pre-made /data image, which does not boot with KVM on "
            "Android 11 (zygote restart loop). Free disk space (8 GB after setup) and run `apkrun android setup` again.")
    img = os.path.join(AVD_DIR, "userdata-qemu.img")
    with open(img, "wb") as f: f.truncate(6442450944)
    rc, out = sh(["mke2fs", "-t", "ext4", "-F", "-b", "4096", "-N", "65536", "-L", "userdata", "-O", "^has_journal", "-E", "lazy_itable_init=1", img])
    if rc: sys.exit("mke2fs failed (apt-get install e2fsprogs): " + out)

# ------------------------------------------------------------------ warm /data template (software CPU only)
# A first boot on an empty /data spends minutes on one-time work (package scan without a cache, dex2oat of the boot and
# system server jars, providers' first start): measured 2026-12-13 without KVM, the boot was 468 s and the guest then stayed
# 100% busy for another ~5 min, so the first app's install took 114 s instead of 5 s. A template is the AVD's /data files
# (the pre-made ext4 image plus the emulator's qcow2 overlay and the metadata-encryption key disk) saved after one first
# boot and that work, made by `apkrun android make-data` and published as a release. Used only without KVM (with KVM the
# emulator makes /data itself) and only for the system image it was made with (build fingerprint). Off: APKRUN_NO_DATA_TEMPLATE=1.
# Releases searched in order, the first one holding this image's template wins: android-data-v2 (google_apis, the image ARM-only
# apps run on) and android-data-v1 (default; a release is never changed, so a new image's template goes into a new tag).
DATA_RELEASES = ([os.environ["APKRUN_ANDROID_DATA_RELEASE"]] if os.environ.get("APKRUN_ANDROID_DATA_RELEASE")
                 else [RELEASE_BASE + "android-data-v2", RELEASE_BASE + "android-data-v1"])
DATA_FILES = ("userdata-qemu.img", "userdata-qemu.img.qcow2", "encryptionkey.img", "encryptionkey.img.qcow2")

def data_name(): return f"android-data-api{API}-{TAG}"
def data_dir(): return os.path.join(SDK, "apkrun-data", data_name())

def image_fingerprint():
    try: return re.search(r"ro\.system\.build\.fingerprint=(\S+)", open(os.path.join(SDK, IMG, "build.prop")).read()).group(1)
    except Exception: return None

def data_template():
    """folder of a warm /data template usable for this image, or None"""
    if os.environ.get("APKRUN_NO_DATA_TEMPLATE"): return None
    d = data_dir()
    try: meta = json.load(open(os.path.join(d, "template.json")))
    except Exception: return None
    if meta.get("fingerprint") != image_fingerprint() or meta.get("api") != API: return None
    return d if all(os.path.exists(os.path.join(d, f)) for f in DATA_FILES) else None

def fetch_data_template():
    """setup: get this image's warm /data template from the first of DATA_RELEASES that publishes it (a missing release or
    template is not an error: /data is then made empty, as before)."""
    if os.environ.get("APKRUN_NO_DATA_TEMPLATE") or API != 30 or kvm_usable() or data_template(): return
    t = rel = None
    for rel in DATA_RELEASES:
        try:
            with urllib.request.urlopen(f"{rel}/android-data-manifest.json", timeout=60) as r: man = json.load(r)
        except Exception as e:
            log(f"  no warm /data template in {rel} ({getattr(e, 'code', e)})"); continue
        t = next((x for x in man.get("templates", []) if x.get("name") == data_name() and x.get("fingerprint") == image_fingerprint()), None)
        if t: break
        log(f"  no warm /data template for this image ({data_name()}) in {rel}")
    if not t:
        log("no warm /data template for this image: the first boot makes /data from empty"); return
    tmp = os.path.join(SDK, "apkrun-data", t["file"]); os.makedirs(os.path.dirname(tmp), exist_ok=True)
    log("download", t["file"], f"{t['bytes']/1e6:.0f} MB (warm /data template, {rel})")
    try:
        with urllib.request.urlopen(f"{rel}/{t['file']}", timeout=120) as r, open(tmp, "wb") as f: shutil.copyfileobj(r, f, 1 << 22)
    except Exception as e:
        log("WARNING: template download failed, the first boot makes /data from empty:", e); return
    if sha256(tmp) != t["sha256"]: os.remove(tmp); log("WARNING: template sha256 mismatch: not used"); return
    shutil.rmtree(data_dir(), ignore_errors=True); os.makedirs(data_dir())
    rc, out = sh(f"tar -xzf '{tmp}' -C '{data_dir()}'", timeout=280, shell=True); os.remove(tmp)
    if rc or not data_template():
        shutil.rmtree(data_dir(), ignore_errors=True); log("WARNING: template unpack failed, not used:", out[-300:]); return
    log("warm /data template ready:", data_dir())

def guest_busy(window=20):
    """share of guest CPU time not idle over `window` s (from /proc/stat), or None"""
    rc, o = adb("shell", f"head -1 /proc/stat; sleep {window}; head -1 /proc/stat", timeout=window + 60)
    rows = [list(map(int, l.split()[1:])) for l in o.splitlines() if l.startswith("cpu ")]
    if rc or len(rows) != 2: return None
    tot = sum(rows[1]) - sum(rows[0]); idle = rows[1][3] + rows[1][4] - rows[0][3] - rows[0][4]
    return 1 - idle / tot if tot > 0 else None

def make_data(a):
    """Make this image's warm /data template: a first boot on an empty /data without KVM, wait until the guest has finished
    its first-boot work, stop cleanly, pack the AVD's /data files. For the release workflow (android-data-release.yml)."""
    if kvm_usable(): sys.exit("make-data needs software emulation (no KVM): with KVM the emulator makes /data itself, and the "
                              "template's pre-made /data image does not boot with KVM. Run it where /dev/kvm is not usable.")
    if API != 30: sys.exit("make-data: only Android 11 (API 30) uses a pre-made /data")
    out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    stop(); make_avd(); reset_userdata(use_template=False)
    t0 = time.time()
    while True:
        rc = boot(argparse_ns(wait=280, fresh=False, full=False, no_gms=False))
        if rc == 0: break
        if rc == 2 or time.time() - t0 > 3600: sys.exit("make-data: the emulator did not boot")
    boot_s = round(time.time() - t0); log(f"first boot: {boot_s} s; waiting for the first-boot work to finish")
    # wait for the guest to be idle (twice in a row under 25% busy). The default image was idle ~4 min after its first boot;
    # google_apis (Play services) stayed at 100% for more than 15 min: measured 2026-12-13, a template saved at a 15 min cap
    # left ~7 min of that work to every boot from it. Hence a cap of 45 min (APKRUN_SETTLE_MAX).
    t1, calm, cap = time.time(), 0, int(os.environ.get("APKRUN_SETTLE_MAX", "2700"))
    while calm < 2 and time.time() - t1 < cap:
        b = guest_busy(); log(f"  guest CPU busy: {'?' if b is None else f'{b:.0%}'}")
        calm = calm + 1 if b is not None and b < 0.25 else 0
    settle_s = round(time.time() - t1)
    if calm < 2: log(f"WARNING: the guest was still busy after {settle_s} s: the template keeps the rest of that work")
    adb("shell", "su 0 sync", timeout=120); adb("emu", "kill", timeout=60)
    for _ in range(120):
        if emu_pid() is None: break
        time.sleep(1)
    if emu_pid(): sys.exit("make-data: the emulator did not stop")
    meta = {"name": data_name(), "api": API, "image": TAG, "fingerprint": image_fingerprint(), "emulator": _revision(os.path.join(SDK, "emulator")),
            "first_boot_s": boot_s, "settle_s": settle_s, "settled": calm >= 2, "made": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), "apkrun": VERSION}
    json.dump(meta, open(os.path.join(AVD_DIR, "template.json"), "w"), indent=1)
    tgz = os.path.join(out, data_name() + ".tar.gz")
    rc, o = sh(["tar", "-cSzf", tgz, "-C", AVD_DIR, "template.json", *DATA_FILES], timeout=600)
    os.remove(os.path.join(AVD_DIR, "template.json"))
    if rc: sys.exit("make-data: tar failed: " + o)
    entry = dict(name=data_name(), file=os.path.basename(tgz), bytes=os.path.getsize(tgz), sha256=sha256(tgz),
                 fingerprint=meta["fingerprint"], emulator=meta["emulator"], first_boot_s=boot_s, settle_s=settle_s, settled=calm >= 2)
    mp = os.path.join(out, "android-data-manifest.json")
    man = json.load(open(mp)) if os.path.exists(mp) else {"templates": []}
    man["templates"] = [x for x in man["templates"] if x["name"] != entry["name"]] + [entry]
    json.dump(man, open(mp, "w"), indent=1)
    print(f"template {tgz} ({entry['bytes']/1e6:.0f} MB): first boot {boot_s} s, then {settle_s} s of first-boot work")
    return 0

def _revision(d):
    try: return re.search(r"Pkg\.Revision=(\S+)", open(os.path.join(d, "source.properties")).read()).group(1)
    except Exception: return None

def argparse_ns(**kw):
    import argparse
    return argparse.Namespace(**kw)

def make_shim():
    if (os.cpu_count() or 1) >= 2: return
    os.makedirs(SHIM_DIR, exist_ok=True)
    open(os.path.join(SHIM_DIR, "n.c"), "w").write(SHIM_C)
    rc, out = sh(["gcc", "-shared", "-fPIC", "-o", SHIM_SO, os.path.join(SHIM_DIR, "n.c"), "-ldl"])
    if rc: log("WARNING: cannot build CPU-count shim (needs gcc):", out)

# ------------------------------------------------------------------ boot
def emu_pid():
    rc, out = sh("ps -eo pid,args | grep '[q]emu-system-x86_64'", shell=True)
    m = re.match(r"\s*(\d+)", out)
    return int(m.group(1)) if m else None

def booted(tries=3):
    # under software emulation the guest is very busy right after boot (load avg 20+): a single 10 s adb call often
    # times out although the system is up (seen on 4 CPU / no KVM). Retry with a longer timeout.
    for i in range(tries):
        rc, out = adb("shell", "getprop", "sys.boot_completed", timeout=30)
        if rc == 0 and out.strip() == "1": return True
        if rc == 0 and out.strip() in ("", "0"): return False   # answered: really not booted yet
        time.sleep(3)
    return False

# ------------------------------------------------------------------ watchdog guard (see android/WatchdogGuard.java)
def guard_running():
    rc, out = adb("shell", "ps -A -o PID,ARGS | grep [W]atchdogGuard", timeout=30)
    return rc == 0 and "WatchdogGuard" in out

def ensure_guard():
    """Start the IActivityController that tells Android's Watchdog to keep waiting instead of killing system_server
    (on a TCG CPU the main thread is regularly blocked > 60 s during boot -> framework restart loop). Idempotent."""
    if os.environ.get("APKRUN_NO_GUARD") or not os.path.exists(GUARD_JAR): return "off"
    rc, st = adb("get-state", timeout=10)
    if rc != 0 or "device" not in st: return "adb-not-ready"
    rc, sz = adb("shell", "stat -c %s /data/local/tmp/wdguard.jar", timeout=30)
    same = sz.strip() == str(os.path.getsize(GUARD_JAR))
    if guard_running():
        if same: return "running"
        adb("shell", "pkill -f WatchdogGuard", timeout=30); log("watchdog guard: new version, restarting")   # pattern runs inside the emulator
    rc, o = adb("push", GUARD_JAR, "/data/local/tmp/wdguard.jar", timeout=60)
    if rc != 0: return "push-failed"
    adb("shell", f"CLASSPATH=/data/local/tmp/wdguard.jar setsid nohup app_process /system/bin apkrun.WatchdogGuard > {GUARD_LOG} 2>&1 < /dev/null &", timeout=30)
    log("watchdog guard started in the emulator")
    return "started"

# Google apps that eat CPU under TCG and are not needed to test an APK (measured: gms, search, messaging, docs ranked
# right after system_server). Disabled once per AVD with `pm disable-user` (persists in /data; undone by boot --fresh).
LITE_DISABLE = ["com.google.android.googlequicksearchbox", "com.google.android.apps.messaging", "com.google.android.apps.docs",
                "com.google.android.apps.maps", "com.google.android.apps.photos", "com.google.android.apps.youtube.music",
                "com.google.android.youtube", "com.google.android.videos", "com.google.android.gm", "com.google.android.calendar",
                "com.google.android.apps.wellbeing", "com.google.android.projection.gearhead", "com.google.android.apps.pixelmigrate",
                "com.google.android.apps.restore", "com.google.android.feedback", "com.google.android.partnersetup",
                "com.google.android.setupwizard", "com.google.android.tts", "com.android.chrome", "com.google.android.deskclock"]
LITE_GMS = ["com.google.android.gms", "com.google.android.gsf"]   # only with --no-gms: apps using Play services will then fail

LITE_ALREADY = []

def lighten(no_gms=False):
    """returns the packages disabled now (empty if already done or impossible)."""
    # the default AOSP image has none of these Google apps: skip the two `pm list packages` calls, made right after
    # boot while the guest is still 100% busy with first-boot work
    if TAG == "default": return []
    rc, out = adb("shell", "pm list packages -d", timeout=120)
    if rc != 0: return []
    already = set(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:"))
    LITE_ALREADY[:] = sorted(already & set(LITE_DISABLE + LITE_GMS))   # e.g. disabled in a warm /data template
    rc, out = adb("shell", "pm list packages", timeout=120)
    there = set(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:"))
    # the default image has none of these Google apps: nothing to disable there
    todo = [p for p in LITE_DISABLE + (LITE_GMS if no_gms else []) if p not in already and (rc != 0 or p in there)]
    if not todo: return []
    adb("shell", "; ".join(f"pm disable-user --user 0 {p} >/dev/null 2>&1" for p in todo), timeout=280)
    adb("shell", "su 0 setprop ctl.stop llkd", timeout=30)   # live-lock daemon: pure overhead in an emulator
    rc, out = adb("shell", "pm list packages -d", timeout=120)
    now = set(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:"))
    return [p for p in todo if p in now]

def guard_log():
    rc, out = adb("shell", "cat", GUARD_LOG, timeout=20)
    return out if rc == 0 else ""

def boot(a):
    st = load_state()
    if not os.path.exists(EMU) or not os.path.isdir(os.path.join(SDK, IMG)):
        log("android: not set up yet; running `apkrun android setup` first (~4 GB download, about 40 s on a fast network)")
        rc = setup(a)
        if rc: return rc
    if emu_pid() is None:
        cfg = os.path.join(AVD_DIR, "config.ini")
        if not os.path.isdir(os.path.join(SDK, IMG)): sys.exit(f"the {TAG} image is not installed: run `apkrun android setup`" + (f" --image {TAG}" if TAG_ASKED else ""))
        if not os.path.exists(cfg) or f"image.sysdir.1={IMG}/" not in open(cfg).read():
            log(f"the AVD was made for another image: making it again for the {TAG} image (fresh /data)"); make_avd()
        env = dict(os.environ, ANDROID_SDK_ROOT=SDK, ANDROID_HOME=SDK, ANDROID_I_WANT_MY_TCG="yes")
        if (os.cpu_count() or 1) < 2 and os.path.exists(SHIM_SO): env["LD_PRELOAD"] = SHIM_SO
        if getattr(a, "fresh", False) or not os.path.exists(os.path.join(AVD_DIR, "userdata-qemu.img")): reset_userdata()
        wipe = [] if os.path.exists(os.path.join(AVD_DIR, "userdata-qemu.img")) else ["-wipe-data"]   # KVM: the emulator makes /data
        cmd = [EMU, "-avd", AVD_NAME, "-no-window", "-no-audio", "-no-snapshot", "-no-metrics", "-gpu", "swiftshader_indirect",
               "-no-boot-anim", "-memory", RAM, "-cores", "2"] + wipe + ([] if kvm_usable() else ["-accel", "off"])
        if wipe: log("KVM: the emulator creates /data itself on this first boot (-wipe-data)")
        logf = open(os.path.expanduser("~/apkrun-emulator.log"), "w")
        subprocess.Popen(cmd, env=env, stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        st = {"started": time.time()}; save_state(st); log("emulator started (detached)")
        time.sleep(15)
        if emu_pid() is None:
            print("emulator exited immediately:\n" + "".join(open(os.path.expanduser("~/apkrun-emulator.log")).readlines()[-8:])); return 2
    deadline = time.time() + a.wait; guard_seen = 0
    while time.time() < deadline:
        if emu_pid() is None:
            print("emulator process died. log tail:\n" + "".join(open(os.path.expanduser("~/apkrun-emulator.log")).readlines()[-10:])); return 2
        # once the guard runs, check it every 30 s, not on every poll: each check is 3 adb calls, and right after boot
        # the guest is 100% busy for minutes (measured 2026-12-13, no KVM), so every call there costs seconds
        if time.time() - guard_seen > 30 and ensure_guard() in ("running", "started"): guard_seen = time.time()
        if booted():
            el = time.time() - st.get("started", time.time()); st["boot_seconds"] = round(el)
            if not getattr(a, "full", False):
                off = lighten(getattr(a, "no_gms", False))
                if off or LITE_ALREADY: st["lite_disabled"] = sorted(set(st.get("lite_disabled", []) + off + LITE_ALREADY))
                if off: log(f"lite: disabled {len(off)} Google apps not needed for testing")
            save_state(st)
            print(f"BOOTED after {el/60:.1f} min since start"); return 0
        time.sleep(3)   # was 10: boot is detected up to 7 s sooner, and a poll is one getprop
    el = (time.time() - st.get("started", time.time())) / 60
    _, st1 = adb("get-state", timeout=8); _, svc = adb("shell", "getprop init.svc.zygote", timeout=8)
    print(f"NOT YET booted ({el:.1f} min since start; adb={st1.strip()[:40]}, zygote={svc.strip()[:20]}). Call `apkrun android boot --wait N` again.")
    return 3

def stop(a=None):
    pid = emu_pid()
    if pid: os.kill(pid, 15); time.sleep(2)
    if emu_pid():
        try: os.kill(emu_pid(), 9)
        except Exception: pass
    print("stopped"); return 0

# ------------------------------------------------------------------ run an APK
def pkgs():
    rc, out = adb("shell", "pm", "list", "packages", "-3", timeout=60)
    return set(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:"))

RUN_LOCK = os.path.expanduser("~/.apkrun-android-run.lock")

def run(a):
    """One emulator, one screen: two `run`s at once tap into each other's app and mix screenshots and reports.
    A second `run` waits for the first (APKRUN_RUN_LOCK_WAIT seconds, default 3600) instead of running over it."""
    import fcntl
    fd = open(RUN_LOCK, "a+")
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fd.seek(0); who = fd.read().strip() or "?"
        log(f"another `apkrun android run` is using the emulator ({who}); waiting for it (runs on one emulator cannot overlap)")
        limit = time.time() + float(os.environ.get("APKRUN_RUN_LOCK_WAIT", "3600"))
        while True:
            time.sleep(5)
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); break
            except OSError:
                if time.time() > limit:
                    print(f"emulator busy: another `apkrun android run` ({who}) still holds {RUN_LOCK}. Run apps one after another."); return 2
    fd.seek(0); fd.truncate(); fd.write(f"pid {os.getpid()} {os.path.basename(a.apk)}"); fd.flush()
    try: return _run(a)
    finally:
        fd.seek(0); fd.truncate(); fd.flush(); fcntl.flock(fd, fcntl.LOCK_UN); fd.close()

def _run(a):
    if not booted(): print("emulator is not booted. Run `apkrun android boot --wait 240` until BOOTED."); return 2
    apk = os.path.abspath(a.apk); out = os.path.abspath(a.out or os.path.join("apkrun-report", os.path.splitext(os.path.basename(apk))[0] + "-android"))
    os.makedirs(out, exist_ok=True); res = []; t0 = time.time()
    def add(name, status, detail="", **kw): res.append({"name": name, "status": status, "detail": detail, **kw}); log(f"[{status}] {name}")
    # Animations off, as UI test runners do: uiautomator dump waits for an idle UI, and every transition under TCG takes
    # seconds. Measured 2026-12-11 (OgenPlay): `uiautomator dump --compressed` was NOT faster (8.09 s vs 8.08 s) and lost
    # 6 of 10 clickable nodes, so the full dump stays. Persists in /data until `boot --fresh`; APKRUN_KEEP_ANIMATIONS=1 keeps them.
    # --animations turns them back on (scale 1, as on a phone): the --video recording then shows real transitions, and
    # each tap costs more (uiautomator waits for an idle screen). The setting persists, so it is set either way.
    if getattr(a, "animations", False):
        adb("shell", "for k in window_animation_scale transition_animation_scale animator_duration_scale; do settings put global $k 1; done", timeout=60)
        add("animations on", "PASS", "window/transition/animator scales = 1 (--animations, as on a phone): real transitions in the video, "
            "slower taps" + ("" if kvm_fast() else " (no KVM: each transition takes seconds under software emulation)"))
    elif not os.environ.get("APKRUN_KEEP_ANIMATIONS"):
        adb("shell", "for k in window_animation_scale transition_animation_scale animator_duration_scale; do settings put global $k 0; done", timeout=60)
        add("animations off", "PASS", "window/transition/animator scales = 0 (faster screen reads; an app that depends on animations may look different)"
            + ("; the video shows screens jump instead of sliding (--animations keeps them)" if getattr(a, "video", False) else ""))
    if a.explore and a.tap_wait > 4 and not getattr(a, "animations", False):
        log(f"tip: animations are off, so --tap-wait 4 is usually enough (now {a.tap_wait} s); a slow app may need the default 8")
    home_before = adb("shell", "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME | tail -1", timeout=60)[1].strip()
    if "ResolverActivity" in home_before:
        # a launcher installed by an earlier test left HOME without a default: HOME then opens a "Use X as Home" chooser
        # that explore took for a dialog of the app under test (iRobot 2026-12-11, after the Nova run: 0 taps)
        q = adb("shell", "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME", timeout=60)[1]
        sysl = [l.strip() for l in q.splitlines() if re.match(r"\s*[\w.]+/[\w.$]+$", l) and "FallbackHome" not in l]
        sysl = [c for c in sysl if "nexuslauncher" in c or "launcher3" in c.lower()] or sysl
        if sysl:
            adb("shell", "cmd", "package", "set-home-activity", sysl[0], timeout=60); home_before = sysl[0]
            add("default home app", "PASS", f"HOME had no default (a chooser opened, probably left by an earlier test); {sysl[0]} set as default")
    splits = []
    import bundle
    if bundle.is_bundle(apk):
        # .xapk/.apkm/.apks/.zip (what sharing sites hand out): install base + every split in one session, as a phone's installer does
        try: b = bundle.unpack(apk, os.path.join(os.path.dirname(STATE), ".apkrun-android-work"))
        except ValueError as e: add("open bundle", "FAIL", str(e)); return finish(a, apk, None, res, out, t0)
        add("open bundle", "PASS", "\n".join(b["notes"]))
        apk, splits = b["base"], b["splits"]
    g = ensure_guard()
    add("watchdog guard", "PASS" if g in ("running", "started", "off") else "WARN",
        {"running": "running", "started": "started now", "off": "disabled (APKRUN_NO_GUARD)"}.get(g, g))
    def installed_size(p):
        rc, o = adb("shell", f"stat -c %s $(pm path {p} | head -1 | cut -d: -f2)", timeout=60)
        return int(o.strip()) if rc == 0 and o.strip().isdigit() else None
    before = pkgs()
    pkg = None
    if a.package and installed_size(a.package) == os.path.getsize(apk):
        pkg = a.package
        add("adb install", "PASS", "already installed (same size), not reinstalled")
    else:
        # right after boot the system may still be finishing (PackageManagerInternal null -> NPE): retry while that is the error.
        # Under TCG, install + dex2oat of a small APK took > 200 s (measured): allow 600 s, then check what really happened.
        for attempt in range(1, 9):
            if splits:
                rc, o = adb("install-multiple", "-r", "-t", "-g", apk, *splits, timeout=int(os.environ.get("APKRUN_INSTALL_TIMEOUT", "900")))
                if rc != 0 and "NO_MATCHING_ABIS" in o:
                    # keep only ABI splits this image can run (x86_64 natively; ARM only through the google_apis image's
                    # ARM translation: the default AOSP image has none, measured 2026-12-12)
                    ok_abi = ("x86_64", "x86") + (ARM_ABIS if has_arm_translation() else ())
                    abi_splits = [s for s in splits if bundle.abi_of(s)]
                    splits = [s for s in splits if bundle.abi_of(s) in (None,) + ok_abi]
                    if abi_splits and not any(bundle.abi_of(s) for s in splits):
                        add("native code for this image", "WARN", ARM_HINT)
                    rc, o = adb("install-multiple", "-r", "-t", "-g", apk, *splits, timeout=int(os.environ.get("APKRUN_INSTALL_TIMEOUT", "900")))
            else:
                rc, o = adb("install", "-r", "-t", "-g", apk, timeout=int(os.environ.get("APKRUN_INSTALL_TIMEOUT", "600")))
            ok = rc == 0 and "Success" in o
            m = re.search(r"INSTALL_FAILED_UPDATE_INCOMPATIBLE: Package (\S+) signatures do not match", o)
            if m and attempt == 1:
                # same package already installed with another signing key: a phone refuses the update too.
                # In the emulator: uninstall the old copy (its data is lost) and install again; reported as a finding.
                adb("uninstall", m.group(1), timeout=200)
                add("signature differs from the installed copy", "WARN", f"{m.group(1)} was installed with another signing key; a phone would refuse this "
                    "update (INSTALL_FAILED_UPDATE_INCOMPATIBLE) until the old app is uninstalled. Emulator: old copy uninstalled.")
                continue
            if ok or ("null object reference" not in o and "Can't find service" not in o and "not ready" not in o.lower()): break
            log(f"  system not ready yet (attempt {attempt}), waiting 20s"); time.sleep(20)
        new = pkgs() - before
        if not ok and rc == 124:
            cand = a.package or (sorted(new)[0] if len(new) == 1 else None)
            if cand and installed_size(cand) == os.path.getsize(apk):
                ok = True; o = "adb timed out, but the package is installed (pm path + size match)"
        detail = "\n".join(o.strip().splitlines()[:6])
        if not ok and "NO_MATCHING_ABIS" in o and not has_arm_translation(): detail += "\n" + ARM_HINT
        add(("adb install-multiple" if splits else "adb install") + (f" (attempt {attempt})" if attempt > 1 else ""), "PASS" if ok else "FAIL", detail)
        if not ok: return finish(a, apk, None, res, out, t0)
        # a reinstall (-r) of an app that is already there adds no new package: read the name from the APK itself
        pkg = a.package or (sorted(new)[0] if len(new) == 1 else None) or apk_package(apk)
    if not pkg: add("detect package", "FAIL", f"could not detect (new packages: {sorted(new)}); pass --package"); return finish(a, apk, None, res, out, t0)
    adb("shell", f"echo {pkg} > /data/local/tmp/wdguard.target")   # ANRs of this package are reported, others waited out
    # `logcat -c` alone clears main/system/crash but NOT events: a previous run's wm_finish_activity (BACK presses)
    # was reported as "the app closed its own activity" (Windroid 2026-12-10). Clear every buffer and also read only
    # from this run's start time.
    adb("logcat", "-b", "all", "-c")
    since = adb("shell", "date '+%m-%d %H:%M:%S.000'")[1].strip()
    since = since if re.fullmatch(r"\d\d-\d\d \d\d:\d\d:\d\d\.000", since) else None
    logcat_args = ["logcat", "-d", "-b", "main,system,crash,events", "-v", "threadtime"] + (["-T", since] if since else [])
    adb("shell", "am", "force-stop", pkg)
    adb("shell", "am", "broadcast", "-a", "android.intent.action.CLOSE_SYSTEM_DIALOGS", timeout=60)   # e.g. an old "isn't responding" dialog
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP"); adb("shell", "wm", "dismiss-keyguard")
    adb("shell", "input", "keyevent", "KEYCODE_HOME")   # so the screenshot never shows the previously tested app
    if getattr(a, "video", False): rec_start(add)        # from the launch on: the start of the app is part of the video
    # Android kills a process that has not attached to the system 10 s after its fork (am_kill ... "start timeout",
    # PROC_START_TIMEOUT). Under software emulation a big APK misses that (Windroid, 227 MB, arm64-only via ARM
    # translation): the process appeared and was killed, and the report said "never appeared". Relaunch up to 3 times;
    # a later start is faster (files are cached). Reported as emulation slowness, not as an app bug.
    t_start = time.time(); pid = ""; timeouts = 0; gone = ""; no_launcher = False
    for launch_try in range(3):
        rc, o = adb("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=120)
        # an app with no launcher screen (a plug-in module, a widget or service app: MAXS ContactsRead) has nothing for
        # monkey to start. It used to be a FAIL, then 150 s of waiting for a process that nobody starts, and the
        # corpus called the emulator broken with half of monkey's argument dump as the reason (2026-12-16).
        no_launcher = "No activities found" in o
        if launch_try == 0:
            add("launch launcher activity", "WARN" if no_launcher else "PASS" if "Events injected: 1" in o else "FAIL",
                "No activities found to run: the app has no launcher screen (a module, widget or service app); its exported "
                "screens can be started with --scenarios" if no_launcher else o.strip()[-300:])
        if no_launcher: break
        # under TCG starting a process can take a minute: wait for it to appear, then observe it for --observe seconds
        t_try = time.time()
        while time.time() - t_try < int(os.environ.get("APKRUN_START_WAIT", "150")):
            ev_args = logcat_args[:2] + ["-b", "events"] + logcat_args[4:]
            pid = app_pid(pkg, ev_args)
            if pid: break
            ev = adb(*ev_args, timeout=60)[1]
            if proc_starts(ev, pkg):   # it started and was already gone when looked for: it did start
                pid = proc_starts(ev, pkg)[-1]; gone = proc_end(ev, pkg) or "no longer running at the next check"; break
            if len(re.findall(r"am_kill\s*: \[[^\]]*," + re.escape(pkg) + r",[^\]]*start timeout", ev)) > timeouts: break
            time.sleep(3)
        if pid: break
        ev = adb(*(logcat_args[:2] + ["-b", "events"] + logcat_args[4:]), timeout=60)[1]
        n = len(re.findall(r"am_kill\s*: \[[^\]]*," + re.escape(pkg) + r",[^\]]*start timeout", ev))
        if n <= timeouts: break
        timeouts = n; log(f"  Android killed the starting process (start timeout, try {launch_try + 1}); launching again")
        time.sleep(5)
    if timeouts:
        add("process start timeout", "WARN", f"Android killed the app's starting process {timeouts}x because it did not attach within 10 s "
            "(am_kill ... start timeout). Software emulation is 10-50x slower than a phone; the tool launched it again." + (" The next start worked." if pid else ""))
    if not no_launcher: add("process started", "PASS" if pid else "FAIL", f"pid {pid} after {time.time()-t_start:.0f}s" + (f" (the system's am_proc_start; {gone})" if gone else "") if pid else
        ("the app process never appeared" + (" (killed by start timeout each time)" if timeouts else "")))
    if a.observe is None: a.observe = 10 if kvm_fast() else 20   # a start crash under KVM shows within seconds
    ev_args = logcat_args[:2] + ["-b", "events"] + logcat_args[4:]
    if not no_launcher:
        time.sleep(a.observe)
        o = app_pid(pkg, ev_args); alive = bool(o)
        end = "" if alive else proc_end(adb(*ev_args, timeout=60)[1], pkg)
        add("process alive after %ds" % a.observe, "PASS" if alive else "FAIL", "pid " + o if alive else "process is not running (crashed or exited)"
            + (f"; the system's record: {end}" if end else ""))
    rc, o = adb("shell", "dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity' | head -2", timeout=60)
    top = o.strip()
    if top: add("app activity on top", "PASS" if pkg in top else "WARN", top[:300])
    else: log("  (top activity not measured: dumpsys did not answer in time under emulation)")
    rc, log_all = adb(*logcat_args, timeout=120)
    open(os.path.join(out, "logcat.txt"), "w").write(log_all)
    # did the app's own activities finish themselves? (Android 11: wm_finish_activity ... ,app-request)
    # A splash/router screen that opens the next screen of the app and then finishes is normal, not a protection check
    # (File Manager Pro 2026-12-11: MainActivity -> FirstLaunchOnboardingActivity, then finish; it was reported as
    # "closed its own activity ... do not bypass", while the app went on running for 25 taps).
    ev = [(m.group(1), m.group(2)) for m in re.finditer(r"(wm_create_activity|wm_finish_activity): \[[^\]]*?(" + re.escape(pkg) + r"/[^,\]]+)", log_all)]
    fin, handed = [], []
    for k, (kind, act) in enumerate(ev):
        if kind != "wm_finish_activity" or not re.search(r"wm_finish_activity: \[[^\]]*?" + re.escape(act) + r",app-request", log_all): continue
        born = max([j for j in range(k) if ev[j] == ("wm_create_activity", act)], default=-1)
        nxt = [a for kd, a in ev[born + 1:k] if kd == "wm_create_activity" and a != act]   # opened by this screen before it closed
        (handed if nxt else fin).append(act + (f" -> {nxt[-1].split('/')[-1]}" if nxt else ""))
    fin, handed = sorted(set(fin)), sorted(set(handed))
    resumed = re.search(r"wm_on_resume_called: \[[^\]]*" + re.escape(pkg), log_all)
    if handed and not fin:
        add("app activity handed over", "PASS", "a screen of the app opened the next one and then closed itself (splash/router "
            "pattern, normal): " + ", ".join(handed))
    if fin:
        add("app activity stayed open", "WARN", "the app closed its own activity right after launch (finish(), reason app-request): " + ", ".join(fin)
            + ". This is the app's decision (e.g. a device/protection check), not an emulator crash; the screenshot then shows something else. Do not bypass it.")
    elif resumed and not handed:
        add("app activity resumed", "PASS", "wm_on_resume_called for " + pkg)
    fatal = [l for l in log_all.splitlines() if "FATAL EXCEPTION" in l or ("ANR in " + pkg) in l or (" E AndroidRuntime" in l and pkg in l)]
    if fatal and not crash_lines(log_all, pkg):
        add("no crash / ANR in logcat", "WARN", ANR_ONLY + "\n" + anr_reasons(log_all, pkg))
    elif fatal:
        i = log_all.find("FATAL EXCEPTION"); add("no crash / ANR in logcat", "FAIL", log_all[i:i + 1800] if i >= 0 else "\n".join(fatal[:10]))
    else: add("no crash / ANR in logcat", "PASS", "no FATAL EXCEPTION / ANR for this package")
    shot = os.path.join(out, "screen.png")
    if screencap(shot): add("screenshot", "PASS", shot)
    elif secure_window(pkg):
        # wa_logger mobile (corpus 2026-12-12): screencap fails for a window with FLAG_SECURE, on a phone too
        add("screenshot", "WARN", "no screenshot: the app marks its screen secure (FLAG_SECURE), so Android blocks screenshots of it "
            "(on a phone too). Not a tool problem; the screen's texts are still read for taps.")
    else: add("screenshot", "WARN", "screencap failed")
    # ---- interaction: the point of the tool is to USE the app (taps), not only to open it
    shots = os.path.join(out, "screens"); taps = []
    if a.tap or a.explore:
        os.makedirs(shots, exist_ok=True)
        for f in os.listdir(shots): os.remove(os.path.join(shots, f))
    if getattr(a, "scenarios", None):
        import emu_scenarios
        os.makedirs(shots, exist_ok=True)
        for f in os.listdir(shots):
            if f.startswith("scen"): os.remove(os.path.join(shots, f))
        emu_scenarios.run_all(pkg, os.path.abspath(a.scenarios), shots, min(a.tap_wait, 4), add)
    for i, step in enumerate(a.tap or [], 1):
        taps.append(tap_step(pkg, step, i, shots, a.tap_wait, add))
    global APP_LABEL
    APP_LABEL = app_label(apk)
    if a.explore: taps += explore(pkg, a.explore, len(taps) + 1, shots, a.tap_wait, add, a.explore_minutes)
    if taps:
        rc, log2 = adb(*logcat_args, timeout=120)
        open(os.path.join(out, "logcat.txt"), "w").write(log2)
        f2 = [l for l in log2.splitlines() if ("Process: " + pkg + ",") in l or ("ANR in " + pkg) in l]   # AndroidRuntime prints "Process: <pkg>, PID: n" under FATAL EXCEPTION
        if f2 and not fatal and not crash_lines(log2, pkg):
            # iRobot 2026-12-11: the same ANR (Firebase SessionLifecycleService, "executing service", load 3.7-5.1) was a WARN
            # with the emulation caveat at the tap and a FAIL here. An ANR alone is a WARN in both places; a crash stays FAIL.
            add("no crash / ANR during taps", "WARN", ANR_ONLY + "\n" + anr_reasons(log2, pkg))
        elif f2 and not fatal:
            i = log2.find("FATAL EXCEPTION"); add("no crash / ANR during taps", "FAIL", log2[i:i + 1800] if i >= 0 else "\n".join(f2[:10]))
        elif not fatal: add("no crash / ANR during taps", "PASS", f"{len(taps)} tap(s)")
    if getattr(a, "a11y", False):
        import a11y
        a11y.test(pkg, apk, shots, a.tap_wait, add, logcat_args)
    if getattr(a, "ime", False):
        import a11y
        a11y.ime_test(pkg, shots, a.tap_wait, add)
    # a dialog answered during --explore may have made the app the default home/dialer/SMS/browser app: undo it, or
    # every later test (HOME key, screenshots) would land in this app. No-op when it holds no role.
    for role in ("DIALER", "SMS", "BROWSER", "ASSISTANT"):
        adb("shell", "cmd", "role", "remove-role-holder", f"android.app.role.{role}", pkg, timeout=60)
    # on Android 11 removing the HOME role holder leaves the preferred home activity in place: set the old one back
    home_now = adb("shell", "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME | tail -1", timeout=60)[1].strip()
    if (home_now.startswith(pkg + "/") or "ResolverActivity" in home_now) and "/" in home_before and not home_before.startswith(("android/", pkg + "/")):
        adb("shell", "cmd", "package", "set-home-activity", home_before, timeout=60)
        add("default home app restored", "PASS", f"the app had become the default home app (or left HOME without a default) during the test; {home_before} set back so later tests start clean")
    rc, o = adb("shell", "su", "0", "id", timeout=15)
    add("root shell (su 0 id)", "PASS" if "uid=0" in o else "WARN", o.strip()[:120] + ("" if "uid=0" in o else "   (userdebug image should allow `adb root`; not available -> root-only features untestable)"))
    if a.uninstall: adb("uninstall", pkg)
    return finish(a, apk, pkg, res, out, t0)

# ------------------------------------------------------------------ interaction (taps, UI tree)
def png_from_raw(raw):
    """PNG bytes from `screencap` without -p (header: width, height, pixel format[, dataspace]; then RGBA pixels), or None.
    Encoding the PNG on the host instead of in the emulator: under software CPU emulation `screencap -p` took 3.1 s and the
    raw capture 2.1 s (measured 2026-12-13, Android 11, 720x1280). Same pixels; only the PNG compression differs."""
    import struct, zlib
    if len(raw) < 12: return None
    w, h, fmt = struct.unpack_from("<III", raw)
    hdr = len(raw) - w * h * 4
    if fmt != 1 or hdr not in (12, 16) or not (0 < w < 10000 and 0 < h < 10000): return None   # 1 = RGBA_8888
    stride = w * 4
    body = b"".join(b"\x00" + raw[hdr + y * stride: hdr + (y + 1) * stride] for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(body, 3)) + chunk(b"IEND", b""))

def screencap(path):
    if not os.environ.get("APKRUN_DEVICE_PNG"):
        try: r = subprocess.run([ADB, "exec-out", "screencap"], capture_output=True, timeout=60)
        except subprocess.TimeoutExpired: r = None
        png = png_from_raw(r.stdout) if r is not None and r.returncode == 0 else None
        if png:
            open(path, "wb").write(png); return True
    try: r = subprocess.run([ADB, "exec-out", "screencap", "-p"], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired: return False
    if r.returncode == 0 and r.stdout[:4] == b"\x89PNG":
        open(path, "wb").write(r.stdout); return True
    return False

def secure_window(pkg):
    """True if a window of the package on screen has FLAG_SECURE (screenshots of it are blocked by Android)"""
    if not pkg: return False
    rc, o = adb("shell", "dumpsys window windows", timeout=60)
    cur = False
    for l in (o or "").splitlines():
        if re.match(r"\s*Window #\d+ Window\{", l): cur = pkg in l
        if cur and re.search(r"\bfl=.*\bSECURE\b", l): return True
    return False

UI_XML = "/data/local/tmp/apkrun-ui.xml"
SRV = {"p": None, "q": None, "fails": 0}

def _srv_stop():
    p = SRV["p"]; SRV["p"] = None
    if p and p.poll() is None:
        try: p.stdin.write("quit\n"); p.stdin.flush(); p.wait(timeout=5)
        except Exception:
            try: p.kill()
            except Exception: pass

def _srv_line(timeout):
    import queue
    try: return SRV["q"].get(timeout=timeout)
    except queue.Empty: return None

def srv(request, timeout=120):
    """Run `dump PATH` or `input ...` in one long-lived process in the emulator (android/ShellServer.java: Android's own
    DumpCommand and Input classes, run again for each request). Returns the answer after "SRV OK" ("" for input, the XML
    for dump), False when the device answered "SRV FAIL", or None when the server is not usable: the caller then runs the
    plain adb command, as before. Under software CPU emulation `uiautomator dump` took ~6 s and `input tap` ~5 s, ~4 s of
    each starting its Java VM (measured 2026-12-13). APKRUN_NO_SHELL_SERVER=1 turns it off; after 2 failures (no answer,
    process gone) in a run it is not tried again."""
    if os.environ.get("APKRUN_NO_SHELL_SERVER") or SRV["fails"] >= 2: return None
    import base64, queue, threading, atexit
    p = SRV["p"]
    if p is None or p.poll() is not None:
        try:
            p = subprocess.Popen([ADB, "shell", "CLASSPATH=/system/framework/uiautomator.jar:/system/framework/input.jar:"
                                  "/data/local/tmp/wdguard.jar exec app_process /system/bin apkrun.ShellServer"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 encoding="utf-8", errors="replace", bufsize=1)
        except OSError: SRV["fails"] = 99; return None
        q = queue.Queue(); SRV.update(p=p, q=q)
        def pump(f=p.stdout, q=q):
            for l in f: q.put(l.rstrip("\r\n"))
            q.put(None)
        threading.Thread(target=pump, daemon=True).start()
        if not SRV.get("atexit"): atexit.register(_srv_stop); SRV["atexit"] = True
        while True:
            l = _srv_line(90)
            if l == "SRV READY": break
            if l is None:   # no jar with ShellServer on the device (APKRUN_NO_GUARD), or app_process failed
                _srv_stop(); SRV["fails"] += 1; return None
    try: p.stdin.write(request + "\n"); p.stdin.flush()
    except Exception: _srv_stop(); SRV["fails"] += 1; return None
    while True:
        l = _srv_line(timeout)
        if l is None: _srv_stop(); SRV["fails"] += 1; return None
        if l == "SRV OK" or l.startswith("SRV OK "):
            data = l[7:]
            return base64.b64decode(data).decode("utf-8", "replace") if request.startswith("dump ") else data
        if l.startswith("SRV FAIL"): return False
        # other lines are what the commands print themselves ("UI hierchary dumped to: ...")

INPUT_RE = re.compile(r"input (tap|swipe|keyevent|motionevent)( [A-Za-z0-9_]+)+")

def uidump():
    """the screen's uiautomator XML through srv(): "" when the screen could not be read now, None: server not usable"""
    o = srv("dump " + UI_XML)
    return "" if o is False else o

def ui_nodes():
    """uiautomator view of the screen (also sees Jetpack Compose, which exposes semantics to accessibility).
    Each clickable node gets a label made of its own and its descendants' text/content-desc. ~15 s under TCG."""
    import xml.etree.ElementTree as ET
    o = uidump()
    if o is None:
        rc, o = adb("shell", f"uiautomator dump {UI_XML} >/dev/null 2>&1; cat {UI_XML}", timeout=120)
    else: rc = 0
    i = o.find("<?xml")
    if rc != 0 or i < 0: return None
    try: root = ET.fromstring(o[i:o.rfind(">") + 1])
    except ET.ParseError: return None
    # bidi marks (U+200E/F, U+202A-E, U+2066-9) wrap Hebrew app names inside English system dialogs:
    # "Set \u200e\u202bמסך הבית מתקדם\u202c\u200e as your default home app?" never matched the app label (2026-12-10)
    bidi = dict.fromkeys(map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"))
    for x in root.iter("node"):
        for k in ("text", "content-desc"):
            if x.get(k): x.set(k, x.get(k).translate(bidi))
    def texts(n): return [t for t in (x.get("text") or x.get("content-desc") for x in n.iter("node")) if t]
    # rows of a ListView-based popup/dropdown (VLC "Group by name | Group by folder", 2026-12-11) are not clickable
    # themselves: the list handles the tap. Direct children of a list are tap targets.
    in_list = {id(c) for p in root.iter("node") if re.search(r"(ListView|GridView|Spinner)$", p.get("class") or "")
               for c in p.findall("node")}
    res = []
    for n in root.iter("node"):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds") or "")
        if not m: continue
        x1, y1, x2, y2 = map(int, m.groups())
        if x2 <= x1 or y2 <= y1: continue
        # rows of a single/multi-choice dialog (CheckedTextView in a ListView) and bare switches are checkable but not
        # clickable: the list handles the tap. OgenPlay 2026-12-11 "איזה סינון יש במכשיר?": 6 options, explore saw
        # "no buttons", waited 52 s and pressed BACK. A user taps them, so they count as tappable.
        res.append({"pkg": n.get("package"), "clickable": n.get("clickable") == "true" or ((n.get("checkable") == "true" or id(n) in in_list) and n.get("enabled") != "false"), "enabled": n.get("enabled") != "false", "text": n.get("text") or "",
                    "desc": n.get("content-desc") or "", "rid": n.get("resource-id") or "", "focused": n.get("focused") == "true", "label": " / ".join(texts(n))[:80], "x": (x1 + x2) // 2, "y": (y1 + y2) // 2,
                    "bounds": n.get("bounds"), "long": n.get("long-clickable") == "true", "checkable": n.get("checkable") == "true", "checked": n.get("checked") == "true", "cls": n.get("class") or "", "scroll": n.get("scrollable") == "true",
                    "rect": (x1, y1, x2, y2)})
    return res

def screen_texts(nodes): return [n["text"] or n["desc"] for n in nodes if n["text"] or n["desc"]]

def app_on_top(pkg):
    """True if pkg is the foreground (top) app, False if it runs in the background, None if its process is gone.
    Read from /proc/<pid>/oom_score_adj (0 = top app): dumpsys is not usable here, it answers "Service dumps disabled
    due to hung system process" once the watchdog guard has deferred a kill, and uiautomator cannot read a screen
    that never goes idle."""
    pid = app_pid(pkg).split()
    if not pid: return None
    rc, o = adb("shell", "cat", f"/proc/{pid[0]}/oom_score_adj")
    return o.strip() == "0" if rc == 0 and o.strip().lstrip("-").isdigit() else None

def wait_readable(pkg, shots, tag, add, until, wait):
    """uiautomator dump needs an idle UI; a progress bar or animation keeps it busy (Windroid's engine install:
    several minutes). While the app is still on top, wait instead of pressing BACK (which left Windroid in the
    middle of its install, 2026-12-10). Returns the nodes, or None if the app is gone / not on top / time is up."""
    t0, shot = time.time(), None
    while time.time() < until:
        top = app_on_top(pkg)
        if not top: return None
        if shot is None:
            shot = os.path.join(shots, f"busy-{tag}.png")
            if not screencap(shot): shot = ""
        time.sleep(wait)
        nodes = ui_nodes()
        if nodes is not None:
            add(f"busy screen ({tag})", "PASS", f"the app stayed on top with a screen uiautomator could not read (animation or progress) "
                f"for {int(time.time() - t0)} s, then it settled" + (f"   screenshot: {shot}" if shot else ""), screenshot=shot or None)
            return nodes
    add(f"busy screen ({tag})", "WARN", f"the app stayed on top but its screen was never idle for {int(time.time() - t0)} s "
        "(continuous animation or a long progress screen): no more taps were possible" + (f"   screenshot: {shot}" if shot else ""),
        screenshot=shot or None)
    return None

def visual_change(a, b):
    """Share of pixels (status bar excluded) that differ between two screenshots, or None if Pillow is missing.
    Text alone misses visual changes: Windroid's dark theme was reported as "screen did not change" (2026-12-10)."""
    try:
        from PIL import Image, ImageChops
        ia, ib = Image.open(a).convert("L"), Image.open(b).convert("L")
        if ia.size != ib.size: return 1.0
        top = ia.size[1] // 20
        box = (0, top, ia.size[0], ia.size[1])
        d = ImageChops.difference(ia.crop(box), ib.crop(box)).point(lambda v: 255 if v > 24 else 0)
        return sum(d.histogram()[255:]) / float((box[2] - box[0]) * (box[3] - box[1]))
    except Exception:
        return None

def kvm_fast():
    """the emulator runs with KVM, so a screen read takes about 2 s (15 s without); APKRUN_FIXED_WAIT=1 says no"""
    return os.access("/dev/kvm", os.R_OK | os.W_OK) and not os.environ.get("APKRUN_FIXED_WAIT")

def settle(wait):
    """After a tap: with KVM, read the screen as soon as it is idle and two reads in a row are the same (usually 1-3 s),
    never longer than `wait` s. It used to sleep the whole --tap-wait (4-8 s) after every tap: in CI, explore of good.apk
    spent most of its 125 s waiting. Without KVM one uiautomator dump alone takes ~15 s, so the fixed wait stays there.
    Returns the nodes it read last (None if none could be read). APKRUN_FIXED_WAIT=1 brings back the fixed wait."""
    if not kvm_fast():
        time.sleep(wait); return None
    t0 = time.time(); time.sleep(min(1.0, wait)); prev = n = None
    while True:
        n = ui_nodes()
        if n is not None:
            sig = [(x["pkg"], x["text"], x["desc"], x["x"], x["y"]) for x in n]
            if sig == prev: return n
            prev = sig
        if time.time() - t0 >= wait: return n
        time.sleep(0.5)

def device_time():
    """the device's clock as logcat -T wants it ('MM-DD HH:MM:SS.000'), or None"""
    o = adb("shell", "date '+%m-%d %H:%M:%S.000'", timeout=20)[1].strip()
    return o if re.fullmatch(r"\d\d-\d\d \d\d:\d\d:\d\d\.000", o) else None

def intents_started(since, pkg=None):
    """Intents of activity starts logged since `since` ("START u0 {act=... dat=... cmp=...}" of ActivityTaskManager),
    without the app's own screens. Android logs the line before it looks for an app that handles the Intent, so a link
    that nothing can open (lite mode disables Chrome) is listed too. Android 14 shortens the data to scheme://host/..."""
    if not since: return []
    o = adb("logcat", "-d", "-b", "system,main", "-v", "brief", "-T", since, timeout=60)[1]
    out = []
    for m in re.finditer(r"START u\d+ \{([^}]*)\}", o):
        x = m.group(1).strip()
        if pkg and re.search(r"\bcmp=" + re.escape(pkg) + r"/", x): continue
        if x not in out: out.append(x)
    return out

def checked_states(nodes):
    """checked state of every checkable element (Switch, CheckBox, radio row), keyed by id/label and position"""
    return {(n["rid"] or n["label"], n["bounds"]): n["checked"] for n in (nodes or []) if n.get("checkable")}

def toggles(before_nodes, nodes):
    """'toggled X: checked false -> true' for each checkable element whose state changed"""
    b, a = checked_states(before_nodes), checked_states(nodes)
    return [f"toggled '{(k[0].split(':id/')[-1] or k[1])}': checked {str(v).lower()} -> {str(a[k]).lower()}" for k, v in b.items() if k in a and a[k] != v]

def no_browser_note(intents):
    st = load_state()
    if "com.android.chrome" in (st.get("lite_disabled") or []) and any("android.intent.action.VIEW" in x and re.search(r"dat=https?:", x) for x in intents):
        return " (lite mode disabled Chrome, so no browser can open a web link here: boot --full keeps it)"
    return ""

def after_tap(pkg, i, label, shots, wait, add, before, before_nodes=None, since=None):
    settled = settle(wait)
    alive = bool(app_pid(pkg))
    path = os.path.join(shots, f"tap-{i:02d}.png"); shot_ok = screencap(path)
    raw = settled if settled is not None else ui_nodes(); nodes = raw or []
    now = screen_texts(nodes); fg = {n["pkg"] for n in nodes}
    if not alive: what = "APP PROCESS GONE (crash or exit)"
    elif raw is None: what = "screen could not be read (UI not idle: animation or progress) - see the screenshot"
    elif anr_dialog(nodes): what = "ANR dialog: " + anr_dialog(nodes)
    elif nodes and pkg not in fg: what = "left the app (now on " + ", ".join(sorted(p for p in fg if p)) + ")"
    elif before is not None and now == before:
        tg = toggles(before_nodes, nodes)
        started = intents_started(since, pkg) if not tg else []
        prev = os.path.join(shots, f"tap-{i - 1:02d}.png")
        v = visual_change(prev, path) if shot_ok and os.path.exists(prev) and not tg else None
        if tg: what = "; ".join(tg)   # uiautomator's checked attribute: the texts of a Switch stay the same
        elif started: what = "started " + " | ".join(started)[:240] + ", the screen did not change" + no_browser_note(started)
        else: what = f"same text, but the picture changed ({v:.1%} of the screen: e.g. colors, selection, theme)" if v is not None and v > 0.002 else "screen did not change"
    else:
        what = "screen changed: " + " | ".join(t for t in now if t not in (before or []))[:200]
        tg = toggles(before_nodes, nodes)
        if tg: what += "; " + "; ".join(tg)
    add(f"tap {i}: {label}", "PASS" if alive else "FAIL", what + (f"   screenshot: {path}" if shot_ok else "   (no screenshot)"),
        screenshot=path if shot_ok else None)
    return {"i": i, "label": label, "alive": alive, "result": what, "screenshot": path if shot_ok else None}, nodes

def tap_step(pkg, step, i, shots, wait, add):
    """step = "x,y" or "text:<visible text or content-desc>" (substring; the clickable that contains it is tapped)."""
    nodes = ui_nodes() or []; before = screen_texts(nodes)
    if step.startswith("text:"):
        want = step[5:]
        hit = [n for n in nodes if n["clickable"] and want in n["label"]] or [n for n in nodes if want in (n["text"] + n["desc"])]
        if not hit:
            add(f"tap {i}: text '{want}'", "FAIL", "not found on screen. Visible: " + " | ".join(before)[:300]); return {"i": i, "label": want, "alive": None, "result": "not found"}
        x, y, label = hit[0]["x"], hit[0]["y"], f"'{want}' at {hit[0]['x']},{hit[0]['y']}"
    else:
        x, y = (int(v) for v in step.split(",")); label = f"{x},{y}"
    since = device_time()
    adb("shell", "input", "tap", str(x), str(y))
    return after_tap(pkg, i, label, shots, wait, add, before, nodes, since)[0]

def anr_dialog(nodes):
    """the system "<app> isn't responding" dialog (Android 11: package android, buttons Close app / Wait)"""
    for n in nodes:
        if n["pkg"] == "android" and re.search(r"isn.t responding|לא מגיב", n["text"]): return n["text"]
    return None

ANR_ONLY = ("no crash, but the app had ANR(s) (not responding). Under software emulation (10-50x slower than a phone) the 5 s input / "
            "20 s service timeouts are easy to hit: check on a real phone before calling it an app bug.")

def crash_lines(log, pkg):
    """lines of a real crash of pkg (FATAL EXCEPTION block naming the process), not ANRs"""
    return [l for l in log.splitlines() if ("Process: " + pkg + ",") in l]

def anr_reasons(log, pkg):
    ls = log.splitlines()
    return "\n".join(sorted({ls[k + 2].split("ActivityManager: ", 1)[-1] for k, l in enumerate(ls)
                             if ("ANR in " + pkg) in l and k + 2 < len(ls) and "Reason:" in ls[k + 2]}))[:600]

def dismiss_anr(nodes, pkg, add, i, tag):
    """report an ANR dialog of the app under test and press Wait (keeps the session going)"""
    txt = anr_dialog(nodes)
    if not txt: return False
    rc, ev = adb("logcat", "-d", "-b", "events", timeout=60)
    reason = ([l for l in ev.splitlines() if "am_anr" in l and pkg in l] or [""])[-1]
    add(f"ANR {tag}", "WARN", f"{txt}. {reason.split(',', 3)[-1].strip(' ]') if reason else ''} Under software emulation (10-50x slower "
        "than a phone, debug build) a 5 s input timeout is easy to hit: check this screen on a real phone before calling it an app bug.")
    w = [n for n in nodes if n["pkg"] == "android" and re.fullmatch(r"(?i)wait|המתן", n["text"] or "")]
    if w: adb("shell", "input", "tap", str(w[0]["x"]), str(w[0]["y"]))
    else: adb("shell", "input", "keyevent", "KEYCODE_BACK")
    return True

def cpu_ticks(pkg):
    """utime+stime of the app's process in clock ticks (/proc/<pid>/stat), or None."""
    pid = app_pid(pkg).split()
    if not pid: return None
    rc, o = adb("shell", "cat", f"/proc/{pid[0]}/stat")
    try: f = o[o.rindex(")") + 2:].split(); return int(f[11]) + int(f[12])
    except Exception: return None

def wait_progress(pkg, nodes, shots, tag, add, until, wait, still_polls=3):
    """The app shows a screen without anything to tap. Poll it while its text changes (a progress counter) or a
    clickable element appears; stop after `still_polls` polls without change. Returns (nodes, True) if it waited and
    the screen moved on (buttons appeared or the app left this screen), else (nodes, False)."""
    t0 = time.time(); shot = os.path.join(shots, f"wait-{tag}.png"); shot = shot if screencap(shot) else ""
    first = screen_texts(nodes); last = first; still = 0; polls = 0; cpu = cpu_ticks(pkg)
    # with KVM a poll every 3 s (a static screen cost 34 s in CI: 3 polls x 10 s); the CPU limit per poll scales with it
    every = 3 if kvm_fast() else max(wait, 10)
    while time.time() < until and still < still_polls:
        time.sleep(every)
        if not app_on_top(pkg): break
        cur = ui_nodes()
        if cur is None: continue   # busy (animation); the app is still on top
        polls += 1; nodes = cur
        if any(n["clickable"] and n["pkg"] == pkg for n in nodes) or pkg not in {n["pkg"] for n in nodes}: break
        texts = screen_texts(nodes); c = cpu_ticks(pkg)
        busy_cpu = c is not None and cpu is not None and c - cpu > 10 * every   # > 10% CPU since the last poll: still working
        cpu = c
        still = still + 1 if texts == last and not busy_cpu else 0
        last = texts
    moved = any(n["clickable"] and n["pkg"] == pkg for n in nodes)
    if polls == 0 and not moved: return nodes, False
    dur = int(time.time() - t0)
    if moved:
        add(f"wait screen ({tag})", "PASS", f"screen without buttons ({' | '.join(first)[:120]}) for {dur} s, then: {' | '.join(screen_texts(nodes))[:160]}"
            + (f"   screenshot: {shot}" if shot else ""), screenshot=shot or None)
        return nodes, True
    end = "time limit (--explore-minutes) reached" if time.time() >= until else "the screen stopped changing and the app used no CPU"
    add(f"wait screen ({tag})", "WARN", f"screen without buttons for {dur} s, {end}. First: {' | '.join(first)[:120]}  last: {' | '.join(last)[:120]}"
        + (f"   screenshot: {shot}" if shot else ""), screenshot=shot or None)
    return nodes, time.time() >= until

SYSTEM_DIALOG_PKGS = {"com.google.android.permissioncontroller", "com.android.permissioncontroller", "com.android.packageinstaller",
                      "com.google.android.packageinstaller", "android", "com.android.settings"}
POSITIVE = re.compile(r"(?i)^(allow|allow all the time|while using the app|only this time|ok|set as default|continue|accept|turn on|"
                      r"אישור|אפשר|הרשה|בזמן השימוש באפליקציה|רק הפעם|הגדרה כברירת מחדל|הגדר כברירת מחדל|המשך|הפעל)$")
APP_LABEL = None   # set by run() from the APK (aapt2), used to pick the app in "choose an app" dialogs

def apk_package(apk):
    """package name from the APK's manifest (aapt2 badging; without aapt2 the binary manifest is read directly), or None.
    The emulator job of CI has no Robolectric deps, so no aapt2: a second `run` of the same APK (a reinstall adds no new
    package) ended in "detect package FAIL" (2026-12-11)."""
    try:
        import a11y
        a = a11y.aapt2()
        if not a:
            import axml
            return axml.package_name(apk)
        o = subprocess.run([a, "dump", "badging", apk], capture_output=True, text=True, timeout=120, errors="replace").stdout
        m = re.search(r"^package: name='([^']+)'", o, re.M)
        return m.group(1) if m else None
    except Exception:
        return None

def app_label(apk):
    try:
        import a11y
        a = a11y.aapt2()
        if not a: return None
        o = subprocess.run([a, "dump", "badging", apk], capture_output=True, text=True, timeout=120, errors="replace").stdout
        m = re.search(r"application-label(?:-he)?:'([^']+)'", o) or re.search(r"application-label:'([^']+)'", o)
        return m.group(1) if m else None
    except Exception:
        return None

DIALOGS_SEEN = {}   # texts of a system screen -> times seen in this explore

def system_dialog(nodes, pkg, i, shots, wait, add):
    """The app opened a system dialog (runtime permission, "set as default home/dialer/SMS app", Settings page).
    Before: explore saw "left the app", pressed BACK 3x and stopped with 0 taps (onelauncher, 2026-12-10).
    Now: report it with a screenshot and answer it as a user who wants to use the app would (pick the app, confirm)."""
    fg = {n["pkg"] for n in nodes if n["pkg"]}
    if not nodes or pkg in fg or not fg <= SYSTEM_DIALOG_PKGS or anr_dialog(nodes): return False
    texts = screen_texts(nodes)
    key = tuple(sorted(set(texts)))
    if key in DIALOGS_SEEN:
        # OgenPlay 2026-12-11: its downloads screen opened "Install unknown apps" again after every answer; explore answered
        # the same screen 6 times in a row (6 identical lines) and tried nothing else. Answer a screen once; a repeat is a WARN.
        DIALOGS_SEEN[key] += 1
        if DIALOGS_SEEN[key] == 2:
            add(f"system dialog repeats before tap {i}", "WARN", "the app opened the same system screen again right after it was "
                "answered (" + " | ".join(texts)[:160] + "); not answered again: BACK")
        adb("shell", "input", "keyevent", "KEYCODE_BACK"); time.sleep(wait)
        return DIALOGS_SEEN[key] <= 3
    DIALOGS_SEEN[key] = 1
    shot = os.path.join(shots, f"dialog-{i:02d}-{len(DIALOGS_SEEN)}.png"); shot = shot if screencap(shot) else ""
    picked = ""
    # a Settings page with a switch ("Install unknown apps: Allow from this source", "Display over other apps"): the app's
    # name is only a header there; tapping it (the chooser rule below) did nothing and the switch stayed off (OgenPlay 2026-12-11)
    # only real switches: the role dialog "Set Nova Launcher as your default home app?" has RADIO rows (checkable too);
    # treating them as a switch pressed BACK instead of "Set as default" (Nova 2026-12-11)
    is_sw = lambda n: n["checkable"] and not n["checked"] and n.get("enabled", True) and re.search(r"(Switch|Toggle)", n.get("cls", ""))
    has_switch = any(is_sw(n) for n in nodes)
    if APP_LABEL and not has_switch:
        # the option rows of a role/chooser dialog are often not marked clickable; tapping the label selects the row
        row = [n for n in nodes if n["clickable"] and APP_LABEL in n["label"]] or \
              [n for n in nodes if (n["text"] or "").strip() == APP_LABEL]
        if row:
            adb("shell", "input", "tap", str(row[0]["x"]), str(row[0]["y"])); time.sleep(max(6, wait)); picked = f"picked '{APP_LABEL}', "
            nodes = ui_nodes() or nodes
    pos = [n for n in nodes if n["clickable"] and n.get("enabled", True) and POSITIVE.match((n["text"] or n["label"] or "").strip())]
    sw = [n for n in nodes if is_sw(n)]
    if sw and not pos:
        row = next((n for n in nodes if n["clickable"] and n["rect"][1] <= sw[0]["y"] <= n["rect"][3] and n["label"]), sw[0])
        adb("shell", "input", "tap", str(sw[0]["x"]), str(sw[0]["y"])); time.sleep(max(4, wait))
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        act = picked + f"turned on the switch '{(row['label'] or 'switch').strip()}', then BACK to the app"
    elif pos:
        adb("shell", "input", "tap", str(pos[0]["x"]), str(pos[0]["y"])); act = picked + f"tapped '{(pos[0]['text'] or pos[0]['label']).strip()}'"
    else:
        adb("shell", "input", "keyevent", "KEYCODE_BACK"); act = picked + "no confirm button found: pressed BACK"
    add(f"system dialog before tap {i}", "PASS", f"the app opened a system screen ({', '.join(sorted(fg))}): " + " | ".join(texts)[:220]
        + f". Answered as a user would: {act}." + (f"   screenshot: {shot}" if shot else ""), screenshot=shot or None)
    time.sleep(wait)
    return True

GESTURE_ORDER = ("tap", "long-press", "swipe-up", "swipe-left", "swipe-right", "drag")

def actions(nodes, pkg):
    """what can be tried on this screen: taps on clickable elements, then gestures (uiautomator marks long-clickable
    and scrollable nodes, Compose too): long press and drag on long-clickable ones, swipes on scrollable ones (the
    direction is not exposed, so up and left are tried), and a horizontal swipe across the screen (pagers, drawers,
    swipe-only areas). Each is (kind, node-or-None, label)."""
    mine = [n for n in nodes if n["pkg"] == pkg]
    acts = [("tap", n, n["label"] or n["bounds"]) for n in mine if n["clickable"]]
    for n in mine:
        lab = n["label"] or n["bounds"]
        if n["long"]: acts += [("long-press", n, lab), ("drag", n, lab)]
        if n["scroll"]: acts += [("swipe-up", n, lab), ("swipe-left", n, lab)]
    acts += [("swipe-left", None, "across the screen"), ("swipe-right", None, "across the screen")]
    return acts

def do_action(kind, n, nodes):
    """run one action with `input` (taps, swipes) or `input motionevent` (drag: hold, then move)"""
    W = max([x["rect"][2] for x in nodes] or [720]); H = max([x["rect"][3] for x in nodes] or [1280])
    x1, y1, x2, y2 = n["rect"] if n else (0, int(H * 0.35), W, int(H * 0.65))
    cx, cy, w, h = (x1 + x2) // 2, (y1 + y2) // 2, x2 - x1, y2 - y1
    if kind == "tap": adb("shell", "input", "tap", str(cx), str(cy))
    elif kind == "long-press": adb("shell", "input", "swipe", str(cx), str(cy), str(cx), str(cy), "1500")
    elif kind == "swipe-up": adb("shell", "input", "swipe", str(cx), str(y1 + int(h * 0.8)), str(cx), str(y1 + int(h * 0.2)), "300")
    elif kind == "swipe-left": adb("shell", "input", "swipe", str(x1 + int(w * 0.85)), str(cy), str(x1 + int(w * 0.15)), str(cy), "300")
    elif kind == "swipe-right": adb("shell", "input", "swipe", str(x1 + int(w * 0.15)), str(cy), str(x1 + int(w * 0.85)), str(cy), "300")
    elif kind == "drag":
        ty = min(H - 2, cy + 300)
        adb("shell", f"input motionevent DOWN {cx} {cy}; sleep 1.5; input motionevent MOVE {cx} {(cy + ty) // 2}; "
                     f"input motionevent MOVE {cx} {ty}; input motionevent UP {cx} {ty}", timeout=90)

def explore(pkg, max_taps, start_i, shots, wait, add, minutes=20):
    """Tap every clickable element of the app once, screen by screen (like a person trying each button).
    Screens are told apart by their clickable elements; BACK is pressed when nothing new is left or the app was left.
    Stops after max_taps, after `minutes`, or when the app is gone. An ANR dialog is reported and answered with Wait."""
    done, out, i, nodes, backs, t_end, anrs = set(), [], start_i, ui_nodes() or [], 0, time.time() + minutes * 60, 0
    exhausted = False   # the last screen inside the app had nothing new to tap
    dialogs = 0; DIALOGS_SEEN.clear(); relaunches = 0
    waited_sigs = set()  # screens without anything to touch that were already waited on (progress screens)
    while len(out) < max_taps and time.time() < t_end:
        if anr_dialog(nodes):
            anrs += 1; dismiss_anr(nodes, pkg, add, i, f"after tap {i - 1}"); time.sleep(wait); nodes = ui_nodes() or []
            if anrs > 3: add("explore stopped", "WARN", "the app kept showing ANR dialogs"); break
            continue
        if not nodes:
            busy = wait_readable(pkg, shots, f"after-tap-{i - 1:02d}", add, t_end, wait)
            if busy is not None: nodes = busy; continue
            if app_on_top(pkg) is None: add("explore stopped", "WARN", "the app process is gone"); break
            if app_on_top(pkg) and time.time() >= t_end: break
        if dialogs < 6 and system_dialog(nodes, pkg, i, shots, wait, add):
            dialogs += 1; nodes = ui_nodes() or []; continue
        if nodes and pkg not in {n["pkg"] for n in nodes} or not nodes:
            backs += 1
            if backs > 3 and not exhausted and relaunches < 2 and time.time() < t_end:
                # iRobot 2026-12-11: after an ANR the app was behind a system screen and explore gave up with 0 taps.
                # A user would open the app again from its icon.
                relaunches += 1; backs = 0
                adb("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=120)
                time.sleep(max(10, wait)); nodes = ui_nodes() or []
                add(f"explore: app opened again before tap {i}", "PASS" if pkg in {n["pkg"] for n in nodes} else "WARN",
                    "BACK did not lead back into the app, so it was opened again from its launcher icon, as a user would")
                continue
            if backs > 3:
                if exhausted: add("explore finished", "PASS", f"every element found was tried ({len(out)} taps and gestures); BACK then left the app")
                else: add("explore stopped", "WARN", "could not get back into the app with BACK (it is in the background or its screen could not be read)")
                break
            adb("shell", "input", "keyevent", "KEYCODE_BACK"); nodes = settle(wait) or ui_nodes() or []; continue
        # a screen is identified by its clickable elements, not all its text: a status/error line appearing after a tap
        # (e.g. "cannot open the privacy policy") must not make the same buttons look new (K-tune: re-tapped in a loop)
        sig = tuple(sorted(n["label"] or n["bounds"] for n in nodes if n["clickable"] and n["pkg"] == pkg))
        cand = [a for a in actions(nodes, pkg) if (sig, a[0], a[2]) not in done]
        # what was never tried anywhere first, taps before gestures, "back"-like buttons last (they only undo progress)
        backish = lambda a: bool(re.search(r"(?i)\bback\b|navigate up|חזרה|חזור|סגור|close", a[2]))
        tried = {k[1:] for k in done}
        cand.sort(key=lambda a: (backish(a), a[:1] + a[2:] in tried, GESTURE_ORDER.index(a[0]), a[1] is None))
        if sig not in waited_sigs and not any((n["clickable"] or n["long"] or n["scroll"]) and n["pkg"] == pkg for n in nodes):
            waited_sigs.add(sig)
            # a screen of the app with nothing to tap is usually a progress/wait screen (Windroid's engine install:
            # "installing... 0%"). BACK there leaves the app mid-work, so wait while its text keeps changing.
            nodes, waited = wait_progress(pkg, nodes, shots, f"after-tap-{i - 1:02d}", add, t_end, wait)
            if waited: continue
        exhausted = not cand
        if not cand:
            backs += 1
            if backs > 3: break
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            nodes = settle(wait) or ui_nodes() or []
            if not app_pid(pkg): break
            continue
        backs = 0
        kind, n, lab = cand[0]; done.add((sig, kind, lab))
        before = screen_texts(nodes); since = device_time()
        do_action(kind, n, nodes)
        r, nodes = after_tap(pkg, i, f"explore {'' if kind == 'tap' else kind + ' '}'{lab}'", shots, wait, add, before, nodes, since)
        out.append(r); i += 1
        if not r["alive"]: break
    if time.time() >= t_end: add("explore time limit", "WARN", f"stopped after {minutes} min ({len(out)} taps); pass --explore-minutes to allow more")
    return out

# ------------------------------------------------------------------ --video: a real screen recording
REC_DIR = "/data/local/tmp/apkrun-rec"
REC = {"on": False}

def rec_start(add):
    """Android's own screenrecord, in the background on the device, one file per 170 s (its limit is 180 s) until
    rec_stop() removes the flag file. 720 px wide: the software encoder keeps up better, and phones play it."""
    rc, o = adb("shell", "command -v screenrecord", timeout=30)
    if "screenrecord" not in o:
        add("screen recording", "WARN", "this system image has no screenrecord; the video will be a slideshow of the screenshots"); return
    size = ""
    wm = adb("shell", "wm size", timeout=30)[1].strip().splitlines()
    m = re.search(r"(\d+)x(\d+)", wm[-1]) if wm else None   # last line: "Override size" when one is set
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        if w > 720: h = int(h * 720 / w) // 2 * 2; w = 720
        size = f"--size {w}x{h} "
    rate = os.environ.get("APKRUN_VIDEO_BITRATE", "2000000")
    # at most APKRUN_VIDEO_PARTS parts (default 40 x 170 s, about 2 h): a recorder whose run was killed stops by itself
    parts = int(os.environ.get("APKRUN_VIDEO_PARTS", "40"))
    adb("shell", f"rm -f {REC_DIR}/on; pkill -INT screenrecord; rm -rf {REC_DIR}; mkdir -p {REC_DIR} && touch {REC_DIR}/on", timeout=30)
    loop = (f"i=100; while [ -e {REC_DIR}/on ] && [ $i -lt {100 + parts} ]; do screenrecord {size}--bit-rate {rate} --time-limit 170 "
            f"{REC_DIR}/part-$i.mp4 >> {REC_DIR}/rec.log 2>&1 || sleep 2; i=$((i+1)); done")
    adb("shell", f"setsid nohup sh -c '{loop}' > /dev/null 2>&1 < /dev/null &", timeout=30)
    # under software emulation screenrecord took more than 2 s to appear (2026-12-12): wait for it, up to 30 s
    t0 = time.time()
    while time.time() - t0 < 30:
        if "started" in adb("shell", f"(pidof screenrecord >/dev/null || [ -e {REC_DIR}/part-100.mp4 ]) && echo started", timeout=30)[1]:
            REC.update(on=True, t=time.time()); log("screen recording started (screenrecord on the device)"); return
        time.sleep(2)
    err = adb("shell", f"cat {REC_DIR}/rec.log", timeout=30)[1].strip()
    adb("shell", f"rm -f {REC_DIR}/on; pkill -INT screenrecord; rm -rf {REC_DIR}", timeout=30)   # never leave a recorder behind
    add("screen recording", "WARN", "screenrecord did not start within 30 s" + (f": {err[-300:]}" if err else "") + "; the video will be a slideshow of the screenshots")

def rec_stop(out, add):
    """Stop the recorder (SIGINT: screenrecord then finishes its MP4 properly), pull the parts, join and check them."""
    import video
    REC["on"] = False
    adb("shell", f"rm -f {REC_DIR}/on; pkill -INT screenrecord", timeout=30)
    for _ in range(20):
        if not adb("shell", "pidof screenrecord", timeout=30)[1].strip(): break
        time.sleep(1)
    tmp = os.path.join(out, ".rec"); shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    names = sorted(n for n in adb("shell", f"ls {REC_DIR}", timeout=30)[1].split() if n.endswith(".mp4"))
    parts = []
    for n in names:
        rc, o = adb("pull", f"{REC_DIR}/{n}", os.path.join(tmp, n), timeout=300)
        if rc == 0: parts.append(os.path.join(tmp, n))
    err = adb("shell", f"cat {REC_DIR}/rec.log", timeout=30)[1].strip()
    adb("shell", f"rm -rf {REC_DIR}", timeout=30)
    dest = os.path.join(out, "video.mp4")
    if os.path.exists(dest): os.remove(dest)
    path, note = video.join_parts(parts, dest)
    shutil.rmtree(tmp, ignore_errors=True)
    if not path:
        add("screen recording", "WARN", note + (f" ({err[-300:]})" if err else "")); return None
    ok, det = video.check_recording(path)
    if not ok:
        os.remove(path); add("screen recording", "WARN", det + "; the video will be a slideshow of the screenshots"); return None
    fast, k = video.timelapse(path, os.path.join(out, "video-fast.mp4"), video.probe_seconds(path))
    if fast: note = (note + "; " if note else "") + f"also video-fast.mp4: the same recording sped up {k:.0f}x (time-lapse, nothing cut)"
    elif k: note = (note + "; " if note else "") + k
    add("screen recording", "PASS", f"{path}   real recording of the device screen ({det}" + (f"; {note}" if note else "") + "). "
        "Software rendering: frames can be few or jumpy; it is not how smooth the app is on a phone.")
    return {"kind": "recording", "path": os.path.basename(path), "ok": True, "detail": det + (f"; {note}" if note else ""),
            **({"fast": os.path.basename(fast), "speedup": round(k, 1)} if fast else {})}

def emu_frames(out, res):
    """slideshow frames from the emulator's screenshots, in run order, captioned with the result that took them"""
    fr = [(os.path.join(out, "screen.png"), "after launch", None)]
    for r in res:
        s = r.get("screenshot")
        if s: fr.append((s, r["name"] + ": " + (r.get("detail") or "").split("   screenshot:")[0], r["status"]))
    return fr

def make_video(a, out, res):
    import video
    v = rec_stop(out, lambda *x, **k: res.append({"name": x[0], "status": x[1], "detail": x[2] if len(x) > 2 else ""})) if REC["on"] else None
    if v: return v
    s = video.slideshow(emu_frames(out, res), os.path.join(out, "walkthrough.mp4"))
    res.append({"name": "video (slideshow)", "status": "PASS" if s["ok"] else "WARN",
                "detail": (os.path.join(out, os.path.basename(s["path"])) + "   " if s["ok"] else "") + s["detail"]})
    return {"kind": "slideshow", "path": os.path.basename(s["path"]) if s["path"] else None, "ok": s["ok"], "detail": s["detail"]}

def finish(a, apk, pkg, res, out, t0):
    vid = make_video(a, out, res) if getattr(a, "video", False) else None
    P = sum(r["status"] == "PASS" for r in res); F = sum(r["status"] == "FAIL" for r in res); W = sum(r["status"] == "WARN" for r in res)
    st = load_state(); h = host_report()
    L = [f"APK: {os.path.basename(apk)}   package={pkg}   mode=android-emulator (REAL {ANDROID_NAME} / API {API} x86_64 {TAG} image, {'KVM' if kvm_usable() else 'software CPU emulation'})   apkrun {VERSION}",
         f"host: {h}   boot_seconds={st.get('boot_seconds')}", ""]
    for r in res:
        L.append(f"[{r['status']}] {r['name']}")
        if r["status"] != "PASS" and r["detail"]:
            L += ["       " + l for l in r["detail"].splitlines()[:25]]
        elif r["detail"] and r["name"].startswith(("tap ", "a11y gesture", "system dialog", "accessibility", "keyboard", "typing",
                                                   "open bundle", "wait screen", "busy screen", "explore", "default home",
                                                   "screen recording", "video", "animations")):
            # what a tap or gesture DID is the result itself: show it for PASS too (it was only in report.json)
            L.append("       " + r["detail"].splitlines()[0][:300])
    gl = guard_log(); deferred = gl.count("WATCHDOG_DEFERRED")
    anr_other = sorted({l.split(" ", 2)[2] for l in gl.splitlines() if l.startswith("ANR_DEFERRED ") and len(l.split(" ", 2)) == 3})
    anr_target = gl.count("ANR_TARGET")
    if anr_other: L.append(f"ANRs of OTHER processes waited out without a dialog (slow emulation, not the app): {', '.join(anr_other)}")
    if anr_target: L.append(f"ANR of the app under test: {anr_target} (see logcat.txt)")
    _, ssc = adb("shell", "getprop", "sys.system_server.start_count", timeout=20)
    if st.get("lite_disabled"): L.append(f"lite mode: {len(st['lite_disabled'])} Google apps disabled to save CPU (boot --full keeps them): {', '.join(st['lite_disabled'])}")
    L += ["", f"system_server start count: {ssc.strip() or '?'} (1 = never restarted)   watchdog kills deferred by the guard: {deferred}"
          + ("   <- the system was hung > 60 s at least once; on a real phone this would have rebooted the framework" if deferred else "")]
    L += ["", f"SUMMARY: {P} passed, {F} failed, {W} warn   wall {time.time()-t0:.1f}s", "NOT TESTED by this tool: " + "; ".join(not_tested())]
    text = "\n".join(L); open(os.path.join(out, "report.txt"), "w").write(text + "\n")
    json.dump({"tool": "apkrun", "tool_version": VERSION, "schema_version": REPORT_SCHEMA,
               "apk": apk, "package": pkg, "mode": "android-emulator", "android_api": API, "summary": {"pass": P, "fail": F, "warn": W}, "results": res, "not_tested": not_tested(), "image": TAG, **({"video": vid} if vid else {})}, open(os.path.join(out, "report.json"), "w"), indent=1, ensure_ascii=False)
    import report_html
    report_html.write(out)
    print(text); print(f"\nreports: {out}/report.txt , report.json , report.html , logcat.txt , screen.png" + (" , screens/tap-*.png" if os.path.isdir(os.path.join(out, "screens")) else "")
          + (f" , {vid['path']} ({'real screen recording' if vid['kind'] == 'recording' else 'slideshow of the screenshots, NOT a recording'})" if vid and vid.get("ok") else "")
          + (f" , {vid['fast']} (the same recording sped up {vid['speedup']}x)" if vid and vid.get("fast") else ""))
    return 1 if F else 0

def status(a=None):
    up = emu_pid() is not None
    info = {"host": host_report(), "android": f"{ANDROID_NAME} (API {API})", "image": TAG, "sdk_present": os.path.exists(EMU) and os.path.isdir(os.path.join(SDK, IMG)), "emulator_running": up, "booted": booted() if up else False, "state": load_state()}
    if up:
        info["guard_running"] = guard_running()
        info["watchdog_deferred"] = guard_log().count("WATCHDOG_DEFERRED")
        info["system_server_start_count"] = adb("shell", "getprop", "sys.system_server.start_count", timeout=20)[1].strip()
    print(json.dumps(info, indent=1))
    return 0

# ------------------------------------------------------------------ environment check / tool choice
def choose():
    """Decide which way to run APKs in THIS sandbox. Returns (tool, reason_he, reason_en, host)."""
    h = host_report()
    kvm_ok = h["kvm"] and h["cpus"] >= 2 and h["ram_gb"] >= 4
    soft_ok = h["cpus"] >= 4 and h["ram_gb"] >= 6
    disk_ok = h["free_disk_gb"] >= 7
    facts = f"{h['cpus']} CPU, {h['ram_gb']}GB RAM, KVM {'yes' if h['kvm'] else 'no'}, {h['free_disk_gb']}GB free disk"
    if (kvm_ok or soft_ok) and disk_ok:
        return ("emulator", f"הסביבה חזקה מספיק ({facts}), אז אשתמש באמולטור אנדרואיד אמיתי (apkrun android). הוא איטי להתחלה, לכן אתחיל בבדיקה מהירה ב-Robolectric במקביל.",
                f"Environment is strong enough ({facts}): using the real-Android emulator (apkrun android); Robolectric smoke can run first.", h)
    why = []
    if not (kvm_ok or soft_ok): why.append("אין מספיק מעבד (צריך KVM או לפחות 4 ליבות ו-6GB זיכרון)")
    if not disk_ok: why.append("אין מספיק מקום בדיסק (צריך 7GB פנויים)")
    return ("robolectric", f"הסביבה חלשה ({facts}): " + " ו".join(why) + ". בלי KVM האמולטור עולה לאט (כ-7 דקות בסביבה כזו), תופס כמעט את כל הזיכרון, וכל לחיצה בו לוקחת 12-30 שניות, לכן אשתמש בכלי המהיר Robolectric (apkrun smoke/run) ולא באמולטור.",
            f"Environment is weak ({facts}): " + "; ".join(why) + ". Using the fast Robolectric path (apkrun smoke/run), NOT the emulator "
            "(without KVM it boots in ~7 min on 1 CPU and takes ~3.2 GB of RAM; installing and using an app there was not measured on such a sandbox). "
            "If a real device is needed (Robolectric FAIL/WARN/SKIP), run the emulator on GitHub Actions: docs/GITHUB_ACTIONS.md.", h)

# measured in a free Claude chat sandbox (1 CPU, 3.9 GB, no KVM), 2026-12-13
DISK_NEEDS = (("apkrun setup (Robolectric deps, automatic)", 0.6), ("apkrun dev setup", 0.3), ("apkrun android setup", 4.0))
EMU_RAM_GB = 3.2

def resources_lines(h):
    """DISK and MEMORY lines of `apkrun env`: what each way costs, against what this sandbox has."""
    need = ", ".join(f"{n} ~{g:g} GB" for n, g in DISK_NEEDS)
    d = f"DISK: {h['free_disk_gb']} GB free. Uses: {need} (android setup needs 6.5 GB free while it downloads)."
    if h["free_disk_gb"] < 6.5: d += " NOT enough free disk for android setup."
    lines = [d]
    if 0 < h["ram_gb"] < 6:
        lines.append(f"MEMORY: {h['ram_gb']} GB. The emulator holds ~{EMU_RAM_GB:g} GB once booted: never run Robolectric "
                     "(another JVM) while it runs, it will run out of memory (not only slow down). `apkrun android stop` first.")
    return "\n".join(lines)

def env(a=None):
    tool, he, en, h = choose()
    import gh_route   # the third way: can THIS session run the app on GitHub Actions?
    g = gh_route.check(getattr(a, "repo", None)) if not getattr(a, "no_github", False) else {"available": False, "reason": "--no-github", "reason_he": ""}
    offer = gh_route.offer_he(g)
    if offer:
        he += " " + offer
    elif tool == "robolectric" and g.get("reason_he"):
        he += f" אם יידרש מכשיר אמיתי: {g['reason_he']}, אז אמולטור על השרתים של GitHub אפשר להפעיל רק מהריפו שלך (templates/apk-test.yml)."
    import netcheck
    net = netcheck.check() if not getattr(a, "no_net", False) else {}
    nl, gradle_line = netcheck.summary(net)
    if getattr(a, "json", False):
        print(json.dumps({"tool": tool, "host": h, "github": g, "network": net, "gradle": netcheck.gradle_ok(net),
                          "reason_he": he, "reason_en": en}, ensure_ascii=False)); return 0
    gl = (f"GITHUB ROUTE: AVAILABLE. {g['reason']}.\n  Offer it to the user (sentence below). Only after their yes: "
          f"python3 apkrun github run app.apk --repo {g['repo']}   (pushes a temporary branch, waits, reads the reports and "
          f"screenshots back from the job logs, deletes the branch; add --backend emulator / --emulator-api 34 / --animations as needed)"
          if g.get("available") else f"GITHUB ROUTE: not available from this session ({g.get('reason')}).")
    print(f"CHOSEN TOOL: {tool}\n{en}\n{gl}\n{nl}\n" + (gradle_line + "\n" if gradle_line else "") + resources_lines(h)
          + f"\n\nTELL THE USER FIRST (Hebrew, before doing anything else):\n{he}")
    return 0
