#!/usr/bin/env python3
"""Sum up a corpus run: one line per app and the results that point at the TOOL rather than the app.

usage: corpus_summary.py REPORTS_DIR [OUT_MD] [--emu EMU_DIR]

REPORTS_DIR holds one folder per app with report.json (from apkrun smoke) or download.txt (why it was not run).
EMU_DIR (the emulator stage) holds one folder per app with verdict.json and, when Robolectric had failed screens, recheck.md.
"""
import glob, json, os, re, sys

TOOL_CATS = {"harness", "jvm_crash", "hang", "simulator-limit", "harness-reentry", "not_run", "play-services", "flaky"}

def first_app_frame(stack, pkg, name=""):
    """the first frame of the app's own code: under its package, or under the package of the component the result is
    about (Mupen64Plus is org.mupen64plusae.v3.alpha, its code paulscode.android.mupen64plusae, 2026-12-29)"""
    roots = [".".join(pkg.split(".")[:2])]
    m = re.search(r"\b((?:[a-z]\w*\.){2,}[A-Z][\w$]*)", name or "")
    if m and not m.group(1).startswith(pkg): roots.append(".".join(m.group(1).split(".")[:2]))
    for l in (stack or "").splitlines():
        m = re.match(r"\s*at ([\w$.]+)\(", l)
        if m and m.group(1).startswith(tuple(roots)): return m.group(1)
    return None

def on_device(emu, pkg):
    """the Robolectric FAIL/WARN screens (names, cut to 70 characters as recheck.md has them) that the emulator stage
    opened fine: the tool's fault whatever the stack says (One List and AndStatus 2026-12-17: an app frame in the stack,
    so not counted, yet both screens opened on the device)"""
    p = os.path.join(emu or "", pkg, "recheck.md")
    if not emu or not os.path.exists(p): return set()
    out = set()
    for l in open(p, encoding="utf-8").read().splitlines():
        c = [x.strip() for x in l.strip().strip("|").split("|")]
        if len(c) >= 4 and c[3].startswith("tool: opens on the real device"): out.add(c[0])
    return out

def suspect(r, pkg, opened=()):
    """why this result may be the tool's fault, or None"""
    c = r.get("category") or ""
    if r["status"] == "PASS" or c in ("native", "launched-out-of-context", "library-out-of-context"): return None
    if r["status"] in ("FAIL", "WARN") and r["name"][:70] in opened: return "opens on the emulator"
    if c in TOOL_CATS: return c
    if r["status"] == "FAIL" and c in ("exception", "app_start") and not first_app_frame(r.get("stack"), pkg, r.get("name")):
        return "no app frame in the stack"
    return None

def short_stack(stack, top=12):
    """the first lines and every 'Caused by' with the line under it: enough to see the cause in a job log"""
    ls = [l for l in stack.strip().splitlines() if "WARNING" not in l]
    # skip the JUnit preamble ("JUnit version", ".E.E", "Time:", "There were N failures", "1) run[...]"):
    # the exception and its first frames are what tell the cause
    s = next((i for i, l in enumerate(ls) if l.startswith("1) ")), None)
    if s is not None: ls = ls[:1] + ls[s + 1:]
    keep = ls[:top]
    for i, l in enumerate(ls[top:], top):
        if l.lstrip().startswith("Caused by"): keep += ["  ..."] + ls[i:i + 4]
    return "\n".join(keep)

