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


class PackedTest(unittest.TestCase):
    def test_packed_failures_become_skip(self):
        sc = [{"name": "app_start", "_packer": "360 Jiagu", "steps": [{"op": "launch"}]},
              {"name": "activity x", "_packer": "360 Jiagu", "steps": [{"op": "launch", "activity": "a.X"}]}]
        res = [{"name": "app_start", "status": "FAIL", "category": "app_start", "stack": "ClassNotFoundException: a.App"},
               {"name": "activity x", "status": "PASS"}]
        A.out_of_context(sc, res)
        self.assertEqual(res[0]["status"], "SKIP"); self.assertEqual(res[0]["category"], "packed")
        self.assertIn("does not unpack", res[0]["stack"]); self.assertIn("ClassNotFoundException", res[0]["stack"])
        self.assertEqual(res[1]["status"], "PASS")

    def test_unpacked_failure_stays(self):
        res = [{"name": "app_start", "status": "FAIL", "category": "app_start", "stack": "x"}]
        A.out_of_context([{"name": "app_start", "_packer": "", "steps": []}], res)
        self.assertEqual(res[0]["status"], "FAIL")


class RetryTest(unittest.TestCase):
    def run_with(self, second, n_fail=2, env=None, no_retry=False):
        calls = []
        def fake_execute(wd, meta, sc, *a, **k):
            calls.append((sc, k.get("run_name"))); return [dict(status=second.pop(0))], 0, ""
        old = A.execute; A.execute = fake_execute
        oldenv = dict(os.environ); os.environ.update(env or {})
        try:
            sc = [{"name": f"s{i}"} for i in range(n_fail + 1)]
            res = [{"name": f"s{i}", "status": "FAIL", "category": "exception", "stack": "boom"} for i in range(n_fail)]
            res.append({"name": "ok", "status": "PASS"})
            class Args: pass
            ar = Args(); ar.no_retry = no_retry
            A.retry_failures("wd", {}, sc, res, 34, None, "2g", ar)
            return res, calls
        finally:
            A.execute = old; os.environ.clear(); os.environ.update(oldenv)

    def test_pass_on_retry_is_flaky_not_pass(self):
        res, calls = self.run_with(["PASS", "FAIL"])
        self.assertEqual([len(c[0]) for c in calls], [1, 1])            # each alone, in its own JVM
        self.assertTrue(all(c[1] == "run-retry" for c in calls))         # never the main run's folder (screens stay)
        self.assertEqual((res[0]["status"], res[0]["category"]), ("WARN", "flaky"))
        self.assertIn("First failure:\nboom", res[0]["stack"])
        self.assertEqual(res[1]["status"], "FAIL"); self.assertIn("reproducible", res[1]["notes"][0])
        self.assertEqual(res[2]["status"], "PASS")

    def test_limits_and_off(self):
        res, calls = self.run_with(["FAIL"], n_fail=3, env={"APKRUN_RETRY_MAX": "1"})
        self.assertEqual(len(calls), 1); self.assertIn("not retried", res[2]["notes"][0])
        res, calls = self.run_with([], no_retry=True)
        self.assertEqual(calls, []); self.assertEqual(res[0]["status"], "FAIL")

    def test_deterministic_categories_are_not_retried(self):
        calls = []
        old = A.execute; A.execute = lambda *a, **k: calls.append(1)
        try:
            res = [{"name": "x", "status": "FAIL", "category": c} for c in ("not_run", "hang", "packed", "native")]
            class Args: no_retry = False
            A.retry_failures("wd", {}, [{}] * 4, res, 34, None, "2g", Args())
        finally:
            A.execute = old
        self.assertEqual(calls, [])


class CoverageTest(unittest.TestCase):
    def test_levels(self):
        launch = [{"name": "a", "steps": [{"op": "launch"}, {"op": "rotate"}, {"op": "deliver_receiver"}]}]
        c = A.coverage(launch, [{"status": "PASS"}])
        self.assertEqual((c["level"], c["functional_status"]), ("launch", "not_tested")); self.assertIn("LAUNCH ONLY", c["text"])
        ex = [{"name": "e", "steps": [{"op": "explore"}]}]
        c = A.coverage(ex, [{"status": "PASS", "extra": {"explore_Main": ["#0 OK -> opened B", "BACK", "#1 Go -> no visible effect"]}}])
        self.assertEqual((c["level"], c["explore_taps"]), ("explored", 2))
        fn = [{"name": "f", "steps": [{"op": "set_text", "id": "x"}, {"op": "click", "id": "go"}, {"op": "assert_text", "id": "t"}]},
              {"name": "g", "steps": [{"op": "call", "expect": "1"}]}]
        c = A.coverage(fn, [{"status": "PASS"}, {"status": "FAIL"}])
        self.assertEqual((c["level"], c["checks_passed"], c["scenarios_with_failed_checks"]), ("functional", 1, 1))
        self.assertEqual(c["functional_status"], "tested")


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
