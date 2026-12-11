"""Accessibility services and accessibility gestures in the emulator (apkrun android run ... --a11y).

Many apps on Israeli kosher-phone stores are built on an AccessibilityService: gesture launchers, edge-swipe
"back" buttons, app hiders, auto-clickers, emergency lights (measured on ogenplay.com 2026-12-10: 4 of 40 APKs).
Opening their activities tests almost nothing: the work happens in the service, after the user enables it in
Settings > Accessibility. This module does what that user does and then uses the phone:
 1. finds the app's accessibility services (`cmd package query-services`; dumpsys is unusable once the watchdog
    guard has deferred a kill) and reads each service's config XML from the APK with aapt2 (event types, flags,
    gesture / touch-exploration / key-filter capabilities);
 2. runs a fixed gesture battery with the service OFF (control), then enables it the way Settings does
    (secure settings enabled_accessibility_services + accessibility_enabled) and runs the same battery again;
 3. per gesture compares control vs service: screenshot difference and which app is on top. Only a difference
    against the control is credited to the service (a swipe up on the home screen opens the app drawer anyway);
 4. checks the service stayed bound (its process alive) and did not crash, then restores the previous settings.
Enabling a service in Settings is what the app asks its user to do; nothing about the app is patched or faked.
"""
import os, re, subprocess, time

import android_emu as E

FLAGS = {1: "DEFAULT", 2: "INCLUDE_NOT_IMPORTANT_VIEWS", 4: "REQUEST_TOUCH_EXPLORATION_MODE", 8: "REQUEST_ENHANCED_WEB_ACCESSIBILITY",
         16: "REPORT_VIEW_IDS", 32: "REQUEST_FILTER_KEY_EVENTS", 64: "RETRIEVE_INTERACTIVE_WINDOWS", 128: "ENABLE_ACCESSIBILITY_VOLUME",
         256: "REQUEST_ACCESSIBILITY_BUTTON", 512: "REQUEST_FINGERPRINT_GESTURES", 1024: "REQUEST_SHORTCUT_WARNING_DIALOG_SPOKEN_FEEDBACK",
         2048: "SERVICE_HANDLES_DOUBLE_TAP", 4096: "REQUEST_MULTI_FINGER_GESTURES", 8192: "REQUEST_2_FINGER_PASSTHROUGH",
         16384: "SEND_MOTION_EVENTS"}
EVENTS = {1: "VIEW_CLICKED", 2: "VIEW_LONG_CLICKED", 4: "VIEW_SELECTED", 8: "VIEW_FOCUSED", 16: "VIEW_TEXT_CHANGED",
          32: "WINDOW_STATE_CHANGED", 64: "NOTIFICATION_STATE_CHANGED", 128: "VIEW_HOVER_ENTER", 256: "VIEW_HOVER_EXIT",
          512: "TOUCH_EXPLORATION_GESTURE_START", 1024: "TOUCH_EXPLORATION_GESTURE_END", 2048: "WINDOW_CONTENT_CHANGED",
          4096: "VIEW_SCROLLED", 8192: "VIEW_TEXT_SELECTION_CHANGED", 16384: "ANNOUNCEMENT", 32768: "VIEW_ACCESSIBILITY_FOCUSED",
          65536: "VIEW_ACCESSIBILITY_FOCUS_CLEARED", 131072: "VIEW_TEXT_TRAVERSED_AT_MOVEMENT_GRANULARITY", 262144: "GESTURE_DETECTION_START",
          524288: "GESTURE_DETECTION_END", 1048576: "TOUCH_INTERACTION_START", 2097152: "TOUCH_INTERACTION_END",
          4194304: "WINDOWS_CHANGED", 8388608: "VIEW_CONTEXT_CLICKED", 16777216: "ASSIST_READING_CONTEXT"}


def aapt2():
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    home = os.environ.get("APKRUN_HOME", os.path.join(root, ".apkrun"))
    p = os.path.join(home, "deps", "tools", "aapt2dir", "aapt2")
    return p if os.path.exists(p) else None


