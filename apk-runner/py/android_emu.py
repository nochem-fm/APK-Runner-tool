#!/usr/bin/env python3
"""apkrun android backend: run an APK on a REAL Android system image (Google emulator, software CPU emulation).

Works without KVM, but is SLOW (first boot can take 20-60+ min on 1-2 CPUs). Designed for the sandbox rules:
 - a tool call lives max 300 s and kills background jobs -> the emulator is started detached (setsid) and
   `boot --wait N` is resumable: call it again until it reports BOOTED.
 - nothing is claimed unless it ran: every check records what was executed.
Stdlib only.
"""
import hashlib, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request

RELEASE = os.environ.get("APKRUN_ANDROID_RELEASE", "https://github.com/nochem-fm/APK-Runner-tool/releases/download/android-v1")
SDK = os.environ.get("APKRUN_ANDROID_SDK", os.path.expanduser("~/android-sdk"))
AVD_NAME = "apkrun"
AVD_DIR = os.path.expanduser(f"~/.android/avd/{AVD_NAME}.avd")
STATE = os.path.expanduser("~/.apkrun-android.json")
ADB = os.path.join(SDK, "platform-tools", "adb")
EMU = os.path.join(SDK, "emulator", "emulator")
GUARD_JAR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "android", "wdguard.jar")
GUARD_LOG = "/data/local/tmp/wdguard.log"
SHIM_DIR = os.path.expanduser("~/.apkrun-shim")
SHIM_SO = os.path.join(SHIM_DIR, "libncpu.so")
IMG = "system-images/android-30/google_apis/x86_64"
APT_LIBS = "libpulse0 libnss3 libx11-6 libxcb1 libgl1 libasound2t64 libxkbcommon0 libxdamage1 libxcomposite1 libxrandr2 libxfixes3 libxext6 libdbus-1-3 libtcmalloc-minimal4t64 libbsd0"

SHIM_C = r'''#define _GNU_SOURCE
#include <unistd.h>
#include <dlfcn.h>
long sysconf(int n){static long(*r)(int);if(!r)r=dlsym(RTLD_NEXT,"sysconf");
 if(n==_SC_NPROCESSORS_ONLN||n==_SC_NPROCESSORS_CONF)return 2;return r(n);}
int get_nprocs(void){return 2;} int get_nprocs_conf(void){return 2;}
'''

NOT_TESTED = ["real GPU/video performance (software rendering, ~10-50x slower than a phone)", "arm64/armv7 native code (image is x86_64; apps with only ARM .so may not run)",
              "real telephony/Bluetooth/NFC hardware", "Google Play Store (google_apis image, no Play Store)", "anything the app does only on a different Android version than API 30"]

def log(*a): print(*a, file=sys.stderr, flush=True)
def sh(cmd, timeout=60, env=None, shell=False):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, shell=shell)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout"

def adb(*args, timeout=30):
    return sh([ADB] + list(args), timeout=timeout)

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

def setup(a=None):
    h = host_report(); log("host:", h)
    if os.path.exists(EMU) and os.path.exists(ADB) and os.path.isdir(os.path.join(SDK, IMG)):
        log("SDK already present:", SDK)
    else:
        if h["free_disk_gb"] < 6.5: sys.exit(f"need ~6.5 GB free disk, have {h['free_disk_gb']} GB")
        tmp = os.path.expanduser("~/apkrun-android-dl"); os.makedirs(tmp, exist_ok=True); os.makedirs(SDK, exist_ok=True)
        fetch("android-manifest.json", os.path.join(tmp, "android-manifest.json"))
        man = json.load(open(os.path.join(tmp, "android-manifest.json")))
        groups = {}
        for f in man["files"]:
            dest = os.path.join(tmp, f["name"]); log("download", f["name"], f"{f['bytes']/1e6:.0f} MB")
            if not (os.path.exists(dest) and sha256(dest) == f["sha256"]):
                fetch(f["name"], dest)
                if sha256(dest) != f["sha256"]: sys.exit("sha256 mismatch: " + f["name"])
            groups.setdefault(f["name"].split(".tar.gz.part")[0], []).append(dest)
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
    make_avd(); make_shim()
    print("android setup OK. Next: apkrun android boot --wait 240   (repeat until BOOTED)")
    return 0

