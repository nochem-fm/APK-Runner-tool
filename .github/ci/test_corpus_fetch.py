import os, sys, unittest, urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus_fetch as F


def err(code):
    return urllib.error.HTTPError("u", code, "x", {}, None)


class Fetch(unittest.TestCase):
    def test_502_then_ok(self):
        calls = []
        def op(u):
            calls.append(u)
            if len(calls) < 3: raise err(502)
            return b"apk"
        self.assertEqual(F.fetch(F.REPO + "/a.apk", op, sleep=lambda s: None), b"apk")
        self.assertEqual(len(calls), 3)

    def test_mirror_after_repeated_502(self):
        seen = []
        def op(u):
            seen.append(u)
            if u.startswith(F.REPO): raise err(502)
            return b"from mirror"
        self.assertEqual(F.fetch(F.REPO + "/a.apk", op, sleep=lambda s: None), b"from mirror")
        self.assertTrue(seen[-1].startswith(F.MIRRORS[0]))

    def test_404_is_not_retried(self):
        seen = []
        def op(u):
            seen.append(u); raise err(404)
        with self.assertRaises(urllib.error.HTTPError):
            F.fetch(F.REPO + "/a.apk", op, sleep=lambda s: None)
        self.assertEqual(len(seen), 2)   # repo once, mirror once


if __name__ == "__main__":
    unittest.main()
