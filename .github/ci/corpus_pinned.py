#!/usr/bin/env python3
"""Pinned regression set: the same real F-Droid apps, at the same version, every time.

The nightly corpus (corpus_pick.py) tests other apps each night: good for finding new tool bugs, blind to a change that
breaks an app that worked yesterday. These apps are pinned by versionCode and SHA-256 (as Gesher pins its e2e apps), and
each has a measured baseline: a change that passes fewer scenarios or fails more of them is a regression of the tool.

usage: corpus_pinned.py download OUT_DIR            fetch every APK (repo, then archive, then mirrors), check its SHA-256
       corpus_pinned.py check REPORTS_DIR [OUT_MD]  compare each REPORTS_DIR/<package>/report.json with its baseline

`knownFailure` says why an app does not pass everything yet. It does not waive a regression: its FAILs are part of the
baseline, and it runs every time, so a fix shows up as "better than the baseline" (then raise the numbers).
Exit 1 on a regression, a missing report or a bad download.
"""
import hashlib, json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PINS = os.path.join(HERE, "corpus_pinned.json")

def load(path=PINS):
    return json.load(open(path, encoding="utf-8"))

def urls(spec, app):
    """F-Droid keeps the newest versions in /repo and moves older ones to /archive"""
    out = []
    for base in [spec["repo"], spec["archive"]] + spec.get("mirrors", []):
        out.append(base.rstrip("/") + "/" + app["file"])
    return out

def download(out_dir, spec=None, fetch=None):
    spec = spec or load(); os.makedirs(out_dir, exist_ok=True); bad = 0
    fetch = fetch or (lambda u: urllib.request.urlopen(u, timeout=120).read())
    for app in spec["apps"]:
        dst = os.path.join(out_dir, app["package"] + ".apk"); errs = []
        for u in urls(spec, app):
            try:
                data = fetch(u)
            except Exception as e:
                errs.append(f"{u}: {e}"); continue
            h = hashlib.sha256(data).hexdigest()
            if h != app["sha256"]:
                errs.append(f"{u}: sha256 {h} is not the pinned {app['sha256']}"); continue
            tmp = dst + ".part"; open(tmp, "wb").write(data); os.replace(tmp, dst)   # only a verified file gets the name
            print(f"ok   {app['package']} {app['versionCode']} from {u}"); break
        else:
            bad += 1; print(f"FAIL {app['package']}: " + " | ".join(errs))
    return bad

def compare(app, summary):
    """problems (regressions) and improvements of one app against its baseline"""
    exp = app["expect"]; probs, better = [], []
    if summary.get("pass", 0) < exp["pass"]: probs.append(f"pass {summary.get('pass', 0)} < baseline {exp['pass']}")
    if summary.get("fail", 0) > exp["fail"]: probs.append(f"fail {summary.get('fail', 0)} > baseline {exp['fail']}")
    if summary.get("pass", 0) > exp["pass"]: better.append(f"pass {summary.get('pass', 0)} > {exp['pass']}")
    if summary.get("fail", 0) < exp["fail"]: better.append(f"fail {summary.get('fail', 0)} < {exp['fail']}")
    return probs, better

def check(reports, out_md=None, spec=None):
    spec = spec or load(); bad = 0
    L = ["| app | version | baseline | got | result |", "|---|---|---|---|---|"]
    for app in spec["apps"]:
        rj = os.path.join(reports, app["package"], "report.json"); exp = app["expect"]
        base = f"{exp['pass']} pass, {exp['fail']} fail"
        if not os.path.exists(rj):
            why = os.path.join(reports, app["package"], "error.txt")
            why = open(why, encoding="utf-8").read().strip()[:120] if os.path.exists(why) else "no report.json"
            bad += 1; L.append(f"| {app['package']} | {app['versionCode']} | {base} | - | **REGRESSION**: {why} |"); continue
        s = json.load(open(rj, encoding="utf-8"))["summary"]
        probs, better = compare(app, s)
        got = f"{s.get('pass', 0)} pass, {s.get('fail', 0)} fail, {s.get('warn', 0)} warn"
        if probs:
            bad += 1; res = "**REGRESSION**: " + "; ".join(probs)
        elif better:
            res = "better than the baseline (" + "; ".join(better) + "): raise it in corpus_pinned.json"
        else:
            res = "same as the baseline"
        if app.get("knownFailure"): res += f" (known failure: {app['knownFailure']})"
        L.append(f"| {app['package']} | {app['versionCode']} | {base} | {got} | {res} |")
    head = [f"## Pinned apps: {len(spec['apps'])} apps, {bad} regression(s)", ""]
    text = "\n".join(head + L) + "\n"
    print(text)
    if out_md: open(out_md, "w", encoding="utf-8").write(text)
    return bad

if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "download": sys.exit(1 if download(a[1]) else 0)
    if len(a) >= 2 and a[0] == "check": sys.exit(1 if check(a[1], a[2] if len(a) > 2 else None) else 0)
    sys.exit(__doc__)
