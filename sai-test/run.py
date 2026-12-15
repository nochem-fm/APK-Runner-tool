"""Android 4.4 (API 19) emulator: SystemAppInstaller end to end. Phase A without busybox, phase B with busybox,
a real move of KitKat Test to /system/app, the app's own reboot, then the system's view of the moved app."""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(__file__)); from ui import *
os.makedirs("shots", exist_ok=True)
print("device:", sh("getprop ro.build.version.release"), "sdk", sh("getprop ro.build.version.sdk"), "abi", sh("getprop ro.product.cpu.abi"))
print("selinux:", sh("getenforce 2>&1"), "| system mount:", sh("mount | grep ' /system '"))
# root for apps: our su (setuid root) in place of the emulator's AOSP su, which refuses app uids
adb("root"); time.sleep(3); adb("wait-for-device"); print("remount:", adb("remount"))
adb("push", "su", "/data/local/tmp/su", check=True)
print(sh("cat /data/local/tmp/su > /system/xbin/su && chown 0:0 /system/xbin/su && chmod 755 /system/xbin/su && ls -l /system/xbin/su"))
def start_su():
    print(sh("/system/xbin/su --daemon </dev/null >/dev/null 2>&1; echo started"))
    time.sleep(1); print("su check:", sh("echo id | /system/xbin/su 2>&1"))
start_su()
print("busybox before:", sh("ls /system/xbin/busybox 2>&1; ls /data/adb 2>&1"))
sh("rm -f /system/xbin/busybox; sync; mount -o remount,ro /system"); print("system ro:", sh("mount | grep ' /system '"))
print(adb("install", "-r", "SystemAppInstaller.apk")); print(adb("install", "-r", "kitkat-test.apk"))
print("kitkat before:", sh("pm path com.test.kitkat"))

print("su through the daemon:", sh("echo 'id' | /system/xbin/su 2>&1"))

# ---------- like the user's device: Android 4.4 + Magisk 22.1 (module folder + magisk -v), NO busybox on the device
sh("mount -o remount,rw /system")
sh("echo '#!/system/bin/sh' > /system/xbin/magisk; echo '[ \"$1\" = -v ] && echo 22.1:MAGISK; [ \"$1\" = -V ] && echo 22100; true' >> /system/xbin/magisk; chmod 755 /system/xbin/magisk")
sh("mkdir -p /data/adb/modules; sync; mount -o remount,ro /system")
print("magisk -v:", sh("magisk -v"))
sh("rm -f /data/local/tmp/su_count")
launch(); shot("A1_start")
w, x = wait_text(["העברה ישירה / מודול", "העברה ישירה בלבד", "מודול בלבד", "המכשיר לא נתמך"], 40)
check(w == "העברה ישירה / מודול", f"4.4 + Magisk 22.1, no busybox on the device: both methods ({w})")
check(not app_crashed(), "no crash at start (Dalvik, API 19)")
check("busybox" in sh("ls /data/data/com.noahem.systemappinstaller/files/ 2>&1"), "bundled busybox extracted to the app's files")

# module mode (it failed on the user's device: printf: not found)
tap("חיפוש"); sh("input text KitKat"); time.sleep(2)
check(tap("KitKat Test"), "KitKat Test in the list")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20)
if w == "אזהרת סיכון": tap("המשך")
w, x = wait_text(["בחר שיטת העברה"], 15); shot("B1_mode")
check(w == "בחר שיטת העברה", "asks which method")
tap("מודול Magisk")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 90); shot("B2_module_result")
print("dialog texts:", " | ".join(texts(x))[:800])
check(w == "הפעולה הושלמה" and "printf" not in x, "module mode works on 4.4 (no 'printf: not found')")
prop = sh("cat /data/adb/modules/system_app_installer/module.prop 2>&1"); print(prop)
check("id=system_app_installer" in prop and "name=System App Installer" in prop, "module.prop written correctly")
check(sh("ls /data/adb/modules/system_app_installer/system/app/ 2>&1").strip() == "com.test.kitkat.apk", "module holds system/app/com.test.kitkat.apk (flat, as 4.4 scans)")
tap("אחר כך")
n = len([l for l in sh("cat /data/local/tmp/su_count 2>/dev/null").splitlines() if l.strip()])
print("su sessions opened by the app so far:", n)
check(1 <= n <= 2, f"one root session for start + detect + module move (Magisk shows a toast per su): {n}")

