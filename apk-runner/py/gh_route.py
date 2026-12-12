"""The third way: run an app on GitHub Actions from a Claude session (apkrun github ...).

`check()` finds out whether THIS session can use it: a GitHub API client (`gh`, or a GH_TOKEN / GITHUB_TOKEN token)
and a repository it may push to. `apkrun env` prints the answer, so the session can offer the route to the user.

`run()` pushes a temporary branch with the app and a small workflow that calls this repository's reusable
workflow (.github/workflows/apk-test.yml), waits for the run, reads the reports and the screenshots back from the
job logs (artifacts may not download through a sandbox proxy) and deletes the branch. Pushing to the user's
repository needs the user's yes: the session asks first; this module never pushes on its own.
"""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request

TOOL_REPO = "nochem-fm/apk-runner-tool"          # the tool's own repository: not a place for app tests
BRANCH_PREFIX = "apkrun-test/"
APP_DIR = ".apkrun"
TS = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")    # timestamp GitHub puts in front of every log line


# ------------------------------------------------------------------ GitHub API (gh, or a token)
def _token():
    return os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""


def client():
    """'gh', 'token' or None"""
    if shutil.which("gh"):
        return "gh"
    return "token" if _token() else None


def api(path, method="GET", body=None, timeout=20):
    """(ok, parsed JSON or text). Never raises for HTTP errors."""
    via = client()
    if via == "gh":
        cmd = ["gh", "api", "-X", method, path]
        if body is not None:
            cmd += ["--input", "-"]
        try:
            r = subprocess.run(cmd, input=json.dumps(body).encode() if body is not None else None,
                               capture_output=True, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError) as e:
            return False, str(e)
        out = r.stdout.decode("utf-8", errors="replace")
        if r.returncode != 0:
            return False, (out + r.stderr.decode("utf-8", errors="replace"))[-400:]
        try:
            return True, json.loads(out) if out.strip() else None
        except ValueError:
            return True, out
    if via == "token":
        req = urllib.request.Request("https://api.github.com/" + path.lstrip("/"), method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": "Bearer " + _token(), "Accept": "application/vnd.github+json",
                                              "User-Agent": "apkrun"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                out = f.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except Exception as e:   # noqa: BLE001  (network, proxy, TLS)
            return False, str(e)[:300]
        try:
            return True, json.loads(out) if out.strip() else None
        except ValueError:
            return True, out
    return False, "no GitHub client (gh) and no GH_TOKEN / GITHUB_TOKEN"


# ------------------------------------------------------------------ which repository
def parse_remote(url):
    """'owner/repo' from a GitHub remote URL (https, ssh, or a session proxy's /git/owner/repo), else None"""
    url = (url or "").strip()
    m = (re.match(r"^(?:https?://)?(?:[^@/]+@)?github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url)
         or re.match(r"^git@github\.com:([^/\s]+)/([^/\s]+?)(?:\.git)?$", url)
         or re.match(r"^https?://[^/]+/git/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url))
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _git_remote(d):
    try:
        r = subprocess.run(["git", "-C", d, "remote", "get-url", "origin"], capture_output=True, timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return r.stdout.decode(errors="replace").strip() if r.returncode == 0 else None


def local_repos(dirs=None):
    """[(owner/repo, remote url, dir)] for git checkouts here: the current folder, its subfolders, and the home folder's"""
    if dirs is None:
        dirs, seen = [], set()
        tool_parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        for base in (os.getcwd(), tool_parent, os.path.expanduser("~"), "/home/user"):   # repos often sit beside the tool's checkout
            for d in [base] + sorted(os.path.join(base, x) for x in (os.listdir(base) if os.path.isdir(base) else [])):
                if os.path.isdir(os.path.join(d, ".git")) and os.path.realpath(d) not in seen:
                    seen.add(os.path.realpath(d)); dirs.append(d)
    out = []
    for d in dirs[:20]:
        url = _git_remote(d)
        repo = parse_remote(url)
        if repo and repo.lower() not in [r[0].lower() for r in out]:
            out.append((repo, url, d))
    return out


def check(explicit=None, call=api, locals_=None):
    """Can this session run an app on GitHub Actions? Returns a dict; 'available' is the answer."""
    res = {"available": False, "client": client(), "login": None, "repo": None, "remote": None, "private": None,
           "default_branch": None, "has_workflow": False, "candidates": [], "reason": "", "reason_he": ""}
    if os.environ.get("GITHUB_ACTIONS") == "true":
        res.update(reason="already running on GitHub Actions", reason_he="")
        return res
    if os.environ.get("APKRUN_NO_GITHUB") == "1":
        res.update(reason="APKRUN_NO_GITHUB=1", reason_he="")
        return res
    if call is api and not res["client"]:
        res.update(reason="no GitHub client: gh is not installed and GH_TOKEN / GITHUB_TOKEN is not set",
                   reason_he="אין לסשן הזה חיבור ל-GitHub")
        return res
    ok_me, me = call("user")
    if ok_me and isinstance(me, dict):
        res["login"] = me.get("login")
    want = explicit or os.environ.get("APKRUN_GH_REPO")
    cands = [(want, None, None)] if want else local_repos() if locals_ is None else locals_
    if not want:
        skipped = [c for c in cands if c[0].lower() == TOOL_REPO]
        cands = [c for c in cands if c[0].lower() != TOOL_REPO]
        if not cands:   # nothing checked out here: the account's own repositories, most recently pushed first
            ok, lst = call("user/repos?affiliation=owner&sort=pushed&per_page=10")
            if ok and isinstance(lst, list):
                cands = [(r["full_name"], None, None) for r in lst if r.get("full_name", "").lower() != TOOL_REPO]
        if skipped and not cands:
            res["note"] = "only the tool's own repository is checked out here; give --repo OWNER/REPO to use it anyway"
    errors = []
    for repo, url, d in cands[:6]:
        ok, info = call(f"repos/{repo}")
        if not ok or not isinstance(info, dict):
            errors.append(f"{repo}: {str(info)[:120]}")
            continue
        push = bool((info.get("permissions") or {}).get("push"))
        res["candidates"].append({"repo": info.get("full_name", repo), "push": push, "private": info.get("private")})
        if push and not res["available"]:
            res.update(available=True, repo=info.get("full_name", repo), remote=url, private=bool(info.get("private")),
                       default_branch=info.get("default_branch") or "main")
            okw, _ = call(f"repos/{res['repo']}/contents/.github/workflows/apk-test.yml")
            res["has_workflow"] = bool(okw)
    if res["available"]:
        res["reason"] = (f"GitHub route available: account {res['login'] or '?'}, repository {res['repo']} "
                         f"({'private' if res['private'] else 'public'}), push allowed")
        res["reason_he"] = ""
    elif res["candidates"]:
        res["reason"] = "no repository with push permission: " + ", ".join(c["repo"] for c in res["candidates"])
        res["reason_he"] = "אין לסשן הרשאת כתיבה לריפו ב-GitHub"
    elif res.get("note"):
        res["reason"] = ("only the tool's own repository (APK-Runner-tool) is checked out here, and it is not used for app "
                         "tests by default: open the session on one of your repositories too, or give --repo OWNER/REPO")
        res["reason_he"] = "לסשן הזה מחובר רק הריפו של הכלי, בלי ריפו שלך"
    elif not ok_me and not cands:
        res["reason"] = "the GitHub API did not answer" + (f" ({str(me)[:120]})" if me else "")
        res["reason_he"] = "אין לסשן הזה חיבור ל-GitHub"
    else:
        res["reason"] = "no GitHub repository this session can reach" + (f": {'; '.join(errors)}" if errors else "")
        res["reason_he"] = "אין לסשן הזה ריפו ב-GitHub שהוא יכול לכתוב אליו"
    return res


def offer_he(g):
    """The Hebrew sentence the session adds to its first message (empty when there is nothing to offer)"""
    if g.get("available"):
        s = (f"יש לי גם גישה ל-GitHub (ריפו {g['repo']}). אם תרצה, אריץ את האפליקציה גם באמולטור אנדרואיד אמיתי על "
             "השרתים של GitHub (עולה בכ-40 שניות). זה דוחף לריפו ענף זמני, ולכן אעשה את זה רק אם תאשר.")
        if g.get("private"):
            s += " בריפו פרטי זה משתמש בדקות ה-Actions של החשבון שלך."
        return s
    return ""


# ------------------------------------------------------------------ the run
def workflow_yaml(branch, apk_path, backend="auto", emulator_api=30, locale="", scenarios="", video=True,
                  animations=False, explore=8, tool_ref="main", emulator_image="auto"):
    """A workflow that runs only on the temporary branch and calls the reusable apk-test.yml once."""
    q = lambda s: json.dumps(str(s))   # a JSON string is a valid YAML scalar
    return "\n".join([
        "# Made by `apkrun github run` for one test; it lives only on this temporary branch.",
        "name: apkrun session test",
        "on:",
        "  push:",
        f"    branches: [{q(branch)}]",
        "jobs:",
        "  test:",
        f"    uses: nochem-fm/APK-Runner-tool/.github/workflows/apk-test.yml@{tool_ref}",
        "    with:",
        f"      apk: {q(apk_path)}",
        f"      backend: {q(backend)}",
        f"      scenarios: {q(scenarios)}",
        f"      locale: {q(locale)}",
        f"      emulator-api: {int(emulator_api)}",
        # only when not auto: an older tool-ref's apk-test.yml has no such input
        *([f"      emulator-image: {q(emulator_image)}"] if emulator_image != "auto" else []),
        f"      explore: {int(explore)}",
        f"      video: {'true' if video else 'false'}",
        f"      animations: {'true' if animations else 'false'}",
        f"      tool-ref: {q(tool_ref)}",
        ""])


def _git(args, cwd, timeout=600):
    r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])} failed: {r.stderr.decode(errors='replace')[-500:]}")
    return r.stdout.decode(errors="replace").strip()


def _remote_url(g):
    return g.get("remote") or f"https://github.com/{g['repo']}.git"   # a checkout's own remote works through a session's git proxy


def push_branch(g, files, branch, msg):
    """Commit `files` ({path in repo: local file}) on top of the default branch and push it as `branch`.
    Only the trees are fetched (no file contents), so a big repository costs little."""
    work = tempfile.mkdtemp(prefix="apkrun-gh-")
    env_url = _remote_url(g)
    _git(["init", "-q"], work)
    _git(["remote", "add", "origin", env_url], work)
    if not g.get("remote") and client() == "token" and _token():
        import base64   # only in this throwaway repository's own config, deleted with it
        _git(["config", "http.https://github.com/.extraheader", "AUTHORIZATION: basic "
              + base64.b64encode(("x-access-token:" + _token()).encode()).decode()], work)
    _git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", g["default_branch"]], work)
    _git(["read-tree", "FETCH_HEAD"], work)
    for path, local in files.items():
        sha = _git(["hash-object", "-w", local], work)
        _git(["update-index", "--add", "--cacheinfo", f"100644,{sha},{path}"], work)
    tree = _git(["write-tree"], work)
    commit = _git(["-c", "user.name=apkrun", "-c", "user.email=apkrun@users.noreply.github.com",
                   "commit-tree", tree, "-p", "FETCH_HEAD", "-m", msg], work)
    try:
        _git(["push", "-q", "origin", f"{commit}:refs/heads/{branch}"], work, timeout=900)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return commit


def delete_branch(st, call=api):
    """Delete the temporary branch this tool pushed: by git (works through a session's git proxy), else by the API."""
    if not st["branch"].startswith(BRANCH_PREFIX):
        return False, "not a branch apkrun made"
    work = tempfile.mkdtemp(prefix="apkrun-gh-")
    try:
        _git(["init", "-q"], work)
        _git(["remote", "add", "origin", st.get("remote") or f"https://github.com/{st['repo']}.git"], work)
        if not st.get("remote") and client() == "token" and _token():
            import base64
            _git(["config", "http.https://github.com/.extraheader", "AUTHORIZATION: basic "
                  + base64.b64encode(("x-access-token:" + _token()).encode()).decode()], work)
        _git(["push", "-q", "origin", "--delete", st["branch"]], work, timeout=120)
        return True, ""
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        ok, why = call(f"repos/{st['repo']}/git/refs/heads/{st['branch']}", method="DELETE")
        return ok, "" if ok else f"{e}; API: {why}"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def find_run(repo, branch, commit, call=api, wait=120):
    end = time.time() + wait
    while time.time() < end:
        ok, d = call(f"repos/{repo}/actions/runs?branch={branch}&event=push&per_page=10")
        if ok and isinstance(d, dict):
            for r in d.get("workflow_runs", []):
                if r.get("head_sha") == commit:
                    return r
        time.sleep(5)
    return None


def clean_log(text):
    return "\n".join(TS.sub("", l) for l in text.splitlines())


REPORT_LINE = re.compile(r"^\s*(\[(PASS|FAIL|WARN|SKIP|NOT RUN|NOTE)[^\]]*\]|SUMMARY:|RESULT:|COVERAGE|FAKE ANSWERS|"
                         r"SET BY THE SCENARIO|NOT TESTED|APK: |mode=|pass=\d|##\[(error|warning)\]|NOT YET booted|"
                         r"BOOTED after|boot took)")


def report_lines(log_text):
    """The report's own lines from a cleaned job log (the full log is saved next to it)"""
    out = []
    for l in log_text.splitlines():
        if REPORT_LINE.match(l):
            out.append(l.rstrip())
        elif out and l.startswith("       ") and not out[-1].startswith(("SUMMARY", "RESULT")):
            out.append(l.rstrip())   # the detail lines under a FAIL / WARN
    last = max((i for i, l in enumerate(out) if l.startswith("APK: ")), default=None)
    if last:   # apkrun printed results as it went, then the whole report: keep the boot lines and the report
        out = [l for l in out[:last] if l.startswith(("##[", "NOT YET", "BOOTED", "boot took"))] + out[last:]
    return out


def collect(repo, run, out, call=api):
    """Reports and screenshots of a finished run, from its job logs. Returns the text to print."""
    os.makedirs(out, exist_ok=True)
    ok, jobs = call(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100")
    jobs = jobs.get("jobs", []) if ok and isinstance(jobs, dict) else []
    L = [f"GitHub run: {run.get('html_url')}   conclusion: {run.get('conclusion')}"]
    for j in jobs:
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", j["name"]).strip("_")
        L.append(f"\n== {j['name']}: {j.get('conclusion')}")
        if j.get("conclusion") == "skipped":
            continue
        okl, raw = call(f"repos/{repo}/actions/jobs/{j['id']}/logs", timeout=120)
        if not okl or not isinstance(raw, str):
            L.append("   (no log)"); continue
        text = clean_log(raw)
        open(os.path.join(out, f"{name}.log"), "w", encoding="utf-8").write(text)
        rep = report_lines(text)
        open(os.path.join(out, f"report-{name}.txt"), "w", encoding="utf-8").write("\n".join(rep) + "\n")
        L += ["   " + l for l in rep[:120]]
        if len(rep) > 120:
            L.append(f"   ... ({len(rep) - 120} more lines in report-{name}.txt)")
    try:
        import log_screens
        n = log_screens.fetch(repo, run["id"], os.path.join(out, "screens")) if client() == "gh" else 0
    except SystemExit:
        n = 0
    L.append(f"\nscreenshots from the job logs: {n} (under {os.path.join(out, 'screens')})")
    L.append("videos, logcat and report.json are in the run's artifacts (the run page above); they are not in the logs")
    return "\n".join(L)


def _state_path(out):
    return os.path.join(out, "github-run.json")


def wait_and_collect(st, out, wait, keep_branch=False, call=api):
    repo = st["repo"]
    end = time.time() + wait
    last = None
    while True:
        ok, run = call(f"repos/{repo}/actions/runs/{st['run_id']}")
        if ok and isinstance(run, dict):
            if run.get("status") == "completed":
                break
            okj, jobs = call(f"repos/{repo}/actions/runs/{st['run_id']}/jobs?per_page=100")
            now = ", ".join(f"{j['name']}: {j.get('conclusion') or j.get('status')}" for j in
                            (jobs.get("jobs", []) if okj and isinstance(jobs, dict) else []))
            if now != last:
                print(f"[{time.strftime('%H:%M:%S')}] {now or run.get('status')}", flush=True); last = now
        if time.time() > end:
            print(f"\nSTILL RUNNING: {st['url']}\nCall again (each call waits up to --wait s):\n"
                  f"  python3 apkrun github result --out {out}")
            return 2
        time.sleep(15)
    print(collect(repo, run, out, call))
    if not keep_branch and st["branch"].startswith(BRANCH_PREFIX) and not st.get("deleted"):
        okd, why = delete_branch(st, call)
        st["deleted"] = okd
        print(f"\ntemporary branch {st['branch']}: " + ("deleted (the run and its logs stay)" if okd else
              "NOT deleted: this session may not delete branches.\n"
              f"TELL THE USER: the branch {st['branch']} stays in {repo}; they can delete it on "
              f"https://github.com/{repo}/branches (the run's logs stay either way)."))
    json.dump(st, open(_state_path(out), "w"), indent=1)
    return 0 if run.get("conclusion") == "success" else 1


def run(a):
    g = check(getattr(a, "repo", None))
    if not g["available"]:
        print(f"GitHub route not available: {g['reason']}")
        return 3
    apk = os.path.abspath(a.apk)
    if not os.path.isfile(apk):
        print(f"no such file: {apk}"); return 3
    ext = os.path.splitext(apk)[1].lower() if os.path.splitext(apk)[1].lower() in (".apk", ".xapk", ".apkm", ".apks", ".zip") else ".apk"
    if os.path.getsize(apk) > 95 * 1024 * 1024:
        print("the app is over 95 MB: GitHub refuses files over 100 MB in a push"); return 3
    stamp = time.strftime("%Y%m%d-%H%M%S")
    branch = BRANCH_PREFIX + stamp
    out = a.out or os.path.join("apkrun-report", re.sub(r"[^\w.-]+", "_", os.path.splitext(os.path.basename(apk))[0]), "github")
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="apkrun-wf-")
    apk_path = f"{APP_DIR}/app{ext}"
    files = {apk_path: apk}
    scen = ""
    if getattr(a, "scenarios", None):
        scen = f"{APP_DIR}/scenarios.json"; files[scen] = os.path.abspath(a.scenarios)
    wf = os.path.join(tmp, "wf.yml")
    open(wf, "w").write(workflow_yaml(branch, apk_path, a.backend, a.emulator_api, a.locale or "", scen,
                                      not a.no_video, a.animations, a.explore, a.tool_ref,
                                      getattr(a, "emulator_image", None) or "auto"))
    files[f".github/workflows/apkrun-test-{stamp}.yml"] = wf
    print(f"pushing temporary branch {branch} to {g['repo']} ({'private' if g['private'] else 'public'}): "
          f"{os.path.basename(apk)} as {apk_path}, backend={a.backend}, emulator Android {'14' if a.emulator_api == 34 else '11'} "
          f"({getattr(a, 'emulator_image', None) or 'auto'} image)", flush=True)
    try:
        commit = push_branch(g, files, branch, f"apkrun test of {os.path.basename(apk)}")
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"PUSH FAILED: {e}\n(a push that adds a workflow file needs the 'workflow' permission)")
        return 3
    r = find_run(g["repo"], branch, commit)
    if not r:
        print(f"pushed {branch}, but no run started within 2 minutes: is GitHub Actions enabled in {g['repo']}?")
        return 3
    st = {"repo": g["repo"], "remote": g.get("remote"), "branch": branch, "commit": commit, "run_id": r["id"], "url": r.get("html_url"),
          "apk": os.path.basename(apk), "started": stamp}
    json.dump(st, open(_state_path(out), "w"), indent=1)
    print(f"run started: {st['url']}", flush=True)
    return wait_and_collect(st, out, a.wait, a.keep_branch)


def result(a):
    out = a.out
    if not out:
        c = sorted((os.path.getmtime(p), p) for p in
                   [os.path.join(r, "github-run.json") for r, _, f in os.walk("apkrun-report") if "github-run.json" in f])
        if not c:
            print("no github-run.json under apkrun-report/: give --out"); return 3
        out = os.path.dirname(c[-1][1])
    st = json.load(open(_state_path(out)))
    return wait_and_collect(st, out, a.wait, a.keep_branch)


def cmd_check(a):
    g = check(getattr(a, "repo", None))
    if getattr(a, "json", False):
        print(json.dumps(g, ensure_ascii=False, indent=1))
    else:
        print(g["reason"]); he = offer_he(g)
        if he:
            print("\nOFFER TO THE USER (Hebrew, then wait for their yes):\n" + he)
    return 0 if g["available"] else 1


def main(a):
    return {"check": cmd_check, "run": run, "result": result}[a.gcmd](a)
