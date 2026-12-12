# אפליקציות ARM-only בלי להפיץ את google_apis — בדיקה, 2026-12-12

**השאלה:** איך מריצים בסנדבוקס אפליקציה שיש לה קוד native ל-ARM בלבד, בלי להפיץ מחדש את
`system-images;android-30;google_apis;x86_64`. היום ההפצה הזו נעשית ב-release android-v1, וסעיף 3.4 ברישיון Android SDK
אוסר אותה.

**התשובה בקצרה:** אין היום מתרגם ARM→x86 בקוד פתוח לאנדרואיד. מה שכן עובד, ונבדק כאן בפועל, הוא לוותר על התרגום:
מריצים **מערכת אנדרואיד ARM64 שלמה**, בנויה מקוד AOSP (Cuttlefish `aosp_cf_arm64_only_phone` מ-ci.android.com), על QEMU
בלי KVM. בדרך הזו אפליקציה arm64-only הותקנה, נפתחה ועברה בין מסכים בסנדבוקס הזה, ואף רכיב של Google בסגנון SDK לא היה
מעורב (ראו ההסתייגויות בסעיף 4).

> זה ניתוח טכני ולא ייעוץ משפטי. את הקריאה של סעיפים 3.4 ו-3.5 ואת חובות ה-GPL כדאי לאשר מול מי שמוסמך לכך.

---

## 1. ממצא שמשנה את התמונה: גם android-v2 לא פותר את בעיית הרישיון

נבדק בפועל ב-`repository2-3.xml` וב-`sys-img2-3.xml` של Google (dl.google.com, 2026-12-12):

| חבילה | רישיון לפי המאגר של Google |
|---|---|
| `emulator` (stable, 16970787) | `android-sdk-license` |
| `platform-tools` (stable, r37.0.3) | `android-sdk-license` |
| `system-images;android-30;default;x86_64` (התמונה של android-v2) | `android-sdk-license` |
| `system-images;android-30;google_apis;x86_64` (android-v1) | `android-sdk-license` |
| `system-images;android-30;google_apis;arm64-v8a` | `android-sdk-arm-dbt-license` |

