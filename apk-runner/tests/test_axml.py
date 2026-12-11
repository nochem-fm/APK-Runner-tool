import os, unittest, zipfile, tempfile
from helpers import SAMPLES
import axml


class AxmlTest(unittest.TestCase):
    def test_package_of_every_sample(self):
        want = {"good.apk": "com.example.good", "broken.apk": "com.example.broken",
                "gestures.apk": "com.example.gestures", "simapp.apk": "com.example.sim"}
        for f, pkg in want.items():
            self.assertEqual(axml.package_name(os.path.join(SAMPLES, f)), pkg, f)

    def test_not_an_apk(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.apk")
            with zipfile.ZipFile(p, "w") as z: z.writestr("readme.txt", "hi")
            self.assertIsNone(axml.package_name(p))
            open(p, "wb").write(b"not a zip")
            self.assertIsNone(axml.package_name(p))


if __name__ == "__main__":
    unittest.main()
