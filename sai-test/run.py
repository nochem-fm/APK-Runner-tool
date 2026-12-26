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
def by_desc(desc, x=None):
    x = x or dump()
    m = re.search(r'<node [^>]*?content-desc="' + desc + r'"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
    if not m: return None
    x1, y1, x2, y2 = map(int, m.groups()); return (x1 + x2) // 2, (y1 + y2) // 2
def focused_has(text):
    """is the focused view (or a view inside it) showing exactly this text?"""
    x = dump()
    m = re.search(r'<node [^>]*?focused="true"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
    if not m: return False
    fx1, fy1, fx2, fy2 = map(int, m.groups())
    for t in re.finditer(r'<node [^>]*?text="([^"]*)"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x):
        if not t.group(1).startswith(text): continue
        x1, y1, x2, y2 = map(int, t.groups()[1:])
        if fx1 <= (x1 + x2) // 2 <= fx2 and fy1 <= (y1 + y2) // 2 <= fy2:
            print(f"focus on {text!r}: focused [{fx1},{fy1}][{fx2},{fy2}] text at [{x1},{y1}][{x2},{y2}]"); return True
    return False
def focus_to(text, tries=25):
    for i in range(tries):
        key("KEYCODE_DPAD_DOWN")
        if focused_has(text): return True
    return False
sh("wm size 480x640"); sh("wm density 320"); time.sleep(3)
launch(); wait_text(["KitKat Test"], 30); shot("K0_small")
x = dump()
check(by_desc("רענן", x) is not None and by_desc("תפריט", x) is not None, "refresh icon next to ⋮ (both found)")
p = by_desc("תפריט", x)
if p: sh(f"input tap {p[0]} {p[1]}"); time.sleep(2)
x = dump(); shot("K1_menu_screen")
check("תפריט" in x and "הגדרות" in x, "⋮ opens the menu screen (sections below the fold are not in a 4.4 dump)")
key("KEYCODE_BACK")
p = by_desc("מיון")
if p: sh(f"input tap {p[0]} {p[1]}"); time.sleep(1.5)
x = dump(); shot("K2_sort_dialog")
check("שם (ת-א)" in x and "חדש לישן" in x, "sort opens a list dialog")
key("KEYCODE_BACK")

# the method dialog: two separate cards
launch(); time.sleep(2); key("KEYCODE_DPAD_DOWN"); sh("input text kit"); time.sleep(2); tap("KitKat Test")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 20)
if w == "אזהרת סיכון": tap("המשך"); w, x = wait_text(["בחר שיטת העברה"], 15)
shot("M1_mode_cards")
check("העברה ישירה" in x and "מודול Magisk" in x and "או" in texts(x), "method dialog: two cards with 'או' between them")
key("KEYCODE_DPAD_DOWN"); shot("M2_mode_focus1")
key("KEYCODE_BACK"); time.sleep(1)

# keys only from here: menu key -> menu screen, open history and diagnosis with arrows + center
launch(); wait_text(["KitKat Test"], 30)
key("KEYCODE_MENU"); time.sleep(1.5); x = dump(); shot("K3_menu_by_key")
check("תפריט" in x and "הגדרות" in x, "menu key opens the menu screen")
ok = focus_to("היסטוריה"); shot("K4_focus_history")
check(ok, "arrows reach the 'היסטוריה' header")
key("KEYCODE_DPAD_CENTER"); time.sleep(3); x = dump(); shot("K5_history_open")
check("▲" in x and "▼" not in [t for t in texts(x)][:0] and focused_has("היסטוריה"), "center opens the history section (▲)")
ok = focus_to("אבחון", 40); shot("K6a_focus_diag"); key("KEYCODE_DPAD_CENTER"); time.sleep(2); x = dump(); shot("K6b_diag_open")
print("after center on אבחון:", " | ".join(texts(x)))
check(ok, "arrows reach the 'אבחון' header")
ok = focus_to("הרץ אבחון", 6); shot("K6_focus_run_diag")
key("KEYCODE_DPAD_CENTER")
w, x = wait_text(["שלח למפתח"], 60); shot("K7_diag_results")
check(w is not None and "נתמכת" in x, "diagnosis runs by keys and shows its results in the section")
key("KEYCODE_BACK"); time.sleep(1)
key("KEYCODE_DPAD_DOWN", "KEYCODE_DPAD_DOWN"); shot("K8_main_focus")

# typing a letter anywhere starts a search
launch(); wait_text(["KitKat Test"], 30); key("KEYCODE_DPAD_DOWN"); sh("input text kit"); time.sleep(2); x = dump(); shot("K15_type_to_search")
check("KitKat Test" in x and "API Demos" not in x, "typing letters from the list filters it")
sh("wm size reset"); sh("wm density reset")

# ---------- Qin 1s: 240x320, and a ROM whose dialog theme is dark while the app is light (same code, only alertDialogTheme differs)
from PIL import Image
def light_share(name):
    im = Image.open(f"shots/{name}.png").convert("L"); w, h = im.size
    px = list(im.crop((w // 8, h // 5, w * 7 // 8, h * 4 // 5)).getdata()); return sum(p > 225 for p in px) / len(px)
print(adb("install", "-r", "hostile-theme.apk"))
sh("wm size 240x320"); sh("wm density 120"); time.sleep(3)
launch(); time.sleep(5); shot("Q0_main")
key("KEYCODE_DPAD_DOWN"); sh("input text kit"); time.sleep(2); tap("KitKat Test")
w, x = wait_text(["אזהרת סיכון", "בחר שיטת העברה"], 25); shot("Q1_first_dialog")
if w == "אזהרת סיכון": tap("המשך"); w, x = wait_text(["בחר שיטת העברה"], 15)
shot("Q2_mode"); check(light_share("Q2_mode") > 0.6, f"dark ROM dialog theme: the method dialog is light ({light_share('Q2_mode'):.2f})")
tap("העברה ישירה")
w, x = wait_text(["הפעולה הושלמה", "הפעולה נכשלה"], 90); shot("Q3_done")
check(w == "הפעולה הושלמה" and light_share("Q3_done") > 0.6, "result dialog is light")
def box(part, x):
    m = re.search(r'text="' + part + r'"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x); return list(map(int, m.groups())) if m else None
b1, b2 = box("הפעל מחדש עכשיו", x), box("אחר כך", x); print("buttons:", b1, b2)
check(b1 and b2 and b1[3] <= b2[1] + 2, "buttons that don't fit are stacked")
tap("אחר כך")
sh("input keyevent 4"); launch(); time.sleep(3)
p = by_desc("מיון")
if p: sh(f"input tap {p[0]} {p[1]}"); time.sleep(1.5)
shot("Q4_sort"); key("KEYCODE_BACK")
key("KEYCODE_MENU"); time.sleep(1.5); focus_to("אבחון", 40); key("KEYCODE_DPAD_CENTER"); focus_to("הרץ אבחון", 6); key("KEYCODE_DPAD_CENTER")
time.sleep(1); shot("Q5_progress"); wait_text(["שלח למפתח"], 60); shot("Q6_diag")
ok = focus_to("דוח מלא", 8); shot("Q7_full_report_focus"); check(ok, "arrows reach 'דוח מלא'")
sh("wm size reset"); sh("wm density reset")

check(not app_crashed(), "no crash in the whole run")
print("\n".join(["", "==== RESULT ===="] + RESULT))
log_shots()
open("result.txt", "w").write("\n".join(RESULT))
sys.exit(1 if any(r.startswith("FAIL") for r in RESULT) else 0)
