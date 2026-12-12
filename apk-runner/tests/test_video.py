import json, os, shutil, tempfile, unittest
import helpers  # noqa: F401  (puts py/ on the path)
import video

try:
    from PIL import Image
except Exception:
    Image = None


class VisualOrderTest(unittest.TestCase):
    def test_latin_is_unchanged(self):
        self.assertEqual(video.visual("tap Button 'OK' -> screen changed"), "tap Button 'OK' -> screen changed")

    def test_hebrew_inside_an_english_line(self):
        # the Hebrew word is drawn reversed in place; the quotes and the English around it stay where they were
        self.assertEqual(video.visual('tap "שלום עולם" -> ok 12'), 'tap "םלוע םולש" -> ok 12')

    def test_hebrew_line_with_numbers_and_brackets(self):
        # right-to-left line: runs in reverse order, numbers keep their own order, brackets are mirrored
        self.assertEqual(video.visual("נפתח מסך (2 מתוך 3)"), "(3 ךותמ 2) ךסמ חתפנ")


@unittest.skipIf(Image is None, "Pillow not installed")
class SlideshowTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "screens"))
        for n, c in (("1-MainActivity.png", "red"), ("3-explore-MainActivity-0.png", "blue"), ("3-explore-MainActivity-1.png", "green")):
            Image.new("RGB", (360, 640), c).save(os.path.join(self.d, "screens", n))
        rep = {"results": [
            {"name": "launch MainActivity", "status": "PASS", "screenshots": ["1-MainActivity.png"]},
            {"name": "explore MainActivity", "status": "PASS",
             "screenshots": ["3-explore-MainActivity-0.png", "3-explore-MainActivity-1.png"],
             "extra": {"explore_MainActivity": ['#0 tap Button "הגדרות" -> opened SettingsActivity', "#1 swipe-up ScrollView -> screen changed: scrolled"]}}]}
        json.dump(rep, open(os.path.join(self.d, "report.json"), "w"), ensure_ascii=False)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_frames_in_run_order_with_the_explore_line_as_caption(self):
        fr = video.robolectric_frames(self.d)
        self.assertEqual([os.path.basename(p) for p, _, _ in fr], ["1-MainActivity.png", "3-explore-MainActivity-0.png", "3-explore-MainActivity-1.png"])
        self.assertEqual(fr[0][1], "screen opened: launch MainActivity")
        self.assertEqual(fr[1][1], 'tap Button "הגדרות" -> opened SettingsActivity')
        self.assertEqual(fr[2][1], "swipe-up ScrollView -> screen changed: scrolled")

    def test_frame_says_it_is_not_a_recording(self):
        out = os.path.join(self.d, "f.png")
        video.render_frame(os.path.join(self.d, "screens", "1-MainActivity.png"), "caption", 1, 3, out)
        im = Image.open(out)
        self.assertEqual(im.size, (video.W, video.H + video.BAR))
        self.assertIn("NOT a screen recording", video.SLIDESHOW_NOTE)

    def test_video_or_gif(self):
        r = video.slideshow(video.robolectric_frames(self.d), os.path.join(self.d, "walkthrough.mp4"), seconds=0.5)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["kind"], "slideshow")
        self.assertEqual(r["frames"], 3)
        self.assertTrue(r["path"].endswith(".mp4" if video.ffmpeg() else ".gif"))
        self.assertGreater(os.path.getsize(r["path"]), 0)
        if video.ffmpeg():
            self.assertAlmostEqual(video.probe_seconds(r["path"]), 1.5, delta=0.2)

    def test_no_frames_no_video(self):
        r = video.slideshow([], os.path.join(self.d, "walkthrough.mp4"))
        self.assertFalse(r["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.d, "walkthrough.mp4")))


@unittest.skipIf(Image is None or not video.ffmpeg(), "needs Pillow and ffmpeg")
class RecordingCheckTest(unittest.TestCase):
    def test_black_recording_is_refused_and_parts_are_joined(self):
        d = tempfile.mkdtemp()
        try:
            parts = []
            for k, color in enumerate(("black", "black")):
                p = os.path.join(d, f"part-{100 + k}.mp4")
                video._run([video.ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=320x640:d=2",
                            "-c:v", "libx264" if "libx264" in video._run([video.ffmpeg(), "-hide_banner", "-encoders"])[1] else "mpeg4", "-pix_fmt", "yuv420p", p])
                parts.append(p)
            path, note = video.join_parts(parts, os.path.join(d, "video.mp4"))
            self.assertEqual(note, "")
            self.assertAlmostEqual(video.probe_seconds(path), 4, delta=0.3)
            ok, det = video.check_recording(path)
            self.assertFalse(ok)
            self.assertIn("black", det)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
