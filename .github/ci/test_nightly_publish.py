import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nightly_publish as N

MD = ("## apkrun corpus: 40 apps, 380 pass, 14 fail, 24 warn, 20 skip\n\n"
      "9 result(s) point at the tool rather than the app (categories ...).\n\n| app | pass |\n")


class Publish(unittest.TestCase):
    def test_numbers_and_files(self):
        d = tempfile.mkdtemp(); src = os.path.join(d, "summary.md"); open(src, "w").write(MD)
        os.environ.update(RUN_URL="https://x/runs/1", RUN_RESULT="success", EMU_RESULT="success")
        info = N.main(src, os.path.join(d, "out"))
        self.assertEqual((info["apps"], info["pass"], info["fail"], info["tool_suspect"]), (40, 380, 14, 9))
        self.assertEqual(json.load(open(os.path.join(d, "out", "latest.json")))["run"], "https://x/runs/1")
        self.assertIn("| app | pass |", open(os.path.join(d, "out", "summary.md")).read())

    def test_missing_summary(self):
        d = tempfile.mkdtemp()
        info = N.main(os.path.join(d, "none.md"), os.path.join(d, "out"))
        self.assertIn("error", info)


if __name__ == "__main__":
    unittest.main()
