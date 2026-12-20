"""Drive SystemAppInstaller on the Android 4.4 emulator with uiautomator dumps and taps."""
import re, subprocess, sys, time, base64, os
def adb(*a, check=False):
    try:
        r = subprocess.run(["adb", *a], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        print(f"   (adb {' '.join(a)[:60]} timed out)", flush=True); return ""
    if check and r.returncode: raise SystemExit(f"adb {a} failed: {r.stderr}")
    return (r.stdout + r.stderr).strip()
def sh(cmd): return adb("shell", cmd)
def _raw_dump():
    for _ in range(5):
        sh("rm -f /data/local/tmp/ui.xml; uiautomator dump /data/local/tmp/ui.xml >/dev/null 2>&1")
        x = sh("cat /data/local/tmp/ui.xml")
        if "<hierarchy" in x: return x
        time.sleep(1)
    return ""
def dump():
    """Dump the screen; first close crash dialogs of OTHER processes (the old emulator's contacts provider crashes at times)."""
    for _ in range(4):
        x = _raw_dump()
        m = re.search(r'text="Unfortunately, (?:the process )?([^"]+?) has stopped\.?"', x)
        if not m or "System App" in m.group(1) or "systemappinstaller" in m.group(1): return x
        print("closing a crash dialog of another process:", m.group(1), flush=True)
        p = find(x, "OK")
        if p: sh(f"input tap {p[0]} {p[1]}")
        else: sh("input keyevent 4")
        time.sleep(1.5)
    return _raw_dump()
def app_crashed():
    """FATAL EXCEPTION in our own process only"""
    log = adb("logcat", "-d", "-v", "brief", "AndroidRuntime:E", "*:S")
    return "com.noahem.systemappinstaller" in log
def texts(x): return [t for t in re.findall(r'text="([^"]*)"', x) if t]
def find(x, part):
    for m in re.finditer(r'<node [^>]*?text="([^"]*)"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
        if part in m.group(1):
            x1, y1, x2, y2 = map(int, m.groups()[1:]); return (x1 + x2) // 2, (y1 + y2) // 2
    return None
def tap(part, x=None):
    x = x or dump(); p = find(x, part)
    if not p: return False
    sh(f"input tap {p[0]} {p[1]}"); time.sleep(1.5); return True
def wait_text(parts, secs=60):
    end = time.time() + secs
    while time.time() < end:
        x = dump()
        for p in parts:
            if p in x: return p, x
        time.sleep(2)
    return None, dump()
SHOTS = []
def shot(name):
    sh(f"screencap -p /data/local/tmp/{name}.png"); adb("pull", f"/data/local/tmp/{name}.png", f"shots/{name}.png")
    SHOTS.append(name)
def log_shots():
    from PIL import Image
    for n in SHOTS:
        p = f"shots/{n}.png"
        if not os.path.exists(p): continue
        im = Image.open(p).convert("RGB"); im.thumbnail((360, 640)); im.save(p + ".jpg", quality=70)
        print(f"===SHOT {n}===\n" + base64.b64encode(open(p + ".jpg", "rb").read()).decode() + f"\n===END {n}===")
def launch():
    sh("am force-stop com.noahem.systemappinstaller")
    sh("am start -n com.noahem.systemappinstaller/.MainActivity"); time.sleep(8)
RESULT = []
def check(ok, what):
    RESULT.append(("PASS" if ok else "FAIL") + "  " + what); print(RESULT[-1], flush=True)