def make_avd():
    os.makedirs(AVD_DIR, exist_ok=True)
    open(os.path.expanduser(f"~/.android/avd/{AVD_NAME}.ini"), "w").write(f"avd.ini.encoding=UTF-8\npath={AVD_DIR}\ntarget=android-30\n")
    open(os.path.join(AVD_DIR, "config.ini"), "w").write(
        "AvdId=apkrun\nPlayStore.enabled=false\nabi.type=x86_64\navd.ini.encoding=UTF-8\nhw.cpu.arch=x86_64\nhw.cpu.ncore=2\nhw.ramSize=2048\n"
        "hw.lcd.width=720\nhw.lcd.height=1280\nhw.lcd.density=320\nhw.gpu.enabled=yes\nhw.gpu.mode=swiftshader_indirect\nhw.keyboard=yes\nhw.sdCard=no\n"
        f"disk.dataPartition.size=6442450944\nimage.sysdir.1={IMG}/\ntag.id=google_apis\ntag.display=Google APIs\nshowDeviceFrame=no\n")
    reset_userdata()

def reset_userdata():
    """Pre-made SPARSE 6 GB ext4 /data. The emulator would otherwise refuse to start with <7.4 GB free disk;
    a raw 1 MB template has no filesystem and Android then never mounts /data (verified: system_server never started)."""
    for n in os.listdir(AVD_DIR):
        if n.startswith(("userdata-qemu", "cache.img", "encryptionkey.img")) or n.endswith(".lock"): os.remove(os.path.join(AVD_DIR, n))
    img = os.path.join(AVD_DIR, "userdata-qemu.img")
    with open(img, "wb") as f: f.truncate(6442450944)
    rc, out = sh(["mke2fs", "-t", "ext4", "-F", "-b", "4096", "-N", "65536", "-L", "userdata", "-O", "^has_journal", "-E", "lazy_itable_init=1", img])
    if rc: sys.exit("mke2fs failed (apt-get install e2fsprogs): " + out)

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

