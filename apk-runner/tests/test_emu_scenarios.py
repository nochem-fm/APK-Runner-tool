import os, unittest
import helpers  # noqa: F401  (puts py/ on the path)
import emu_scenarios as S


def node(**k):
    n = {"rid": "", "text": "", "desc": "", "clickable": False, "cls": "android.widget.TextView"}
    n.update(k); return n


class MatchTest(unittest.TestCase):
    def test_id_matches_view_ids_and_compose_tags(self):
        self.assertTrue(S._matches(node(rid="com.x:id/go"), {"id": "go"}))
        self.assertTrue(S._matches(node(rid="go"), {"id": "go"}))          # testTagsAsResourceId
        self.assertFalse(S._matches(node(rid="com.x:id/gone"), {"id": "go"}))

    def test_text_and_desc(self):
        self.assertTrue(S._matches(node(text="Hello world"), {"text": "Hello"}))
        self.assertTrue(S._matches(node(desc="Back"), {"text": "Back"}))
        self.assertTrue(S._matches(node(desc="Open menu"), {"desc": "menu"}))
        self.assertFalse(S._matches(node(text="x"), {}))                    # an empty selector never matches

    def test_component_names(self):
        self.assertEqual(S._cls("com.x", ".Main"), "com.x/com.x.Main")
        self.assertEqual(S._cls("com.x", "org.y.Act"), "com.x/org.y.Act")


class StepsTest(unittest.TestCase):
    def test_robolectric_only_steps_are_not_run(self):
        for op in ("call", "assert_shell", "assert_toast"):
            with self.assertRaises(NotImplementedError):
                S.step("com.x", {"op": op}, {"wait": 1})

    def test_unknown_step(self):
        with self.assertRaisesRegex(NotImplementedError, "unknown step"):
            S.step("com.x", {"op": "teleport"}, {"wait": 1})


class ReportHtmlTest(unittest.TestCase):
    def test_page_has_counts_results_and_screens(self):
        import json, tempfile, report_html
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "screens"))
            open(os.path.join(d, "screens", "1-Main.png"), "wb").write(b"\x89PNG")
            json.dump({"apk": "/x/app.apk", "package": "com.x", "mode": "smoke", "tool_version": "1.1.0",
                       "summary": {"pass": 1, "fail": 1, "warn": 0, "skip": 0},
                       "results": [{"name": "launch <Main>", "status": "PASS"},
                                   {"name": "שלום", "status": "FAIL", "stack": "boom", "category": "app"}]},
                      open(os.path.join(d, "report.json"), "w"))
            page = open(report_html.write(d), encoding="utf-8").read()
            self.assertIn("pass: 1", page); self.assertIn("fail: 1", page)
            self.assertIn("launch &lt;Main&gt;", page)          # escaped
            self.assertIn("שלום", page); self.assertIn("boom", page)
            self.assertIn("screens/1-Main.png", page)


if __name__ == "__main__":
    unittest.main()
