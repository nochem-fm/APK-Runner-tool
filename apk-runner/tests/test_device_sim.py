"""Fake su rules, emulator scroll/toggle/intent helpers and log_screens' skipped jobs (ChargeGuard field report, 1.1.18)."""
import json, os, subprocess, tempfile, unittest
from unittest import mock
from helpers import ROOT, load_apkrun
import android_emu as E
import emu_scenarios as S
import log_screens as L

A = load_apkrun()
SU = os.path.join(ROOT, "shellsim", "su")


def su(args, rules=None, stdin=None):
    env = dict(os.environ)
    env.pop("APKRUN_SHELL_LOG", None)
    if rules is not None:
        f = tempfile.NamedTemporaryFile("w", suffix=".tsv", delete=False)
        f.write("".join(l + "\n" for l in rules)); f.close()
        env["APKRUN_SU_RULES"] = f.name
    else:
        env.pop("APKRUN_SU_RULES", None)
    p = subprocess.run([SU] + args, input=stdin, capture_output=True, text=True, env=env)
    return p.returncode, p.stdout


class FakeSuTest(unittest.TestCase):
    def test_every_fake_command_is_the_same_script(self):
        d = os.path.join(ROOT, "shellsim"); ref = open(os.path.join(d, "_generic")).read()
        for n in os.listdir(d):
            self.assertEqual(open(os.path.join(d, n)).read(), ref, n)

    def test_default_answers_as_root(self):
        self.assertEqual(su(["-c", "id"]), (0, "uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0\n"))
        self.assertEqual(su(["-c", "cat /sys/x"]), (0, ""))

    def test_scripted_answer_and_exit_code(self):
        rules = [A.su_rule("cat .*current_now", "1520000"), A.su_rule("input_suspend", "", 1),
                 A.su_rule("^echo SET", "SET /sys/a|1\nSET /sys/b|2")]
        self.assertEqual(su(["-c", "cat /sys/class/power_supply/battery/current_now"], rules), (0, "1520000\n"))
        self.assertEqual(su(["-c", "echo 1 > /sys/input_suspend"], rules), (1, ""))
        self.assertEqual(su([], rules, "echo SET x\nexit\n"), (0, "SET /sys/a|1\nSET /sys/b|2\n"))
        self.assertEqual(su(["-c", "id"], rules)[0], 0)            # no rule: the canned answer

    def test_stdin_script_exit(self):
        self.assertEqual(su([], [], "id\nexit 3\n")[0], 3)

    def test_deny(self):
        self.assertEqual(su(["-c", "id"], ["DENY"]), (1, ""))
        self.assertEqual(su([], ["DENY"], "id\n"), (1, ""))

    def test_backslash_and_tab_survive(self):
        self.assertEqual(su(["-c", "x"], [A.su_rule("^x$", "a\\b\tc")]), (0, "a\\b\tc\n"))

    def test_bad_regex_line(self):
        with self.assertRaises(ValueError): A.su_rule("a\tb")
        with self.assertRaises(ValueError): A.su_rule("")

    def test_base_rules_from_env(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump([{"match": "current_now", "stdout": "900000"}, {"match": "suspend", "exit": 1}], f)
        with mock.patch.dict(os.environ, {"APKRUN_SU": "deny", "APKRUN_SU_ANSWERS": f.name}):
            self.assertEqual(A.su_base_rules(), ["DENY", "current_now\t0\t900000", "suspend\t1\t"])
        with open(f.name, "w") as g: json.dump({"current_now": "5", "x": {"stdout": "y", "exit": 2}}, g)
        with mock.patch.dict(os.environ, {"APKRUN_SU_ANSWERS": f.name}, clear=False):
            os.environ.pop("APKRUN_SU", None)
            self.assertEqual(A.su_base_rules(), ["current_now\t0\t5", "x\t2\ty"])
        with mock.patch.dict(os.environ, {"APKRUN_SU": "maybe"}), self.assertRaises(SystemExit):
            A.su_base_rules()


def node(text="", rid="", scroll=False, rect=(0, 0, 720, 100), checkable=False, checked=False, label=None):
    return {"pkg": "com.x", "text": text, "desc": "", "rid": rid, "clickable": True, "cls": "android.widget.TextView",
            "scroll": scroll, "rect": rect, "bounds": str(rect), "checkable": checkable, "checked": checked,
            "label": label if label is not None else text, "x": 1, "y": 1}


class EmulatorScrollTest(unittest.TestCase):
    def pages(self):
        frame = node(scroll=True, rect=(0, 100, 720, 1200))
        return [[frame, node("Title"), node("Start")], [frame, node("Start"), node("1000 mA", "com.x:id/limit_value")],
                [frame, node("Start"), node("1000 mA", "com.x:id/limit_value")]]

    def test_find_scrolls_below_the_fold(self):
        pages = self.pages(); pos = [0]; swipes = []
        def ui(): return pages[min(pos[0], len(pages) - 1)]
        def sh(cmd, timeout=60):
            if cmd.startswith("input swipe"): swipes.append(cmd); pos[0] += 1
            return 0, ""
        with mock.patch.object(E, "ui_nodes", ui), mock.patch.object(S, "_sh", sh), mock.patch.object(S.time, "sleep"):
            n, _ = S._find({"id": "limit_value", "timeout": 5})
        self.assertEqual(n["text"], "1000 mA"); self.assertEqual(len(swipes), 1)
        self.assertIn("input swipe 360 925 360 375", swipes[0])   # upward swipe inside the scrollable area

    def test_scroll_false_and_no_scroller(self):
        with mock.patch.object(E, "ui_nodes", lambda: [node("A")]), mock.patch.object(S, "_sh") as sh, \
             mock.patch.object(S.time, "sleep"), mock.patch.object(S, "_timeout", lambda st: 0):
            with self.assertRaises(S.StepFail): S._find({"text": "Z"})
            sh.assert_not_called()

    def test_scroll_search_stops_at_the_end_and_comes_back(self):
        frame = node(scroll=True, rect=(0, 0, 720, 1000))
        swipes = []
        with mock.patch.object(E, "ui_nodes", lambda: [frame, node("same")]), \
             mock.patch.object(S, "_sh", lambda c, timeout=60: (swipes.append(c), (0, ""))[1]), mock.patch.object(S.time, "sleep"):
            r, _ = S._scroll_search(lambda ns: None, [frame, node("same")])
        self.assertIsNone(r); self.assertEqual(len(swipes), 2)   # one down, one up: nothing moved


class EmulatorExploreHelpersTest(unittest.TestCase):
    def test_toggle_is_reported(self):
        a = [node("Start at boot", "com.x:id/sw_autostart", checkable=True, checked=False)]
        b = [node("Start at boot", "com.x:id/sw_autostart", checkable=True, checked=True)]
        self.assertEqual(E.toggles(a, b), ["toggled 'sw_autostart': checked false -> true"])
        self.assertEqual(E.toggles(a, a), [])

    def test_started_intents_from_logcat(self):
        log = ("I/ActivityTaskManager( 512): START u0 {act=android.intent.action.VIEW dat=https://example.org/... flg=0x10000000} from uid 10150\n"
               "I/ActivityTaskManager( 512): START u0 {flg=0x10000000 cmp=com.x/.Second} from uid 10150\n")
        with mock.patch.object(E, "adb", lambda *a, **k: (0, log)):
            got = E.intents_started("12-12 10:00:00.000", "com.x")
        self.assertEqual(got, ["act=android.intent.action.VIEW dat=https://example.org/... flg=0x10000000"])
        self.assertEqual(E.intents_started(None, "com.x"), [])

    def test_assert_activity_started_by_action(self):
        with mock.patch.object(E, "intents_started", lambda since, pkg=None: ["act=android.intent.action.VIEW dat=https://example.org/..."]), \
             mock.patch.object(E, "load_state", lambda: {}):
            r = S.step("com.x", {"op": "assert_activity_started", "action": "android.intent.action.VIEW", "data_contains": "example.org"},
                       {"wait": 1, "since_time": "x"})
        self.assertIn("example.org", r)

    def test_app_locale_android_14_and_11(self):
        calls = []
        def sh(cmd, timeout=60):
            calls.append(cmd)
            if cmd.startswith("getprop"): return 0, "34"
            if "get-app-locales" in cmd: return 0, "Locales for com.x for user 0 are [iw]"
            return 0, ""
        with mock.patch.object(S, "_sh", sh):
            ok, why = S.set_app_locale("com.x", "he")
        self.assertTrue(ok, why); self.assertIn("cmd locale set-app-locales com.x --locales he", calls)
        with mock.patch.object(S, "_sh", lambda cmd, timeout=60: (0, "30")):
            ok, why = S.set_app_locale("com.x", "he")
        self.assertFalse(ok); self.assertIn("no per-app language", why)


class LogScreensSkippedJobTest(unittest.TestCase):
    def test_skipped_job_is_not_fetched(self):
        jobs = json.dumps({"jobs": [{"id": 1, "name": "robolectric", "conclusion": "skipped"},
                                    {"id": 2, "name": "emulator", "conclusion": "success"}]}).encode()
        asked = []
        def gh(path, must=True):
            asked.append(path)
            return jobs if path.endswith("per_page=100") else b""
        with mock.patch.object(L, "gh", gh), tempfile.TemporaryDirectory() as d:
            L.fetch("o/r", "9", d)
        self.assertEqual([p for p in asked if "/logs" in p], ["repos/o/r/actions/jobs/2/logs"])


if __name__ == "__main__":
    unittest.main()
