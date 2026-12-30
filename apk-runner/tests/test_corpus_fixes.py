"""Tool fixes from the F-Droid corpus runs of 2026-12-13..15 that can be checked without a JVM or an emulator."""
import os, tempfile, unittest, zipfile
from unittest import mock
from helpers import load_apkrun
import android_emu as E

A = load_apkrun()


class JavaServicesTest(unittest.TestCase):
    def test_copied_and_relocated(self):
        d = tempfile.mkdtemp()
        apk, jar = os.path.join(d, "a.apk"), os.path.join(d, "app.jar")
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("classes.dex", b"")
            z.writestr("META-INF/services/kotlinx.coroutines.internal.MainDispatcherFactory",
                       "# comment\nkotlinx.coroutines.android.AndroidDispatcherFactory\n")
            z.writestr("META-INF/services/kotlin.Plugin", "kotlin.Impl\n")
        with zipfile.ZipFile(jar, "w") as z:
            z.writestr("kotlinx/coroutines/android/AndroidDispatcherFactory.class", b"")
            z.writestr("apkrun_relocated/kotlin/Plugin.class", b"")
            z.writestr("apkrun_relocated/kotlin/Impl.class", b"")
        self.assertEqual(A.copy_java_services(apk, jar), 2)
        with zipfile.ZipFile(jar) as z:
            self.assertIn("kotlinx.coroutines.android.AndroidDispatcherFactory",
                          z.read("META-INF/services/kotlinx.coroutines.internal.MainDispatcherFactory").decode())
            # a class JarFix moved is named under its new place, in the file name and in the body
            self.assertEqual(z.read("META-INF/services/apkrun_relocated.kotlin.Plugin").decode().strip(), "apkrun_relocated.kotlin.Impl")
        self.assertEqual(A.copy_java_services(apk, jar), 0)   # already there: not added twice


class JunitFailureTest(unittest.TestCase):
    OUT = ("1) run[app_start](apkrun.Harness)\njava.lang.RuntimeException: boom\n\tat x.y(Z.java:1)\n"
           "2) [activity .Main]\njava.lang.IllegalStateException: other\n\nFAILURES!!!\nTests run: 2")

    def test_both_formats(self):
        self.assertIn("boom", A.junit_failure(self.OUT, "app_start"))
        self.assertNotIn("other", A.junit_failure(self.OUT, "app_start"))
        self.assertIn("other", A.junit_failure(self.OUT, "activity .Main"))
        self.assertEqual(A.junit_failure(self.OUT, "missing"), "")


class ArtInternalTest(unittest.TestCase):
    def test_hidden_api_bypass_is_a_simulator_limit(self):
        st = ("java.lang.NoClassDefFoundError: Could not initialize class d62\n\tat com.merxury.blocker.BlockerApplication.onCreate(Unknown Source)\n"
              "Caused by: java.lang.ExceptionInInitializerError\nCaused by: java.lang.NoSuchMethodException: sun.misc.Unsafe.getUnsafe()\n")
        sc = [{"name": "app_start", "steps": []}]
        rs = [{"status": "FAIL", "category": "app_start", "stack": st}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("WARN", "simulator-limit"))

    def test_plain_app_crash_untouched(self):
        sc = [{"name": "app_start", "steps": []}]
        rs = [{"status": "FAIL", "category": "app_start", "stack": "java.lang.NullPointerException\n\tat com.x.App.onCreate(Unknown Source)\n"}]
        A.out_of_context(sc, rs)
        self.assertEqual(rs[0]["status"], "FAIL")


class AppPidTest(unittest.TestCase):
    EV = ("12-14 10:00:01 I am_proc_start: [0,4321,10123,com.rootmyandroid,top-activity,{com.rootmyandroid/com.rootmyandroid.Main}]\n"
          "12-14 10:00:09 I am_proc_died: [0,1111,com.other,0,2]\n")

    def test_parse_events(self):
        self.assertEqual(E.proc_starts(self.EV, "com.rootmyandroid"), ["4321"])
        self.assertEqual(E.proc_end(self.EV, "com.rootmyandroid"), "")
        self.assertIn("com.other", E.proc_end(self.EV, "com.other"))

    def test_pid_from_events_when_pidof_and_ps_miss(self):
        def adb(*a, **k):
            if a[:2] == ("shell", "pidof"): return 1, ""
            if a[0] == "shell" and a[1].startswith("ps "): return 0, "PID NAME ARGS\n1 init /init\n"
            if a[0] == "shell" and "/proc/4321" in a[1]: return 0, "yes\n"
            return 0, self.EV
        with mock.patch.object(E, "adb", adb):
            self.assertEqual(E.app_pid("com.rootmyandroid", ("logcat", "-b", "events", "-d")), "4321")
            self.assertEqual(E.app_pid("com.rootmyandroid"), "")   # without the events log: not found

    def test_pid_from_ps(self):
        def adb(*a, **k):
            if a[:2] == ("shell", "pidof"): return 0, ""
            return 0, "PID NAME ARGS\n77 com.rootmyandroid com.rootmyandroid\n"
        with mock.patch.object(E, "adb", adb):
            self.assertEqual(E.app_pid("com.rootmyandroid"), "77")


