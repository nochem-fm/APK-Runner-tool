"""Scenario JSON files on the real emulator:  apkrun android run app.apk --scenarios file.json

Same file format as the Robolectric backend (`apkrun run app.apk file.json`): {"scenarios": [{"name", "steps": [...]}]}.
Each scenario starts with the app stopped (am force-stop); steps run in order and the first failing step ends it.

The difference that matters when writing a scenario for both: Robolectric checks view objects, so it can read a field
of a screen that another screen now covers; the emulator reads what is on the screen (uiautomator), like a person.
After a click opens a new screen, check the new screen.

Steps (fields in brackets are optional):
  launch_main                          open the launcher activity, wait until the app's screen can be read
  launch {activity}                    open one activity (".Second" or the full class name), as `am start` does
  click / long_click {id|text|desc|x,y}  wait for the element (up to [timeout] s), tap it (long: 0.8 s press)
  set_text {id|text|desc} {value}      focus the field, clear it, paste the value (any language: through the clipboard)
  assert_text [{id|text|desc}] {equals|contains|regex}   the element's text, or any text on the screen
                                       (regex must match the whole text, as in Robolectric; matches: a part)
  assert_exists {id|text|desc}         the element is on the screen;  assert_gone: it is not
  assert_activity_started {activity}   the activity was created since the scenario started
  assert_log {contains} [tag]          logcat since the scenario started has the text
  start_service {service} / broadcast {action} / deliver_receiver {receiver, action} / grant {permission}
  back / home / wait {ms} / screenshot [name] / dump / rotate [{landscape: true|false}] / fail [message]
Device simulation (through the emulator console or system services; each step checks that the device took it):
  sim_call {number} [action: ring|accept|end]    an incoming call (telephony state RINGING, OFFHOOK, IDLE)
  sim_sms {from, text}                 an incoming SMS
  sim_network {connected} [wifi] [mobile]       network off or on (Wi-Fi and mobile data)
  sim_location {lat, lon}              GPS fix
  sim_battery {level} [charging]       battery level and charger; reset after the scenarios
  sim_telephony {call_state, incoming_number}   the Robolectric step; call_state 1 = ring, 2 = accept, 0 = end
Robolectric-only steps (call, assert_shell, lifecycle steps, provider, ...) and assert_toast are listed as not run and
make the scenario a WARN, so a PASS always means every step ran.
"""
import base64, json, os, re, time

import android_emu as E

NOT_ON_EMULATOR = {
    "call": "calls a Java method of the app directly; only Robolectric can do that",
    "assert_shell": "checks the simulated root shell of Robolectric; the emulator has no such log",
    "assert_toast": "toast text is drawn by the system and uiautomator cannot read it on Android 11",
    "lifecycle_full": "Robolectric lifecycle driver", "pause": "Robolectric lifecycle driver", "resume": "Robolectric lifecycle driver",
    "stop": "Robolectric lifecycle driver", "destroy": "Robolectric lifecycle driver", "recreate": "Robolectric lifecycle driver",
    "set_qualifiers": "Robolectric configuration", "bind_system_service": "Robolectric binding", "stop_services": "Robolectric services",
    "provider": "Robolectric content provider call", "dump_files": "Robolectric file dump", "sim_boot": "Robolectric boot broadcast",
    "explore": "use --explore of `android run` instead", "idle": None,
}


class StepFail(Exception):
    pass


def _timeout(st):
    base = float(st.get("timeout", os.environ.get("APKRUN_STEP_TIMEOUT", 20)))
    return base if E.kvm_usable() else base * 4   # uiautomator takes ~15 s per read under software emulation


def _cls(pkg, act):
    return pkg + "/" + (act if not act.startswith(".") else pkg + act)


def _matches(n, st):
    if st.get("id"):
        rid = n["rid"]
        if not (rid == st["id"] or rid.endswith(":id/" + st["id"])): return False
    if st.get("text") and st["text"] not in n["text"] and st["text"] != n["desc"]: return False
    if st.get("desc") and st["desc"] not in n["desc"]: return False
    return bool(st.get("id") or st.get("text") or st.get("desc"))


def _what(st):
    return ", ".join(f"{k}={st[k]!r}" for k in ("id", "text", "desc") if st.get(k)) or "?"


def _find(st, until=None, want=True):
    """Poll the screen until an element matching st is there (want=True) or gone (want=False)."""
    until = until or time.time() + _timeout(st)
    nodes = []
    while True:
        nodes = E.ui_nodes() or []
        hit = [n for n in nodes if _matches(n, st)]
        # prefer a clickable/editable match: a label inside a button matches too
        hit.sort(key=lambda n: (not n["clickable"], "EditText" not in n["cls"]))
        if want and hit: return hit[0], nodes
        if not want and not hit and nodes: return None, nodes
        if time.time() > until: break
        time.sleep(1)
    if want:
        raise StepFail(f"{_what(st)} not on the screen after {_timeout(st):.0f} s. Visible: " + " | ".join(E.screen_texts(nodes))[:300])
    raise StepFail(f"{_what(st)} still on the screen after {_timeout(st):.0f} s")