def _sh(cmd, timeout=120):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return r.returncode, r.stdout + r.stderr
    except (subprocess.TimeoutExpired, OSError) as e:
        return 1, str(e)


def bits(v, table):
    if v in (None, ""): return []
    v = int(v, 0) & 0xFFFFFFFF
    if v == 0xFFFFFFFF: return ["ALL"]
    return [n for b, n in sorted(table.items()) if v & b] + ([hex(v)] if v & ~sum(table) else [])


def service_configs(apk, pkg):
    """{service class: {"flags": [...], "events": [...], "gestures": bool, "window_content": bool, "file": res path}}
    read from the APK with aapt2 (None if aapt2 is missing: run any Robolectric command once to install it)."""
    a = aapt2()
    if not a: return None
    rc, man = _sh([a, "dump", "xmltree", "--file", "AndroidManifest.xml", apk])
    if rc != 0: return None
    res_ids = {}
    cur = None
    for line in man.splitlines():
        s = line.strip()
        m = re.search(r":name\(0x01010003\)=\"([^\"]+)\"", s)
        if s.startswith("E: service"): cur = {"name": None, "a11y": False}
        if cur is not None and m and cur["name"] is None: cur["name"] = m.group(1)
        if cur is not None and "BIND_ACCESSIBILITY_SERVICE" in s: cur["a11y"] = True
        if cur is not None and cur["a11y"] and cur["name"]:
            r = re.search(r":resource\(0x01010025\)=@(0x[0-9a-f]+)", s)
            if r: res_ids[cur["name"]] = r.group(1)
    if not res_ids: return {}
    rc, dump = _sh([a, "dump", "resources", apk], timeout=300)
    out = {}
    for svc, rid in res_ids.items():
        name = svc if not svc.startswith(".") else pkg + svc
        m = re.search(r"resource " + rid + r" \S+\n(?:.*\n){0,3}?\s*\(\)\s*\(file\)\s*(\S+)", dump)
        cfg = {"file": m.group(1) if m else None}
        if m:
            rc, x = _sh([a, "dump", "xmltree", "--file", m.group(1), apk])
            def attr(n):
                q = re.search(n + r"\(0x[0-9a-f]+\)=(?:\(type 0x[0-9a-f]+\))?(0x[0-9a-f]+|\"[^\"]*\"|\d+|true|false)", x)
                return q.group(1) if q else None
            cfg["flags"] = bits(attr("accessibilityFlags"), FLAGS)
            cfg["events"] = bits(attr("accessibilityEventTypes"), EVENTS)
            cfg["gestures"] = attr("canPerformGestures") in ("true", "0xffffffff")
            cfg["window_content"] = attr("canRetrieveWindowContent") in ("true", "0xffffffff")
            cfg["key_events"] = attr("canRequestFilterKeyEvents") in ("true", "0xffffffff")
            cfg["fingerprint"] = attr("canRequestFingerprintGestures") in ("true", "0xffffffff")
        out[name] = cfg
    return out


def services(pkg):
    rc, o = E.adb("shell", "cmd", "package", "query-services", "--brief", "--components", "-a",
                  "android.accessibilityservice.AccessibilityService", timeout=60)
    return [l.strip() for l in o.splitlines() if l.strip().startswith(pkg + "/")]


def screen_size():
    rc, o = E.adb("shell", "wm", "size")
    m = re.findall(r"(\d+)x(\d+)", o)
    return tuple(map(int, m[-1])) if m else (1080, 1920)