android-v2, כפי ש-PR #44 בונה אותו (`make_android_release.py` + `android-release.yml`), אורז את **אותן שלוש חבילות prebuilt
של Google** דרך sdkmanager. ההבדל היחיד הוא שתמונת default נבנתה מקוד AOSP. סעיף 3.5 ("components of the SDK licensed under
an open source software license") אולי מכסה את רוב התוכן שלה, אבל החבילה עצמה מוגשת תחת `android-sdk-license`. לכן הפצה
שלה ב-GitHub release נשארת באותו אזור סיכון כמו android-v1, ובמקרה של emulator ו-platform-tools בוודאות. **ההמלצה היא
לא לפרסם את android-v2 במתכונת הנוכחית** (נכון לעכשיו הוא עוד לא פורסם).

נוסח הסעיפים, כפי שמופיע ברישיון שבמאגר:

> 3.4 … Except to the extent required by applicable third party licenses, you may not copy (except for backup purposes),
> modify, adapt, redistribute, … the SDK or any part of the SDK.
>
> 3.5 Use, reproduction and distribution of components of the SDK licensed under an open source software license are
> governed solely by the terms of that open source software license and not the License Agreement.

---

## 2. מה הורץ בפועל ומה רק נבדק בתיאוריה

### הורץ בפועל (בסנדבוקס הזה: 4 ליבות, 15 GB RAM, **בלי `/dev/kvm`**, קרנל בלי `CONFIG_VHOST_VSOCK`)

| # | בדיקה | תוצאה |
|---|---|---|
| R1 | רישיונות החבילות ב-XML של המאגר של Google | הטבלה בסעיף 1 |
| R2 | Berberis (המתרגם הבינארי הפתוח ב-AOSP, `platform/frameworks/libs/binary_translation`, ענף main) | `decoder`, `interpreter`, `lite_translator`, `heavy_optimizer` ו-`native_bridge` קיימים ל-`riscv64` בלבד. ל-arm/arm64 יש רק `guest_state`/`guest_abi`, בלי מתרגם. ה-README: "riscv64 native code on x86_64". הקומיט הציבורי האחרון: 27.3.2025 |
| R3 | רשימת 3,169 הפרויקטים ב-android.googlesource.com | אין `ndk_translation` ואין houdini. יש רק `native_bridge_support` (ספריות הצד של האורח, בלי המתרגם) |
| R4 | האמולטור של Google (16970787) עם `default;arm64-v8a` API 30 (הורד לבדיקה מקומית בלבד) | `FATAL: Avd's CPU Architecture 'arm64' is not supported by the QEMU2 emulator on x86_64 host`. גם הפעלה ישירה של `qemu-system-aarch64-headless` מהחבילה נכשלה (`PCI bus not available for hda`). זה מבוי סתום, ובכל מקרה אי אפשר להפיץ אותו |
| R5 | ci.android.com, ענף `aosp-android-latest-release`, build ‏17174557, target ‏`aosp_cf_arm64_only_phone-userdebug` | הורדו `aosp_cf_arm64_only_phone-img-17174557.zip` (1.1 GB) ו-`cvd-host_package-x86_64.tar.gz` (0.93 GB). חבילת המארח כוללת `qemu-system-aarch64` (QEMU 10.2.90) ו-`bootloader_aarch64` |
| R6 | `cvd` מ-`cuttlefish-base` 1.57.15 (מאגר ה-apt של Cuttlefish ב-us-apt.pkg.dev, ‏`copyright`: Apache-2.0) | הותקן. `launch_cvd --vm_manager=qemu_cli` נכשל על `Could not open '/dev/vhost-vsock'`, כי הקרנל של הסנדבוקס בנוי בלי VHOST_VSOCK. הדגל `--vhost_user_vsock` נתמך רק ב-crosvm, ו-crosvm דורש KVM |
| R7 | עקיפה: wrapper ל-qemu שמחליף את `vhost-vsock-pci` ב-`vhost-user-vsock-pci`, יחד עם `vhost-device-vsock` 0.3.0 (rust-vmm, נבנה עם `cargo install`) וגשר TCP→vsock קטן (python) ל-adb | **Android 17 (API 37) ARM64 אותחל במלואו**: `sys.boot_completed=1` אחרי כ-6 דקות שעון קיר (320 שניות זמן אורח). `ro.product.cpu.abilist=arm64-v8a`, `uname -m=aarch64` |
| R8 | `adb` מאובונטו (`apt install adb`, ‏34.0.4-debian, Apache-2.0) במקום platform-tools | עבד מול המכשיר דרך הגשר |
| R9 | בינארי ARM64 סטטי אמיתי (`aarch64-linux-gnu-gcc`, לולאה של 50M איטרציות) | `ARM64 native code ran: machine=aarch64`, ‏0.47 שניות (אותו קוד ב-x86 native: ‏0.026 שניות) |
| R10 | `samples/arm64only.apk` | `adb install`: **Success** (65 שניות). `primaryCpuAbi=arm64-v8a`. `am start` הציג את "Good App"/Hello/GO ([צילום מסך](img/cuttlefish-arm64-arm64only.png)). לחיצה על GO פתחה את `SecondActivity`. אין רשומות ב-`logcat -b crash` ואין ANR |
| R11 | NOTICE בתוך התמונה (`/system`, ‏`/product`, ‏`/vendor` `etc/NOTICE.xml.gz`) | Apache/BSD/MIT/GPL. **הסתייגות:** ב-`/product` אפליקציות AOSP (Calendar, Camera2, DeskClock, Gallery2, LatinIME, messaging, Contacts, Dialer, ImsServiceEntitlement, SettingsIntelligence, StatementService) מצרפות גם את נוסח "Android Software Development Kit License Agreement". כנראה זה בגלל ספריות prebuilt מ-`prebuilts/sdk`, אבל זה לא אומת |
| R12 | משאבים | ‏RSS של qemu היה כ-7.5 GB (`--memory_mb=6144` עם prealloc; אפשר להקטין). ‏`super.img` תופס 1.95 GB, חבילת המארח 3.7 GB אחרי פריסה, ו-overlays של ריצה כ-23 GB (רובם קבצים דלילים או `qemu.mem`) |

### נבדק רק בתיאוריה (לא הורץ)

- **טעינת `.so` של ARM64 דרך JNI מתוך אפליקציה.** ה-`.so` ב-`arm64only.apk` הוא placeholder שלא נטען. ההסקה שזה יעבוד
  מבוססת על R9 ועל כך שהמעבד המדומה הוא ARM64 עצמו, בלי שכבת תרגום. אפליקציה אמיתית עם JNI לא נבדקה.
- **אפליקציות 32-bit (`armeabi-v7a` בלבד).** תמונת `arm64_only` לא מריצה 32-bit. יש target בשם `aosp_cf_arm64_phone`
  (עם 32-bit), אבל ב-`aosp-android-latest-release` הוא החזיר 404.
- **Android 11 / API 30 ב-ARM64 מ-ci.android.com.** נבדק רק הענף העדכני (Android 17). ענפים ישנים לא נבדקו.
- **מהירות בהשוואה ל-google_apis (x86_64 ב-TCG + libndk_translation).** לא נמדדה. גם התמונה הנוכחית רצה כאן בלי KVM, כך
  שבשתי הדרכים כל המערכת מדומה בתוכנה.
- **Cuttlefish x86_64 (`aosp_cf_x86_64_only_phone`) כתחליף פתוח ל-android-v2.** קיים ב-ci.android.com באותו build, אבל לא הורץ.
- **הרישיון של קבצי ci.android.com עצמם.** הקבצים נבנים מקוד AOSP הציבורי (`manifest_17174557.xml` מצורף ל-build), אבל לא
  מצאתי באתר תנאי הפצה מפורשים. `cvd` מדפיס בהפעלה "By using this Android Virtual Device, you agree to Google Terms of Service".
- **סביבות אחרות.** הנתיב הזה לא נבדק ב-GitHub runners (שם יש KVM ו-vhost-vsock, כך ש-crosvm/qemu אמורים לעבוד בלי ה-wrapper)
  ולא בסנדבוקס שאין לו גישה לדומיינים של Google.

---

## 3. החלופות שנבדקו

| חלופה | קוד פתוח? | עובד בסנדבוקס? | הערות |
|---|---|---|---|
| libndk_translation (בתוך google_apis) | לא, קנייני של Google | כן (android-v1) | זה בדיוק מה שאסור להפיץ |
| houdini (Intel) | לא, קנייני | לא נבדק | נמצא רק בהפצות קהילתיות (Waydroid/BlissOS scripts) שמורידות אותו מצד שלישי. לא חוקי להפיץ |
| Berberis (AOSP) | כן, Apache-2.0 | — | אין בו מתרגם ARM, רק riscv64 (R2) |
| תמונת ARM64 של Google באמולטור של Google | לא (android-sdk-license) | לא (R4) | האמולטור חוסם אורח arm64 על מארח x86_64 |
| **Cuttlefish ARM64 מ-ci.android.com על QEMU** | כן ברובו: Apache/GPL, עם ההסתייגות ב-R11 | **כן, עם עקיפה (R7–R10)** | בלי תרגום: מערכת ARM שלמה ב-TCG |
| בנייה עצמית מ-AOSP (`aosp_cf_arm64_only_phone` או `sdk_phone64_arm64`) | כן | לא נבדק | שליטה מלאה (אפשר להוציא את האפליקציות מ-R11 ולבחור גרסת Android), אבל `repo sync` ובנייה דורשים מאות GB ושעות |
| להוריד את google_apis ישירות מ-Google במכונה של המשתמש | הרישיון מתיר שימוש, רק לא הפצה | כן, אם dl.google.com נגיש (כאן הוא נגיש) | חוקי כשהמשתמש עצמו מקבל את הרישיון. apkrun לא מקבל רישיונות בשמו. מתאים למי שצריך Play services |

---

## 4. ההמלצה

1. **לא לפרסם את android-v2 כפי שהוא** (סעיף 1). את android-v1 לא שיניתי ולא מחקתי. מה לעשות איתו זו החלטה שלך.
2. **לאפליקציות ARM-only: backend חדש של Cuttlefish ARM64 מ-AOSP**, במקום `--image google_apis`:
   - התמונה וחבילת המארח מ-ci.android.com (build מקובע, למשל 17174557, עם sha256 ב-manifest). `cvd` מחבילת
     `cuttlefish-base`, ו-`adb` מ-apt של אובונטו.
   - **עדיף לא להפיץ בכלל:** `apkrun android setup` מוריד ישירות מ-ci.android.com ומ-us-apt.pkg.dev בכל מקום שהם נגישים
     (כאן הם נגישים). רק לסנדבוקס בלי גישה אליהם: מראה ב-release, עם כל קבצי NOTICE, `manifest_17174557.xml`, והפניה לקוד
     המקור של הקרנל, QEMU ו-u-boot כדי לעמוד בחובות ה-GPL.
   - לפני הפצה, לפתור את R11: לבדוק אם אפליקציות `/product` נושאות בפועל רכיב תחת רישיון SDK. אם כן, לבנות עצמית בלי
     אותן אפליקציות, או להסיר אותן מהתמונה.
3. **מי שצריך Play services / google_apis:** הורדה ישירה מ-dl.google.com במכונה של המשתמש, אחרי שהוא עצמו מאשר את
   הרישיון (דגל מפורש), בלי הפצה. כך כבר עובד היום ב-GitHub runners דרך sdkmanager.
4. **בהמשך, לתמונת ברירת המחדל (x86_64):** אותו מנגנון עם `aosp_cf_x86_64_only_phone` מ-ci.android.com, במקום
   `default;x86_64` של Google. צריך קודם לבדוק אותו בפועל (לא נבדק כאן).

עלות הנתיב המומלץ: אתחול ראשון של כ-6 דקות בסנדבוקס בלי KVM, בערך 7.5 GB RAM (אפשר להקטין), ובערך 6 GB דיסק לקבצים, לפני
overlays. בנוסף צריך שלושה רכיבי עקיפה (wrapper ל-qemu, ‏`vhost-device-vsock` וגשר ל-adb) כל עוד לקרנל של הסנדבוקס אין
vhost-vsock. כל זה עוד לא משולב ב-apkrun.

---

## 5. שחזור (הפקודות שהורצו בפועל, בקיצור)

```sh
# קבצים: ci.android.com (קישור חתום מתוך /builds/submitted/<id>/<target>/latest/view/<artifact>)
B=17174557 T=aosp_cf_arm64_only_phone-userdebug
#   aosp_cf_arm64_only_phone-img-$B.zip + cvd-host_package-x86_64.tar.gz -> פריסה לתיקייה אחת (CF)
apt-get install -y adb ./cuttlefish-base_1.57.15_amd64.deb     # deb מ-us-apt.pkg.dev/projects/android-cuttlefish-artifacts
groupadd -f kvm; groupadd -f render; usermod -aG kvm,cvdnetwork,render root
/etc/init.d/cuttlefish-host-resources start                     # התקני tap/bridge (בלי systemd)
cargo install --root VHD vhost-device-vsock                       # 0.3.0
VHD/bin/vhost-device-vsock --guest-cid 3 --socket vsock.sock --uds-path vsock-uds &
# QW/qemu-system-aarch64 = wrapper: "-device vhost-vsock-pci-non-transitional,guest-cid=3" ->
#   "-chardev socket,id=vsk0,path=vsock.sock -device vhost-user-vsock-pci,chardev=vsk0", ואז exec ל-qemu של חבילת המארח
cd CF && HOME=$PWD setpriv --groups <kvm,cvdnetwork,render> -- ./bin/launch_cvd --daemon --vm_manager=qemu_cli \
  --qemu_binary_dir=QW --gpu_mode=guest_swiftshader --cpus=4 --memory_mb=6144 --report_anonymous_usage_stats=n \
  --start_webrtc=false --enable_host_bluetooth=false --netsim=false --enable_modem_simulator=false \
  --enable_audio=false --start_gnss_proxy=false --enable_sandbox=false --enable_bootanimation=false
python3 vsock_bridge.py vsock-uds 6555 5555 &   # TCP 127.0.0.1:6555 -> "CONNECT 5555\n" -> adbd באורח
adb connect 127.0.0.1:6555 && adb -s 127.0.0.1:6555 install -r -t -g samples/arm64only.apk
```
(`launch_cvd` הסתיים עם `"status" : "Running"`. ה-proxy של adb ב-Cuttlefish (`socket_vsock_proxy`) מתחבר באמצעות
AF_VSOCK, שלא עובד כאן, ולכן adb עובר דרך הגשר.)