# direct move of the same app (module removed, like a user who switches)
sh("rm -rf /data/adb/modules/system_app_installer")
tap("KitKat Test") or (tap("חיפוש") and sh("input text KitKat") and tap("KitKat Test"))
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20)
if w == "אזהרת סיכון": tap("המשך"); wait_text(["בחר שיטת העברה"], 15)
tap("העברה ישירה")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 90); shot("B3_result")
print("dialog texts:", " | ".join(texts(x))[:800])
check(w == "הפעולה הושלמה" and "com.test.kitkat.apk" in x, "direct move finished: " + str(w))
check(sh("ls /system/app/com.test.kitkat.apk 2>&1").endswith("com.test.kitkat.apk"), "file is /system/app/com.test.kitkat.apk")
m = sh("mount | grep ' /system '"); print("system mount after move:", m)
check(" ro," in m or ",ro," in m, "/system back to read-only")
check(not sh("ls /system/xbin/busybox 2>&1").endswith("busybox"), "the device itself still has no busybox")

# ---------- the app's own reboot button
tap("הפעל מחדש עכשיו"); time.sleep(10)
adb("wait-for-device")
for i in range(120):
    if sh("getprop sys.boot_completed") == "1": break
    time.sleep(3)
time.sleep(10); print("rebooted, boot_completed =", sh("getprop sys.boot_completed"))
adb("root"); time.sleep(3); adb("wait-for-device"); start_su()
path = sh("pm path com.test.kitkat"); print("kitkat after reboot:", path)
dp = sh("dumpsys package com.test.kitkat | grep -iE 'codePath|pkgFlags|flags='"); print(dp)
check("/system/app/" in path or "SYSTEM" in dp, "after reboot the system knows KitKat Test as a system app")
launch(); shot("C1_after_reboot")

# ---------- the new ⋮ menu (Qin 1s: system PopupMenu text was white on white)
x = dump()
more = None
for m in re.finditer(r'<node [^>]*?class="android.widget.ImageView"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
    x1, y1, x2, y2 = map(int, m.groups())
    if y2 < 200 and x1 < 200: more = ((x1 + x2) // 2, (y1 + y2) // 2); break
if more:
    sh(f"input tap {more[0]} {more[1]}"); time.sleep(1.5); shot("D1_menu")
    x = dump(); check(all(t in x for t in ["היסטוריה", "רענן", "הגדרות", "אבחון"]), "⋮ menu shows its four items")
    sh("input keyevent 4"); time.sleep(1)
else:
    check(False, "⋮ button found")

# ---------- the user's bug: move to system, reboot, then "ביטול" from history -> the app vanished
def where(): return sh("pm path com.test.kitkat") or "(not installed)"
print("before undo:", where())
sh("am start -n com.noahem.systemappinstaller/.HistoryActivity"); time.sleep(4); shot("E1_history")
x = dump(); print("history texts:", " | ".join(texts(x))[:700])
check(tap("ביטול", x), "history shows 'ביטול' for the move")
w, x = wait_text(["בטל העברה"], 15); shot("E2_confirm")
tap("בטל העברה")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה", "הוסרה מהמערכת"], 120); shot("E3_undo_result")
print("undo dialog:", " | ".join(texts(x))[:900])
print("after undo, before reboot:", where())
check("הפעולה נכשלה" not in x, "undo finished without an error")
print("dumpsys:", sh("dumpsys package com.test.kitkat | grep -iE 'codePath|pkgFlags|flags=|versionCode'"))
print("logcat PM:", adb("logcat", "-d", "-s", "PackageManager:*")[-1500:])
adb("logcat", "-c")
if not tap("הפעל מחדש עכשיו"): sh("reboot")
time.sleep(10); adb("wait-for-device")
for i in range(120):
    if sh("getprop sys.boot_completed") == "1": break
    time.sleep(3)
time.sleep(10)
path = where(); print("after undo + reboot:", path)
print("logcat PM after boot:", adb("logcat", "-d", "-s", "PackageManager:*")[-2500:])
check(path.startswith("package:/data/app/"), "after undo + reboot the app is still installed, as a user app")
check(not sh("ls /system/app/com.test.kitkat.apk 2>&1").endswith("com.test.kitkat.apk"), "and it is gone from /system/app")
check(not app_crashed(), "no crash in the whole run")
print("\n".join(["", "==== RESULT ===="] + RESULT))
log_shots()
open("result.txt", "w").write("\n".join(RESULT))
sys.exit(1 if any(r.startswith("FAIL") for r in RESULT) else 0)
