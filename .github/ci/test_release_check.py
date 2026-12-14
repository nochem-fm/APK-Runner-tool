"""Unit tests of release_check.py (python3 -m unittest discover -s .github/ci -p 'test_release_check.py')."""
import os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release_check as R


class ReleaseCheckTest(unittest.TestCase):
    def repo(self, version="1.1.31", notes="# APK Runner 1.1.31\n"):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "apk-runner")); os.makedirs(os.path.join(d, "docs", "releases"))
        open(os.path.join(d, "apk-runner", "VERSION"), "w").write(version + "\n")
        if notes is not None:
            open(os.path.join(d, "docs", "releases", "V1.1.31.md"), "w").write(notes)
        return d

    def test_ok(self):
        self.assertEqual(R.check("V1.1.31", "docs/releases/V1.1.31.md", self.repo()), [])
        self.assertEqual(R.check("v1.1.31", "docs/releases/V1.1.31.md", self.repo()), [])

    def test_bad_tag(self):
        self.assertTrue(any("not V<major>" in p for p in R.check("1.1.31", "docs/releases/V1.1.31.md", self.repo())))
        self.assertTrue(any("not V<major>" in p for p in R.check("V1.1.31-rc", "docs/releases/V1.1.31.md", self.repo())))

    def test_version_mismatch(self):
        p = R.check("V1.1.31", "docs/releases/V1.1.31.md", self.repo(version="1.1.30"))
        self.assertTrue(any("does not match apk-runner/VERSION (1.1.30)" in x for x in p), p)

    def test_notes_missing_empty_wrong_or_outside(self):
        self.assertTrue(any("does not exist" in p for p in R.check("V1.1.31", "docs/releases/V1.1.31.md", self.repo(notes=None))))
        self.assertTrue(any("is empty" in p for p in R.check("V1.1.31", "docs/releases/V1.1.31.md", self.repo(notes="  \n"))))
        self.assertTrue(any("does not mention" in p for p in R.check("V1.1.31", "docs/releases/V1.1.31.md", self.repo(notes="# 1.1.29\n"))))
        self.assertTrue(any("inside the repository" in p for p in R.check("V1.1.31", "../etc/passwd", self.repo())))
        self.assertTrue(any("inside the repository" in p for p in R.check("V1.1.31", "", self.repo())))

    def test_real_repository_notes_of_the_current_version(self):
        version = open(os.path.join(R.ROOT, "apk-runner", "VERSION")).read().strip()
        notes = f"docs/releases/V{version}.md"
        if os.path.exists(os.path.join(R.ROOT, notes)):
            self.assertEqual(R.check(f"V{version}", notes), [])


if __name__ == "__main__":
    unittest.main()
