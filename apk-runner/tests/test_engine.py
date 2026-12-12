import io, os, sys, tempfile, unittest, zipfile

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

    def test_packers_by_library(self):
        r = E.classify(["classes.dex", "assets/libjiagu.so", "assets/libjiagu_a64.so"])
        self.assertEqual(r["packer"], "360 Jiagu"); self.assertTrue(r["device_first"]); self.assertIn("does not unpack", r["reason"])
        self.assertEqual(E.classify(["assets/libjgcge_a64.so"])["packer"], "360 Jiagu")          # Gesher 0095: EWPE Smart
        self.assertEqual(E.classify(["lib/x86_64/libexecmain_x86.so"])["packer"], "Ijiami")      # Gesher 0084: Soundcore
        self.assertEqual(E.classify(["lib/arm64-v8a/libshella-3.0.0.0.so"])["packer"], "Tencent Legu")
        self.assertEqual(E.classify(["lib/arm64-v8a/libDexHelper.so"])["packer"], "Bangcle / SecNeo")
        # a packer wins over the engine: the engine's code is inside the encrypted part
        self.assertEqual(E.classify(["lib/arm64-v8a/libflutter.so", "lib/arm64-v8a/libDexHelper.so"])["packer"], "Bangcle / SecNeo")

    def test_no_false_packer(self):
        for f in (["lib/arm64-v8a/libexec.so"], ["lib/arm64-v8a/libshell.so"], ["assets/jiagu.txt"], ["classes.dex"]):
            self.assertEqual(E.classify(f)["packer"], "", f)

    def test_packer_by_stub_class(self):
        with tempfile.TemporaryDirectory() as d:
            apk = os.path.join(d, "a.apk")
            with zipfile.ZipFile(apk, "w") as z:
                z.writestr("classes.dex", b"dex\n035\0...Lcom/tencent/StubShell/TxAppEntry;...")
            m = E.dex_markers(apk)
            self.assertEqual(m, ["Tencent Legu"])
            r = E.classify(E.names(apk), m)
            self.assertEqual(r["packer"], "Tencent Legu"); self.assertIn("com.tencent.StubShell", r["reason"])
            # inside a bundle (.xapk / .apks)
            b = os.path.join(d, "b.xapk"); buf = io.BytesIO(open(apk, "rb").read())
            with zipfile.ZipFile(b, "w") as z: z.writestr("base.apk", buf.getvalue())
            self.assertEqual(E.dex_markers(b), ["Tencent Legu"])
        self.assertEqual(E.dex_markers(os.path.join(os.path.dirname(__file__), "..", "samples", "good.apk")), [])


if __name__ == "__main__":
    unittest.main()