def lighten(no_gms=False):
    """returns the packages disabled now (empty if already done or impossible)."""
    rc, out = adb("shell", "pm list packages -d", timeout=120)
    if rc != 0: return []
    already = set(l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:"))
    todo = [p for p in LITE_DISABLE + (LITE_GMS if no_gms else []) if p not in already]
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
    if not os.path.exists(EMU): sys.exit("not set up: run `apkrun android setup`")
    if emu_pid() is None:
        env = dict(os.environ, ANDROID_SDK_ROOT=SDK, ANDROID_HOME=SDK, ANDROID_I_WANT_MY_TCG="yes")
        if (os.cpu_count() or 1) < 2 and os.path.exists(SHIM_SO): env["LD_PRELOAD"] = SHIM_SO
        if getattr(a, "fresh", False) or not os.path.exists(os.path.join(AVD_DIR, "userdata-qemu.img")): reset_userdata()
        cmd = [EMU, "-avd", AVD_NAME, "-no-window", "-no-audio", "-no-snapshot", "-no-metrics", "-gpu", "swiftshader_indirect",
               "-no-boot-anim", "-memory", "2048", "-cores", "2"] + ([] if os.path.exists("/dev/kvm") else ["-accel", "off"])
        logf = open(os.path.expanduser("~/apkrun-emulator.log"), "w")
        subprocess.Popen(cmd, env=env, stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        st = {"started": time.time()}; save_state(st); log("emulator started (detached)")
        time.sleep(15)
        if emu_pid() is None:
            print("emulator exited immediately:\n" + "".join(open(os.path.expanduser("~/apkrun-emulator.log")).readlines()[-8:])); return 2
    deadline = time.time() + a.wait
    while time.time() < deadline:
        if emu_pid() is None:
            print("emulator process died. log tail:\n" + "".join(open(os.path.expanduser("~/apkrun-emulator.log")).readlines()[-10:])); return 2
        ensure_guard()
        if booted():
            el = time.time() - st.get("started", time.time()); st["boot_seconds"] = round(el)
            if not getattr(a, "full", False):
                off = lighten(getattr(a, "no_gms", False))
                if off: st["lite_disabled"] = sorted(set(st.get("lite_disabled", []) + off)); log(f"lite: disabled {len(off)} Google apps not needed for testing")
            save_state(st)
            print(f"BOOTED after {el/60:.1f} min since start"); return 0
        time.sleep(10)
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

def run(a):
    if not booted(): print("emulator is not booted. Run `apkrun android boot --wait 240` until BOOTED."); return 2
    apk = os.path.abspath(a.apk); out = os.path.abspath(a.out or os.path.join("apkrun-report", os.path.basename(apk)[:-4] + "-android"))
    os.makedirs(out, exist_ok=True); res = []; t0 = time.time()
    def add(name, status, detail="", **kw): res.append({"name": name, "status": status, "detail": detail, **kw}); log(f"[{status}] {name}")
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
        add("adb install" + (f" (attempt {attempt})" if attempt > 1 else ""), "PASS" if ok else "FAIL", "\n".join(o.strip().splitlines()[:6]))
        if not ok: return finish(a, apk, None, res, out, t0)
        pkg = a.package or (sorted(new)[0] if len(new) == 1 else None)
    if not pkg: add("detect package", "FAIL", f"could not detect (new packages: {sorted(new)}); pass --package"); return finish(a, apk, None, res, out, t0)
    adb("shell", f"echo {pkg} > /data/local/tmp/wdguard.target")   # ANRs of this package are reported, others waited out
    adb("logcat", "-c"); adb("shell", "am", "force-stop", pkg)
    adb("shell", "am", "broadcast", "-a", "android.intent.action.CLOSE_SYSTEM_DIALOGS", timeout=60)   # e.g. an old "isn't responding" dialog
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP"); adb("shell", "wm", "dismiss-keyguard")
    adb("shell", "input", "keyevent", "KEYCODE_HOME")   # so the screenshot never shows the previously tested app
    rc, o = adb("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1", timeout=120)
    add("launch launcher activity", "PASS" if "Events injected: 1" in o else "FAIL", o.strip()[-300:])
    # under TCG starting a process can take a minute: wait for it to appear, then observe it for --observe seconds
    t_start = time.time(); pid = ""
    while time.time() - t_start < int(os.environ.get("APKRUN_START_WAIT", "150")):
        pid = adb("shell", "pidof", pkg, timeout=30)[1].strip()
        if pid: break
        time.sleep(3)
    add("process started", "PASS" if pid else "FAIL", f"pid {pid} after {time.time()-t_start:.0f}s" if pid else "the app process never appeared")
    time.sleep(a.observe)
    rc, o = adb("shell", "pidof", pkg); alive = bool(o.strip())
    add("process alive after %ds" % a.observe, "PASS" if alive else "FAIL", "pid " + o.strip() if alive else "process is not running (crashed or exited)")
    rc, o = adb("shell", "dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity' | head -2", timeout=60)
    top = o.strip()
    if top: add("app activity on top", "PASS" if pkg in top else "WARN", top[:300])
    else: log("  (top activity not measured: dumpsys did not answer in time under emulation)")
    rc, log_all = adb("logcat", "-d", "-b", "main,system,crash,events", "-v", "threadtime", timeout=120)
    open(os.path.join(out, "logcat.txt"), "w").write(log_all)
    # did the app's own activities finish themselves? (Android 11: wm_finish_activity ... ,app-request)
    fin = sorted({m.group(1) for m in re.finditer(r"wm_finish_activity: \[[^\]]*?(" + re.escape(pkg) + r"/[^,\]]+),app-request", log_all)})
    resumed = re.search(r"wm_on_resume_called: \[[^\]]*" + re.escape(pkg), log_all)
    if fin:
        add("app activity stayed open", "WARN", "the app closed its own activity right after launch (finish(), reason app-request): " + ", ".join(fin)
            + ". This is the app's decision (e.g. a device/protection check), not an emulator crash; the screenshot then shows something else. Do not bypass it.")
    elif resumed:
        add("app activity resumed", "PASS", "wm_on_resume_called for " + pkg)
    fatal = [l for l in log_all.splitlines() if "FATAL EXCEPTION" in l or ("ANR in " + pkg) in l or (" E AndroidRuntime" in l and pkg in l)]
    if fatal:
        i = log_all.find("FATAL EXCEPTION"); add("no crash / ANR in logcat", "FAIL", log_all[i:i + 1800] if i >= 0 else "\n".join(fatal[:10]))
    else: add("no crash / ANR in logcat", "PASS", "no FATAL EXCEPTION / ANR for this package")
    shot = os.path.join(out, "screen.png")
    if screencap(shot): add("screenshot", "PASS", shot)
    else: add("screenshot", "WARN", "screencap failed")
    # ---- interaction: the point of the tool is to USE the app (taps), not only to open it
    shots = os.path.join(out, "screens"); taps = []
    if a.tap or a.explore:
        os.makedirs(shots, exist_ok=True)
        for f in os.listdir(shots): os.remove(os.path.join(shots, f))
    for i, step in enumerate(a.tap or [], 1):
        taps.append(tap_step(pkg, step, i, shots, a.tap_wait, add))
    if a.explore: taps += explore(pkg, a.explore, len(taps) + 1, shots, a.tap_wait, add, a.explore_minutes)
    if taps:
        rc, log2 = adb("logcat", "-d", "-b", "main,system,crash,events", "-v", "threadtime", timeout=120)
        open(os.path.join(out, "logcat.txt"), "w").write(log2)
        f2 = [l for l in log2.splitlines() if ("Process: " + pkg + ",") in l or ("ANR in " + pkg) in l]   # AndroidRuntime prints "Process: <pkg>, PID: n" under FATAL EXCEPTION
        if f2 and not fatal:
            i = log2.find("FATAL EXCEPTION"); add("no crash / ANR during taps", "FAIL", log2[i:i + 1800] if i >= 0 else "\n".join(f2[:10]))
        elif not fatal: add("no crash / ANR during taps", "PASS", f"{len(taps)} tap(s)")
    rc, o = adb("shell", "su", "0", "id", timeout=15)
    add("root shell (su 0 id)", "PASS" if "uid=0" in o else "WARN", o.strip()[:120] + ("" if "uid=0" in o else "   (userdebug image should allow `adb root`; not available -> root-only features untestable)"))
    if a.uninstall: adb("uninstall", pkg)
    return finish(a, apk, pkg, res, out, t0)

# ------------------------------------------------------------------ interaction (taps, UI tree)
def screencap(path):
    try: r = subprocess.run([ADB, "exec-out", "screencap", "-p"], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired: return False
    if r.returncode == 0 and r.stdout[:4] == b"\x89PNG":
        open(path, "wb").write(r.stdout); return True
    return False

def ui_nodes():
    """uiautomator view of the screen (also sees Jetpack Compose, which exposes semantics to accessibility).
    Each clickable node gets a label made of its own and its descendants' text/content-desc. ~15 s under TCG."""
    import xml.etree.ElementTree as ET
    rc, o = adb("shell", "uiautomator dump /data/local/tmp/apkrun-ui.xml >/dev/null 2>&1; cat /data/local/tmp/apkrun-ui.xml", timeout=120)
    i = o.find("<?xml")
    if rc != 0 or i < 0: return None
    try: root = ET.fromstring(o[i:o.rfind(">") + 1])
    except ET.ParseError: return None
    def texts(n): return [t for t in (x.get("text") or x.get("content-desc") for x in n.iter("node")) if t]
    res = []
    for n in root.iter("node"):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds") or "")
        if not m: continue
        x1, y1, x2, y2 = map(int, m.groups())
        if x2 <= x1 or y2 <= y1: continue
        res.append({"pkg": n.get("package"), "clickable": n.get("clickable") == "true", "text": n.get("text") or "",
                    "desc": n.get("content-desc") or "", "label": " / ".join(texts(n))[:80], "x": (x1 + x2) // 2, "y": (y1 + y2) // 2,
                    "bounds": n.get("bounds")})
    return res

def screen_texts(nodes): return [n["text"] or n["desc"] for n in nodes if n["text"] or n["desc"]]

def after_tap(pkg, i, label, shots, wait, add, before):
    time.sleep(wait)
    alive = bool(adb("shell", "pidof", pkg)[1].strip())
    path = os.path.join(shots, f"tap-{i:02d}.png"); shot_ok = screencap(path)
    nodes = ui_nodes() or []
    now = screen_texts(nodes); fg = {n["pkg"] for n in nodes}
    if not alive: what = "APP PROCESS GONE (crash or exit)"
    elif anr_dialog(nodes): what = "ANR dialog: " + anr_dialog(nodes)
    elif nodes and pkg not in fg: what = "left the app (now on " + ", ".join(sorted(p for p in fg if p)) + ")"
    elif before is not None and now == before: what = "screen did not change"
    else: what = "screen changed: " + " | ".join(t for t in now if t not in (before or []))[:200]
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
    adb("shell", "input", "tap", str(x), str(y))
    return after_tap(pkg, i, label, shots, wait, add, before)[0]

def anr_dialog(nodes):
    """the system "<app> isn't responding" dialog (Android 11: package android, buttons Close app / Wait)"""
    for n in nodes:
        if n["pkg"] == "android" and re.search(r"isn.t responding|לא מגיב", n["text"]): return n["text"]
    return None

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

def explore(pkg, max_taps, start_i, shots, wait, add, minutes=20):
    """Tap every clickable element of the app once, screen by screen (like a person trying each button).
    Screens are told apart by their clickable elements; BACK is pressed when nothing new is left or the app was left.
    Stops after max_taps, after `minutes`, or when the app is gone. An ANR dialog is reported and answered with Wait."""
    done, out, i, nodes, backs, t_end, anrs = set(), [], start_i, ui_nodes() or [], 0, time.time() + minutes * 60, 0
    while len(out) < max_taps and time.time() < t_end:
        if anr_dialog(nodes):
            anrs += 1; dismiss_anr(nodes, pkg, add, i, f"after tap {i - 1}"); time.sleep(wait); nodes = ui_nodes() or []
            if anrs > 3: add("explore stopped", "WARN", "the app kept showing ANR dialogs"); break
            continue
        if nodes and pkg not in {n["pkg"] for n in nodes} or not nodes:
            backs += 1
            if backs > 3:
                add("explore stopped", "WARN", "could not get back into the app (or the screen could not be read: uiautomator needs an idle UI)"); break
            adb("shell", "input", "keyevent", "KEYCODE_BACK"); time.sleep(wait); nodes = ui_nodes() or []; continue
        # a screen is identified by its clickable elements, not all its text: a status/error line appearing after a tap
        # (e.g. "cannot open the privacy policy") must not make the same buttons look new (K-tune: re-tapped in a loop)
        sig = tuple(sorted(n["label"] or n["bounds"] for n in nodes if n["clickable"] and n["pkg"] == pkg))
        cand = [n for n in nodes if n["clickable"] and n["pkg"] == pkg and (sig, n["label"] or n["bounds"]) not in done]
        # try what was never tapped anywhere first, "back"-like buttons last (they only undo progress)
        backish = lambda n: bool(re.search(r"(?i)\bback\b|navigate up|חזרה|חזור|סגור|close", n["label"]))
        tapped = {k[1] for k in done}
        cand.sort(key=lambda n: (backish(n), (n["label"] or n["bounds"]) in tapped))
        if not cand:
            backs += 1
            if backs > 3: break
            adb("shell", "input", "keyevent", "KEYCODE_BACK"); time.sleep(wait)
            nodes = ui_nodes() or []
            if not bool(adb("shell", "pidof", pkg)[1].strip()): break
            continue
        backs = 0
        n = cand[0]; done.add((sig, n["label"] or n["bounds"]))
        before = screen_texts(nodes)
        adb("shell", "input", "tap", str(n["x"]), str(n["y"]))
        r, nodes = after_tap(pkg, i, f"explore '{n['label'] or n['bounds']}'", shots, wait, add, before)
        out.append(r); i += 1
        if not r["alive"]: break
    if time.time() >= t_end: add("explore time limit", "WARN", f"stopped after {minutes} min ({len(out)} taps); pass --explore-minutes to allow more")
    return out

def finish(a, apk, pkg, res, out, t0):
    P = sum(r["status"] == "PASS" for r in res); F = sum(r["status"] == "FAIL" for r in res); W = sum(r["status"] == "WARN" for r in res)
    st = load_state(); h = host_report()
    L = [f"APK: {os.path.basename(apk)}   package={pkg}   mode=android-emulator (REAL Android 11 / API 30 x86_64 google_apis, software CPU emulation)",
         f"host: {h}   boot_seconds={st.get('boot_seconds')}", ""]
    for r in res:
        L.append(f"[{r['status']}] {r['name']}")
        if r["status"] != "PASS" and r["detail"]:
            L += ["       " + l for l in r["detail"].splitlines()[:25]]
    gl = guard_log(); deferred = gl.count("WATCHDOG_DEFERRED")
    anr_other = sorted({l.split(" ", 2)[2] for l in gl.splitlines() if l.startswith("ANR_DEFERRED ") and len(l.split(" ", 2)) == 3})
    anr_target = gl.count("ANR_TARGET")
    if anr_other: L.append(f"ANRs of OTHER processes waited out without a dialog (slow emulation, not the app): {', '.join(anr_other)}")
    if anr_target: L.append(f"ANR of the app under test: {anr_target} (see logcat.txt)")
    _, ssc = adb("shell", "getprop", "sys.system_server.start_count", timeout=20)
    if st.get("lite_disabled"): L.append(f"lite mode: {len(st['lite_disabled'])} Google apps disabled to save CPU (boot --full keeps them): {', '.join(st['lite_disabled'])}")
    L += ["", f"system_server start count: {ssc.strip() or '?'} (1 = never restarted)   watchdog kills deferred by the guard: {deferred}"
          + ("   <- the system was hung > 60 s at least once; on a real phone this would have rebooted the framework" if deferred else "")]
    L += ["", f"SUMMARY: {P} passed, {F} failed, {W} warn   wall {time.time()-t0:.1f}s", "NOT TESTED by this tool: " + "; ".join(NOT_TESTED)]
    text = "\n".join(L); open(os.path.join(out, "report.txt"), "w").write(text + "\n")
    json.dump({"apk": apk, "package": pkg, "mode": "android-emulator", "summary": {"pass": P, "fail": F, "warn": W}, "results": res, "not_tested": NOT_TESTED}, open(os.path.join(out, "report.json"), "w"), indent=1, ensure_ascii=False)
    print(text); print(f"\nreports: {out}/report.txt , report.json , logcat.txt , screen.png" + (" , screens/tap-*.png" if os.path.isdir(os.path.join(out, "screens")) else ""))
    return 1 if F else 0

def status(a=None):
    up = emu_pid() is not None
    info = {"host": host_report(), "sdk_present": os.path.exists(EMU), "emulator_running": up, "booted": booted() if up else False, "state": load_state()}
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
    return ("robolectric", f"הסביבה חלשה ({facts}): " + " ו".join(why) + ". באמולטור אמיתי הבוט איטי מאוד והמערכת קורסת בלולאה, לכן אשתמש בכלי המהיר Robolectric (apkrun smoke/run) ולא באמולטור.",
            f"Environment is weak ({facts}): " + "; ".join(why) + ". Using the fast Robolectric path (apkrun smoke/run), NOT the emulator.", h)

def env(a=None):
    tool, he, en, h = choose()
    if getattr(a, "json", False):
        print(json.dumps({"tool": tool, "host": h, "reason_he": he, "reason_en": en}, ensure_ascii=False)); return 0
    print(f"CHOSEN TOOL: {tool}\n{en}\n\nTELL THE USER FIRST (Hebrew, before doing anything else):\n{he}")
    return 0
