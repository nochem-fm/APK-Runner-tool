"""The corpus workflow's helper scripts (.github/ci/corpus_*.py): picking apps for the emulator and reading its verdict."""
import json, os, sys, tempfile, unittest

CI = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "ci")
sys.path.insert(0, CI)
import corpus_emu as E, corpus_pick as P, corpus_summary as S


def rep(*steps):
    return {"results": [{"name": n, "status": s, "detail": d} for n, s, d in steps]}

OK_RUN = [("adb install", "PASS", "Success"), ("launch launcher activity", "PASS", "Events injected: 1"),
          ("process started", "PASS", "pid 1"), ("process alive after 10s", "PASS", ""),
          ("no crash / ANR in logcat", "PASS", ""), ("screenshot", "PASS", "s.png")]


class VerdictTest(unittest.TestCase):
    def test_ran(self):
        self.assertEqual(E.verdict(rep(*OK_RUN))[:2], (True, True))

    def test_app_crash_is_not_the_emulator(self):
        r = rep(*OK_RUN[:4], ("no crash / ANR in logcat", "FAIL", "FATAL EXCEPTION: main\njava.lang.IllegalStateException: x"))
        e, ok, text = E.verdict(r)
        self.assertEqual((e, ok), (True, False)); self.assertIn("IllegalStateException", text)

    def test_install_failure_is_the_emulator_unless_the_image_cannot_take_it(self):
        self.assertFalse(E.verdict(rep(("adb install", "FAIL", "adb: device offline")))[0])
        self.assertTrue(E.verdict(rep(("adb install", "FAIL", "Failure [INSTALL_FAILED_NO_MATCHING_ABIS: x]")))[0])

    def test_secure_screen_is_not_an_emulator_problem(self):
        r = rep(*OK_RUN[:5], ("screenshot", "WARN", "no screenshot: the app marks its screen secure (FLAG_SECURE), ..."))
        self.assertEqual(E.verdict(r)[:2], (True, True))
        self.assertFalse(E.verdict(rep(*OK_RUN[:5], ("screenshot", "WARN", "screencap failed")))[0])

    def test_no_launcher(self):
        r = rep(("adb install", "PASS", ""), ("launch launcher activity", "FAIL", "** No activities found to run, monkey aborted."))
        self.assertEqual(E.verdict(r)[:2], (True, True))

    def test_start_timeout_is_the_emulator(self):
        r = rep(("adb install", "PASS", ""), ("launch launcher activity", "PASS", ""), ("process start timeout", "WARN", ""),
                ("process started", "FAIL", ""))
        self.assertFalse(E.verdict(r)[0])


class SelectTest(unittest.TestCase):
    def test_order_and_controls(self):
        d = tempfile.mkdtemp()
        def put(pkg, results, meta=None, why=None):
            os.makedirs(os.path.join(d, pkg))
            if why: open(os.path.join(d, pkg, "download.txt"), "w").write(why); return
            json.dump({"package": pkg, "meta": meta or {}, "results": results}, open(os.path.join(d, pkg, "report.json"), "w"))
        put("a.flutter", [{"name": "x", "status": "PASS"}], {"device_first": {"device_first": True, "reason": "Flutter"}})
        put("b.broken", [{"name": "app_start", "status": "FAIL", "category": "app_start", "stack": "at b.broken.App.onCreate("}])
        put("c.sus", [{"name": "x", "status": "PASS"}, {"name": "y", "status": "WARN", "category": "harness"}])
        put("d.ok", [{"name": "x", "status": "PASS"}]); put("e.ok", [{"name": "x", "status": "PASS"}])
        put("f.dl", [], why="download failed: 404")
        apps = [{"package": p} for p in ("a.flutter", "b.broken", "c.sus", "d.ok", "e.ok", "f.dl")]
        got = [x["package"] for x in E.select(d, apps, n_max=4, n_controls=1)]
        self.assertEqual(got[:3], ["a.flutter", "b.broken", "c.sus"])
        self.assertIn(got[3], ("d.ok", "e.ok")); self.assertEqual(len(got), 4)


class PickTest(unittest.TestCase):
    def test_only_named_apps(self):
        v = {"1": {"file": {"name": "/a.apk", "sha256": "s", "size": 10}, "manifest": {"versionCode": 1}}}
        index = {"packages": {p: {"versions": v} for p in ("x.a", "x.b", "x.c")}}
        self.assertEqual([a["package"] for a in P.pick(index, 1, "s", only={"x.a", "x.c"})], ["x.a", "x.c"])
        self.assertEqual(len(P.pick(index, 2, "s")), 2)


class SummaryTest(unittest.TestCase):
    def test_short_stack_keeps_causes(self):
        st = "E: top\n" + "\n".join(f"\tat a.B{i}(B.java)" for i in range(30)) + "\nCaused by: java.lang.X: why\n\tat c.D(D.java)"
        s = S.short_stack(st)
        self.assertIn("Caused by: java.lang.X: why", s); self.assertLess(len(s.splitlines()), 20)


if __name__ == "__main__":
    unittest.main()
