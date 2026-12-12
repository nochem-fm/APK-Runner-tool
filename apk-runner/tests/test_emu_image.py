"""Emulator system image choice: default (AOSP, release android-v2) or google_apis (release android-v1), 1.1.22."""
import importlib, os, tempfile, unittest
from unittest import mock
import helpers  # noqa: F401
import android_emu


def load(sdk, image=""):
    with mock.patch.dict(os.environ, {"APKRUN_ANDROID_SDK": sdk, "APKRUN_EMU_IMAGE": image, "APKRUN_EMU_API": "30",
                                      "APKRUN_ANDROID_RELEASE": ""}):
        return importlib.reload(android_emu)


class EmuImageTest(unittest.TestCase):
    def setUp(self):
        self.sdk = tempfile.mkdtemp()
        self.addCleanup(lambda: importlib.reload(android_emu))

    def img_dir(self, tag):
        os.makedirs(os.path.join(self.sdk, f"system-images/android-30/{tag}/x86_64"))

    def test_new_sdk_gets_the_default_image_from_android_v2(self):
        E = load(self.sdk)
        self.assertEqual(E.TAG, "default")
        self.assertTrue(E.RELEASE.endswith("/android-v2"))
        self.assertEqual(E.IMG, "system-images/android-30/default/x86_64")

    def test_sdk_set_up_from_android_v1_keeps_google_apis(self):
        self.img_dir("google_apis")
        E = load(self.sdk)
        self.assertEqual(E.TAG, "google_apis")
        self.assertTrue(E.RELEASE.endswith("/android-v1"))

    def test_asked_image_wins(self):
        self.img_dir("default")
        E = load(self.sdk, "google_apis")
        self.assertEqual(E.TAG, "google_apis")
        self.assertIn("google_apis", E.image_label())

    def test_unknown_image_is_refused(self):
        with self.assertRaises(SystemExit):
            load(self.sdk, "playstore")

    def test_only_the_default_image_lists_play_services_as_not_tested(self):
        E = load(self.sdk)
        self.assertTrue(any("Play services" in n for n in E.not_tested()))
        E = load(self.sdk, "google_apis")
        self.assertFalse(any("Play services" in n for n in E.not_tested()))

    def _setup(self, E, manifests, sdkmanager=None):
        host = {"cpus": 4, "ram_gb": 16, "free_disk_gb": 40, "kvm": False}
        with mock.patch.object(E, "host_report", return_value=host), \
             mock.patch.object(E, "fetch_manifest", side_effect=manifests), \
             mock.patch.object(E, "sdkmanager", return_value=sdkmanager), \
             mock.patch.object(E, "setup_sdkmanager", side_effect=RuntimeError("sdkmanager used")):
            E.setup()

    def test_without_android_v2_a_sandbox_falls_back_to_android_v1(self):
        E = load(self.sdk)
        with self.assertRaises(SystemExit) as c:
            self._setup(E, [None, None])
        self.assertEqual(E.TAG, "google_apis")
        self.assertIn("android-v1", str(c.exception))

    def test_without_android_v2_github_uses_sdkmanager(self):
        E = load(self.sdk)
        with self.assertRaises(RuntimeError) as c:
            self._setup(E, [None], sdkmanager="/sdk/cmdline-tools/latest/bin/sdkmanager")
        self.assertEqual(str(c.exception), "sdkmanager used")
        self.assertEqual(E.TAG, "default")

    def test_default_asked_by_name_does_not_fall_back(self):
        E = load(self.sdk, "default")
        with self.assertRaises(SystemExit) as c:
            self._setup(E, [None])
        self.assertEqual(E.TAG, "default")
        self.assertIn("android-v2", str(c.exception))

    def test_avd_config_names_the_image(self):
        E = load(self.sdk)
        os.makedirs(os.path.join(self.sdk, ".android", "avd"))
        with mock.patch.object(E, "AVD_DIR", os.path.join(self.sdk, "avd")), mock.patch.object(E, "reset_userdata"), \
             mock.patch("os.path.expanduser", side_effect=lambda p: p.replace("~", self.sdk)):
            E.make_avd()
            cfg = open(os.path.join(self.sdk, "avd", "config.ini")).read()
        self.assertIn("image.sysdir.1=system-images/android-30/default/x86_64/", cfg)
        self.assertIn("tag.id=default", cfg)


