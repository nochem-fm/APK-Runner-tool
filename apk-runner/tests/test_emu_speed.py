"""Emulator speed-ups without KVM (2026-12-13): screenshots encoded on the host, the long-lived process for uiautomator dump and input,
and the warm /data template. No emulator needed: adb and the release are stand-ins."""
import importlib, io, json, os, shutil, struct, tarfile, tempfile, unittest, zlib
from unittest import mock
import helpers  # noqa: F401
import android_emu


def load(sdk, image="default"):
    with mock.patch.dict(os.environ, {"APKRUN_ANDROID_SDK": sdk, "APKRUN_EMU_IMAGE": image, "APKRUN_EMU_API": "30",
                                      "APKRUN_ANDROID_RELEASE": "", "APKRUN_ANDROID_DATA_RELEASE": "", "APKRUN_NO_DATA_TEMPLATE": ""}):
        return importlib.reload(android_emu)


def raw_capture(w, h, header=16, fmt=1):
    px = bytes((x * 7 % 256, y % 256, (x + y) % 256, 255) [i] for y in range(h) for x in range(w) for i in range(4))
    return struct.pack("<III", w, h, fmt) + (b"\0\0\0\0" if header == 16 else b"") + px, px


def png_pixels(png):
    """RGBA rows of an 8-bit RGBA, non-interlaced PNG with filter 0 on every row (what png_from_raw writes)"""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    i, idat, w = 8, b"", None
    while i < len(png):
        n, = struct.unpack(">I", png[i:i + 4]); t = png[i + 4:i + 8]; d = png[i + 8:i + 8 + n]
        if zlib.crc32(t + d) & 0xffffffff != struct.unpack(">I", png[i + 8 + n:i + 12 + n])[0]: raise AssertionError("bad crc")
        if t == b"IHDR": w, h, depth, ctype = struct.unpack(">IIBB", d[:10]); assert (depth, ctype) == (8, 6)
        if t == b"IDAT": idat += d
        i += 12 + n
    raw = zlib.decompress(idat); row = w * 4 + 1
    assert all(raw[r * row] == 0 for r in range(h))
    return b"".join(raw[r * row + 1:(r + 1) * row] for r in range(h)), (w, h)


class ScreencapTest(unittest.TestCase):
    def test_raw_capture_becomes_the_same_pixels_as_png(self):
        for header in (16, 12):   # Android 11 writes a dataspace word after the format; older versions do not
            raw, px = raw_capture(5, 3, header)
            got, size = png_pixels(android_emu.png_from_raw(raw))
            self.assertEqual(size, (5, 3)); self.assertEqual(got, px)

    def test_unknown_pixel_format_or_short_data_is_refused(self):
        raw, _ = raw_capture(4, 4, fmt=4)
        self.assertIsNone(android_emu.png_from_raw(raw))
        raw, _ = raw_capture(4, 4)
        self.assertIsNone(android_emu.png_from_raw(raw[:-5]))
        self.assertIsNone(android_emu.png_from_raw(b""))

    def test_screencap_falls_back_to_the_device_png(self):
        calls = []
        def run(cmd, **kw):
            calls.append(cmd)
            out = b"garbage" if cmd[-1] == "screencap" else b"\x89PNG device"
            return mock.Mock(returncode=0, stdout=out)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(android_emu.subprocess, "run", side_effect=run):
            self.assertTrue(android_emu.screencap(os.path.join(d, "s.png")))
            self.assertEqual(open(os.path.join(d, "s.png"), "rb").read(), b"\x89PNG device")
        self.assertEqual([c[-1] for c in calls], ["screencap", "-p"])


