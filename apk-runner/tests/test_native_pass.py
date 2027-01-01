"""apkrun --native: which results may change and how (no JVM, no loader, no compiler)."""
import os, sys, tempfile, unittest, zipfile
from unittest import mock
from helpers import load_apkrun

A = load_apkrun()
import native_pass as N

SKIP = {"name": "a", "status": "SKIP", "category": "native", "stack": "no x in java.library.path"}


class MergeTest(unittest.TestCase):
    def test_only_native_skips_are_candidates(self):
        rs = [{"status": "PASS"}, SKIP, {"status": "SKIP", "category": "declaration-only"}, {"status": "SKIP", "category": "not_run"},
              {"status": "FAIL", "category": "native"}]
        self.assertEqual(N.candidates(rs), [1])

    def test_pass_is_taken_and_marked(self):
        r = N.merge(SKIP, {"name": "a", "status": "PASS"}, ["loaded libx.so"])
        self.assertEqual((r["status"], r["native"]), ("PASS", "ran"))
        self.assertIn("--native", r["notes"][0])

    def test_a_loader_problem_stays_skip(self):
        for new in ({"status": "FAIL", "category": "jvm_crash", "stack": "SIGSEGV"}, {"status": "FAIL", "category": "harness"},
                    {"status": "WARN", "category": "hang"}, {"status": "SKIP", "category": "not_run"}, {"status": "SKIP", "category": "native"},
                    {"status": "FAIL", "category": "exception", "stack": "java.lang.NoClassDefFoundError: Could not initialize class go.Seq"},
                    {"status": "FAIL", "category": "app_start", "stack": "UnsatisfiedLinkError: no x in java.library.path"}):
            r = N.merge(SKIP, new, ["opening libx.so", "failed libx.so: cannot locate symbol"])
            self.assertEqual((r["status"], r["category"], r["stack"]), ("SKIP", "native", SKIP["stack"]), new)
            self.assertIn("stays SKIP", r["notes"][-1])
        self.assertNotIn("notes", SKIP)   # the first result is copied, not changed

    def test_a_failure_behind_the_loader_is_never_fail(self):
        r = N.merge(SKIP, {"status": "FAIL", "category": "exception", "stack": "java.lang.NullPointerException"}, [])
        self.assertEqual((r["status"], r["category"]), ("WARN", "native-unverified"))
        self.assertIn("NullPointerException", r["stack"])


class SetupTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.d = d.name
        for p in (mock.patch.object(N.platform, "system", return_value="Linux"), mock.patch.object(N.platform, "machine", return_value="x86_64"),
                  mock.patch.object(N.shutil, "which", return_value="/usr/bin/gcc")):
            p.start(); self.addCleanup(p.stop)

    def touch(self, *p):
        f = os.path.join(self.d, *p); os.makedirs(os.path.dirname(f), exist_ok=True); open(f, "w").close()

    def test_loader(self):
        self.assertIn("APKRUN_BIONIC is not set", N.loader(None))
        self.assertIn("no libdl_bio.so", N.loader(self.d))
        self.touch("lib", "libunwind.so.8"); self.touch("lib", "x86_64-linux-gnu", "libdl_bio.so")
        self.assertIn("cfg.d", N.loader(self.d))
        self.touch("share", "bionic_translation", "cfg.d", "a.cfg")
        ld = N.loader(self.d)
        self.assertEqual(ld["lib_dirs"], [os.path.join(self.d, "lib", "x86_64-linux-gnu"), os.path.join(self.d, "lib")])
        with mock.patch.object(N.platform, "machine", return_value="aarch64"): self.assertIn("x86_64", N.loader(self.d))

    def test_app_libs(self):
        apk = os.path.join(self.d, "a.apk")
        with zipfile.ZipFile(apk, "w") as z:
            for n in ("lib/x86_64/liba.so", "lib/arm64-v8a/libb.so", "lib/x86_64/sub/libc.so", "lib/x86_64/../../libd.so", "assets/e.so"): z.writestr(n, b"x")
        self.assertEqual(N.app_libs(apk, os.path.join(self.d, "out")), ["liba.so"])
        self.assertEqual(os.listdir(os.path.join(self.d, "out")), ["liba.so"])

    def test_the_option_stops_before_the_run(self):
        args = mock.Mock(native=True)
        with mock.patch.dict(os.environ), self.assertRaises(SystemExit) as e:
            os.environ.pop("APKRUN_BIONIC", None); A.native_loader(args)
        self.assertIn("docs/NATIVE.md", str(e.exception))
        self.assertIsNone(A.native_loader(mock.Mock(native=False)))


if __name__ == "__main__":
    unittest.main()
