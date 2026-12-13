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

# ---------- phase A: no busybox, no Magisk -> "not supported" + send diagnosis
launch(); shot("A1_start")
w, x = wait_text(["המכשיר לא נתמך", "העברה ישירה"], 40)
check(w == "המכשיר לא נתמך", "4.4 without busybox: app says the device is not supported")
check("busybox" in x, "the reason mentions busybox")
check("FATAL EXCEPTION" not in adb("logcat", "-d", "-s", "AndroidRuntime:E"), "no crash at start (Dalvik, API 19)")
tap("סגור"); time.sleep(1)
tap("שיטת העברה") or None
# settings + history screens must open on 4.4 (PNG icons, no vectors)
sh("am start -n com.noahem.systemappinstaller/.SettingsActivity"); time.sleep(4); shot("A2_settings")
x = dump(); check("מיקום ההעברה" in x and "זמין מאנדרואיד 5" in x, "settings open; phone-lock auth shows 'from Android 5'")
sh("am start -n com.noahem.systemappinstaller/.HistoryActivity"); time.sleep(3); shot("A3_history")
check("FATAL EXCEPTION" not in adb("logcat", "-d", "-s", "AndroidRuntime:E"), "settings and history open without a crash")

# ---------- phase B: busybox like Magisk / BusyBox app would provide
sh("mount -o remount,rw /system"); adb("push", "busybox", "/data/local/tmp/busybox", check=True)
print(sh("cat /data/local/tmp/busybox > /system/xbin/busybox && chmod 755 /system/xbin/busybox && ls -l /system/xbin/busybox"))
sh("sync; mount -o remount,ro /system"); print("system ro again:", sh("mount | grep ' /system '"))
adb("logcat", "-c")
launch(); w, x = wait_text(["העברה ישירה בלבד", "המכשיר לא נתמך"], 40); shot("B1_start")
check(w == "העברה ישירה בלבד", f"with busybox: direct move detected ({w})")
# find it with the app's search box (the list is longer than the screen)
tap("חיפוש"); sh("input text KitKat"); time.sleep(2); shot("B1b_search")
ok = tap("KitKat Test"); check(ok, "KitKat Test is in the app list (search)")
w, x = wait_text(["אזהרת סיכון", "הפעולה הושלמה", "הפעולה נכשלה"], 20)
if w == "אזהרת סיכון": shot("B2_risk"); tap("המשך")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 90); shot("B3_result")
print("dialog texts:", " | ".join(texts(x))[:1500])
check(w == "הפעולה הושלמה" and "com.test.kitkat.apk" in x, "move finished: " + str(w))
print("on disk:", sh("ls -l /system/app/com.test.kitkat.apk /system/app/com.test.kitkat 2>&1"))
print("system mount after move:", sh("mount | grep ' /system '"))
check(sh("ls /system/app/com.test.kitkat.apk 2>&1").endswith("com.test.kitkat.apk"), "file is /system/app/com.test.kitkat.apk (flat, as 4.4 scans)")
check(" ro," in sh("mount | grep ' /system '") or ",ro" in sh("mount | grep ' /system '") or " ro " in sh("mount | grep ' /system '"), "/system back to read-only")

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
check("FATAL EXCEPTION" not in adb("logcat", "-d", "-s", "AndroidRuntime:E"), "no crash in the whole run")
print("\n".join(["", "==== RESULT ===="] + RESULT))
log_shots()
open("result.txt", "w").write("\n".join(RESULT))
sys.exit(1 if any(r.startswith("FAIL") for r in RESULT) else 0)
