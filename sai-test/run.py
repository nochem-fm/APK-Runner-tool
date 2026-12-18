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

def kpath():
    return [l for l in sh("pm path com.test.kitkat").splitlines() if l.startswith("package:")]
def pmlog(tag):
    lines = [l for l in adb("logcat", "-d", "-s", "PackageManager:*").splitlines() if "kitkat" in l.lower()]
    print(f"logcat PackageManager ({tag}):\n" + "\n".join(lines[-25:])); adb("logcat", "-c")
def reboot_wait(tap_button=True):
    if not (tap_button and tap("הפעל מחדש עכשיו")): sh("reboot")
    time.sleep(10); adb("wait-for-device")
    for i in range(120):
        if sh("getprop sys.boot_completed") == "1": break
        time.sleep(3)
    time.sleep(10); adb("root"); time.sleep(3); adb("wait-for-device"); start_su()
MARK = "/data/data/com.test.kitkat/sai_marker"
def mark(): sh(f"echo keep-me > {MARK}")
def marked(): return sh(f"cat {MARK} 2>&1") == "keep-me"
def undo_from_history(tag):
    sh("am start -n com.noahem.systemappinstaller/.HistoryActivity"); time.sleep(4); shot(tag + "1_history")
    x = dump(); print("history:", " | ".join(texts(x))[:600])
    if not tap("ביטול", x): return None, x
    w, x = wait_text(["בטל העברה"], 15); shot(tag + "2_confirm")
    tap("בטל העברה")
    w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 120); shot(tag + "3_result")
    print("undo dialog:", " | ".join(texts(x))[:900])
    return w, x

print("right after the direct move (before reboot):", kpath()); mark(); pmlog("move")

# ---------- the app's own reboot button
reboot_wait()
print("rebooted, boot_completed =", sh("getprop sys.boot_completed"))
path = sh("pm path com.test.kitkat"); print("kitkat after reboot:", kpath())
dp = sh("dumpsys package com.test.kitkat | grep -iE 'codePath|pkgFlags|flags='"); print(dp)
check("/system/app/" in path or "SYSTEM" in dp, "after reboot the system knows KitKat Test as a system app")
check(marked(), "app data kept through the move")
pmlog("boot after move")
launch(); shot("C1_after_reboot")

# ---------- the new ⋮ menu (Qin 1s: the system PopupMenu text was white on white) - see the screenshot
x = dump()
for m in re.finditer(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
    x1, y1, x2, y2 = map(int, m.groups())
    if y2 < 120 and x2 < 120 and x2 - x1 < 120:
        sh(f"input tap {(x1+x2)//2} {(y1+y2)//2}"); break
time.sleep(1.5); shot("D1_menu"); sh("input keyevent 4"); time.sleep(1)

# ---------- the user's bug: move -> reboot -> "ביטול" in history -> app gone from the device
w, x = undo_from_history("E")
check(w is not None, "history shows 'ביטול' after reboot (4.4 keeps a flat .apk, not a folder)")
check(w == "הפעולה הושלמה", f"undo after reboot finished: {w}")
p = kpath(); print("after undo, before reboot:", p, "| system file:", sh("ls /system/app/com.test.kitkat.apk 2>&1"))
check(any("/data/app/" in l for l in p), "right after undo the app is installed as a user app")
check(marked(), "and its data is still there")
pmlog("undo")
reboot_wait()
p = kpath(); print("after undo + reboot:", p); pmlog("boot after undo")
check(any("/data/app/" in l for l in p), "after undo + reboot the app is still installed, as a user app")
check(not sh("ls /system/app/com.test.kitkat.apk 2>&1").endswith("com.test.kitkat.apk"), "and it is gone from /system/app")
check(marked(), "data survived the whole round trip")

# ---------- undo BEFORE rebooting (status "ממתין להפעלה מחדש")
launch(); time.sleep(3)
tap("חיפוש"); sh("input text KitKat"); time.sleep(2)
tap("KitKat Test")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20)
if w == "אזהרת סיכון": tap("המשך"); wait_text(["בחר שיטת העברה"], 15)
tap("העברה ישירה")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 90); shot("F0_move2")
check(w == "הפעולה הושלמה", "second direct move (KitKat listed again after the undo)")
tap("אחר כך")
print("after the second move:", kpath()); pmlog("move 2")
w, x = undo_from_history("F")
check(w == "הפעולה הושלמה", f"undo before reboot finished: {w}")
p = kpath(); print("after undo (no reboot):", p)
check(any("/data/app/" in l for l in p) and marked(), "still installed with its data right after")
pmlog("undo 2")
reboot_wait()
p = kpath(); print("after undo-before-reboot + reboot:", p); pmlog("boot after undo 2")
check(any("/data/app/" in l for l in p) and marked(), "after reboot: still a user app, data kept")
check(not sh("ls /system/app/com.test.kitkat.apk 2>&1").endswith("com.test.kitkat.apk"), "nothing left in /system/app")

