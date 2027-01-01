"""apkrun live: keep an app open on Robolectric and use it one command at a time.

  apkrun live start app.apk [--api 30] [--locale he]     start it in the background and wait until its first screen is up
  apkrun live do [-s NAME] "screen" "tap Save" "shot"    one or more commands, in order; stops at the first that fails
  apkrun live status                                     the sessions and their state
  apkrun live stop [-s NAME]                             close the app, write the report and the recorded scenario

Commands of `do` (coordinates are those of the screenshots, 720 x 1280; 1280 x 720 after rotate):
  screen                 what is on the screen: one line per element, with its number @n and its center
  tap TEXT | tap id:ID | tap desc:TEXT    run the click of the element with this text / id / description
  tap X,Y | tap @N       a real touch at a place, or on element N of the last `screen`
  press X,Y|@N|TEXT      long press                     swipe up|down|left|right   or   swipe X,Y X2,Y2
  type TEXT              into the field that has the focus    set TEXT|id:ID = VALUE    replace a field's text
  enter                  the keyboard's action key      back    BACK (closes a dialog first)
  shot [NAME]            a screenshot                   log [TEXT]    the last log lines (that contain TEXT)
  wait MS                let time pass in the app       rotate        to landscape
  open                   start the app again after it closed
  {"op": ...}            any scenario step (sim_network, assert_text, broadcast ...), see README "Scenario format"

A session is an ordinary scenario (launch_main, then the harness op `live`) run by a background process, so `stop` or a
crash ends in the same report as `apkrun run`. The two sides talk through files in .apkrun/live/NAME: cmd-N.json is
answered by reply-N.json.
"""
import argparse, fcntl, glob, json, os, re, shutil, signal, subprocess, sys, time

PHONE = "w360dp-h640dp-xhdpi"   # the simulated display: 720 x 1280 pixels, as the screenshots, at a phone's density
XY = re.compile(r"\s*(\d+)\s*,\s*(\d+)\s*$")
BARE = {"screen": "screen", "enter": "enter", "back": "back_press", "rotate": "rotate", "open": "launch_main"}


def _named(target):
    for k in ("id", "desc", "text"):
        if target.startswith(k + ":"): return {k: target[len(k) + 1:].strip()}
    return {"text": target}


def _place(target):
    """a place to touch: 'X,Y', '@N' or the name of an element"""
    m = XY.match(target)
    if m: return {"x": int(m.group(1)), "y": int(m.group(2))}
    if re.fullmatch(r"@\d+", target): return {"node": int(target[1:])}
    return None


def parse(text):
    """one command of `live do` -> a scenario step (ValueError with the reason when it is not one)"""
    text = text.strip()
    if text.startswith("{"):
        try: st = json.loads(text)
        except ValueError as e: raise ValueError(f"not valid JSON: {e}")
        if not isinstance(st.get("op"), str): raise ValueError('a JSON step needs "op"')
        if st["op"] in ("live", "quit"): raise ValueError(f"{st['op']} is not a command (use `apkrun live stop` to end)")
        return st
    verb, _, rest = text.partition(" ")
    verb, rest = verb.lower(), rest.strip()
    if verb in BARE:
        if rest: raise ValueError(f"`{verb}` takes nothing after it")
        return {"op": BARE[verb]}
    if verb == "shot": return {"op": "screenshot", **({"name": rest} if rest else {})}
    if verb == "log": return {"op": "log", "contains": rest}
    if not rest: raise ValueError(f"`{verb}` needs something after it" if verb in ("tap", "press", "swipe", "type", "set", "wait")
                                  else f"unknown command `{verb}`; see `apkrun live -h`")
    if verb == "tap":
        p = _place(rest)
        return {"op": "touch", **p} if p else {"op": "click", **_named(rest)}
    if verb == "press": return {"op": "long_press", **(_place(rest) or {"find": rest})}
    if verb == "swipe":
        if rest.lower() in ("up", "down", "left", "right"): return {"op": "swipe", "dir": rest.lower()}
        m = re.fullmatch(r"(\d+)\s*,\s*(\d+)\s+(?:to\s+)?(\d+)\s*,\s*(\d+)", rest)
        if not m: raise ValueError("swipe takes up, down, left, right or X,Y X2,Y2")
        return {"op": "swipe", **dict(zip(("x", "y", "x2", "y2"), map(int, m.groups())))}
    if verb == "type": return {"op": "type", "value": rest}
    if verb == "set":
        t, eq, v = rest.partition("=")
        if not eq or not t.strip(): raise ValueError("write: set FIELD = VALUE")
        return {"op": "set_text", **_named(t.strip()), "value": v.strip()}
    if verb == "wait":
        if not rest.isdigit(): raise ValueError("wait takes milliseconds")
        return {"op": "wait", "ms": int(rest)}
    raise ValueError(f"unknown command `{verb}`; see `apkrun live -h`")


def base(A): return os.path.join(A.HOME, "live")


def read(path):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return None


