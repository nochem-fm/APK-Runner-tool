"""apkrun live: the command language, the session files and the exchange with the app's side, without a JVM."""
import io, json, os, subprocess, sys, tempfile, threading, time, types, unittest
from contextlib import redirect_stdout
from unittest import mock
from helpers import load_apkrun
import live as L

A = load_apkrun()


class ParseTest(unittest.TestCase):
    def check(self, command, **step): self.assertEqual(L.parse(command), step, command)

    def test_tap(self):
        self.check("tap Save it", op="click", text="Save it")
        self.check("tap id:save", op="click", id="save")
        self.check("TAP desc:Open menu", op="click", desc="Open menu")
        self.check("tap 10, 20", op="touch", x=10, y=20)
        self.check("tap @3", op="touch", node=3)
        self.check("tap 12:30", op="click", text="12:30")   # a text with a colon is not a selector
        self.check("tap שמור", op="click", text="שמור")

    def test_gestures(self):
        self.check("press Item 3", op="long_press", find="Item 3")
        self.check("press 5,6", op="long_press", x=5, y=6)
        self.check("swipe Up", op="swipe", dir="up")
        self.check("swipe 1,2 3,4", op="swipe", x=1, y=2, x2=3, y2=4)
        self.check("swipe 1,2 to 3,4", op="swipe", x=1, y=2, x2=3, y2=4)

    def test_text(self):
        self.check("type hello  there", op="type", value="hello  there")
        self.check("set id:name = a=b", op="set_text", id="name", value="a=b")
        self.check("set id:name =", op="set_text", id="name", value="")

    def test_rest(self):
        self.check("back", op="back_press"); self.check("shot", op="screenshot"); self.check("shot home", op="screenshot", name="home")
        self.check("log", op="log", contains=""); self.check("wait 500", op="wait", ms=500)
        self.check('{"op":"sim_network","type":"none"}', op="sim_network", type="none")

    def test_mistakes(self):
        for bad in ("", "tap", "fly", "fly home", "swipe sideways", "wait soon", "set name", "back now", "{bad", '{"x":1}', '{"op":"live"}', '{"op":"quit"}'):
            with self.assertRaises(ValueError, msg=bad): L.parse(bad)


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(); self.A = types.SimpleNamespace(HOME=self.home, ROOT=A.ROOT)

    def session(self, name, running=True):
        d = os.path.join(self.home, "live", name); os.makedirs(d)
        # a stand-in background process that, like the real one, has the session folder on its command line
        pid = 0
        if running:
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", d]); pid = p.pid
            self.addCleanup(p.wait); self.addCleanup(p.kill)
            end = time.time() + 10
            while not L.alive(d) and time.time() < end:   # until exec has replaced the forked copy
                L.write(os.path.join(d, "session.json"), {"args": {"out": self.home}, "pid": pid}); time.sleep(0.02)
        L.write(os.path.join(d, "session.json"), {"args": {"out": self.home}, "pid": pid})
        return d

    def test_alive(self):
        d = self.session("a"); self.assertTrue(L.alive(d))
        L.write(os.path.join(d, "session.json"), {"args": {}, "pid": os.getpid()})   # the pid now belongs to another program
        self.assertFalse(L.alive(d))
        self.assertFalse(L.alive(self.session("b", running=False)))

    def test_pick(self):
        with self.assertRaises(SystemExit): L.pick(self.A, None)
        a = self.session("a"); self.session("old", running=False)
        self.assertEqual(L.pick(self.A, None), a)
        self.session("b")
        with self.assertRaises(SystemExit) as e: L.pick(self.A, None)
        self.assertIn("a, b", str(e.exception))
        self.assertEqual(L.pick(self.A, "a"), a)
        with self.assertRaises(SystemExit): L.pick(self.A, "missing")

    def app(self, d, replies):
        """plays the harness: answers cmd-1, cmd-2 ..."""
        def run():
            for n, r in enumerate(replies, 1):
                while not os.path.exists(os.path.join(d, f"cmd-{n}.json")): time.sleep(0.005)
                L.write(os.path.join(d, f"reply-{n}.json"), r)
        t = threading.Thread(target=run, daemon=True); t.start(); return t

    def do(self, *cmds):
        b = io.StringIO()
        with redirect_stdout(b): rc = L.do(self.A, types.SimpleNamespace(commands=list(cmds), session=None, timeout=5))
        return rc, b.getvalue()

    def test_do_in_order_and_stop_at_failure(self):
        d = self.session("a"); open(os.path.join(d, "ready"), "w").close()
        self.app(d, [{"ok": True, "ms": 4, "appeared": ["Saved"]}, {"ok": False, "error": "nothing here"}])
        rc, out = self.do("tap Save", "tap X", "tap never")
        self.assertEqual(rc, 1); self.assertIn("new on the screen: Saved", out); self.assertIn("nothing here", out)
        self.assertEqual(L.read(os.path.join(d, "cmd-1.json")), {"op": "click", "text": "Save"})
        self.assertFalse(os.path.exists(os.path.join(d, "cmd-3.json")))

    def test_mistake_runs_nothing(self):
        d = self.session("a"); open(os.path.join(d, "ready"), "w").close()
        with self.assertRaises(SystemExit): self.do("tap Save", "fly")
        self.assertFalse(os.path.exists(os.path.join(d, "cmd-1.json")))

    def test_no_answer(self):
        d = self.session("a")
        self.assertIn("no answer", L.send(d, {"op": "screen"}, 0.1)["error"])
        self.assertIn("busy", L.send(d, {"op": "screen"}, 0.1)["error"])   # the first one is still unanswered
        self.assertFalse(os.path.exists(os.path.join(d, "cmd-2.json")))

    def test_ended_session(self):
        self.assertIsNone(L.send(self.session("gone", running=False), {"op": "screen"}, 5))


class CommandLineTest(unittest.TestCase):
    def test_reaches_live(self):
        seen = []
        with mock.patch.dict(sys.modules, {A.__name__: A}), mock.patch.object(L, "main", lambda mod, a: seen.append((a.lcmd, a.commands, a.session)) or 0), \
             mock.patch.object(sys, "argv", ["apkrun", "live", "do", "-s", "x", "tap Save", "shot"]):
            try: A.main()
            except SystemExit: pass
        self.assertEqual(seen, [("do", ["tap Save", "shot"], "x")])


if __name__ == "__main__": unittest.main()
