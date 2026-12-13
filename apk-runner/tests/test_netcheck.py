"""1.1.28, from a free Claude chat report: `apkrun env` says which download hosts answer and whether Gradle can work,
what disk and memory each way needs; `dev setup` does not try a dead host twice; `android boot` sets up first."""
import importlib, io, os, sys, tempfile, unittest, urllib.error
from contextlib import redirect_stdout
from unittest import mock
import helpers  # noqa: F401
import android_emu
import devkit as D
import netcheck as N

BLOCKED = {"github.com": True, "dl.google.com": False, "maven.google.com": False, "repo1.maven.org": False,
           "plugins.gradle.org": False, "services.gradle.org": False}


class NetcheckTest(unittest.TestCase):
    def setUp(self): N._dead.clear()

    def test_free_chat_sandbox_says_gradle_is_unavailable(self):
        net, gradle = N.summary(BLOCKED)
        self.assertIn("reaches github.com", net)
        self.assertIn("BLOCKED: dl.google.com", net)
        self.assertIn("GRADLE: unavailable", gradle)
        self.assertIn("light", gradle)
        self.assertIs(N.gradle_ok(BLOCKED), False)

    def test_open_network_says_gradle_is_possible(self):
        net, gradle = N.summary({h: True for h in N.HOSTS})
        self.assertNotIn("BLOCKED", net)
        self.assertIn("GRADLE: possible", gradle)

    def test_github_blocked_is_said_loudly(self):
        net, _ = N.summary(dict(BLOCKED, **{"github.com": False}))
        self.assertIn("apkrun setup", net)

    def test_switch_off(self):
        with mock.patch.dict(os.environ, {"APKRUN_NO_NET_CHECK": "1"}):
            self.assertEqual(N.check(), {})
        self.assertIsNone(N.gradle_ok({}))

    def test_an_http_error_is_an_answer_a_dns_error_is_not(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.HTTPError("u", 404, "nf", {}, None)):
            self.assertTrue(N.reach("https://x.example/"))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Could not resolve host")):
            self.assertFalse(N.reach("https://x.example/"))


class EnvLinesTest(unittest.TestCase):
    def test_weak_sandbox_lines(self):
        h = {"cpus": 1, "ram_gb": 3.9, "free_disk_gb": 5.0, "kvm": False}
        txt = android_emu.resources_lines(h)
        self.assertIn("android setup ~4 GB", txt)
        self.assertIn("NOT enough free disk", txt)
        self.assertIn("MEMORY", txt)
        self.assertIn("run out of memory", txt)

    def test_strong_sandbox_has_no_memory_warning(self):
        txt = android_emu.resources_lines({"cpus": 4, "ram_gb": 16, "free_disk_gb": 40, "kvm": True})
        self.assertNotIn("MEMORY", txt); self.assertNotIn("NOT enough", txt)

    def test_env_prints_network_and_gradle(self):
        h = {"cpus": 1, "ram_gb": 3.9, "free_disk_gb": 10, "kvm": False}
        a = mock.Mock(json=False, no_github=True, no_net=False, repo=None)
        out = io.StringIO()
        with mock.patch.object(android_emu, "host_report", return_value=h), mock.patch.object(N, "check", return_value=BLOCKED), \
             redirect_stdout(out):
            android_emu.env(a)
        s = out.getvalue()
        self.assertIn("CHOSEN TOOL: robolectric", s)
        self.assertIn("GRADLE: unavailable", s)
        self.assertIn("DISK:", s)
        self.assertNotIn("קורסת בלולאה", s)   # the boot was measured to work: no "restart loop" claim to the user


class DevkitFetchTest(unittest.TestCase):
    def setUp(self):
        N._dead.clear(); self.d = tempfile.mkdtemp()

    def test_a_dead_host_is_not_tried_again(self):
        tried = []
        def urlopen(u, timeout=0):
            tried.append(u.split("/")[2]); raise urllib.error.URLError("Could not resolve host")
        N.mark_dead("https://dl.google.com/x")
        with mock.patch("urllib.request.urlopen", side_effect=urlopen), self.assertRaises(SystemExit):
            D.fetch("r8", os.path.join(self.d, "r8.jar"))
        self.assertEqual(tried, ["github.com"])   # straight to the mirror

    def test_mirror_first(self):
        tried = []
        def urlopen(u, timeout=0):
            tried.append(u.split("/")[2]); raise urllib.error.HTTPError(u, 404, "nf", {}, None)
        with mock.patch.dict(os.environ, {"APKRUN_DEV_MIRROR_FIRST": "1"}), \
             mock.patch("urllib.request.urlopen", side_effect=urlopen), self.assertRaises(SystemExit):
            D.fetch("r8", os.path.join(self.d, "r8.jar"))
        self.assertEqual(tried, ["github.com", "dl.google.com"])
        self.assertFalse(N.is_dead("https://dl.google.com/"))   # a 404 is an answer: the host is alive


class BootSetsUpTest(unittest.TestCase):
    def test_boot_runs_setup_when_nothing_is_installed(self):
        sdk = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"APKRUN_ANDROID_SDK": sdk, "APKRUN_EMU_IMAGE": "", "APKRUN_EMU_API": "30"}):
            E = importlib.reload(android_emu)
        self.addCleanup(lambda: importlib.reload(android_emu))
        with mock.patch.object(E, "setup", return_value=2) as s:
            self.assertEqual(E.boot(mock.Mock(wait=1)), 2)
        s.assert_called_once()


if __name__ == "__main__":
    unittest.main()
