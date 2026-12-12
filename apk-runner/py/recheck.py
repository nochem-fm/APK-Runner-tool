#!/usr/bin/env python3
"""Check every Robolectric FAIL/WARN of an exported screen once more on the real Android emulator, and say whose
fault it was: a screen that opens on the device but failed in Robolectric points at the tool (simulator limit or
conversion), one that crashes on the device too is the app's.

  recheck.py make    ROBOLECTRIC_REPORT.json OUT_SCENARIOS.json [USER_SCENARIOS.json]
  recheck.py compare ROBOLECTRIC_REPORT.json EMULATOR_REPORT.json [OUT.md]

`make` writes one emulator scenario per exported activity that did not pass ("recheck: <Robolectric name>": launch,
wait, screenshot), after the user's own scenarios if given. Internal (not exported) screens cannot be started from the
shell on a device, so they are listed as not checked.
"""
import json, re, sys

PREFIX = "recheck: "

def activity_of(name, meta):
    m = re.match(r"activity (\S+) \(", name)
    if not m: return None, None
    pkg = meta.get("package", ""); s = m.group(1)
    full = pkg + s if s.startswith(".") else s
    a = next((x for x in meta.get("activities", []) if x.get("name") == full), None)
    return full, bool(a and a.get("exported"))

def make(rob, out, user=None):
    r = json.load(open(rob, encoding="utf-8")); meta = r.get("meta") or {}
    sc = []
    if user:
        u = json.load(open(user, encoding="utf-8")); sc += u["scenarios"] if isinstance(u, dict) else u
    n = 0
    for x in r.get("results", []):
        if x.get("status") not in ("FAIL", "WARN") or x.get("category") in ("not_run",): continue
        act, exported = activity_of(x["name"], meta)
        if not act or not exported: continue
        sc.append({"name": PREFIX + x["name"], "steps": [{"op": "launch", "activity": act}, {"op": "wait", "ms": 3000},
                                                         {"op": "screenshot", "name": "recheck-" + act.split(".")[-1]}]})
        n += 1
    json.dump({"scenarios": sc}, open(out, "w"), ensure_ascii=False, indent=1)
    print(f"{n} Robolectric FAIL/WARN screen(s) to check on the emulator")
    return n

def compare(rob, emu, out=None):
    r = json.load(open(rob, encoding="utf-8")); meta = r.get("meta") or {}
    e = json.load(open(emu, encoding="utf-8"))
    on_dev = {}
    for x in e.get("results", []):
        i = x.get("name", "").find(PREFIX)
        if i >= 0: on_dev[x["name"][i + len(PREFIX):]] = x.get("status")
    rows, tool, app, unchecked = [], 0, 0, 0
    for x in r.get("results", []):
        if x.get("status") not in ("FAIL", "WARN") or x.get("category") == "not_run": continue
        act, exported = activity_of(x["name"], meta)
        if not act: continue
        d = on_dev.get(x["name"])
        if d == "PASS": verdict = "tool: opens on the real device"; tool += 1
        elif d in ("FAIL",): verdict = "app: fails on the real device too"; app += 1
        elif d: verdict = f"device says {d}"; unchecked += 1
        else: verdict = "not checked" + ("" if exported else " (internal screen: the shell cannot start it)"); unchecked += 1
        rows.append(f"| {x['name'][:70]} | {x['status']} ({x.get('category', '')}) | {d or '-'} | {verdict} |")
    head = [f"## Robolectric FAIL/WARN screens on the real device: {tool} tool, {app} app, {unchecked} not checked", "",
            "| screen | Robolectric | emulator | whose fault |", "|---|---|---|---|"]
    text = "\n".join(head + (rows or ["| none | | | |"])) + "\n"
    print(text)
    if out: open(out, "w", encoding="utf-8").write(text)
    return tool, app, unchecked

if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "make": make(a[1], a[2], a[3] if len(a) > 3 else None)
    elif len(a) >= 3 and a[0] == "compare": compare(a[1], a[2], a[3] if len(a) > 3 else None)
    else: sys.exit(__doc__)