def emulator_section(e):
    """one line per app the emulator stage ran: did the EMULATOR run it, did the app run, and the Robolectric screens it settled"""
    vs = []
    for app in sorted(os.listdir(e)) if os.path.isdir(e) else []:
        p = os.path.join(e, app, "verdict.json")
        if os.path.exists(p): vs.append(json.load(open(p, encoding="utf-8")))
    if not vs: return []
    bad = [v for v in vs if v.get("emulator_ok") is False]
    ran = [v for v in vs if v.get("emulator_ok") is not None]
    L = ["", f"### Emulator: {len(ran)} app(s) run, {len(bad)} where the emulator itself failed", "",
         "| app | why it was picked | image | emulator | app on the device | time |", "|---|---|---|---|---|---|"]
    for v in vs:
        em = {True: "ok", False: "**problem**", None: "-"}[v.get("emulator_ok")]
        L.append(f"| {v['package']} | {v.get('why', '')[:60]} | {v.get('image', '-')} | {em} | {v.get('text', '')[:150]} | {v.get('seconds', '-')} s |")
    for v in vs:
        rp = os.path.join(e, v["package"], "recheck.md")
        if os.path.exists(rp):
            first = open(rp, encoding="utf-8").read().splitlines()[0].lstrip("# ")
            L.append(f"- **{v['package']}** {first}")
    return L

def main():
    args = sys.argv[1:]; emu = None
    if "--emu" in args: i = args.index("--emu"); emu = args[i + 1]; del args[i:i + 2]
    sys.argv = sys.argv[:1] + args
    d = sys.argv[1]; L = ["| app | pass | fail | warn | skip | tool-suspect |", "|---|---|---|---|---|---|"]
    sus = []; stacks = []; totals = [0, 0, 0, 0]; apps = 0
    for app in sorted(os.listdir(d)):
        rj = os.path.join(d, app, "report.json")
        if not os.path.exists(rj):
            why = open(os.path.join(d, app, "download.txt")).read().strip() if os.path.exists(os.path.join(d, app, "download.txt")) else "no report"
            L.append(f"| {app} | - | - | - | - | not run: {why[:80]} |"); continue
        rep = json.load(open(rj, encoding="utf-8")); pkg = rep.get("package") or app; res = rep.get("results") or []
        c = [sum(r["status"] == s for r in res) for s in ("PASS", "FAIL", "WARN", "SKIP")]
        totals = [t + x for t, x in zip(totals, c)]; apps += 1
        opened = on_device(emu, pkg)
        mine = [(r["name"], suspect(r, pkg, opened), (r.get("stack") or "").strip().splitlines()[:1]) for r in res]
        mine = [m for m in mine if m[1]]
        for r in res:
            # the tool-suspect ones, and an app that does not start at all (its cause decides every other result)
            if r.get("stack") and (suspect(r, pkg, opened) or (r["status"] == "FAIL" and r["name"].startswith("app_start"))):
                st_ = short_stack(r["stack"])
                # what prepare changed in the app is often the lead: under the app's start, and once under the app's
                # first tool-suspect stack when its start passed (net.stargw.fok 2026-12-28: was JarFix 12 applied?)
                if r["name"].startswith("app_start") or not any(a == app for a, _, _ in stacks):
                    st_ += "".join("\nnote: " + n[:900 if "HiddenApiBypass" in n else 300] for n in ((rep.get("meta") or {}).get("notes") or [])[:10])
                stacks.append((app, r["name"], st_))
        L.append(f"| {app} | {c[0]} | {c[1]} | {c[2]} | {c[3]} | {len(mine)} |")
        for n, why, first in mine: sus.append(f"- **{app}** {n}: {why}" + (f" ({first[0][:140]})" if first else ""))
    head = [f"## apkrun corpus: {apps} apps, {totals[0]} pass, {totals[1]} fail, {totals[2]} warn, {totals[3]} skip", "",
            f"{len(sus)} result(s) point at the tool rather than the app (categories {', '.join(sorted(TOOL_CATS))}, a FAIL with no app frame, or a screen the emulator opened).", ""]
    st = ["", "### Stacks (tool-suspect results, and apps that did not start)", ""]
    seen = set()
    for app, n, s in stacks:
        if (app, s) in seen: continue
        seen.add((app, s)); st += [f"<details><summary>{app} {n}</summary>", "", "```", s, "```", "</details>", ""]
    text = "\n".join(head + L + ["", "### Tool-suspect results", ""] + (sus[:300] or ["none"]) + (emulator_section(emu) if emu else []) + (st if stacks else [])) + "\n"
    print(text)
    if len(sys.argv) > 2: open(sys.argv[2], "w").write(text)

if __name__ == "__main__":
    main()
