#!/usr/bin/env python3
"""Run every sample in expected.json through apkrun and compare report.json with the expected counts.

Usage: python3 .github/ci/check_samples.py   (from the repository root)
Exit 1 if any count differs, so a change that makes a good app fail, or a broken app pass, turns CI red.
"""
import json, os, subprocess, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(REPO, "apk-runner")
spec = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected.json"), encoding="utf-8"))

bad = 0
summary = ["| run | expected | got | screens | result |", "|---|---|---|---|---|"]
for r in spec["runs"]:
    t0 = time.time()
    p = subprocess.run([sys.executable, os.path.join(TOOL, "apkrun")] + r["args"], cwd=TOOL, capture_output=True, text=True)
    rep = os.path.join(TOOL, "apkrun-report", r["report"], "report.json")
    problems = []
    got = {}
    if not os.path.exists(rep):
        problems.append(f"no report.json (apkrun exit {p.returncode})")
        print(p.stdout[-3000:], p.stderr[-3000:], sep="\n")
    else:
        got = json.load(open(rep, encoding="utf-8"))["summary"]
        for k, v in r["expect"].items():
            if got.get(k) != v:
                problems.append(f"{k}={got.get(k)} (expected {v})")
    txt_p = rep.replace("report.json", "report.txt")
    txt = open(txt_p, encoding="utf-8").read() if os.path.exists(txt_p) else ""
    for want in r.get("report_contains", []):   # lines the report must have (e.g. a FAKE ANSWERS line)
        if want not in txt:
            problems.append(f"report.txt lacks {want!r}")
    shots = 0
    sd = os.path.join(TOOL, "apkrun-report", r["report"], "screens")
    if os.path.isdir(sd):
        shots = sum(f.endswith(".png") for f in os.listdir(sd))
    if shots < r.get("min_screens", 0):
        problems.append(f"{shots} screenshots (expected at least {r['min_screens']})")
    status = "OK" if not problems else "WRONG: " + "; ".join(problems)
    print(f"[{'OK' if not problems else 'WRONG'}] {r['name']}  ({time.time() - t0:.0f}s)")
    if problems:
        bad += 1
        print("      " + "; ".join(problems))
        if txt:
            print("      report.txt:\n" + "".join("        " + l for l in txt.splitlines(True)[:60]))
    exp = ", ".join(f"{k}={v}" for k, v in r["expect"].items())
    gotS = ", ".join(f"{k}={got.get(k)}" for k in r["expect"]) if got else "-"
    summary.append(f"| {r['name']} | {exp} | {gotS} | {shots} | {status} |")

out = os.environ.get("GITHUB_STEP_SUMMARY")
if out:
    with open(out, "a", encoding="utf-8") as f:
        f.write("### Sample apps on Robolectric\n\n" + "\n".join(summary) + "\n")
print("SAMPLES RESULT:", "ALL OK" if not bad else f"{bad} WRONG (if a count changed on purpose, update .github/ci/expected.json)")
sys.exit(1 if bad else 0)