def battery(w, h):
    """name -> adb shell command. Edge swipes are what gesture apps listen for (via overlays or the service);
    centre swipes/taps are the TalkBack-style gestures a touch-exploration service receives."""
    cx, cy = w // 2, h // 2
    sw = lambda x1, y1, x2, y2, ms=250: f"input swipe {x1} {y1} {x2} {y2} {ms}"
    return [
        ("edge swipe left->right", sw(3, cy, int(w * .45), cy)),
        ("edge swipe right->left", sw(w - 3, cy, int(w * .55), cy)),
        ("edge swipe up from bottom", sw(cx, h - 3, cx, int(h * .7))),
        ("edge swipe down from top-left", sw(int(w * .2), 3, int(w * .2), int(h * .4))),
        ("swipe up (centre)", sw(cx, int(h * .7), cx, int(h * .3))),
        ("swipe down (centre)", sw(cx, int(h * .3), cx, int(h * .7))),
        ("swipe left (centre)", sw(int(w * .8), cy, int(w * .2), cy)),
        ("swipe right (centre)", sw(int(w * .2), cy, int(w * .8), cy)),
        ("double tap (centre)", f"input tap {cx} {cy}; input tap {cx} {cy}"),
        ("long press (centre)", sw(cx, cy, cx, cy, 1500)),
        ("key BACK", "input keyevent KEYCODE_BACK"),
        ("key APP_SWITCH (recents)", "input keyevent KEYCODE_APP_SWITCH"),
    ]


def top_package():
    """package of the visible top task, from `am stack list` (~7 s under TCG). uiautomator was used first, but on the
    home screen it waits for an idle UI that never comes (~2 min per gesture, onelauncher 2026-12-10)."""
    rc, o = E.adb("shell", "am", "stack", "list", timeout=60)
    for l in o.splitlines():
        m = re.search(r"taskId=\d+: ([\w.]+)/\S+ .*visible=true", l)
        if m: return m.group(1)
    return "?"


