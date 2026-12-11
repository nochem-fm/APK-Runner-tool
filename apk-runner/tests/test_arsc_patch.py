import os, struct, tempfile, unittest, zipfile
from helpers import SAMPLES
import arsc_patch


def table_with_lang(lang):
    """a minimal resources.arsc: table > package > type chunk whose ResTable_config language is `lang`"""
    typ = bytearray(64); struct.pack_into("<HHI", typ, 0, 0x0201, 64, 64); typ[28:30] = lang
    pkg = bytearray(16) + typ; struct.pack_into("<HHI", pkg, 0, 0x0200, 16, len(pkg))
    tab = bytearray(12) + pkg; struct.pack_into("<HHI", tab, 0, 0x0002, 12, len(tab))
    return bytes(tab)


class ArscPatchTest(unittest.TestCase):
    def test_he_becomes_iw(self):
        out, n = arsc_patch.patch_arsc(table_with_lang(b"he"))
        self.assertEqual(n, 1)
        self.assertEqual(out[12 + 16 + 28:12 + 16 + 30], b"iw")

    def test_other_languages_untouched(self):
        data = table_with_lang(b"fr")
        self.assertEqual(arsc_patch.patch_arsc(data), (data, 0))

    def test_good_apk_has_one_hebrew_config(self):
        with tempfile.TemporaryDirectory() as d:
            dst = os.path.join(d, "out.apk")
            arsc_patch.main(os.path.join(SAMPLES, "good.apk"), dst)
            with zipfile.ZipFile(dst) as z:
                self.assertEqual(arsc_patch.patch_arsc(z.read("resources.arsc"))[1], 0)   # already iw
                self.assertIn("AndroidManifest.xml", z.namelist())


if __name__ == "__main__":
    unittest.main()
