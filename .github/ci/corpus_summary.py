#!/usr/bin/env python3
"""Sum up a corpus run: one line per app and the results that point at the TOOL rather than the app.

usage: corpus_summary.py REPORTS_DIR [OUT_MD]

REPORTS_DIR holds one folder per app with report.json (from apkrun smoke) or download.txt (why it was not run).
"""
import glob, json, os, re, sys

TOOL_CATS = {"harness", "jvm_crash", "hang", "simulator-limit", "harness-reentry", "not_run", "play-services", "flaky"}

def first_app_frame(stack, pkg):
    root = ".".join(pkg.split(".")[:2])
    for l in (stack or "").splitlines():
        m = re.match(r"\s*at ([\w$.]+)\(", l)
        if m and m.group(1).startswith(root): return m.group(1)
    return None

def suspect(r, pkg):
    """why this result may be the tool's fault, or None"""
    c = r.get("category") or ""
    if r["status"] == "PASS" or c in ("native", "launched-out-of-context", "library-out-of-context"): return None
    if c in TOOL_CATS: return c
    if r["status"] == "FAIL" and c in ("exception", "app_start") and not first_app_frame(r.get("stack"), pkg):
        return "no app frame in the stack"
    return None

def main():
    d = sys.argv[1]; L = ["| app | pass | fail | warn | skip | tool-suspect |", "|---|---|---|---|---|---|"]
    sus = []; totals = [0, 0, 0, 0]; apps = 0
    for app in sorted(os.listdir(d)):
        rj = os.path.join(d, app, "report.json")
        if not os.path.exists(rj):
            why = open(os.path.join(d, app, "download.txt")).read().strip() if os.path.exists(os.path.join(d, app, "download.txt")) else "no report"
            L.append(f"| {app} | - | - | - | - | not run: {why[:80]} |"); continue
        rep = json.load(open(rj, encoding="utf-8")); pkg = rep.get("package") or app; res = rep.get("results") or []
        c = [sum(r["status"] == s for r in res) for s in ("PASS", "FAIL", "WARN", "SKIP")]
        totals = [t + x for t, x in zip(totals, c)]; apps += 1
        mine = [(r["name"], suspect(r, pkg), (r.get("stack") or "").strip().splitlines()[:1]) for r in res]
        mine = [m for m in mine if m[1]]
        L.append(f"| {app} | {c[0]} | {c[1]} | {c[2]} | {c[3]} | {len(mine)} |")
        for n, why, first in mine: sus.append(f"- **{app}** {n}: {why}" + (f" ({first[0][:140]})" if first else ""))
    head = [f"## apkrun corpus: {apps} apps, {totals[0]} pass, {totals[1]} fail, {totals[2]} warn, {totals[3]} skip", "",
            f"{len(sus)} result(s) point at the tool rather than the app (categories {', '.join(sorted(TOOL_CATS))}, or a FAIL with no app frame).", ""]
    text = "\n".join(head + L + ["", "### Tool-suspect results", ""] + (sus[:300] or ["none"])) + "\n"
    print(text)
    if len(sys.argv) > 2: open(sys.argv[2], "w").write(text)

if __name__ == "__main__":
    main()
