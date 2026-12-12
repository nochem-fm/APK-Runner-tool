#!/usr/bin/env python3
"""The corpus run's emulator stage: which apps go to the real Android emulator, and what the emulator said.

  corpus_emu.py select ROB_REPORTS_DIR APPS_JSON OUT_JSON [--max 10] [--controls 2] [--seed S]
  corpus_emu.py verdict EMU_REPORT_JSON [PACKAGE]

`select` picks, in this order: apps that apkrun sends to the emulator first (Flutter, Unity, ARM-only ...), apps that
Robolectric could not run (no report, or nothing passed), apps with tool-suspect results, and then a few apps that
passed fully as a control: if the emulator cannot run an app that Robolectric runs, the fault is the emulator's.

`verdict` reads one `apkrun android run` report and says whether the EMULATOR ran the app (install, start, screen),
whether the app itself crashed there, and what went wrong if the emulator did not do its part.
"""
import json, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from corpus_summary import suspect

def rob_report(d, pkg):
    p = os.path.join(d, pkg, "report.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None

def select(rob_dir, apps, n_max=10, n_controls=2, seed="x"):
    first, broken, sus, ok = [], [], [], []
    for a in apps:
        r = rob_report(rob_dir, a["package"])
        if r is None:
            why = os.path.join(rob_dir, a["package"], "download.txt")
            why = open(why).read() if os.path.exists(why) else ""
            # a failed download has no APK for the emulator either
            if not why.startswith(("download failed", "sha256")): broken.append((a, "no Robolectric report"))
            continue
        res = r.get("results") or []
        df = ((r.get("meta") or {}).get("device_first") or {})
        n_sus = sum(1 for x in res if suspect(x, r.get("package") or a["package"]))
        if df.get("device_first"): first.append((a, "emulator first: " + (df.get("reason") or "")))
        elif not any(x["status"] == "PASS" for x in res): broken.append((a, "nothing passed in Robolectric"))
        elif n_sus: sus.append((a, f"{n_sus} tool-suspect result(s) in Robolectric", n_sus))
        else: ok.append((a, "control: passed in Robolectric"))
    sus.sort(key=lambda x: -x[2])
    random.Random(seed).shuffle(ok)
    pick = first + broken + [x[:2] for x in sus]
    pick = pick[:max(0, n_max - min(n_controls, len(ok)))] + ok[:n_controls]
    return [dict(a, why=why) for a, why in pick]

def verdict(rep, pkg=None):
    """(emulator_ok, app_ok, text): emulator_ok is False only when the emulator side failed, not the app"""
    res = {x["name"]: x for x in rep.get("results") or []}
    get = lambda prefix: next((x for n, x in res.items() if n.startswith(prefix)), None)
    inst = get("adb install")
    if inst is None or inst["status"] != "PASS":
        d = (inst or {}).get("detail", "") if inst else "no install step"
        # an APK the image cannot take is the app's (or the image's) limit, not a broken emulator
        if any(k in d for k in ("NO_MATCHING_ABIS", "OLDER_SDK", "INSTALL_FAILED_TEST_ONLY", "INVALID_APK", "MISSING_SPLIT")):
            return True, False, "not installable on this image: " + d.splitlines()[-1][:160]
        return False, False, "install failed: " + (d.splitlines() or ["?"])[-1][:160]
    launch, started = get("launch launcher activity"), get("process started")
    if launch and launch["status"] != "PASS":
        if "No activities found" in launch.get("detail", ""):
            return True, True, "no launcher screen (service-only or widget app)"
        return False, False, "launch failed: " + launch.get("detail", "")[-160:]
    crash = get("no crash / ANR in logcat")
    if crash and crash["status"] == "FAIL":
        first = next((l for l in crash.get("detail", "").splitlines() if "Exception" in l or "Error" in l), "")
        gms = "com.google.android.gms" in crash.get("detail", "") or "GooglePlayServices" in crash.get("detail", "")
        return True, False, ("app crashed on the device" + (" (needs Google Play services, which this image does not fully have)" if gms else "")
                             + (": " + first.strip()[:160] if first else ""))
    if started and started["status"] != "PASS":
        if get("process start timeout"): return False, False, "the emulator was too slow to start the process (start timeout)"
        return True, False, "the app's process never started: " + started.get("detail", "")[:160]
    alive = get("process alive")
    shot = get("screenshot")
    if shot and shot["status"] != "PASS":
        if "FLAG_SECURE" in shot.get("detail", ""):
            return True, True, "ran on the device (no screenshot: the app's screen is marked secure)"
        return False, True, "app ran, but the emulator could not take a screenshot"
    if alive and alive["status"] != "PASS": return True, False, "the app exited by itself after start (no crash in logcat)"
    if crash and crash["status"] == "WARN": return True, False, "app not responding (ANR) on the device"
    return True, True, "ran on the device: installed, started, screen shown, no crash"

def main():
    a = sys.argv[1:]
    opt = lambda k, d: a[a.index(k) + 1] if k in a else d
    if len(a) >= 4 and a[0] == "select":
        apps = json.load(open(a[2], encoding="utf-8"))
        pick = select(a[1], apps, int(opt("--max", 10)), int(opt("--controls", 2)), opt("--seed", "x"))
        json.dump(pick, open(a[3], "w"), indent=1, ensure_ascii=False)
        print(f"{len(pick)} app(s) for the emulator")
        for x in pick: print(f"  {x['package']}: {x['why']}")
    elif len(a) >= 2 and a[0] == "verdict":
        e, ok, text = verdict(json.load(open(a[1], encoding="utf-8")), a[2] if len(a) > 2 else None)
        print(("EMULATOR OK" if e else "EMULATOR PROBLEM") + " | " + ("APP OK" if ok else "APP NOT OK") + " | " + text)
    else: sys.exit(__doc__)

if __name__ == "__main__":
    main()
