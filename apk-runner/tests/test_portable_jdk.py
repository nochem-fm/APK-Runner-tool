"""The JDK fallback (no javac on PATH, apt blocked): a fake JDK tarball over file://, no network and no JVM."""
import hashlib, io, os, subprocess, sys, tarfile, tempfile, unittest
from pathlib import Path
from unittest import mock
from helpers import ROOT, load_apkrun

A = load_apkrun()


def tarball(path, names=("bin/java", "bin/javac")):
    with tarfile.open(path, "w:gz") as t:
        for n in names:
            body = b"#!/bin/sh\necho fake-jdk\n"
            i = tarfile.TarInfo("jdk-21/" + n); i.size, i.mode = len(body), 0o755
            t.addfile(i, io.BytesIO(body))


class PortableJdkTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.home, self.tar = os.path.join(d.name, "home"), os.path.join(d.name, "jdk.tar.gz")
        self.empty = os.path.join(d.name, "empty"); os.makedirs(self.empty)
        tarball(self.tar)
        env = {"PATH": self.empty, "APKRUN_JDK_URL": Path(self.tar).as_uri()}
        for p in (mock.patch.object(A, "HOME", self.home), mock.patch.dict(os.environ, env)):
            p.start(); self.addCleanup(p.stop)
        for k in ("APKRUN_JDK_SHA256", "APKRUN_SKIP_APT", "JAVA_HOME"): os.environ.pop(k, None)

    def test_downloaded_once_then_reused(self):
        A.ensure_java()
        self.assertEqual(A.shutil.which("javac"), os.path.join(self.home, "jdk", "bin", "javac"))
        self.assertEqual(os.environ["JAVA_HOME"], os.path.join(self.home, "jdk"))
        self.assertEqual(os.listdir(self.home), ["jdk"])   # no tarball or staging folder left
        os.environ["PATH"] = self.empty
        with mock.patch.object(A, "_install_portable_jdk", side_effect=AssertionError("downloaded again")):
            A.ensure_java()
        self.assertTrue(A.shutil.which("java"))

    def test_sha256(self):
        os.environ["APKRUN_JDK_SHA256"] = "0" * 64
        with self.assertRaisesRegex(SystemExit, "sha256 mismatch"): A.ensure_java()
        self.assertEqual(os.listdir(self.home), [])
        os.environ["APKRUN_JDK_SHA256"] = hashlib.sha256(Path(self.tar).read_bytes()).hexdigest().upper()
        A.ensure_java()

    def test_names_itself(self):
        """Adoptium answers 403 to Python's default User-Agent."""
        with mock.patch.object(A.urllib.request, "urlopen", side_effect=OSError("offline")) as u:
            with self.assertRaisesRegex(SystemExit, "offline"): A.ensure_java()
        self.assertEqual(u.call_args[0][0].get_header("User-agent"), "apkrun")

    def test_bad_tarballs(self):
        tarball(self.tar, ("bin/java",))
        with self.assertRaisesRegex(SystemExit, "exactly one JDK root"): A.ensure_java()
        Path(self.tar).write_bytes(Path(self.tar).read_bytes()[:40])
        with self.assertRaisesRegex(SystemExit, "extraction failed"): A.ensure_java()
        self.assertEqual(os.listdir(self.home), [])

    def apt(self, update):
        """ensure_java with an apt-get whose `update` does `update`; returns the apt-get commands that ran."""
        with open(os.path.join(self.empty, "apt-get"), "w") as f: f.write("#!/bin/sh\n")
        os.chmod(f.name, 0o755)
        calls = []
        def sh(cmd, **k):
            if cmd[0] == "apt-get":
                calls.append(cmd[1])
                if isinstance(update, Exception): raise update
                return update, "apt output"
            return 0, "javac 21"
        with mock.patch.object(A, "sh", sh): A.ensure_java()
        self.assertTrue(A.shutil.which("javac"))
        return calls

    def test_failed_update_skips_install(self):
        self.assertEqual(self.apt(100), ["update"])

    def test_hung_update_skips_install(self):
        self.assertEqual(self.apt(subprocess.TimeoutExpired(["apt-get", "update"], 300)), ["update"])

    def test_skip_apt(self):
        os.environ["APKRUN_SKIP_APT"] = "1"
        self.assertEqual(self.apt(0), [])

    def test_later_command_finds_it(self):
        """`apkrun smoke` / `apkrun dev` after setup is a new process that never calls setup(): it needs the JDK too."""
        A.ensure_java()
        env = dict(os.environ, PATH=self.empty, APKRUN_HOME=self.home)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "apkrun"), "dev", "status"], env=env, capture_output=True, text=True)
        self.assertIn("fake-jdk", p.stdout, p.stderr)


if __name__ == "__main__":
    unittest.main()