class ShellServerTest(unittest.TestCase):
    XML = '<?xml version="1.0"?><hierarchy><node text="Go" clickable="true" bounds="[0,0][10,10]" package="p"/></hierarchy>'

    def setUp(self):
        android_emu.SRV.update(p=None, q=None, fails=0)
        self.addCleanup(lambda: android_emu.SRV.update(p=None, q=None, fails=0))

    def fake_server(self, answers):
        """a stand-in for `adb shell ... apkrun.ShellServer`: READY, then the given lines"""
        class P:
            def __init__(s): s.stdin = io.StringIO(); s.stdout = iter(["SRV READY\n"] + [a + "\n" for a in answers]); s.rc = None
            def poll(s): return s.rc
            def wait(s, timeout=None): s.rc = 0
            def kill(s): s.rc = -9
        return P()

    def b64(self, x):
        import base64
        return base64.b64encode(x.encode()).decode()

    def test_one_process_serves_reads_and_taps_and_a_failed_read_is_none(self):
        srv = self.fake_server(["UI hierchary dumped to: x", "SRV OK " + self.b64(self.XML), "SRV OK",
                                "SRV FAIL no dump written (screen not idle?)"])
        with mock.patch.object(android_emu.subprocess, "Popen", return_value=srv) as popen, \
             mock.patch.object(android_emu, "sh", return_value=(0, "")) as sh:
            self.assertEqual([x["text"] for x in android_emu.ui_nodes()], ["Go"])
            self.assertEqual(android_emu.adb("shell", "input", "tap", "5", "5"), (0, ""))
            self.assertIsNone(android_emu.ui_nodes())          # not the previous screen again
        self.assertEqual(popen.call_count, 1)
        self.assertIn("apkrun.ShellServer", popen.call_args[0][0][-1])
        sh.assert_not_called()
        self.assertEqual(srv.stdin.getvalue().splitlines(), ["dump " + android_emu.UI_XML, "input tap 5 5", "dump " + android_emu.UI_XML])

    def test_only_plain_input_commands_go_to_the_server(self):
        with mock.patch.object(android_emu, "srv", return_value="") as srv, mock.patch.object(android_emu, "sh", return_value=(0, "x")) as sh:
            android_emu.adb("shell", "input keyevent KEYCODE_BACK")
            android_emu.adb("shell", "input text hello\\ world")
            android_emu.adb("shell", "input tap 1 2; input tap 1 2")
            android_emu.adb("shell", "pidof", "p")
        self.assertEqual([c[0][0] for c in srv.call_args_list], ["input keyevent KEYCODE_BACK"])
        self.assertEqual(sh.call_count, 3)

    def test_without_the_class_on_the_device_the_old_commands_run(self):
        srv = self.fake_server([]); srv.stdout = iter(["Exception: ClassNotFoundException apkrun.ShellServer\n"])
        with mock.patch.object(android_emu.subprocess, "Popen", return_value=srv), \
             mock.patch.object(android_emu, "sh", return_value=(0, self.XML)) as sh:
            n = android_emu.ui_nodes()
            android_emu.adb("shell", "input", "tap", "1", "2")
        self.assertEqual([x["text"] for x in n], ["Go"])
        self.assertIn("uiautomator dump", sh.call_args_list[0][0][0][-1])
        self.assertEqual(sh.call_args_list[1][0][0][1:], ["shell", "input", "tap", "1", "2"])

    def test_turned_off_by_env(self):
        with mock.patch.dict(os.environ, {"APKRUN_NO_SHELL_SERVER": "1"}), \
             mock.patch.object(android_emu.subprocess, "Popen") as popen:
            self.assertIsNone(android_emu.uidump())
        popen.assert_not_called()