def write(path, obj):
    with open(path + ".tmp", "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def alive(d):
    """is the background process of this session still running? (a pid that another program took over does not count)"""
    s = read(os.path.join(d, "session.json"))
    if not s or not s.get("pid") or os.path.exists(os.path.join(d, "done")): return False
    try:
        with open(f"/proc/{s['pid']}/stat") as f:
            if f.read().rsplit(")", 1)[1].split()[0] == "Z": return False
        with open(f"/proc/{s['pid']}/cmdline", "rb") as f: return d.encode() in f.read()
    except OSError: return False


def sessions(A): return sorted(os.path.dirname(p) for p in glob.glob(os.path.join(base(A), "*", "session.json")))


def pick(A, name):
    if name:
        d = os.path.join(base(A), name)
        if not os.path.exists(os.path.join(d, "session.json")): sys.exit(f"no live session named {name}; `apkrun live status` lists them")
        return d
    on = [d for d in sessions(A) if alive(d)]
    if len(on) == 1: return on[0]
    sys.exit("no live session is running; start one: apkrun live start app.apk" if not on else
             "more than one live session is running, choose with -s: " + ", ".join(map(os.path.basename, on)))


def tail(path, n=12):
    try: return "\n".join(open(path, encoding="utf-8", errors="replace").read().rstrip().splitlines()[-n:])
    except OSError: return ""


# ------------------------------------------------------------------ commands
def start(A, a):
    apk = os.path.abspath(a.apk)
    if not os.path.exists(apk): sys.exit(f"no such file: {apk}")
    stem = re.sub(r"[^\w.-]", "_", os.path.splitext(os.path.basename(apk))[0])
    name = a.name or f"{stem}-api{a.api}"
    if not re.fullmatch(r"[\w.-]+", name) or name.startswith("."): sys.exit("--name: letters, digits, '-', '_' and '.' only")
    d = os.path.join(base(A), name)
    if alive(d): sys.exit(f"{name} is already running: use it (apkrun live do -s {name} ...) or stop it first")
    shutil.rmtree(d, ignore_errors=True)   # the files of an earlier session of this name; its report is elsewhere
    os.makedirs(d)
    args = dict(vars(a), apk=apk, out=os.path.abspath(a.out or os.path.join("apkrun-report", f"live-{name}")))
    write(os.path.join(d, "session.json"), {"args": args})
    with open(os.path.join(d, "server.log"), "w") as lf:
        p = subprocess.Popen([sys.executable, os.path.join(A.ROOT, "apkrun"), "live", "_serve", d],
                             stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
    write(os.path.join(d, "session.json"), {"args": args, "pid": p.pid, "started": time.time()})
    t0 = time.time()
    while not os.path.exists(os.path.join(d, "ready")):
        if p.poll() is not None:
            print(tail(os.path.join(d, "server.log"), 40)); print(f"\nLIVE {name}: the app did not start (above)"); return 1
        if time.time() - t0 > a.wait:
            print(f"LIVE {name}: still starting after {a.wait} s (converting a big app takes minutes). Check: apkrun live status"); return 2
        time.sleep(0.1)
    act = open(os.path.join(d, "ready"), encoding="utf-8").read()
    print(f"LIVE {name}: open after {time.time() - t0:.1f} s, Android API {a.api}, on {act}\n"
          f"(Robolectric: the app's real code on a simulated Android, not a device)\nnext: apkrun live do \"screen\" \"shot\"")
    return 0


def serve(A, d):
    """the background process: one scenario that stays in the harness op `live` until it is told to end"""
    rc = 1
    try:
        a = argparse.Namespace(**read(os.path.join(d, "session.json"))["args"])
        os.environ["APKRUN_SCENARIO_STALL"] = str(7 * 86400)   # waiting for the next command is not a hang
        A.open_bundle(a)
        A.need_setup(a.api)
        wd, meta = A.prepare(a.apk, a)
        first = {"op": "launch", "activity": a.activity} if a.activity else {"op": "launch_main"}
        sc = [{"name": "live session", "steps": [first, {"op": "live", "dir": d, "idle_minutes": a.idle_minutes}]}]
        run = "live-" + os.path.basename(d)
        display = (a.locale + "-" if a.locale else "") + PHONE
        res, dur, out = A.execute(wd, meta, sc, a.api, display, 7 * 86400, a.xmx, a.out, True, run_name=run)
        steps = [first] + (read(os.path.join(d, "recorded.json")) or [])
        meta["coverage"] = A.coverage([{"steps": steps}], res)
        rc = A.finish(a, meta, res, dur, "live", a.api, a.locale, out, run_name=run)
        write(os.path.join(a.out, "recorded.json"), {"locale": display, "scenarios": [{"name": "recorded live session", "recorded": True, "steps": steps}]})
    finally:
        write(os.path.join(d, "done"), {"rc": rc})
    return rc


def send(d, step, timeout):
    """one command to the app; its reply, or None when the session ended or did not answer in time"""
    with open(os.path.join(d, "lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        n = len(glob.glob(os.path.join(d, "cmd-*.json"))) + 1
        if n > 1 and not os.path.exists(os.path.join(d, f"reply-{n - 1}.json")) and alive(d):
            return {"ok": False, "error": "the app is still busy with the previous command"}
        write(os.path.join(d, f"cmd-{n}.json"), step)
        rp, t0 = os.path.join(d, f"reply-{n}.json"), time.time()
        while time.time() - t0 < timeout:
            r = read(rp)
            if r is not None: return r
            if not alive(d): return read(rp)
            time.sleep(0.02)
    return {"ok": False, "error": f"no answer after {timeout} s: the app is busy or hangs (the command may still finish)"}


def wait_end(d, s=60):
    t0 = time.time()
    while alive(d) and time.time() - t0 < s: time.sleep(0.1)
    return not alive(d)


def show(cmd, r, out):
    print(f"> {cmd}   {'ok' if r.get('ok') else 'FAILED'}" + (f"  ({r['ms']} ms)" if "ms" in r else ""))
    for l in r.get("screen", []) + r.get("log", []): print("  " + l)
    if "error" in r: print("  " + r["error"].replace("\n", "\n  "))
    if "crash" in r: print("  THE APP CRASHED:\n  " + re.split(r"\n\s+at apkrun\.Harness", r["crash"])[0].replace("\n", "\n  "))
    if "loop_error" in r: print("  an exception in a message the app posted (on a phone this crashes it; can also be a simulator limit):\n  "
                                + r["loop_error"].replace("\n", "\n  "))
    for e in r.get("events", []):
        if not e.startswith("screenshot saved"): print("  - " + e[:400])
    for e in r.get("notes", []): print("  note: " + e[:400])
    if r.get("toast"): print("  toast: " + r["toast"])
    new, gone = r.get("appeared") or [], r.get("gone") or []
    if new: print("  new on the screen: " + " | ".join(x[:80] for x in new[:12]) + (f" (+{len(new) - 12} more)" if len(new) > 12 else ""))
    if gone: print("  gone: " + " | ".join(x[:80] for x in gone[:8]) + (f" (+{len(gone) - 8} more)" if len(gone) > 8 else ""))
    if r.get("ok") and "activity" in r and not r["activity"]: print("  the app is closed now (`open` starts it again)")
    if r.get("shot"):
        to = os.path.join(out, "screens"); os.makedirs(to, exist_ok=True)
        print("  screenshot: " + shutil.copy(r["shot"], to))


def do(A, a):
    try: steps = [(c, parse(c)) for c in a.commands]   # a typing mistake stops here, before anything ran
    except ValueError as e: sys.exit(f"apkrun live: {e}")
    d = pick(A, a.session); s = read(os.path.join(d, "session.json"))
    if not alive(d): sys.exit(f"{os.path.basename(d)} has ended; its report: {s['args']['out']}/report.txt")
    if not os.path.exists(os.path.join(d, "ready")): sys.exit(f"{os.path.basename(d)} is still starting; check `apkrun live status`")
    for c, st in steps:
        r = send(d, st, a.timeout)
        if r is None:
            wait_end(d); print(f"> {c}   the session ended; report: {s['args']['out']}/report.txt"); return 1
        show(c, r, s["args"]["out"])
        if "exit" in r:
            wait_end(d); print(f"  the app closed itself (System.exit), so the session ended. Report: {s['args']['out']}/report.txt"); return 0
        if "crash" in r:
            wait_end(d); print(f"The session ended, as the app's process would. Report: {s['args']['out']}/report.txt"); return 1
        if not r.get("ok"): return 1
    return 0


def status(A, a):
    ds = sessions(A)
    if not ds: print("no live sessions")
    for d in ds:
        s = read(os.path.join(d, "session.json")) or {"args": {}}
        st = ("starting" if not os.path.exists(os.path.join(d, "ready")) else "RUNNING") if alive(d) else "ended"
        print(f"{os.path.basename(d)}: {st}, {len(glob.glob(os.path.join(d, 'reply-*.json')))} command(s), report folder {s['args'].get('out')}")
        if st == "starting": print("  " + tail(os.path.join(d, "server.log"), 2).replace("\n", "\n  "))
    return 0


def stop(A, a):
    d = pick(A, a.session); s = read(os.path.join(d, "session.json")); name = os.path.basename(d)
    if alive(d) and os.path.exists(os.path.join(d, "ready")): send(d, {"op": "quit"}, 20)
    if not wait_end(d, 40 if os.path.exists(os.path.join(d, "ready")) else 0):
        os.killpg(s["pid"], signal.SIGKILL)   # its own process group (start_new_session): the session and its JVM only
        write(os.path.join(d, "done"), {"rc": -9})
        print(f"{name}: did not close by itself, so it was stopped; there is no report"); return 1
    log = tail(os.path.join(d, "server.log"), 400)
    print("\n".join(l for l in log.splitlines() if l.startswith(("RESULT:", "COVERAGE"))) or log[-1500:])
    print(f"{name}: closed. Report: {s['args']['out']}/report.txt ; the same steps as a scenario: {s['args']['out']}/recorded.json "
          f"(apkrun run app.apk recorded.json)")
    return 0


def main(A, a):
    if a.lcmd == "_serve": return serve(A, a.dir)
    return {"start": start, "do": do, "status": status, "stop": stop}[a.lcmd](A, a)
