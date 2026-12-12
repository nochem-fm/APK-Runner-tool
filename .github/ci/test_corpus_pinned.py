"""Unit tests of corpus_pinned.py: no network, no apkrun (python3 -m unittest discover -s .github/ci -p 'test_corpus_pinned.py')."""
import hashlib, json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus_pinned as P

DATA = b"fake apk bytes"
SPEC = {"repo": "https://r/repo", "archive": "https://r/archive", "mirrors": ["https://m/repo"],
        "apps": [{"package": "a.b", "name": "A", "versionCode": 1, "file": "a.b_1.apk", "sha256": hashlib.sha256(DATA).hexdigest(),
                  "expect": {"pass": 3, "fail": 1}, "knownFailure": "one screen needs a server"}]}


class PinnedTest(unittest.TestCase):
    def test_real_pin_file_is_complete(self):
        spec = P.load()
        self.assertGreaterEqual(len(spec["apps"]), 5)
        for a in spec["apps"]:
            for k in ("package", "name", "versionCode", "file", "sha256", "expect", "why"):
                self.assertIn(k, a, a.get("package"))
            self.assertEqual(len(a["sha256"]), 64)
            self.assertTrue(a["file"].startswith(a["package"] + "_"), a["file"])

    def test_download_falls_back_to_archive_and_rejects_wrong_bytes(self):
        seen = []
        def fetch(u):
            seen.append(u)
            if u.startswith("https://r/repo"): raise OSError("404: moved to the archive")
            return DATA
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(P.download(d, SPEC, fetch), 0)
            self.assertEqual(open(os.path.join(d, "a.b.apk"), "rb").read(), DATA)
            self.assertEqual(seen, ["https://r/repo/a.b_1.apk", "https://r/archive/a.b_1.apk"])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(P.download(d, SPEC, lambda u: b"other"), 1)
            self.assertFalse(os.path.exists(os.path.join(d, "a.b.apk")))   # nothing unverified keeps the name

    def check(self, summary):
        with tempfile.TemporaryDirectory() as d:
            if summary is not None:
                os.makedirs(os.path.join(d, "a.b"))
                json.dump({"summary": summary}, open(os.path.join(d, "a.b", "report.json"), "w"))
            out = os.path.join(d, "o.md")
            return P.check(d, out, SPEC), open(out).read()

    def test_regressions_and_improvements(self):
        bad, md = self.check({"pass": 3, "fail": 1, "warn": 0}); self.assertEqual(bad, 0); self.assertIn("same as the baseline", md)
        self.assertIn("known failure: one screen needs a server", md)
        bad, md = self.check({"pass": 2, "fail": 2}); self.assertEqual(bad, 1); self.assertIn("REGRESSION", md)
        bad, md = self.check({"pass": 4, "fail": 0}); self.assertEqual(bad, 0); self.assertIn("raise it", md)
        bad, md = self.check(None); self.assertEqual(bad, 1); self.assertIn("no report.json", md)


if __name__ == "__main__":
    unittest.main()