if __name__ == "__main__":
    unittest.main()


class HarnessFirstTest(unittest.TestCase):
    """2026-12-17 fixes: any shipped gson class (One List ships TypeToken without JsonReader) puts the harness's gson first"""
    def jar(self, *names):
        d = tempfile.mkdtemp(); j = os.path.join(d, "app.jar")
        with zipfile.ZipFile(j, "w") as z:
            for n in names: z.writestr(n, b"")
        return j

    def test_shrunk_gson_and_guava(self):
        libs = ["/x/gson-2.15.0.jar", "/x/guava-33.4.jar", "/x/failureaccess-1.0.2.jar", "/x/junit-4.13.2.jar"]
        with mock.patch.object(A, "cp_libs", return_value=libs):
            self.assertEqual(A.harness_first(self.jar("com/google/gson/reflect/TypeToken.class")), ["/x/gson-2.15.0.jar"])
            self.assertEqual(A.harness_first(self.jar("com/google/common/base/Preconditions.class")),
                             ["/x/guava-33.4.jar", "/x/failureaccess-1.0.2.jar"])
            self.assertEqual(A.harness_first(self.jar("com/example/Main.class", "com/google/gson/README.txt")), [])


class WithCausesTest(unittest.TestCase):
    def test_cause_past_the_cut_is_kept(self):
        st = "java.lang.ExceptionInInitializerError\n" + "\tat java.x(X.java:1)\n" * 200 + "Caused by: java.lang.RuntimeException: boom\n\tat a.B.c(B.java:1)\n"
        r = A.with_causes(st)
        self.assertIn("Caused by: java.lang.RuntimeException: boom", r)
        self.assertEqual(A.with_causes("short"), "short")


class OutsideSandboxTest(unittest.TestCase):
    def test_stub_from_jul_handler_is_a_simulator_limit(self):
        st = ("java.lang.ExceptionInInitializerError\n\tat java.logging/java.util.logging.LogManager.createLoggerHandlers(LogManager.java:1005)\n"
              "Caused by: java.lang.RuntimeException: Stub!\n\tat android.util.Log.println(Log.java:58)\n")
        sc = [{"name": "app_start", "steps": []}]
        rs = [{"status": "FAIL", "category": "app_start", "stack": st}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("WARN", "simulator-limit"))


class Nightly1223Test(unittest.TestCase):
    """2026-12-23 fixes: androidx.test first, the APK's Java resources in the jar"""
    def test_shrunk_androidx_test_puts_monitor_first(self):
        d = tempfile.mkdtemp(); j = os.path.join(d, "app.jar")
        with zipfile.ZipFile(j, "w") as z: z.writestr("androidx/test/internal/util/Checks.class", b"")
        libs = ["/x/libs/junit-4.13.2.jar", "/x/aar/monitor-1.8.0.jar", "/x/aar/runner-1.7.0.jar", "/x/aar/espresso-core-3.7.0.jar"]
        with mock.patch.object(A, "cp_libs", return_value=libs):
            self.assertEqual(A.harness_first(j), ["/x/aar/monitor-1.8.0.jar", "/x/aar/runner-1.7.0.jar"])

    def test_java_resources_copied(self):
        d = tempfile.mkdtemp(); apk, jar = os.path.join(d, "a.apk"), os.path.join(d, "app.jar")
        with zipfile.ZipFile(apk, "w") as z:
            for n in ("classes.dex", "AndroidManifest.xml", "resources.arsc", "res/layout/a.xml", "assets/x", "lib/arm64-v8a/a.so",
                      "META-INF/CERT.SF", "kotlin/kotlin.kotlin_builtins", "org/threeten/bp/TZDB.dat", "DebugProbesKt.bin"):
                z.writestr(n, b"x")
        with zipfile.ZipFile(jar, "w") as z: z.writestr("a/B.class", b"")
        self.assertEqual(A.copy_java_resources(apk, jar), 2)
        with zipfile.ZipFile(jar) as z:
            self.assertEqual(sorted(z.namelist()), ["DebugProbesKt.bin", "a/B.class", "org/threeten/bp/TZDB.dat"])
        self.assertEqual(A.copy_java_resources(apk, jar), 0)


