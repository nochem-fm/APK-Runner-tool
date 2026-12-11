import json, os, tempfile, unittest, zipfile
from helpers import SAMPLES
import bundle

GOOD = open(os.path.join(SAMPLES, "good.apk"), "rb").read()


def make(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items(): z.writestr(name, data)
    return path


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_xapk_base_from_manifest(self):
        p = make(os.path.join(self.d, "app.xapk"), {
            "com.example.good.apk": GOOD, "config.arm64_v8a.apk": b"x", "config.xxhdpi.apk": b"y",
            "manifest.json": json.dumps({"split_apks": [{"file": "com.example.good.apk", "id": "base"}]})})
        r = bundle.unpack(p, self.d)
        self.assertEqual(os.path.basename(r["base"]), "com.example.good.apk")
        self.assertEqual(sorted(os.path.basename(s) for s in r["splits"]), ["config.arm64_v8a.apk", "config.xxhdpi.apk"])
        self.assertEqual(bundle.abi_of(r["splits"][0]) or bundle.abi_of(r["splits"][1]), "arm64_v8a")

    def test_apks_base_by_name(self):
        r = bundle.unpack(make(os.path.join(self.d, "a.apks"), {"base.apk": GOOD, "split_config.he.apk": b"z"}), self.d)
        self.assertEqual(os.path.basename(r["base"]), "base.apk")
        self.assertEqual(len(r["splits"]), 1)

    def test_zip_with_one_apk(self):
        r = bundle.unpack(make(os.path.join(self.d, "a.zip"), {"app/good.apk": GOOD, "readme.txt": b"r"}), self.d)
        self.assertEqual(r["splits"], [])
        self.assertIn("holds one APK", r["notes"][0])

    def test_refusals(self):
        with self.assertRaisesRegex(ValueError, "no .apk inside"):
            bundle.unpack(make(os.path.join(self.d, "a.zip"), {"setup.exe": b"MZ"}), self.d)
        with self.assertRaisesRegex(ValueError, "separate APKs"):
            bundle.unpack(make(os.path.join(self.d, "b.zip"), {"one.apk": GOOD, "two.apk": GOOD}), self.d)
        p = os.path.join(self.d, "c.xapk"); open(p, "wb").write(b"nope")
        with self.assertRaisesRegex(ValueError, "not a zip"):
            bundle.unpack(p, self.d)

    def test_is_bundle(self):
        self.assertTrue(bundle.is_bundle("x.XAPK"))
        self.assertFalse(bundle.is_bundle("x.apk"))


if __name__ == "__main__":
    unittest.main()
