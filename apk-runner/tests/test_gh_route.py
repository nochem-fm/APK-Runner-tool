import os, unittest
from unittest import mock
import helpers  # noqa: F401
import gh_route as G


def fake_api(answers):
    """call(path) -> answers[path] (ok) or a failure"""
    def call(path, method="GET", body=None, timeout=20):
        for k, v in answers.items():
            if path.startswith(k):
                return True, v
        return False, "HTTP 404"
    return call


class GhRouteTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "", "APKRUN_NO_GITHUB": "", "APKRUN_GH_REPO": ""})
        p.start(); self.addCleanup(p.stop)

    def test_parse_remote(self):
        for url in ("https://github.com/me/app", "https://github.com/me/app.git", "git@github.com:me/app.git",
                    "https://x-access-token:abc@github.com/me/app.git", "http://local_proxy@127.0.0.1:1234/git/me/app"):
            self.assertEqual(G.parse_remote(url), "me/app", url)
        self.assertIsNone(G.parse_remote("https://gitlab.com/me/app"))
        self.assertIsNone(G.parse_remote(""))

    def test_available_with_push(self):
        g = G.check(call=fake_api({"user": {"login": "me"}, "repos/me/app": {"full_name": "me/app", "private": True,
                    "default_branch": "dev", "permissions": {"push": True}}}), locals_=[("me/app", "u", "/d")])
        self.assertTrue(g["available"])
        self.assertEqual((g["repo"], g["default_branch"], g["remote"], g["login"]), ("me/app", "dev", "u", "me"))
        self.assertIn("me/app", G.offer_he(g))
        self.assertIn("דקות", G.offer_he(g))   # private: Actions minutes

    def test_read_only_repo_is_not_offered(self):
        g = G.check(call=fake_api({"repos/other/lib": {"full_name": "other/lib", "permissions": {"push": False}}}),
                    locals_=[("other/lib", None, None)])
        self.assertFalse(g["available"])
        self.assertEqual(G.offer_he(g), "")
        self.assertTrue(g["reason_he"])

    def test_tool_repo_is_skipped_unless_named(self):
        tool = {"full_name": "nochem-fm/APK-Runner-tool", "permissions": {"push": True}, "default_branch": "main"}
        g = G.check(call=fake_api({"repos/nochem-fm/APK-Runner-tool": tool}), locals_=[("nochem-fm/APK-Runner-tool", None, None)])
        self.assertFalse(g["available"])
        self.assertIn("tool's own repository", g["reason"])
        g = G.check("nochem-fm/APK-Runner-tool", call=fake_api({"repos/nochem-fm/APK-Runner-tool": tool}))
        self.assertTrue(g["available"])

    def test_inside_github_actions_nothing_is_offered(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertFalse(G.check(call=fake_api({}))["available"])

    def test_workflow_runs_only_on_its_branch(self):
        y = G.workflow_yaml("apkrun-test/1", ".apkrun/app.apk", backend="both", emulator_api=34, animations=True)
        self.assertIn('branches: ["apkrun-test/1"]', y)
        self.assertIn("uses: nochem-fm/APK-Runner-tool/.github/workflows/apk-test.yml@main", y)
        self.assertIn("emulator-api: 34", y)
        self.assertIn("animations: true", y)
        self.assertIn('apk: ".apkrun/app.apk"', y)
        self.assertNotIn("emulator-image", y)   # older tool-refs have no such input: only written when asked
        y = G.workflow_yaml("apkrun-test/1", ".apkrun/app.apk", emulator_image="google_apis")
        self.assertIn('emulator-image: "google_apis"', y)

    def test_report_lines_from_a_job_log(self):
        log = G.clean_log("\n".join("2026-12-12T20:00:00.1234567Z " + l for l in [
            "##[group]Run apkrun", "setup ok", "[PASS] launch MainActivity", "[FAIL] tap #2",
            "       java.lang.NullPointerException", "SUMMARY: 1 passed, 1 failed, 0 warn", "Post job cleanup."]))
        self.assertEqual(G.report_lines(log), ["[PASS] launch MainActivity", "[FAIL] tap #2",
                                               "       java.lang.NullPointerException", "SUMMARY: 1 passed, 1 failed, 0 warn"])


    def test_report_printed_twice_is_kept_once(self):
        log = "\n".join(["NOT YET booted (0.5 min)", "BOOTED after 0.9 min since start", "[PASS] adb install",
                          "APK: app.apk   mode=android-emulator", "[PASS] adb install", "SUMMARY: 1 passed"])
        self.assertEqual(G.report_lines(log), ["NOT YET booted (0.5 min)", "BOOTED after 0.9 min since start",
                                               "APK: app.apk   mode=android-emulator", "[PASS] adb install", "SUMMARY: 1 passed"])


if __name__ == "__main__":
    unittest.main()
