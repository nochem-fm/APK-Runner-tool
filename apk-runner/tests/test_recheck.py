import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py"))
import recheck as R

META = {"package": "com.ex", "activities": [{"name": "com.ex.Main", "exported": True},
                                            {"name": "com.ex.Inner", "exported": False}]}
ROB = {"meta": META, "results": [
    {"name": "activity .Main (exported)", "status": "FAIL", "category": "exception"},
    {"name": "activity .Inner (internal)", "status": "FAIL", "category": "exception"},
    {"name": "activity .Main (explore)", "status": "SKIP", "category": "not_run"},
    {"name": "launcher", "status": "PASS"}]}


class RecheckTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.rob = os.path.join(self.d, "rob.json"); json.dump(ROB, open(self.rob, "w"))

    def test_make_only_exported_failures(self):
        out = os.path.join(self.d, "sc.json")
        user = os.path.join(self.d, "user.json"); json.dump({"scenarios": [{"name": "mine", "steps": []}]}, open(user, "w"))
        self.assertEqual(R.make(self.rob, out, user), 1)
        sc = json.load(open(out))["scenarios"]
        self.assertEqual([s["name"] for s in sc], ["mine", "recheck: activity .Main (exported)"])
        self.assertEqual(sc[1]["steps"][0], {"op": "launch", "activity": "com.ex.Main"})

    def test_compare_verdicts(self):
        emu = os.path.join(self.d, "emu.json"); md = os.path.join(self.d, "r.md")
        json.dump({"results": [{"name": "scenario: recheck: activity .Main (exported)", "status": "PASS"}]}, open(emu, "w"))
        self.assertEqual(R.compare(self.rob, emu, md), (1, 0, 1))
        text = open(md).read()
        self.assertIn("tool: opens on the real device", text)
        self.assertIn("internal screen", text)


if __name__ == "__main__":
    unittest.main()
