"""py/devkit.py (apkrun dev): the parts that need no download. The builds themselves run in CI (devkit job)."""
import argparse, io, json, os, re, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "py"))
import devkit as D
import devkit_templates as TPL


class KindTest(unittest.TestCase):
    def setUp(self): self.d = tempfile.mkdtemp()
    def tearDown(self): shutil.rmtree(self.d)

    def touch(self, *names):
        for n in names:
            p = os.path.join(self.d, n); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").close()

    def test_light_gradle_apktool(self):
        self.touch("AndroidManifest.xml"); self.assertEqual(D.kind_of(self.d), "light")
        self.touch("settings.gradle.kts"); self.assertEqual(D.kind_of(self.d), "gradle")
        self.touch("apktool.yml"); self.assertEqual(D.kind_of(self.d), "apktool")

    def test_unknown_folder_stops_with_a_message(self):
        with self.assertRaises(SystemExit): D.kind_of(self.d)


class NewProjectTest(unittest.TestCase):
    def setUp(self): self.d = tempfile.mkdtemp()
    def tearDown(self): shutil.rmtree(self.d)

    def make(self, **kw):
        a = argparse.Namespace(dir=os.path.join(self.d, "p"), package="com.example.t", name=None, lang="kotlin", gradle=False, ui=None)
        vars(a).update(kw)
        with redirect_stdout(io.StringIO()): D.new(a)
        return a.dir

    def test_light_kotlin(self):
        p = self.make()
        self.assertEqual(D.kind_of(p), "light")
        self.assertIn('package="com.example.t"', open(os.path.join(p, "AndroidManifest.xml")).read())
        self.assertTrue(os.path.exists(os.path.join(p, "src", "com", "example", "t", "MainActivity.kt")))
        self.assertTrue(os.path.exists(os.path.join(p, "res", "layout", "activity_main.xml")))
        self.assertIn("שלום", open(os.path.join(p, "res", "values-iw", "strings.xml"), encoding="utf-8").read())
        json.load(open(os.path.join(p, "scenarios.json")))

    def test_light_java(self):
        p = self.make(lang="java")
        self.assertTrue(os.path.exists(os.path.join(p, "src", "com", "example", "t", "MainActivity.java")))

    def test_views_material3(self):
        p = self.make(gradle=True)      # --gradle = --ui views
        self.assertEqual(D.kind_of(p), "gradle")
        app = open(os.path.join(p, "app", "build.gradle.kts")).read()
        self.assertIn('namespace = "com.example.t"', app)
        self.assertIn("com.google.android.material:material:" + TPL.VERSIONS["material"], app)
        self.assertNotIn("jvmToolchain", app)          # a toolchain pin fails where only another JDK is installed
        self.assertIn("Theme.Material3.DayNight", open(os.path.join(p, "app", "src", "main", "res", "values", "themes.xml")).read())
        self.assertIn(TPL.VERSIONS["agp"], open(os.path.join(p, "build.gradle.kts")).read())
        self.assertTrue(os.path.exists(os.path.join(p, "app", "src", "main", "java", "com", "example", "t", "MainActivity.kt")))
        self.assertIn("local.properties", open(os.path.join(p, ".gitignore")).read())

    def test_views_java_has_no_kotlin_plugin(self):
        p = self.make(ui="views", lang="java")
        self.assertNotIn("kotlin", open(os.path.join(p, "app", "build.gradle.kts")).read())
        self.assertTrue(os.path.exists(os.path.join(p, "app", "src", "main", "java", "com", "example", "t", "MainActivity.java")))

    def test_compose_material3(self):
        p = self.make(ui="compose")
        app = open(os.path.join(p, "app", "build.gradle.kts")).read()
        self.assertIn("compose-bom:" + TPL.VERSIONS["compose-bom"], app)
        self.assertIn("androidx.compose.material3:material3", app)
        self.assertIn("compose = true", app)
        self.assertIn("org.jetbrains.kotlin.plugin.compose", open(os.path.join(p, "build.gradle.kts")).read())

    def test_compose_in_java_and_bad_input_are_refused(self):
        with self.assertRaises(SystemExit): self.make(ui="compose", lang="java")
        with self.assertRaises(SystemExit): self.make(package="NoDots")
        p = self.make()
        with self.assertRaises(SystemExit): self.make()   # same folder, now not empty
        self.assertTrue(os.path.isdir(p))


class SdkLicenceTest(unittest.TestCase):
    def test_sdk_is_never_installed_without_the_users_acceptance(self):
        old_dev, old_sdk = D.DEV, D.SDK
        D.DEV = tempfile.mkdtemp(); D.SDK = os.path.join(D.DEV, "sdk")
        orig = D.sdk_license_text; D.sdk_license_text = lambda: "TERMS"
        try:
            with self.assertRaises(SystemExit): D.install_sdk(False)
            self.assertFalse(os.path.exists(D.SDK))
            self.assertEqual(open(os.path.join(D.DEV, "android-sdk-license.txt")).read(), "TERMS")
        finally:
            shutil.rmtree(D.DEV); D.DEV, D.SDK = old_dev, old_sdk; D.sdk_license_text = orig

    def test_sdk_is_not_mirrored(self):
        self.assertNotIn("cmdline-tools", D.MIRRORED)


class PinsTest(unittest.TestCase):
    def test_downloads_are_pinned_or_checked(self):
        for k, (url, sha, _) in D.DOWNLOADS.items():
            self.assertTrue(url.startswith("https://"), k)
            if k in ("r8", "kotlinc"): self.assertRegex(sha, r"^[0-9a-f]{64}$")

    def test_colab_mirror_matches_devkit(self):
        src = open(os.path.join(D.ROOT, "tools", "colab_mirror.py")).read()
        for k in ("R8_VER", "KOTLIN_VER", "GRADLE_VER"):
            self.assertIn(f'"{getattr(D, k)}"', src, k)
        for k in ("r8", "kotlinc"):
            self.assertIn(D.DOWNLOADS[k][1], src)

    def test_colab_mirror_never_prints_the_token(self):
        src = open(os.path.join(D.ROOT, "tools", "colab_mirror.py")).read()
        self.assertFalse(re.search(r"print\([^)]*\btok\b", src))
        self.assertIn("getpass.getpass", src); self.assertIn("userdata.get", src)


class SummaryTest(unittest.TestCase):
    def test_fail_lines_show_step_message_app_frames_and_log(self):
        d = tempfile.mkdtemp()
        try:
            json.dump({"package": "com.x", "results": [
                {"name": "ok", "status": "PASS"},
                {"name": "sum", "status": "FAIL", "category": "assertion", "failed_step": '6: {"op":"assert_text"}',
                 "stack": "java.lang.AssertionError: text is '1', expected equals '2'\n\tat apkrun.Harness.x(Harness.java:1)\n\tat com.x.Main.f(Main.kt:9)",
                 "logs": ["I/X: one", "I/X: two", "I/X: three"]}]}, open(os.path.join(d, "report.json"), "w"))
            buf = io.StringIO()
            with redirect_stdout(buf): n = D.summarize(d)
            out = buf.getvalue()
            self.assertEqual(n, 1)
            self.assertIn("FAIL: sum [assertion]", out)
            self.assertIn("expected equals '2'", out)
            self.assertIn("com.x.Main.f(Main.kt:9)", out)
            self.assertNotIn("Harness.x", out)
            self.assertIn("I/X: three", out); self.assertNotIn("I/X: one", out)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