class DataTemplateTest(unittest.TestCase):
    FP = "Android/sdk_phone_x86_64/generic_x86_64:11/RSR1/1:userdebug/test-keys"

    def setUp(self):
        self.sdk = tempfile.mkdtemp()
        self.addCleanup(lambda: importlib.reload(android_emu))
        img = os.path.join(self.sdk, "system-images/android-30/default/x86_64"); os.makedirs(img)
        open(os.path.join(img, "build.prop"), "w").write(f"ro.system.build.fingerprint={self.FP}\n")
        self.E = load(self.sdk)

    def make_template(self, fingerprint=None, files=None):
        d = self.E.data_dir(); os.makedirs(d, exist_ok=True)
        json.dump({"api": 30, "fingerprint": fingerprint or self.FP}, open(os.path.join(d, "template.json"), "w"))
        for f in files if files is not None else self.E.DATA_FILES: open(os.path.join(d, f), "w").write(f)
        return d

    def test_template_only_for_the_image_it_was_made_with(self):
        self.assertIsNone(self.E.data_template())
        d = self.make_template()
        self.assertEqual(self.E.data_template(), d)
        self.make_template(fingerprint="another/build")
        self.assertIsNone(self.E.data_template())

    def test_incomplete_template_or_env_off_is_not_used(self):
        self.make_template(files=self.E.DATA_FILES[:2])
        self.assertIsNone(self.E.data_template())
        self.make_template()
        with mock.patch.dict(os.environ, {"APKRUN_NO_DATA_TEMPLATE": "1"}):
            self.assertIsNone(self.E.data_template())

    def avd(self):
        avd = os.path.join(self.sdk, "avd"); os.makedirs(avd, exist_ok=True)
        for f in ("userdata-qemu.img.qcow2", "cache.img", "x.lock"): open(os.path.join(avd, f), "w").write("old")
        return avd

    def test_reset_copies_the_template_without_kvm(self):
        self.make_template(); avd = self.avd()
        with mock.patch.object(self.E, "AVD_DIR", avd), mock.patch.object(self.E, "kvm_usable", return_value=False):
            self.E.reset_userdata()
        self.assertEqual(sorted(os.listdir(avd)), sorted(self.E.DATA_FILES))
        self.assertEqual(open(os.path.join(avd, "userdata-qemu.img.qcow2")).read(), "userdata-qemu.img.qcow2")

    def test_reset_without_template_makes_an_empty_data_image(self):
        self.make_template(); avd = self.avd()
        with mock.patch.object(self.E, "AVD_DIR", avd), mock.patch.object(self.E, "kvm_usable", return_value=False), \
             mock.patch.object(self.E, "sh", return_value=(0, "")) as sh:
            self.E.reset_userdata(use_template=False)
        self.assertEqual(os.listdir(avd), ["userdata-qemu.img"])
        self.assertEqual(sh.call_args[0][0][0], "mke2fs")

    def serve(self, entries, tgz=None):
        """urlopen stand-in for the data release: the manifest and one tar.gz"""
        def urlopen(url, timeout=None):
            if url.endswith("android-data-manifest.json"): return io.BytesIO(json.dumps({"templates": entries}).encode())
            return io.BytesIO(tgz)
        return mock.patch.object(self.E.urllib.request, "urlopen", side_effect=urlopen)

    def tgz(self):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for name, data in [("template.json", json.dumps({"api": 30, "fingerprint": self.FP}))] + [(f, f) for f in self.E.DATA_FILES]:
                i = tarfile.TarInfo(name); i.size = len(data); t.addfile(i, io.BytesIO(data.encode()))
        return b.getvalue()

    def test_setup_downloads_the_template_of_its_image(self):
        import hashlib
        data = self.tgz()
        entry = {"name": "android-data-api30-default", "file": "android-data-api30-default.tar.gz", "bytes": len(data),
                 "sha256": hashlib.sha256(data).hexdigest(), "fingerprint": self.FP}
        with self.serve([entry], data), mock.patch.object(self.E, "kvm_usable", return_value=False):
            self.E.fetch_data_template()
        self.assertEqual(self.E.data_template(), self.E.data_dir())

    def test_setup_ignores_a_template_of_another_build_or_a_bad_download(self):
        data = self.tgz()
        entry = {"name": "android-data-api30-default", "file": "a.tar.gz", "bytes": len(data), "sha256": "0" * 64, "fingerprint": self.FP}
        with self.serve([dict(entry, fingerprint="other")], data), mock.patch.object(self.E, "kvm_usable", return_value=False):
            self.E.fetch_data_template()
        self.assertIsNone(self.E.data_template())
        with self.serve([entry], data), mock.patch.object(self.E, "kvm_usable", return_value=False):
            self.E.fetch_data_template()                       # sha256 does not match
        self.assertIsNone(self.E.data_template())

    def test_each_image_finds_its_template_in_the_release_that_has_it(self):
        """android-data-v1 holds default only, android-data-v2 google_apis: a release is never changed, so a new image's
        template lives in a newer tag, and setup searches android-data-v2 then android-data-v1"""
        import hashlib, urllib.error
        self.assertEqual([r.rsplit("/", 1)[1] for r in self.E.DATA_RELEASES], ["android-data-v2", "android-data-v1"])
        img = os.path.join(self.sdk, "system-images/android-30/google_apis/x86_64"); os.makedirs(img)
        open(os.path.join(img, "build.prop"), "w").write(f"ro.system.build.fingerprint={self.FP}\n")
        data = self.tgz()
        def entry(tag): return {"name": f"android-data-api30-{tag}", "file": f"android-data-api30-{tag}.tar.gz", "bytes": len(data),
                                "sha256": hashlib.sha256(data).hexdigest(), "fingerprint": self.FP}
        for tag, v2 in (("google_apis", [entry("google_apis")]), ("default", [entry("google_apis")]), ("default", None)):
            E = load(self.sdk, tag); asked = []
            def urlopen(url, timeout=None):
                asked.append(url.split("/download/")[1])
                rel, name = url.split("/download/")[1].split("/")
                if rel == "android-data-v2" and v2 is None: raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
                if name == "android-data-manifest.json":
                    return io.BytesIO(json.dumps({"templates": v2 if rel == "android-data-v2" else [entry("default")]}).encode())
                return io.BytesIO(data)
            with mock.patch.object(E.urllib.request, "urlopen", side_effect=urlopen), mock.patch.object(E, "kvm_usable", return_value=False):
                E.fetch_data_template()
            self.assertEqual(E.data_template(), E.data_dir(), (tag, asked))
            want = "android-data-v2" if tag == "google_apis" else "android-data-v1"
            self.assertEqual(asked[-1], f"{want}/android-data-api30-{tag}.tar.gz")
            shutil.rmtree(E.data_dir())

    def test_the_env_release_replaces_the_list(self):
        with mock.patch.dict(os.environ, {"APKRUN_ANDROID_DATA_RELEASE": "http://127.0.0.1:8765"}):
            self.assertEqual(importlib.reload(android_emu).DATA_RELEASES, ["http://127.0.0.1:8765"])

    def test_no_release_is_not_an_error_and_kvm_needs_no_template(self):
        import urllib.error
        err = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        with mock.patch.object(self.E.urllib.request, "urlopen", side_effect=err), mock.patch.object(self.E, "kvm_usable", return_value=False):
            self.E.fetch_data_template()
        with mock.patch.object(self.E.urllib.request, "urlopen") as u, mock.patch.object(self.E, "kvm_usable", return_value=True):
            self.E.fetch_data_template()
        u.assert_not_called()


if __name__ == "__main__":
    unittest.main()