def _settle(pkg, wait):
    """Wait until the screen can be read again (the UI is idle) instead of a fixed sleep; at most `wait` * 3 s."""
    until = time.time() + max(wait, 1) * 3
    time.sleep(0.5)
    while time.time() < until:
        if E.ui_nodes() is not None: return
        time.sleep(1)


def _sh(cmd, timeout=60):
    return E.adb("shell", cmd, timeout=timeout)


def _emu(*args):
    """Emulator console command through adb (`adb emu ...`); OK or KO in the answer."""
    rc, o = E.adb("emu", *args, timeout=30)
    if rc != 0 or "KO" in o:
        raise StepFail(f"emulator console refused `{' '.join(args)}`: {o.strip()[:200]}")
    return o


def _poll(fn, timeout, what):
    until = time.time() + timeout; last = None
    while time.time() < until:
        ok, last = fn()
        if ok: return last
        time.sleep(1)
    raise StepFail(f"{what} (last seen: {str(last)[:200]})")


def _call_state():
    o = _sh("dumpsys telephony.registry | grep -m1 mCallState")[1]
    m = re.search(r"mCallState=(\d)", o)
    return int(m.group(1)) if m else None


def _paste(text):
    b64 = base64.b64encode(text.encode("utf-8")).decode()
    rc, o = _sh(f"CLASSPATH=/data/local/tmp/wdguard.jar app_process /system/bin apkrun.SetClip {b64}")
    if "CLIP_SET" not in o:
        raise StepFail("could not set the clipboard to type the text: " + o.strip()[:200])
    _sh("input keyevent 279")   # KEYCODE_PASTE


