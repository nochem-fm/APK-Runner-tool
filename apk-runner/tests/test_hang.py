import unittest
from helpers import load_apkrun

A = load_apkrun()

def dump(state, *frames, name="SDK 34 Main Thread", other=""):
    body = "".join(f"\tat {f}\n" for f in frames)
    return ("noise\nFull thread dump OpenJDK 64-Bit Server VM:\n\n"
            '"main" #1 prio=5 waiting on condition\n   java.lang.Thread.State: WAITING (parking)\n\tat jdk.internal.misc.Unsafe.park(java.base@21/Native Method)\n\n'
            f'"{name}" #23 prio=5 waiting\n   java.lang.Thread.State: {state}\n{body}\n' + other + "JNI global refs: 10\n")


class HangWhereTest(unittest.TestCase):
    def test_sleep_in_app_code(self):
        w = A.hang_where(dump("TIMED_WAITING (sleeping)", "java.lang.Thread.sleep0(java.base@21/Native Method)",
                              "java.lang.Thread.sleep(java.base@21/Thread.java:509)", "com.qin.irgonit.MainActivity.onCreate(Unknown Source)",
                              "android.app.Activity.performCreate(Activity.java:8595)"))
        self.assertIn("sleeps", w)
        self.assertIn("in com.qin.irgonit.MainActivity.onCreate", w)
        self.assertIn("at java.lang.Thread.sleep(Thread.java:509)", w)

    def test_lock_and_other_thread(self):
        other = ('"pool-1-thread-1" #30 prio=5\n   java.lang.Thread.State: RUNNABLE\n'
                 "\tat com.example.Worker.run(Worker.java:12)\n\n")
        w = A.hang_where(dump("WAITING (parking)", "jdk.internal.misc.Unsafe.park(java.base@21/Native Method)",
                              "java.util.concurrent.FutureTask.get(java.base@21/FutureTask.java:191)", "com.example.Main.onResume(Main.java:40)",
                              other=other))
        self.assertIn("another thread or a lock", w)
        self.assertIn("other thread 'pool-1-thread-1' (RUNNABLE) is in com.example.Worker.run", w)

    def test_network(self):
        w = A.hang_where(dump("RUNNABLE", "sun.nio.ch.Net.connect0(Native Method)", "sun.nio.ch.Net.connect(Net.java:589)",
                              "okhttp3.internal.connection.RealConnection.connect(RealConnection.java:1)"))
        self.assertIn("network", w)
        self.assertIn("okhttp3", w)

    def test_no_dump(self):
        self.assertEqual(A.hang_where("no dump here"), "")


if __name__ == "__main__":
    unittest.main()
