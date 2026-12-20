"""Android 11 (API 30) emulator: how the package manager reacts to what SystemAppInstaller does, step by step, as root.
1) user app + the same APK in /product/app, reboot -> "system app with a user copy (update)"
2) remove the user copy: pm uninstall -k, then plain pm uninstall
3) undo: install a user copy from a backup, delete the system copy, before and after reboot"""
import os, sys, time, functools, subprocess
print = functools.partial(print, flush=True)
sys.path.insert(0, os.path.dirname(__file__)); from ui import *
P = "com.test.kitkat"; SYS = "/product/app/" + P; MARK = f"/data/data/{P}/sai_marker"
def kpath(): return [l for l in sh(f"pm path {P}").splitlines() if l.startswith("package:")]
def state(tag):
    print(f"--- {tag}: path={kpath()} marker={sh(f'cat {MARK} 2>&1')!r}")
    print("    flags:", sh(f"dumpsys package {P} | grep -E 'codePath|pkgFlags|versionCode' | head -6").replace('\n', ' | '))
def pmlog(tag):
    lines = [l for l in adb("logcat", "-d", "-s", "PackageManager:*", "PackageManager.Settings:*").splitlines() if "kitkat" in l.lower()]
    print(f"    logcat ({tag}):\n      " + "\n      ".join(lines[-15:])); adb("logcat", "-c")
EMU = os.path.join(os.environ.get("ANDROID_HOME", os.environ.get("ANDROID_SDK_ROOT", "/usr/local/lib/android/sdk")), "emulator", "emulator")
def booted(): return sh("getprop sys.boot_completed") == "1"
def wait_boot(secs):
    t = time.time()
    while time.time() - t < secs:
        if booted(): return True
        if int(time.time() - t) % 60 < 6: adb("reconnect", "offline")
        time.sleep(5)
    return False
def reboot():
    """adb reboot leaves this CI emulator offline; try it, reconnect, and if needed restart the emulator itself
    (the writable system image and /data are kept between runs of the same AVD)"""
    print("   rebooting...")
    adb("reboot"); time.sleep(25)
    ok = wait_boot(150)
    if not ok:
        print("   still offline: restarting adb server"); subprocess.run(["adb", "kill-server"]); time.sleep(2); subprocess.run(["adb", "start-server"])
        ok = wait_boot(90)
    if not ok:
        print("   restarting the emulator")
        subprocess.run(["adb", "emu", "kill"], timeout=60); time.sleep(15)
        subprocess.run(["pkill", "-9", "-f", "qemu-system"]); time.sleep(5)
        subprocess.Popen([EMU, "-port", "5554", "-avd", "test", "-no-window", "-gpu", "swiftshader_indirect", "-no-snapshot",
                          "-noaudio", "-no-boot-anim", "-writable-system"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(30); adb("wait-for-device"); ok = wait_boot(400)
    print(f"   booted: {ok}")
    time.sleep(8); adb("root"); time.sleep(5)
    for i in range(20):
        if sh("id").startswith("uid=0"): break
        time.sleep(3)

def run(cmd):
    o = sh(cmd + " 2>&1"); print(f"$ {cmd}\n    {o}"); return o

print("device:", sh("getprop ro.build.version.release"), "sdk", sh("getprop ro.build.version.sdk"), "abi", sh("getprop ro.product.cpu.abi"))
adb("root"); time.sleep(3); adb("wait-for-device")
print("disable-verity:", adb("disable-verity")); reboot()
print("remount:", adb("remount")); time.sleep(2)
print("product:", sh("ls -ld /product/app; mount | grep -E ' /product | /system ' | head -3"))
print(adb("install", "-r", "kitkat-test.apk"))
sh(f"echo keep-me > {MARK}")
run(f"mkdir -p {SYS} && cp $(pm path {P} | cut -d: -f2) {SYS}/base.apk && chmod 755 {SYS} && chmod 644 {SYS}/base.apk && ls -l {SYS}")
adb("logcat", "-c"); reboot(); state("after copying to /product/app and reboot"); pmlog("boot")

print("\n===== remove the user copy =====")
o = run(f"pm uninstall -k {P}"); state("after pm uninstall -k"); pmlog("uninstall -k")
if "Success" not in o:
    run(f"cmd package uninstall -k {P}"); state("after cmd package uninstall -k"); pmlog("cmd uninstall -k")
if not any("/product/" in l for l in kpath()) or any("/data/app" in l for l in kpath()):
    run(f"pm uninstall {P}"); state("after plain pm uninstall"); pmlog("uninstall")
reboot(); state("after reboot"); pmlog("boot 2")

print("\n===== undo: user copy from a backup, then delete the system copy =====")
B = "/data/local/tmp/sai_undo_test"
run(f"mkdir -p {B} && cp {SYS}/base.apk {B}/0_base.apk && chmod 755 {B} && chmod 644 {B}/0_base.apk")
run(f"pm install -r {B}/0_base.apk"); state("after pm install -r backup"); pmlog("install")
run(f"rm -rf {SYS}"); state("right after deleting the system copy")
time.sleep(6); state("6s later"); pmlog("delete")
if not kpath():
    run(f"pm install -r {B}/0_base.apk"); state("after reinstall from backup"); pmlog("reinstall")
    run(f"pm install -r -d {B}/0_base.apk"); run(f"pm install {B}/0_base.apk")
reboot(); state("after reboot"); pmlog("boot 3")

print("\n===== same, but the copy is installed through a session (like install-multiple) =====")