def step(pkg, st, ctx):
    op = st.get("op")
    T = _timeout(st)
    if op == "launch_main":
        rc, o = _sh(f"monkey -p {pkg} -c android.intent.category.LAUNCHER 1", timeout=120)
        if "Events injected: 1" not in o: raise StepFail("no launcher activity: " + o.strip()[-200:])
        _poll(lambda: (E.app_on_top(pkg) is True, E.app_on_top(pkg)), T * 3, "the app did not come to the front")
        _settle(pkg, ctx["wait"]); return "opened"
    if op == "launch":
        c = _cls(pkg, st["activity"])
        rc, o = _sh(f"am start -W -n {c}", timeout=120)
        if "Error" in o or "Exception" in o: raise StepFail(o.strip()[-300:])
        _settle(pkg, ctx["wait"]); return c
    if op in ("click", "long_click"):
        if "x" in st and "y" in st: x, y, label = int(st["x"]), int(st["y"]), f"{st['x']},{st['y']}"
        else:
            n, _ = _find(st); x, y, label = n["x"], n["y"], (n["label"] or _what(st))
        if op == "click": _sh(f"input tap {x} {y}")
        else: _sh(f"input swipe {x} {y} {x} {y} 800")
        _settle(pkg, ctx["wait"]); return f"{label} at {x},{y}"
    if op == "set_text":
        value = str(st.get("value", ""))
        n, _ = _find(st)
        _sh(f"input tap {n['x']} {n['y']}"); time.sleep(0.5)
        old = n["text"]
        if old:
            _sh("input keyevent KEYCODE_MOVE_END")
            _sh("input keyevent " + " ".join(["67"] * (len(old) + 2)))   # DEL; a hint shown as text is only cleared if typed
        if value:
            _paste(value)
        key = {"id": st["id"]} if st.get("id") else None
        def check():
            cur = [m for m in (E.ui_nodes() or []) if (key and _matches(m, key)) or (not key and m["focused"])]
            return (bool(cur) and cur[0]["text"] == value), (cur[0]["text"] if cur else None)
        try: _poll(check, min(T, 15), f"the field does not show {value!r}")
        except StepFail:
            if value.isascii() and " " not in value:   # last resort for plain ASCII
                _sh("input text " + re.sub(r"([^A-Za-z0-9._@-])", r"\\\1", value)); _poll(check, min(T, 15), f"the field does not show {value!r}")
            else: raise
        return f"{_what(st)} = {value!r}"
    if op == "assert_text":
        def check():
            nodes = E.ui_nodes() or []
            cand = [n for n in nodes if _matches(n, st)] if (st.get("id") or st.get("desc")) else nodes
            texts = [n["text"] or n["desc"] for n in cand]
            for t in texts:
                if ("equals" in st and t == st["equals"]) or ("contains" in st and st["contains"] in t) or \
                   ("matches" in st and re.search(st["matches"], t)) or ("regex" in st and re.fullmatch(st["regex"], t)): return True, t
            return False, " | ".join(t for t in texts if t)
        want = st.get("equals", st.get("contains", st.get("matches", st.get("regex"))))
        return "found " + repr(_poll(check, T, f"text {want!r} not shown" + (f" in {_what(st)}" if st.get("id") or st.get("desc") else "")))
    if op == "assert_exists":
        n, _ = _find(st); return f"{_what(st)} at {n['x']},{n['y']}"
    if op == "assert_gone":
        _find(st, want=False); return f"{_what(st)} not on the screen"
    if op == "assert_activity_started":
        c = _cls(pkg, st["activity"])
        def check():
            ev = E.adb(*ctx["logcat"](["events"]), timeout=60)[1]
            cls = c.split("/", 1)[1]
            forms = {c, pkg + "/" + (cls[len(pkg):] if cls.startswith(pkg + ".") else cls)}   # events log the short form
            return any(re.search(r"wm_(create|restart)_activity: \[[^\]]*" + re.escape(f) + r"[,\]]", ev) for f in forms), None
        _poll(check, T, f"{c} was not created since the scenario started"); return c
    if op == "assert_log":
        def check():
            lg = E.adb(*ctx["logcat"](["main", "system", "crash"]), timeout=60)[1]
            lines = [l for l in lg.splitlines() if st["contains"] in l and (not st.get("tag") or f" {st['tag']}" in l)]
            return bool(lines), (lines[0].strip() if lines else None)
        return _poll(check, T, f"logcat has no line with {st['contains']!r}")
    if op == "start_service":
        c = _cls(pkg, st["service"]); rc, o = _sh(f"am startservice -n {c}")
        if "Error" in o: raise StepFail(o.strip()[-300:])
        return c
    if op in ("broadcast", "deliver_receiver"):
        target = f"-n {_cls(pkg, st['receiver'])}" if op == "deliver_receiver" else f"-p {pkg}"
        rc, o = _sh(f"am broadcast -a {st['action']} {target}")
        if "Broadcast completed" not in o: raise StepFail(o.strip()[-300:])
        return st["action"]
    if op == "grant":
        rc, o = _sh(f"pm grant {pkg} {st['permission']}")
        if rc != 0 or o.strip(): raise StepFail(o.strip()[-300:])
        return st["permission"]
    if op == "back": _sh("input keyevent KEYCODE_BACK"); _settle(pkg, ctx["wait"]); return "BACK"
    if op == "home": _sh("input keyevent KEYCODE_HOME"); _settle(pkg, ctx["wait"]); return "HOME"
    if op == "wait": time.sleep(float(st.get("ms", 1000)) / 1000); return f"{st.get('ms', 1000)} ms"
    if op == "screenshot":
        tag = re.sub(r"[^\w-]", "_", st.get("name", "step"))[:30]
        p = os.path.join(ctx["shots"], f"scen{ctx['n']:02d}-{tag}.png")
        if not E.screencap(p):
            if E.secure_window(ctx.get("pkg")):   # Android blocks screenshots of such a screen, on a phone too
                return "no screenshot: the app marks this screen secure (FLAG_SECURE)"
            raise StepFail("screencap failed")
        ctx["screens"].append(p); return p
    if op == "dump":
        return " | ".join(E.screen_texts(E.ui_nodes() or []))[:400]
    if op == "rotate":
        land = st.get("landscape", True)
        _sh("settings put system accelerometer_rotation 0"); _sh(f"settings put system user_rotation {1 if land else 0}")
        ctx["rotated"] = True; _settle(pkg, ctx["wait"]); return "landscape" if land else "portrait"
    if op == "fail":
        raise StepFail(st.get("message", "explicit fail step"))
    # ---- device simulation
    if op == "sim_telephony":
        cs = st.get("call_state")
        if cs is None: raise NotImplementedError("operator name and phone number come from the emulator's SIM and cannot be set")
        st = {"number": st.get("incoming_number", "0500000000"), "action": {1: "ring", 2: "accept", 0: "end"}.get(int(cs), "ring")}
        op = "sim_call"
    if op == "sim_call":
        num = re.sub(r"[^\d+]", "", str(st.get("number", "0500000000"))); act = st.get("action", "ring")
        cmd, want = {"ring": ("call", 1), "accept": ("accept", 2), "end": ("cancel", 0)}[act]
        _emu("gsm", cmd, num)
        _poll(lambda: (_call_state() == want, _call_state()), T, f"telephony state did not become {act}")
        return f"{act} {num} (telephony state {want})"
    if op == "sim_sms":
        _emu("sms", "send", re.sub(r"[^\d+]", "", str(st["from"])), str(st.get("text", "")))
        return f"SMS from {st['from']}"
    if op == "sim_network":
        on = bool(st.get("connected", True))
        wifi, data = (st.get("wifi", True), st.get("mobile", True)) if on else (False, False)
        _sh(f"svc wifi {'enable' if wifi else 'disable'}"); _sh(f"svc data {'enable' if data else 'disable'}")
        ctx["network_changed"] = True
        def check():
            o = _sh("dumpsys connectivity | grep -m1 -i 'Active default network'")[1].strip()
            none = "none" in o.lower() or o == ""
            return (none != on), o
        _poll(check, T * 2, f"the network did not go {'on' if on else 'off'}")
        return ("online" + (" wifi" if wifi else "") + (" mobile" if data else "")) if on else "offline"
    if op == "sim_location":
        _emu("geo", "fix", str(st["lon"]), str(st["lat"]))
        return f"GPS fix {st['lat']},{st['lon']}"
    if op == "sim_battery":
        if "level" in st: _sh(f"dumpsys battery set level {int(st['level'])}")
        if "charging" in st:
            _sh("dumpsys battery set ac 1" if st["charging"] else "dumpsys battery unplug")
        ctx["battery_changed"] = True
        o = _sh("dumpsys battery | grep -E 'level|AC powered'")[1]
        if "level" in st and f"level: {int(st['level'])}" not in o: raise StepFail("battery level not taken: " + o.strip())
        return " ".join(o.split())
    raise NotImplementedError(NOT_ON_EMULATOR.get(op) or f"unknown step {op!r}")


