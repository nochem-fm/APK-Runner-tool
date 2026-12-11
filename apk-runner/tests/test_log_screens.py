import base64, io, os, tempfile, unittest
from contextlib import redirect_stdout
import helpers  # noqa: F401
import log_screens as L

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40   # 10 KB, several log lines


class LogScreensTest(unittest.TestCase):
    def emit(self, files, kb=4000):
        d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "screens"))
        for n, b in files.items():
            with open(os.path.join(d, "screens", n), "wb") as f: f.write(b)
        buf = io.StringIO()
        with redirect_stdout(buf): L.emit(d, kb, "robolectric")
        return "\n".join("2026-12-11T10:00:00.1234567Z " + l for l in buf.getvalue().splitlines())

    def test_round_trip_through_a_timestamped_log(self):
        got = L.parse(self.emit({"1-Main.png": PNG, "2-Next.png": b"\x89PNGx"}))
        self.assertEqual(got, {"robolectric/1-Main.png": PNG, "robolectric/2-Next.png": b"\x89PNGx"})

    def test_cut_log_drops_the_picture(self):
        log = self.emit({"1-Main.png": PNG}).splitlines()
        self.assertEqual(L.parse("\n".join(log[:-3])), {})

    def test_wrong_bytes_fail_the_sha256(self):
        log = self.emit({"1-Main.png": PNG}).splitlines()
        part = log[1].rsplit(" ", 1)
        bad = base64.b64encode(b"Z" * len(base64.b64decode(part[1]))).decode()
        log[1] = part[0] + " " + bad
        self.assertEqual(L.parse("\n".join(log)), {})

    def test_budget(self):
        log = self.emit({"1-big.png": PNG, "2-small.png": b"x"}, kb=5)
        self.assertEqual(list(L.parse(log)), ["robolectric/2-small.png"])
        self.assertIn("1 left out", log)


if __name__ == "__main__":
    unittest.main()
