import hashlib, os, tempfile, unittest
from helpers import load_apkrun

A = load_apkrun()


class ParseManifestTest(unittest.TestCase):
    def test_components_launcher_and_exported(self):
        xml = """<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.x">
          <uses-permission android:name="android.permission.INTERNET"/>
          <application android:name=".App">
            <activity android:name=".Main"><intent-filter><action android:name="android.intent.action.MAIN"/>
              <category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>
            <activity android:name="Second" android:exported="false"/>
            <service android:name="com.other.Svc"/>
            <service android:name=".Off" android:enabled="false"/>
            <provider android:name=".P" android:authorities="a;b"/>
          </application></manifest>"""
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as f: f.write(xml)
        try: m = A.parse_manifest(f.name)
        finally: os.remove(f.name)
        self.assertEqual(m["package"], "com.x")
        self.assertEqual(m["application"], "com.x.App")
        self.assertEqual(m["launcher"], "com.x.Main")
        self.assertEqual([a["name"] for a in m["activities"]], ["com.x.Main", "com.x.Second"])
        self.assertTrue(m["activities"][0]["exported"]); self.assertFalse(m["activities"][1]["exported"])
        self.assertEqual(m["services"][0]["name"], "com.other.Svc")
        self.assertTrue(m["services"][0]["enabled"]); self.assertFalse(m["services"][1]["enabled"])
        self.assertEqual(m["providers"][0]["authorities"], ["a", "b"])
        self.assertEqual(m["permissions"], ["android.permission.INTERNET"])


class DownloadTest(unittest.TestCase):
    """download() checks sha256; a file:// release stands in for the GitHub release."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); d = self.tmp.name
        self.data = b"dependency bytes"
        open(os.path.join(d, "dep.jar"), "wb").write(self.data)
        self.old = A.RELEASE, dict(A.SHA256)
        A.RELEASE = "file://" + d

    def tearDown(self):
        A.RELEASE, sha = self.old; A.SHA256.clear(); A.SHA256.update(sha); self.tmp.cleanup()

    def test_good_digest_is_kept(self):
        A.SHA256["dep.jar"] = hashlib.sha256(self.data).hexdigest()
        dest = os.path.join(self.tmp.name, "out.jar")
        A.download("dep.jar", dest)
        self.assertEqual(open(dest, "rb").read(), self.data)

    def test_wrong_digest_stops_and_leaves_nothing(self):
        A.SHA256["dep.jar"] = "0" * 64
        dest = os.path.join(self.tmp.name, "out.jar")
        with self.assertRaises(SystemExit) as e:
            A.download("dep.jar", dest)
        self.assertIn("does not match its sha256", str(e.exception))
        self.assertFalse(os.path.exists(dest) or os.path.exists(dest + ".part"))

    def test_every_release_file_has_a_digest(self):
        for f in list(A.ANDROID_ALL.values()) + [z + ".zip" for z in ("libs", "tools", "tools-libs", "android-platforms")]:
            self.assertRegex(A.SHA256.get(f, ""), r"^[0-9a-f]{64}$", f)


class VersionTest(unittest.TestCase):
    def test_version_and_changelog(self):
        self.assertRegex(A.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertIn(f"## {A.VERSION} ", open(os.path.join(A.ROOT, "CHANGELOG.md")).read())


class WorkdirTest(unittest.TestCase):
    def test_non_ascii_name_gives_ascii_folder(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("אפליקציה טובה.apk", "app (1).apk", "קריין.apk"):
                p = os.path.join(d, name)
                open(p, "wb").write(name.encode())
                w = os.path.basename(A.workdir(p))
                self.assertTrue(w.isascii(), w)
                self.assertRegex(w, r"^[A-Za-z0-9._-]+$")
            self.assertTrue(os.path.basename(A.workdir(os.path.join(d, "app (1).apk"))).startswith("app_1-"))


class RunTimeoutTest(unittest.TestCase):
    def test_scales_with_scenarios(self):
        plain = [{"name": f"a{i}", "steps": [{"op": "launch"}]} for i in range(400)]
        ex = [{"name": f"e{i}", "steps": [{"op": "explore"}]} for i in range(300)]
        self.assertEqual(A.run_timeout(plain[:10], None), 900)
        self.assertGreater(A.run_timeout(plain + ex, None), 2 * 400 + 4 * 300)
        self.assertEqual(A.run_timeout(plain + ex, 60), 60)


if __name__ == "__main__":
    unittest.main()


class JobsTest(unittest.TestCase):
    def setUp(self): self.old = os.environ.pop("APKRUN_JOBS", None)
    def tearDown(self):
        os.environ.pop("APKRUN_JOBS", None)
        if self.old is not None: os.environ["APKRUN_JOBS"] = self.old

    def test_few_scenarios_one_jvm(self):
        self.assertEqual(A.jvm_jobs(5, "2g"), 1)

    def test_never_more_than_cpus_or_8(self):
        n = A.jvm_jobs(10 ** 6, "1m")
        self.assertGreaterEqual(n, 1)
        self.assertLessEqual(n, min(8, os.cpu_count() or 1))

    def test_env_overrides(self):
        os.environ["APKRUN_JOBS"] = "3"
        self.assertEqual(A.jvm_jobs(1, "2g"), 3)

    def test_parallel_shortens_the_limit(self):
        many = [{"name": f"s{i}", "steps": []} for i in range(2000)]
        self.assertLess(A.run_timeout(many, None, 4), A.run_timeout(many, None, 1))


class ResultClassTest(unittest.TestCase):
    def test_vendor_api_only_for_a_framework_owner(self):
        self.assertEqual(A.vendor_api("java.lang.NoSuchMethodError: 'void android.app.ActivityManager.sprdX(int)'"), "android.app.ActivityManager")
        self.assertEqual(A.vendor_api("java.lang.NoSuchMethodError: android.os.Foo: method 'void bar()' not found"), "android.os.Foo")
        # a missing app constructor that takes a Context is not a phone maker's API
        self.assertIsNone(A.vendor_api("java.lang.NoSuchMethodError: 'void w.g.<init>(android.content.Context)'"))
        self.assertIsNone(A.vendor_api("java.lang.NoSuchMethodError: 'void android.support.v4.app.X.y()'"))

    def test_newer_framework_class(self):
        st = ("java.lang.ExceptionInInitializerError\n\tat android.app.ContextImpl.x(ContextImpl.java:10)\n"
              "\tat android.app.appfunctions.AppFunctionService.<clinit>(Unknown Source)")
        self.assertEqual(A.newer_framework_class(st), "android.app.appfunctions.AppFunctionService")
        self.assertIsNone(A.newer_framework_class("x\n\tat android.app.Service.onCreate(Service.java:1)\n\tat com.a.B.c(Unknown Source)"))