# ---------- keypad devices + small screen like the Qin 1s (480x640, xhdpi)
def key(*names):
    for n in names: sh(f"input keyevent {n}"); time.sleep(0.8)
def focused(x):
    m = re.search(r'<node [^>]*?text="([^"]*)"[^>]*?focused="true"[^>]*?bounds="([^"]*)"', x)
    return (m.group(1), m.group(2)) if m else None
sh("wm size 480x640"); sh("wm density 320"); time.sleep(3)
launch(); wait_text(["KitKat Test"], 30); shot("K0_small")
x = dump()
more = None
for m in re.finditer(r'<node [^>]*?content-desc="תפריט"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
    x1, y1, x2, y2 = map(int, m.groups()); more = ((x1 + x2) // 2, (y1 + y2) // 2)
check(more is not None, "⋮ has a content description (and is found)")
if more: sh(f"input tap {more[0]} {more[1]}"); time.sleep(1.5)
shot("K1_menu_touch"); x = dump()
check(all(t in x for t in ["היסטוריה", "רענן", "הגדרות", "אבחון"]), "touch: ⋮ menu shows its four items")
key("KEYCODE_BACK")
for m in re.finditer(r'<node [^>]*?content-desc="מיון"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', dump()):
    x1, y1, x2, y2 = map(int, m.groups()); sh(f"input tap {(x1+x2)//2} {(y1+y2)//2}"); time.sleep(1.5)
shot("K2_sort_touch"); key("KEYCODE_BACK")
# the method dialog: two separate cards
launch(); wait_text(["KitKat Test"], 30); tap("KitKat Test")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20)
if w == "אזהרת סיכון": tap("המשך"); w, x = wait_text(["בחר שיטת העברה"], 15)
shot("M1_mode_cards")
check("העברה ישירה" in x and "מודול Magisk" in x and "או" in texts(x), "method dialog: two cards with 'או' between them")
key("KEYCODE_DPAD_DOWN"); shot("M2_mode_focus1"); key("KEYCODE_DPAD_DOWN"); shot("M3_mode_focus2")
key("KEYCODE_BACK"); time.sleep(1)

# keys only from here
launch(); wait_text(["KitKat Test"], 30)
key("KEYCODE_MENU"); shot("K3_menu_key"); x = dump()
check(all(t in x for t in ["היסטוריה", "רענן", "הגדרות", "אבחון"]), "menu key opens the ⋮ menu")
key("KEYCODE_DPAD_CENTER"); time.sleep(3); x = dump(); shot("K4_history_by_keys")
check("בטל העברה" in x or "ביטול" in x or "הסר רשומה" in x or "אין עדיין" in x or "היסטוריה" in x and "KitKat" in x, "menu key + center opened History")
key("KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN"); shot("K5_history_focus")
key("KEYCODE_BACK"); time.sleep(1)
key("KEYCODE_DPAD_DOWN"); shot("K6_main_focus1")
key("KEYCODE_DPAD_DOWN"); shot("K7_main_focus2")
key("KEYCODE_DPAD_DOWN"); shot("K8_main_focus3")
key("KEYCODE_DPAD_UP", "KEYCODE_DPAD_UP", "KEYCODE_DPAD_UP", "KEYCODE_DPAD_UP"); shot("K9_top")
# into the list and open the first app with center
for i in range(6):
    x = dump()
    if re.search(r'class="android.widget.ListView"[^>]*?focused="true"', x): break
    key("KEYCODE_DPAD_DOWN")
shot("K10_list_focus")
key("KEYCODE_DPAD_CENTER")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20); shot("K11_dialog_by_keys")
check(w is not None, f"center on a list row opens the move flow ({w})")
key("KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN"); shot("K12_dialog_focus")
key("KEYCODE_BACK"); time.sleep(1)
# settings by keys
key("KEYCODE_MENU", "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_CENTER"); time.sleep(2)
x = dump(); check("מצב העברה" in x or "שיטת העברה" in x or "הגדרות" in x, "menu key + down down + center opened Settings")
key("KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN"); shot("K13_settings_focus")
key("KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN"); shot("K14_settings_focus2")
key("KEYCODE_BACK")
# typing a letter anywhere starts a search
launch(); wait_text(["KitKat Test"], 30); key("KEYCODE_DPAD_DOWN"); sh("input text kit"); time.sleep(2); x = dump(); shot("K15_type_to_search")
check("KitKat Test" in x and "API Demos" not in x, "typing letters from the list filters it")
sh("wm size reset"); sh("wm density reset")

check(not app_crashed(), "no crash in the whole run")
print("\n".join(["", "==== RESULT ===="] + RESULT))
log_shots()
open("result.txt", "w").write("\n".join(RESULT))
sys.exit(1 if any(r.startswith("FAIL") for r in RESULT) else 0)