def run_battery(tag, gestures, shots, wait):
    res = {}
    for i, (name, cmd) in enumerate(gestures, 1):
        E.adb("shell", "input", "keyevent", "KEYCODE_HOME"); time.sleep(max(3, wait // 2))
        before = os.path.join(shots, f"a11y-{tag}-{i:02d}-before.png"); E.screencap(before)
        E.adb("shell", cmd, timeout=60); time.sleep(wait)
        after = os.path.join(shots, f"a11y-{tag}-{i:02d}.png"); ok = E.screencap(after)
        v = E.visual_change(before, after) if ok else None
        res[name] = {"shot": after if ok else None, "change": v, "top": top_package()}
    E.adb("shell", "input", "keyevent", "KEYCODE_HOME")
    return res


def test(pkg, apk, shots, wait, add, logcat_args):
    svcs = services(pkg)
    if not svcs:
        add("accessibility service", "PASS", f"{pkg} declares no accessibility service; --a11y has nothing to enable"); return
    cfg = service_configs(apk, pkg)
    for s in svcs:
        cls = s.split("/", 1)[1]; cls = pkg + cls if cls.startswith(".") else cls
        c = (cfg or {}).get(cls)
        if c is None:
            add(f"accessibility config {cls}", "WARN", "could not read the service config XML" + ("" if cfg is not None else
                " (aapt2 missing: run `apkrun inspect <apk>` once so the Robolectric deps, which include aapt2, are installed)"))
        else:
            caps = [k for k in ("gestures", "window_content", "key_events", "fingerprint") if c.get(k)]
            add(f"accessibility config {cls}", "PASS", f"events: {', '.join(c.get('events') or ['(none)'])}; flags: {', '.join(c.get('flags') or ['(none)'])}; "
                f"can: {', '.join(caps) or '(nothing extra)'}; file {c.get('file')}")
            if "REQUEST_TOUCH_EXPLORATION_MODE" in (c.get("flags") or []):
                add("touch exploration", "WARN", "this service turns on touch exploration (like TalkBack): once enabled, a single tap only "
                    "focuses and a double tap activates. The gesture battery below then measures exactly that mode.")
    os.makedirs(shots, exist_ok=True)
    w, h = screen_size(); g = battery(w, h)
    prev = E.adb("shell", "settings", "get", "secure", "enabled_accessibility_services")[1].strip()
    prev_on = E.adb("shell", "settings", "get", "secure", "accessibility_enabled")[1].strip()
    # HOME must reach a real home screen before every gesture. With two launchers and no default, HOME opened the
    # "Use Pixel Launcher as Home / Just once / Always" chooser, and the battery swiped on that and on Chrome's welcome
    # page: "98.5% different from the control" was noise (Nova 2026-12-11). For a launcher under test, it is made the
    # default home (what its user wants) for the battery; the previous default is restored afterwards.
    home_prev = E.adb("shell", "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME | tail -1", timeout=60)[1].strip()
    if "ResolverActivity" in home_prev: home_prev = ""   # no default: HOME opens the chooser
    rc, q = E.adb("shell", "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME", timeout=60)
    mine = next((l.strip() for l in q.splitlines() if l.strip().startswith(pkg + "/")), None)
    if mine:
        E.adb("shell", "cmd", "package", "set-home-activity", mine, timeout=60)
        add("default home for the battery", "PASS", f"{mine} set as the default home app so HOME is the same screen in every run (was: {home_prev or 'no default, HOME opened a chooser'}"
            + ("; restored afterwards)" if home_prev else "; it stays the default, as a user who installs a launcher sets it)"))
    elif not home_prev:
        add("default home for the battery", "WARN", "HOME has no default (a chooser opens): gestures may start from the chooser, so differences are weak signals")
    E.adb("shell", "settings", "put", "secure", "enabled_accessibility_services", "''")
    control = run_battery("control", g, shots, wait)
    since = E.adb("shell", "date '+%m-%d %H:%M:%S.000'")[1].strip()
    E.adb("shell", "settings", "put", "secure", "enabled_accessibility_services", ":".join(svcs))
    E.adb("shell", "settings", "put", "secure", "accessibility_enabled", "1")
    time.sleep(max(10, wait))
    pid = E.adb("shell", "pidof", pkg)[1].strip()
    now = E.adb("shell", "settings", "get", "secure", "enabled_accessibility_services")[1].strip()
    bound = bool(pid) and all(s in now for s in svcs)
    add("accessibility service enabled", "PASS" if bound else "FAIL",
        (f"enabled like Settings > Accessibility does ({', '.join(svcs)}); the app process runs (pid {pid}) to host the service" if bound else
         f"after enabling, the app process is {'running' if pid else 'NOT running'} and the setting reads '{now}' "
         "(the system removes a service it cannot bind, e.g. one that crashes in onCreate/onServiceConnected)"))
    touch = E.adb("shell", "settings", "get", "secure", "touch_exploration_enabled")[1].strip()
    if touch == "1": add("touch exploration active", "PASS", "the system switched to touch-exploration mode for this service")
    shot0 = os.path.join(shots, "a11y-enabled.png")
    E.adb("shell", "input", "keyevent", "KEYCODE_HOME"); time.sleep(wait)
    if E.screencap(shot0):
        v = E.visual_change(control[g[0][0]]["shot"].replace(".png", "-before.png"), shot0) if control[g[0][0]]["shot"] else None
        if v is not None and v > 0.002:
            add("service overlay on the home screen", "PASS", f"with the service on, the home screen looks different ({v:.1%} of the pixels): "
                f"an overlay, edge handle or floating button. screenshot: {shot0}", screenshot=shot0)
    svc = run_battery("service", g, shots, wait)
    effects = 0
    for name, _ in g:
        c, s = control[name], svc[name]
        alive = bool(E.adb("shell", "pidof", pkg)[1].strip())
        d = E.visual_change(c["shot"], s["shot"]) if c["shot"] and s["shot"] else None
        diff_top = c["top"] != s["top"]
        weak = "APP_SWITCH" in name and not diff_top
        start = E.visual_change(c["shot"].replace(".png", "-before.png"), s["shot"].replace(".png", "-before.png")) if c["shot"] and s["shot"] else None
        if d is not None and (d > 0.02 or diff_top) and start is not None and start > 0.02:
            what = (f"{d:.1%} of the screen differs, but the two runs did not start from the same screen ({start:.1%} differs before "
                    "the gesture): not counted as an effect of the service")
        elif d is not None and (d > 0.02 or diff_top) and weak:
            what = (f"{d:.1%} of the screen differs, but the recent-apps screen shows thumbnails that change between runs: weak "
                    "signal, not counted as an effect of the service")
        elif d is not None and (d > 0.02 or diff_top):
            effects += 1
            what = f"DIFFERENT from the control: {d:.1%} of the screen differs" + (f", on top: {s['top']} (control: {c['top']})" if diff_top else "")
        elif d is None: what = "could not compare (screenshot failed)"
        else: what = f"same as without the service (on top: {s['top']})"
        add(f"a11y gesture: {name}", "PASS" if alive else "FAIL", what + (f"   screenshot: {s['shot']}" if s["shot"] else "") +
            ("" if alive else "   THE APP PROCESS IS GONE"), screenshot=s["shot"])
    base = logcat_args[:logcat_args.index("-T")] if "-T" in logcat_args else logcat_args
    ok_since = re.fullmatch(r"\d\d-\d\d \d\d:\d\d:\d\d\.000", since or "")
    rc, lg = E.adb(*(base + (["-T", since] if ok_since else [])), timeout=120)
    crash = [l for l in lg.splitlines() if ("Process: " + pkg + ",") in l or ("ANR in " + pkg) in l]
    i = lg.find("FATAL EXCEPTION")
    add("accessibility: no crash / ANR", "FAIL" if crash else "PASS", (lg[i:i + 1500] if i >= 0 else "\n".join(crash[:8])) if crash else
        f"{len(g)} gestures with the service on; {effects} behaved differently from the control run")
    if effects == 0:
        add("accessibility gestures: effect", "WARN", "no gesture behaved differently with the service on. Either the service reacts to "
            "something else (events in other apps, a notification, its own settings screen first), or its gesture needs multi-touch / "
            "fingerprint / the accessibility button, which `input` cannot send. Not proof that it does nothing.")
    if mine and home_prev: E.adb("shell", "cmd", "package", "set-home-activity", home_prev, timeout=60)
    E.adb("shell", "settings", "put", "secure", "enabled_accessibility_services", prev if prev and prev != "null" else "''")
    E.adb("shell", "settings", "put", "secure", "accessibility_enabled", prev_on if prev_on in ("0", "1") else "0")
    E.adb("shell", "settings", "put", "secure", "touch_exploration_enabled", "0")


# ------------------------------------------------------------------ keyboards (apkrun android run ... --ime)
def ime_test(pkg, shots, wait, add):
    """A keyboard app (InputMethodService) does nothing until the user enables it and picks it. Do that, open a real
    text field (Contacts: new contact, focused name field), screenshot the keyboard, TAP ITS KEYS (not `input text`,
    which bypasses the keyboard) and check that text arrived in the field. Then restore the previous keyboard."""
    rc, o = E.adb("shell", "ime", "list", "-a", "-s", timeout=60)
    ids = [l.strip() for l in o.splitlines() if l.strip().startswith(pkg + "/")]
    if not ids:
        # the app may declare an InputMethodService that Android refuses to load (then no user can ever enable it)
        rc, q = E.adb("shell", "cmd", "package", "query-services", "-a", "android.view.InputMethod", "--brief", timeout=60)
        declared = [l.strip() for l in q.splitlines() if l.strip().startswith(pkg + "/")]
        if not declared:
            add("keyboard", "PASS", f"{pkg} declares no input method; --ime has nothing to enable"); return
        rc, log = E.adb("logcat", "-d", "-s", "InputMethodManagerService:E", timeout=60)
        why = ""
        lines = log.splitlines()
        for i, l in enumerate(lines):
            if "Unable to load input method " + declared[0] in l or ("Unable to load input method" in l and pkg in l):
                why = next((x.split(": ", 1)[-1] for x in lines[i + 1:i + 3] if "Exception" in x), "")
        add("keyboard", "FAIL", f"{declared[0]} is declared as a keyboard (BIND_INPUT_METHOD service) but Android refuses to load it, "
            "so it never appears in Settings > Languages & input and cannot be enabled on a phone"
            + (f": {why.strip()[:200]}" if why else "")
            + (" (a keyboard service needs <meta-data android:name=\"android.view.im\" android:resource=\"@xml/method\"/>)"
               if "android.view.im" in why else ""))
        return
    prev = E.adb("shell", "settings", "get", "secure", "default_input_method")[1].strip()
    os.makedirs(shots, exist_ok=True)
    E.adb("shell", "ime", "enable", ids[0]); rc, o = E.adb("shell", "ime", "set", ids[0])
    cur = E.adb("shell", "settings", "get", "secure", "default_input_method")[1].strip()
    add("keyboard enabled", "PASS" if cur == ids[0] else "FAIL",
        f"enabled and selected {ids[0]} as Settings > Languages & input does" if cur == ids[0] else f"ime set answered: {o.strip()[:200]}; current: {cur}")
    if cur != ids[0]: return
    E.adb("shell", "am", "start", "-a", "android.intent.action.INSERT", "-t", "vnd.android.cursor.dir/contact", timeout=60)
    time.sleep(max(15, wait * 2))
    nodes = E.ui_nodes() or []
    field = [n for n in nodes if n["pkg"] == "com.android.contacts" and re.search(r"(?i)first name|name|שם", n["text"] or n["desc"] or "")]
    if field:
        E.adb("shell", "input", "tap", str(field[0]["x"]), str(field[0]["y"])); time.sleep(wait)
    shot = os.path.join(shots, "keyboard.png"); ok = E.screencap(shot)
    w, h = screen_size()
    alive = bool(E.adb("shell", "pidof", pkg)[1].strip())
    if not alive:
        add("keyboard shown", "FAIL", "the keyboard's process is not running after a text field was focused (crash in onCreateInputView?)"
            + (f"   screenshot: {shot}" if ok else ""), screenshot=shot if ok else None)
    else:
        add("keyboard shown", "PASS", f"keyboard process runs with a text field focused   screenshot: {shot}" if ok else "keyboard process runs (no screenshot)",
            screenshot=shot if ok else None)
    # tap the keyboard area (bottom third): 3 points on the top letter row, then 2 on the middle row
    before = " ".join(E.screen_texts(E.ui_nodes() or []))
    for fx, fy in ((.15, .73), (.45, .73), (.75, .73), (.3, .8), (.6, .8)):
        E.adb("shell", "input", "tap", str(int(w * fx)), str(int(h * fy))); time.sleep(2)
    time.sleep(wait)
    after_nodes = E.ui_nodes() or []
    typed = [n["text"] for n in after_nodes if n["pkg"] == "com.android.contacts" and n["text"] and n["text"] not in before]
    shot2 = os.path.join(shots, "keyboard-typed.png"); ok2 = E.screencap(shot2)
    add("typing with the keyboard", "PASS" if typed else "WARN",
        (f"5 taps on the keyboard's keys put text into the field: {typed[0][:40]!r}" if typed else
         "5 taps on the lower part of the screen put no new text into the field (keys elsewhere, a different layout, or the "
         "keyboard did not commit text): look at the screenshots") + (f"   screenshot: {shot2}" if ok2 else ""), screenshot=shot2 if ok2 else None)
    E.adb("shell", "input", "keyevent", "KEYCODE_BACK"); E.adb("shell", "input", "keyevent", "KEYCODE_BACK")
    E.adb("shell", "input", "keyevent", "KEYCODE_HOME")
    if prev and prev != "null": E.adb("shell", "ime", "set", prev)
    E.adb("shell", "ime", "disable", ids[0])
