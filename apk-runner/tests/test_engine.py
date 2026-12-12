import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py"))
import engine as E


class EngineTest(unittest.TestCase):
    def test_flutter(self):
        r = E.classify(["classes.dex", "lib/arm64-v8a/libflutter.so", "lib/arm64-v8a/libapp.so", "lib/x86_64/libflutter.so"])
        self.assertEqual(r["engine"], "Flutter"); self.assertTrue(r["device_first"]); self.assertFalse(r["arm_only"])
        self.assertIn("libflutter.so", r["reason"])

    def test_react_native_and_unity(self):
        self.assertEqual(E.classify(["lib/armeabi-v7a/libhermes.so"])["engine"], "React Native")
        self.assertEqual(E.classify(["lib/arm64-v8a/libil2cpp.so"])["engine"], "Unity")

    def test_arm_only_many_libs(self):
        r = E.classify([f"lib/arm64-v8a/lib{n}.so" for n in "abc"])
        self.assertTrue(r["arm_only"]); self.assertTrue(r["device_first"])

    def test_plain_java_app_stays(self):
        self.assertFalse(E.classify(["classes.dex", "lib/arm64-v8a/libsqlcipher.so"])["device_first"])
        self.assertFalse(E.classify(["classes.dex"])["device_first"])


if __name__ == "__main__":
    unittest.main()