class DisabledAbstractTest(unittest.TestCase):
    def test_abstract_disabled_receiver_is_declaration_only(self):
        sc = [{"name": "receiver x.Gate (no-action)", "steps": [], "_disabled": True}]
        rs = [{"status": "FAIL", "category": "exception", "stack": "java.lang.InstantiationException\n\tat a.b(C.java:1)\n"}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("SKIP", "declaration-only"))


class Nightly1227Test(unittest.TestCase):
    """2026-12-27 fixes: components whose class is in no dex, androidx.webkit features"""
    def test_absent_component_is_declaration_only(self):
        meta = {"package": "a.b", "launcher": None, "activities": [{"name": "x.Preview", "exported": True, "filters": []}],
                "services": [], "receivers": [], "providers": [], "absent_components": ["x.Preview"]}
        sc = [s for s in A.smoke_scenarios(meta) if s["name"].startswith("activity")]
        self.assertTrue(sc[0].get("_absent"))
        rs = [{"status": "WARN", "category": "simulator-limit", "stack": "java.lang.IllegalStateException: class not found in app code: x.Preview"}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("SKIP", "declaration-only"))

    def test_webview_apk_feature_is_a_simulator_limit(self):
        sc = [{"name": "activity .Browser (exported)", "steps": []}]
        rs = [{"status": "FAIL", "category": "exception", "stack": "java.lang.UnsupportedOperationException: This method is not "
               "supported by the current version of the framework and the current WebView APK\n\tat q8.l(Unknown Source)\n"}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("WARN", "simulator-limit"))


class Nightly1229Test(unittest.TestCase):
    """2026-12-29 fixes: an internal service started with an empty Intent"""
    def test_internal_service_is_out_of_context(self):
        meta = {"package": "a.b", "launcher": None, "activities": [], "receivers": [], "providers": [],
                "services": [{"name": "x.task.Cache", "exported": False, "filters": []},
                             {"name": "x.Open", "exported": True, "filters": []}]}
        sc = [s for s in A.smoke_scenarios(meta) if s["name"].startswith("service")]
        self.assertEqual([s.get("_internal") for s in sc], [True, False])
        st = "java.lang.IllegalArgumentException: Invalid parameters\n\tat x.task.Cache.onStartCommand(Unknown Source)\n"
        rs = [{"status": "FAIL", "category": "exception", "stack": st}, {"status": "FAIL", "category": "exception", "stack": st}]
        A.out_of_context(sc, rs)
        self.assertEqual([(r["status"], r["category"]) for r in rs], [("WARN", "launched-out-of-context"), ("FAIL", "exception")])


class Nightly1230Test(unittest.TestCase):
    """2026-12-30 fixes: a service class with no constructor without arguments"""
    def test_no_default_constructor_is_not_a_tool_suspect(self):
        sc = [{"name": "service .utils.GPSService", "steps": [{"op": "start_service", "service": "a.b.utils.GPSService"}], "_internal": False}]
        rs = [{"status": "WARN", "category": "simulator-limit", "stack": "java.lang.IllegalStateException: apkrun: no-default-constructor: "
               "a.b.utils.GPSService has no constructor without arguments and the app has no AppComponentFactory\n\tat apkrun.Harness.startService(Harness.java:1)\n"}]
        A.out_of_context(sc, rs)
        self.assertEqual((rs[0]["status"], rs[0]["category"]), ("WARN", "no-default-constructor"))

    def test_soloader_dso_not_found_is_native(self):
        sc = [{"name": "app_start (Application.onCreate)", "steps": []}, {"name": "activity .MainActivity (exported, LAUNCHER)", "steps": []}]
        st = ("Application.onCreate threw before the scenario could run\nCaused by: java.lang.ExceptionInInitializerError: Exception ee1: "
              "couldn't find DSO to load: libreactnative.so\n\texisting SO sources:\n")
        rs = [{"status": "FAIL", "category": "app_start", "stack": st}, {"status": "FAIL", "category": "app_start", "stack": st}]
        A.out_of_context(sc, rs)
        self.assertEqual([(r["status"], r["category"]) for r in rs], [("SKIP", "native")] * 2)
        self.assertIn("libreactnative.so", rs[0]["stack"].splitlines()[0])