if __name__ == "__main__":
    unittest.main()


class MakeReleaseTest(unittest.TestCase):
    def test_packs_a_sdk_into_parts_a_manifest_and_notices(self):
        import subprocess, sys, json, hashlib
        from helpers import ROOT
        sdk, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.rmdir(out)
        for rel, extra in (("emulator", {"NOTICE.txt": "Apache License"}), ("platform-tools", {"NOTICE.txt": "GPL"}),
                           ("system-images/android-30/default/x86_64", {"package.xml":
                            '<x><license id="android-sdk-license" type="text">Terms &amp; conditions</license></x>'})):
            os.makedirs(os.path.join(sdk, rel))
            open(os.path.join(sdk, rel, "source.properties"), "w").write("Pkg.Revision=7\n")
            for n, t in extra.items(): open(os.path.join(sdk, rel, n), "w").write(t)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_android_release.py"), "--sdk", sdk, "--out", out],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        man = json.load(open(os.path.join(out, "android-manifest.json")))
        self.assertEqual(man["image_type"], "default")
        self.assertEqual([f["name"] for f in man["files"]], ["emulator.tar.gz.part00", "platform-tools.tar.gz.part00",
                                                            "system-image-api30-default-x86_64.tar.gz.part00"])
        for f in man["files"]:
            self.assertEqual(hashlib.sha256(open(os.path.join(out, f["name"]), "rb").read()).hexdigest(), f["sha256"])
        self.assertIn("NOTICE-emulator.txt", man["notices"])
        self.assertEqual(open(os.path.join(out, "LICENSE-system-image-api30-default-x86_64-android-sdk-license.txt")).read(),
                         "Terms & conditions\n")
        restored = tempfile.mkdtemp()
        subprocess.run(f"cat {out}/system-image-api30-default-x86_64.tar.gz.part* | tar -xz -C {restored}", shell=True, check=True)
        self.assertTrue(os.path.isdir(os.path.join(restored, "system-images/android-30/default/x86_64")))


class ArmTranslationTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: importlib.reload(android_emu))

    def test_only_google_apis_translates_arm(self):
        sdk = tempfile.mkdtemp()
        self.assertFalse(load(sdk).has_arm_translation())
        E = load(sdk, "google_apis")
        self.assertTrue(E.has_arm_translation())
        E = load(sdk)
        self.assertTrue(any("ARM" in n and "google_apis" in n for n in E.not_tested()))


class NativeAbiTest(unittest.TestCase):
    def test_arm_only_apps_need_arm_translation(self):
        import bundle
        from helpers import ROOT
        s = os.path.join(ROOT, "samples")
        self.assertEqual(bundle.native_abis(os.path.join(s, "arm64only.apk")), {"arm64_v8a"})
        self.assertTrue(bundle.needs_arm_translation(os.path.join(s, "arm64only.apk")))
        self.assertFalse(bundle.needs_arm_translation(os.path.join(s, "good.apk")))   # no native code at all

    def test_bundle_with_an_x86_split_does_not(self):
        import bundle, zipfile
        d = tempfile.mkdtemp(); p = os.path.join(d, "app.xapk")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("base.apk", b"not read")
            z.writestr("config.arm64_v8a.apk", b"x"); z.writestr("config.x86_64.apk", b"x"); z.writestr("config.he.apk", b"x")
        self.assertEqual(bundle.native_abis(p), {"arm64_v8a", "x86_64"})
        self.assertFalse(bundle.needs_arm_translation(p))
