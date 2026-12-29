import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import corpus_summary


class OnDevice(unittest.TestCase):
    def test_screen_the_emulator_opened_counts_as_tool(self):
        with tempfile.TemporaryDirectory() as d:
            rep, emu = os.path.join(d, "rep", "a.b"), os.path.join(d, "emu", "a.b")
            os.makedirs(rep); os.makedirs(emu)
            res = [{"name": "activity .Main (exported)", "status": "FAIL", "category": "exception",
                    "stack": "java.lang.RuntimeException\n\tat a.b.Main.onCreate(Main.java:1)"},
                   {"name": "activity .Other (exported)", "status": "FAIL", "category": "exception",
                    "stack": "java.lang.RuntimeException\n\tat a.b.Other.onCreate(Other.java:1)"}]
            json.dump({"package": "a.b", "results": res}, open(os.path.join(rep, "report.json"), "w"))
            open(os.path.join(emu, "recheck.md"), "w").write(
                "## x\n\n| screen | Robolectric | emulator | whose fault |\n|---|---|---|---|\n"
                "| activity .Main (exported) | FAIL (exception) | PASS | tool: opens on the real device |\n"
                "| activity .Other (exported) | FAIL (exception) | FAIL | app: fails on the real device too |\n")
            self.assertEqual(corpus_summary.on_device(os.path.join(d, "emu"), "a.b"), {"activity .Main (exported)"})
            out = subprocess.run([sys.executable, os.path.join(HERE, "corpus_summary.py"), os.path.join(d, "rep"),
                                  "--emu", os.path.join(d, "emu")], capture_output=True, text=True).stdout
            self.assertIn("activity .Main (exported): opens on the emulator", out)
            self.assertNotIn("activity .Other (exported): opens", out)


if __name__ == "__main__":
    unittest.main()


class AppFrame(unittest.TestCase):
    def test_component_package_counts_as_app_code(self):
        # Mupen64Plus (2026-12-29): package org.mupen64plusae.v3.alpha, code paulscode.android.mupen64plusae
        st = "java.lang.IllegalArgumentException: x\n\tat paulscode.android.mupen64plusae.task.CacheRomInfoService.onStartCommand(Unknown Source)"
        self.assertIsNone(corpus_summary.first_app_frame(st, "org.mupen64plusae.v3.alpha"))
        self.assertEqual(corpus_summary.first_app_frame(st, "org.mupen64plusae.v3.alpha",
                                                        "service paulscode.android.mupen64plusae.task.CacheRomInfoService"),
                         "paulscode.android.mupen64plusae.task.CacheRomInfoService.onStartCommand")
