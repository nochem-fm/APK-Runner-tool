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


if __name__ == "__main__":
    unittest.main()