def run_all(pkg, path, shots, wait, add):
    """Run every scenario of the file; one result line per scenario."""
    spec = json.load(open(path, encoding="utf-8"))
    scenarios = spec["scenarios"] if isinstance(spec, dict) else spec
    if isinstance(spec, dict) and spec.get("locale"):
        add("scenario locale", "WARN", f"the file asks for locale {spec['locale']!r}; the emulator keeps its system language "
            "(English), so texts from translated resources differ from a Robolectric run with --locale")
    os.makedirs(shots, exist_ok=True)
    ctx = {"wait": wait, "shots": shots, "screens": [], "pkg": pkg}
    for n, sc in enumerate(scenarios, 1):
        ctx["n"] = n
        _sh(f"am force-stop {pkg}")
        since = _sh("date '+%m-%d %H:%M:%S.000'")[1].strip()
        since = ["-T", since] if re.fullmatch(r"\d\d-\d\d \d\d:\d\d:\d\d\.000", since) else []
        if not since: E.adb("logcat", "-b", "all", "-c")   # no device time: start from an empty log instead
        ctx["logcat"] = lambda bufs, since=since: ["logcat", "-d", "-b", ",".join(bufs), "-v", "threadtime"] + since
        log_lines, status, skipped, t0 = [], "PASS", [], time.time()
        for k, st in enumerate(sc.get("steps", []), 1):
            try:
                r = step(pkg, st, ctx)
                log_lines.append(f"  {k}. {st.get('op')}: {r}")
            except NotImplementedError as e:
                skipped.append(st.get("op")); log_lines.append(f"  {k}. {st.get('op')}: NOT RUN on the emulator ({e})")
            except StepFail as e:
                status = "FAIL"; log_lines.append(f"  {k}. {st.get('op')}: FAILED: {e}"); break
            except Exception as e:   # a bad step (missing field) is the scenario's fault, reported as such
                status = "FAIL"; log_lines.append(f"  {k}. {st.get('op')}: step error {type(e).__name__}: {e}"); break
        lg = E.adb(*ctx["logcat"](["main", "system", "crash"]), timeout=60)[1]
        if ("Process: " + pkg + ",") in lg:
            i = lg.find("FATAL EXCEPTION"); status = "FAIL"
            log_lines.append("  the app crashed during the scenario:\n" + lg[i:i + 1500])
        shot = os.path.join(shots, f"scen{n:02d}-end.png")
        shot = shot if E.screencap(shot) else None
        if status == "PASS" and skipped:
            status = "WARN"; log_lines.append(f"  not every step ran on the emulator ({', '.join(sorted(set(skipped)))}); the others passed")
        add(f"scenario: {sc.get('name', n)}", status, "\n".join(log_lines) + (f"\n  screenshot: {shot}" if shot else "") +
            f"\n  ({time.time() - t0:.0f} s)", screenshot=shot)
    # leave the device as it was for the next test
    if ctx.get("battery_changed"): _sh("dumpsys battery reset")
    if ctx.get("network_changed"): _sh("svc wifi enable"); _sh("svc data enable")
    if ctx.get("rotated"): _sh("settings put system user_rotation 0")
