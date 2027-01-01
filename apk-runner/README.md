> **Claude: read START_HERE.md first. First command: `python3 apkrun env`.**

# apkrun - run Android APK code for real inside Claude's sandbox

Runs an APK's Java/Kotlin code on the host JVM with **Robolectric 4.16.1 and the real Android framework
(android-all-instrumented, API 28-36)**. The app's own `AndroidManifest.xml` and `resources.arsc` are used, so
layouts, strings (including `values-he`), Application class, Activities, Services, Receivers and Providers behave as
they would at runtime. No emulator, no KVM, no root, no phone.

## One-line install and use (Linux, JDK 17+, python3)

```sh
git clone https://github.com/nochem-fm/APK-Runner-tool && cd APK-Runner-tool && python3 apkrun setup   # ~0.6 GB from release deps-v1
python3 apkrun smoke  app.apk --api 34 --locale he     # launch Application + every component, PASS/FAIL each
python3 apkrun inspect app.apk                          # package, components, permissions, native libs, sdk
python3 apkrun run    app.apk scenarios/example.json    # your own scenarios
python3 apkrun selftest                                 # proves it passes a good app and FAILS a broken one
```

If this folder lives outside the repo, set `APKRUN_HOME` to where deps should go (default: `./.apkrun`).
With no JDK on `PATH`, `setup` tries apt-get and then downloads Temurin 21 (~200 MB, Adoptium) into `.apkrun/jdk`, which later
commands use by themselves. `APKRUN_SKIP_APT=1` skips apt, `APKRUN_JDK_URL` sets another source (a mirror or `file://`),
`APKRUN_JDK_SHA256` is checked before extraction (without it the download is not checked against a pinned hash).
`setup` is also run automatically the first time a command needs it. Exit code is 1 when any scenario FAILs.
Scenarios run in several JVMs at once (one per CPU, as many as free memory holds); `APKRUN_JOBS=N` sets the number, `1` = one JVM.

## What you get
`apkrun-report/<apk>/report.txt` (read this first), `report.json` (full data, full stack traces), `jvm-output.txt`.
Per scenario: PASS / FAIL / SKIP(native), failed step, stack trace, started activities/services, toasts, broadcasts,
app log lines (`Log.*`), view tree dumps. A future Claude can iterate from the report alone.

## Scenario format (JSON)
`{"locale":"he","scenarios":[{"name":"..","steps":[{"op":"..", ...}]}]}`  - a fresh app instance per scenario.

| op | fields |
|---|---|
| launch_main / launch | `activity` (".Name" or full), `extras`, `action`, `categories` (list) |
| click / set_text / assert_exists | view by `id` (resource name or 0xHEX), `text` (contains) or `desc`; set_text also `value`. An open dialog or popup is searched first, then the screen; by `text`/`desc` the best match wins (exact text before "contains", a view with a click handler before one without, a shown view before a hidden one) |
| (screens) | as on a device: after `click`, `back`, `set_text`, `wait` and `idle`, a screen of the app that the app opened is shown (the one under it gets onPause, then onStop), and a screen that called `finish()` (or got BACK) is closed: onPause, onActivityResult of the screen under it when it asked for a result, its onRestart/onStart/onResume, then onStop/onDestroy. No `launch` or `pause` step is needed for that. `"follow": false` on a scenario keeps the old way (the scenario stays on the first screen; `assert_activity_started` still sees the Intent) |
| (list rows) | a `click` on a row of a ListView/GridView (or on a text inside it) reaches the list's OnItemClickListener, as a finger does; a view with no click handler passes the tap to the nearest view around it that has one |
| assert_text | optional view selector + `equals` / `contains` / `regex` (no selector = all text on screen) |
| assert_activity_started | `activity`, and/or `action` + `data_contains` (an Intent to another app, e.g. a browser link: `{"op":"assert_activity_started","action":"android.intent.action.VIEW","data_contains":"example.org"}`) |
| assert_toast / assert_log | `contains` / `contains` |
| start_service, stop_services | `service`, `action`, `extras`. A service the APP starts (startService / startForegroundService, e.g. from a button) runs too: onCreate + onStartCommand, again on a 2nd start; stopService / stopSelf destroy it. `APKRUN_RUN_SERVICES=0`: only record it |
| sim_su | `match` (regex on the command line) + `stdout` + `exit`; or `deny: true` / `grant: true`. See the fake `su` below |
| sim_battery | `level`, `charging`, `plugged` (ac/usb/wireless/none), `current_ua`, `current_avg_ua`, `temp` (0.1 C), `voltage` (mV), `status`; same op on the emulator |
| broadcast | `action`, `package`, `extras` (real routing via sendBroadcast) |
| deliver_receiver | `receiver`, `action`, `extras` (calls onReceive directly) |
| provider | `class`, `authority`, optional `query` (uri) |
| call | `class`, `method`, `args`, optional `expect`, `target` ("application"/"activity") |
| sim_telephony, sim_network, sim_boot, assert_shell | see the Simulated device features table |
| (clicks) | a `click` and each explore tap wait (up to 1.5 s, `-Dapkrun.tapwait`) while a thread the app started is still working (a `su` call, a sleep, a read), so a toast is reported under the tap that caused it. `assert_toast` also waits up to 1.5 s (`-Dapkrun.toastwait`) for a toast a background thread posts late. A Switch/CheckBox reports `checked false -> true` |
| rotate, back, pause, resume, stop, destroy, recreate, lifecycle_full, idle, set_qualifiers (`value`) | |
| grant | `permission`: one the user must allow (CAMERA). Those Android grants at install time (INTERNET, the app's own signature permissions) are granted already |
| dump | prints the view tree; any step may also have `"dump": true` |
| fail | `message` (forces a failure) |
| touch, long_press | `x`,`y` in screenshot coordinates, or `find` (a text on the screen): real touch events, also on a dialog or popup |
| swipe | `x`,`y`,`x2`,`y2`, or `dir`: `up` / `down` / `left` / `right` |
| type, enter | `value` into the field that has the focus; the keyboard's action key |
| back_press | BACK to the dialog or popup on top, else to the activity |
| explore | optional `activity` (default: the screen the scenario is on, or the launcher activity), optional `max` (40): taps every clickable view once, the first 3 rows of a list with an OnItemClickListener, then gestures; records started activity / toast / dialog / finish / crash per tap (`smoke --explore` adds one per activity) |

Jetpack Compose: `click`, `set_text`, `assert_text` and `assert_exists` also find Compose elements, through the semantics
tree: `text` (contained in the node's text), `desc` (content description) or `id` (the `testTag`). A Compose click runs
the node's OnClick action and `set_text` its SetText action, as compose-ui-test does. `samples/src/compose` and
`scenarios/compose.json` show it (CI builds that app; it needs Google Maven).

The same file runs on the emulator: `apkrun android run app.apk --scenarios file.json` (see below).

Smoke mode generates: Application start; per Activity launch + view tree + rotate + full lifecycle; per Service start/stop;
per Receiver deliver each declared action; per Provider create. Internal (non-exported) activities may legitimately need
extras - read the failure before assuming a bug.

### Live session (`apkrun live`, prototype)
For trying an app by hand, step by step, without a new start per step:

```bash
python3 apkrun live start app.apk --api 30        # background process; returns when the first screen is up
python3 apkrun live do screen "tap bread" "type !" "shot edited"
python3 apkrun live do "tap @2"                   # element 2 of the last `screen` list
python3 apkrun live stop                          # report + recorded.json (run it again: apkrun run app.apk recorded.json)
```

`apkrun live -h` lists the commands; any scenario step works too, as JSON. The app's state stays between calls. Each
answer says what appeared and what went away, and shows toasts and a crash with its stack. A crash ends the session, as it
ends the app's process; a wrong command does not.
- The simulated display is a 720 x 1280 phone at xhdpi (`run` and `smoke` use Robolectric's default, 320 x 470 mdpi, and
  lay out to 720 x 1280), so a screen can look different from the one in a smoke report.
- The app's clock stands still between commands: `wait 3000` lets 3 s pass. Background threads do run.
- `tap TEXT` runs the click handler of the element; `tap X,Y`, `tap @N`, `press` and `swipe` are touch events.
- A session closes after 30 minutes without a command (`--idle-minutes`). Each one is a JVM of up to `--xmx` (2g).
- The same limits as the rest of this backend: no WebView page, no ARM native code, no system UI, no other apps.

## How it works (so you can debug it)
1. `apktool d -s` decodes the manifest to text; `dex2jar` (fallback: `enjarify`) converts `classes*.dex` to `app.jar`.
2. `res.apk` is a copy of the APK used as Robolectric's `android_resource_apk` (binary resources mode) via
   `com/android/tools/test_config.properties`.
3. **Hebrew fix:** Robolectric's native asset manager asks for language `iw`, aapt2 writes `he`, so `values-he` is
   silently never selected. `py/arsc_patch.py` rewrites `he`->`iw` in the copy only (verified: without it strings stay English).
4. `harness/src/apkrun/Harness.java` is a `ParameterizedRobolectricTestRunner`: one sandbox per scenario, writes one
   `result-N.json` each; all failures are captured, none escape.
5. Android 15 note: Robolectric 4.16.1 wants build `13954326`, the release holds `14663667`; apkrun symlinks the name.

## Simulated device features (the app sees them; nothing real happens)
| feature | how | what you can verify |
|---|---|---|
| root / `su` | (`apkrun` makes `shellsim/*` executable and REFUSES to run if `su` would resolve to the host's real `su`: before 2026-12-10 the files had no exec bit in git, so Java ran the host's `/usr/bin/su` and the app's root commands really executed. Calls made on background threads are now kept too; the report adds `SIMULATED ROOT/SHELL` + a note that "root: active" on screen is simulated.) Commands without `su` (plain `sh -c ...`) still run on the host, as the app's own user would on a phone. fake `su`, `pm`, `am`, `settings`, `dumpsys`, `iptables`, `input`, `svc`, `getprop`... first in PATH (`shellsim/`) | `su -c id` returns uid=0; **every command is recorded and never executed** (shown as "simulated shell" in the report; `assert_shell` op). Canned output only for `id`, `whoami`, `getprop`, `settings get`, `pm list packages`, `dumpsys battery`; everything else returns empty + exit 0, unless scripted: `--su deny` (or `APKRUN_SU=deny`, or the step `{"op":"sim_su","deny":true}`) makes `su` exit 1 with no output (root refused); `--su-answers answers.json` (`APKRUN_SU_ANSWERS`) = `[{"match":"cat .*current_now","stdout":"1520000","exit":0}]`, and the step `{"op":"sim_su","match":"...","stdout":"...","exit":0}` adds a rule for one scenario. The regex (grep -E) is tried on the `su -c` command or on each line written to su's stdin; the newest rule wins |
| battery | `sim_battery` (`level`, `charging`, `plugged`, `current_ua`, `temp`, `voltage`, `status`) | the sticky `ACTION_BATTERY_CHANGED` Intent, `BatteryManager.getIntProperty` (CAPACITY, CURRENT_NOW, CURRENT_AVERAGE, STATUS), `isCharging()`, `POWER_CONNECTED/DISCONNECTED` broadcasts and the fake `dumpsys battery`. Every scenario starts at 80 %, unplugged, 25 C, 3.9 V, -350 mA (a phone always has a battery Intent; Robolectric had none) |
| telephony | `sim_telephony` (`operator`, `number`, `sim_state`, `call_state` 0/1/2 + `incoming_number`) | app reads operator/number; incoming-call state also sends the `PHONE_STATE` broadcast to its receivers |
| network | `sim_network` (`connected`, `wifi`) | the app's ConnectivityManager checks; no real traffic |
| boot | `sim_boot` | BOOT_COMPLETED reaches the app's receivers |
| audio, permissions, notifications, location | Robolectric shadows exist; use `grant`, or `call` a method | basic state only |

## Screenshots (real rendering)
`apkrun smoke app.apk --locale he --screens` renders every launched Activity to a PNG (`apkrun-report/<apk>/screens/`), and the
`screenshot` op (`name`, `width`, `height`) does it inside your own scenarios. A dialog or popup that is open is drawn on top
of the screen, with the dim behind it, where the window manager puts it; one-line text fields get their pre-draw pass first,
so `gravity="right"` / `"end"` text is drawn at the right edge as on a device. Uses Robolectric native graphics (real Skia and
fonts), so Hebrew/RTL layout, colors, icons are visible; **Claude can open the PNG with the Read tool and look at it**.
Notes: it is a one-frame render of the view tree, not a live screen: no animations in progress, no WebView, no SurfaceView/video,
no system bars. Slower (about 2x). Verified on API 34 only. `harness/src/org/robolectric/nativeruntime/BitmapRegionDecoderNatives.java`
is a stub needed because nativeruntime-dist-compat 1.0.20 is newer than Robolectric 4.16.1's jar.

## Status values
`PASS`, `FAIL` (app code threw or an assertion failed), `SKIP` (native `.so`), **`WARN`** = the failing frame has no app code
(Robolectric shadow bug, e.g. `ShadowTileService`, `Environment.isExternalStorageManager` on API 33/34). WARN does not fail the
exit code but is counted separately: verify it on a device. Try another `--api` (29/30 often avoids shadow bugs).

### What the report says besides the counts (ideas taken from Gesher's e2e reports, 1.1.15)
- **Retry, `WARN [flaky]`**: every FAIL (at most `APKRUN_RETRY_MAX`, default 8) runs once more, alone, in a new JVM. Fails
  again: stays FAIL with the note "reproducible". Passes now: `WARN [flaky]`, with the first failure kept: never a plain
  PASS. The report adds a `FLAKY (n)` line. `--no-retry` turns it off.
- **`FAKE ANSWERS`**: the system services Robolectric lacks (`Harness.SERVICE_STUBS`) answer 0/false/null; each call the app
  really makes is recorded (`consumer_ir.hasIrEmitter`), and so is a bind of Play services client code to the simulated
  Play services (it never answers). Per scenario in `report.txt` and `fake_answers` in `report.json`; one summary line. A
  PASS of such a scenario rests on the simulation.
  Since 1.1.19 the list also covers services Robolectric simulates itself (`harness/src/apkrun/RecordingShadows.java`,
  41 methods: the ones that say what the device has, where it is and whether it is connected): `telephony.*` (operator,
  SIM state/operator/country, line number, network type, call state, roaming), `connectivity.*` (active network and its
  info/capabilities, all networks, metered, network callbacks), `wifi.*` (enabled, state, connection info, scan results),
  `location.*` (last known location, providers, location enabled, best provider, location updates, current location),
  `bluetooth.*` (default adapter, enabled, state, bonded devices, BluetoothManager.getAdapter), `sensor.*` (default
  sensor, sensor list), `camera.*` (camera ids, characteristics). Each is a subclass of Robolectric's shadow that records
  the call and returns super's answer, so the app gets exactly what it got before (e.g. `telephony.getSimState` answers
  5 = SIM ready, `location.getLastKnownLocation` null: a made-up device). Only calls the app's code (or a library it
  bundles: androidx, kotlin, Play services client code) makes directly are listed: not the framework's own, even on the
  app's behalf (`Linkify` reads the SIM country to find phone numbers in a TextView with `autoLink`: not listed), and not
  apkrun's. A call made inside another recorded call is listed once. `APKRUN_NO_SHADOW_RECORDING=1` turns the recording off.
- **`SET BY THE SCENARIO`** (`scenario_answers` in `report.json`): a `sim_telephony` / `sim_network` step chose the answer
  before the app asked (`operator` -> `telephony.getNetworkOperatorName`, `number` -> `getLine1Number`, `country` ->
  `getNetworkCountryIso`, `sim_state` -> `getSimState`, `call_state` -> `getCallState`; `sim_network` ->
  `connectivity.getActiveNetworkInfo`, `getActiveNetwork`, `getNetworkInfo`). Those calls are not fake answers and are
  not counted in the `FAKE ANSWERS` summary. The same call made before the step is still a fake answer.
- **`COVERAGE`** (`coverage` in `report.json`): `launch` (screens opened, nothing used), `explored` (taps by `--explore`
  or click steps, nothing checked what they did) or `functional` (an `assert_*` step or a `call ... expect` passed).
  `functional_status` stays `not_tested` below `functional`: a launch-only PASS means "did not crash on opening".
- **Packed apps** (360 Jiagu, Ijiami, Tencent Legu, Bangcle/SecNeo, Baidu, Alibaba, NQ, APKProtect): `py/engine.py`
  recognizes the packer's shell library or stub class. The real code is encrypted and unpacked by native code at start,
  so the Robolectric failures are `SKIP [packed]`, and the GitHub workflow goes straight to the emulator. apkrun never
  unpacks or patches it.
- **Almost-empty screenshots**: a NOTE when under 0.5% of a PNG differs from its background color, or fewer than 150 pixels
  look like text or lines (still loading, or drawing failed). In `--explore` with `--screens`, a tap that changes no text
  but at least 0.2% of the picture (as the emulator backend; Gesher's 30 pixels let a blinking caret count) is reported as "same text, but the picture changed", not "no visible effect".

## What it CANNOT test (always stated in the report)
the REAL root effect (commands are recorded, not run: whether `iptables` rules actually block traffic); real telephony/SMS
radio; audio output, TTS voices, media playback; live animation/GPU/WebView/video frames (screenshots are static view-tree renders); arm64/armv7 native
`.so` code (SKIP on `UnsatisfiedLinkError`; native-engine, ARM-only and packed apps are `device_first` and go to the emulator);
WebView content; accessibility services as the system runs them; device admin; answers from Google Play Services (they are
reported installed and available, but calls into them get nothing: a crash inside them is a WARN `play-services`); real network,
Bluetooth, USB, Gemini/HTTP calls (simulated answers the app read are listed under `FAKE ANSWERS`). A PASS means "the app code ran without crashing and the
assertions held in this simulation", not "works on every device".

## Gotchas learned on real apps
* dex2jar output has no stackmap frames: the JVM runs with bytecode verification off (otherwise `VerifyError` on every class).
* If only a JRE is installed, `setup` runs `apt-get update` then installs `openjdk-21-jdk-headless`.
* `ShadeX` and `Phone Doctor 7.1` (real apps) smoke-tested: 6/6 and 15/16 PASS + 1 WARN.
* **JarFix** (`harness/src/apkrun/JarFix.java`, runs once per APK after dex2jar, result cached) fixes three conversion
  problems found on real apps (2026-12-10). Each fix is listed as a NOTE in the report:
  1. R8 writes `new-instance Sub; invoke-direct Super.<init>` (legal on ART, typical for enums). dex2jar turns it into
     `new Super` -> `InstantiationError: java.lang.Enum` in Application.onCreate. The app is also converted with enjarify,
     and for every method whose `new` types differ, the enjarify body is used. Only the body: enjarify drops annotations,
     and androidx.navigation reads them (`No @Navigator.Name annotation found`).
  2. Static/direct calls to interface methods get the interface flag (dex has none; the JVM wants an InterfaceMethodref:
     `IncompatibleClassChangeError ... must be InterfaceMethodref constant`, seen in Jetpack Compose drawing code).
  3. App classes that the runtime also provides are dropped (device behaviour: the boot class path wins). An app that
     bundles `org.conscrypt` otherwise kills the JVM: `RegisterNatives failed for 'org/conscrypt/NativeCrypto'`.
     App libraries such as kotlin, androidx, guava are NOT touched: the app keeps its own version.
  Measured: HTransfer (Compose, R8) 0/5 -> 4/5 PASS + 1 WARN with a real screenshot; APKTranslatorAi 0/7 -> 7/7 PASS.
* An activity that calls `finish()` during launch gets a NOTE in the report: its screen is empty because the app chose to
  close (e.g. a device or protection check). Report that to the user. **Do not bypass an app's protection checks**
  (no fake device files, no patching): the tool only shows what the app does on its own.
* **kotlin-reflect leak** (Windroid, 2026-12-10): the harness ships kotlin-reflect 2.5; an app that bundles an older
  kotlin-stdlib (2.0.21) but no kotlin-reflect then got `NoSuchMethodError CallableReference.getBoundContextArguments`
  in `SemanticsPropertiesKt.<clinit>`, so every Compose screen failed. When the app has kotlin-stdlib and no
  kotlin-reflect, the harness's kotlin-reflect is left off the class path (as on a phone). Windroid: 15 -> 17 PASS.
* **Simulated phone** (Windroid): Robolectric's `getSystemAvailableFeatures()` returns null until a feature is registered
  (a phone always returns an array), and its CPU is `armeabi-v7a`. The harness registers touchscreen, wifi, both
  orientations and GL ES 3.2 (no Vulkan, camera or telephony), and when the APK's native code is only arm64-v8a
  (or only x86_64) it reports a device that could install it (`arm64-v8a,armeabi-v7a,armeabi`). Both are NOTEs in
  the scenario events. Before: Windroid's home screen crashed (NPE), then said "device not supported: armeabi-v7a".
* **Compose buttons in `--explore`** (Windroid, 2026-12-10): Compose draws everything in one AndroidComposeView, so explore
  found "no clickable Views". It now also reads the Compose semantics tree (`AndroidComposeView.getSemanticsOwner()`, merged
  tree for labels) and taps every node that has an `OnClick` action, is not `Disabled` and has non-empty bounds, by running that
  action (what compose-ui-test's `performSemanticsAction` does). Not a touch: `pointerInput`-only gestures are not reached.
  Two traps: the accessibility node provider of the view returned a root without children under Robolectric (not used), and the
  window must be measured + laid out first (as `screenshot()` does), otherwise inner nodes have 0x0 bounds. A tap whose effect is
  only new text is reported as `screen changed: <new texts>`. Windroid: `compose "התחלה" -> screen changed: מתקין את רכיבי המנוע… 0%`.
* **`--explore` goes screen by screen** (like `android run --explore`): one activity instance is used, a screen is identified
  by the labels of its clickable elements, untapped elements first and back-like ones last, BACK (`onBackPressed`) when a
  screen has nothing new; an activity of the app that a tap starts is opened on top (Robolectric does not do that by itself)
  and left with BACK; after a crash or `finish()` the activity is relaunched and continues with what is left. Up to 25 taps
  per launched activity (`"max"`). Before: each tap on a fresh launch, so only the first screen was ever tested.
  Measured: samples/good.apk `Go -> opened SecondActivity`; Windroid's old Winlator screen 1 -> 8 taps on 4 screens.
* **Gestures in `--explore`** (both tools): after the taps of a screen come long press and drag (elements that are
  long-clickable: View `isLongClickable`, Compose `OnLongClick`, uiautomator `long-clickable`), a swipe on every scrollable
  container (View `canScrollVertically/Horizontally`, Compose `Vertical/HorizontalScrollAxisRange`, uiautomator `scrollable`:
  up and left, as the direction is not exposed there) and a left and right swipe across the middle of the screen (pagers,
  drawers, swipe-only areas). Robolectric: real MotionEvent DOWN/MOVE/UP sent to the activity, with the looper clock advanced
  (long press = timeout + 300 ms, drag = hold then 300 px down, swipe = 120 ms). Emulator: `input swipe` (long press = a
  1.5 s swipe in place) and `input motionevent` for drag. `samples/gestures.apk` (in `selftest`) proves each one:
  `long pressed`, `dragged`, `scrolled`, `swipe-left across the screen -> opened SwipedActivity`.
  The emulator part was written but NOT yet run on a booted emulator (the session ended first).
* A scenario during which the JVM aborts is retried once in a new JVM (the abort is timing-dependent); a result from the
  retry carries a NOTE. Windroid: 17/24 in 3 of 3 runs after this.
* Flaky JVM abort seen once in 4 Windroid runs: `Illegal class file ... in method currentRecord` while initializing
  `DefaultLazyKey` (same family as K-tune's `observeReads`): the JVM rejects a converted method only when the GC builds its
  oop map. The scenario is marked `jvm_crash` and the rest re-run in a new JVM; re-running the smoke usually passes.
* `Application.onCreate` exceptions are reported as category `app_start` with the app's own `Caused by`, instead of a
  generic "harness" failure.

## Real apps from ogenplay.com (2026-12-10): 40 APKs + 3 split bundles, what broke and what was fixed
Downloaded from an Israeli app site (kosher phones, Hebrew), the way users get them. Each fix below came from a real app:
| Problem (app) | Before | Fix | After |
|---|---|---|---|
| Robolectric never starts the manifest's ContentProviders; Android starts them BEFORE `Application.onCreate`. `androidx.startup` (WorkManager, ProcessLifecycle, Emoji2) and Firebase were missing (OgenPlay 1.3: "WorkManager is not initialized properly") | 0/26 | `StartupProviders` shadow: providers by `initOrder`, then `onCreate`. A provider that throws is a NOTE | 24/26 (+ receivers fix: all receivers PASS) |
| Receivers got no `PendingResult`: `goAsync()` returned null, `setResultCode()` threw (WorkManager RescheduleReceiver, ProfileInstallReceiver) | FAIL | the harness attaches one (`"ordered": true` for ordered broadcasts) | PASS |
| dex2jar declares a too-small max stack in some methods; with verification off the JVM aborts later ("Internal Error (generateOopMap.cpp) Illegal class file ... in method currentRecord", Compose `DerivedSnapshotState`). ASM's COMPUTE_MAXS did not see the block | JVM abort (2 apps) | JarFix 7: ASM Analyzer per method, raise max stack until it passes (~100 classes per app, ~4 s) | 14/17, 7/7 |
| R8 put an API-model outline into `kotlin.io.path` (MemoraX). Robolectric loads `kotlin.*` outside its sandbox: `LinkageError: loader constraint violation` | 8/10 | JarFix 6: app classes under `kotlin/` that reference `android/` move to `apkrun_relocated/kotlin/` | 10/10 |
| App bundles an old guava; the runner needs guava 21+ (`ImmutableList.sortedCopyOf`) before any scenario (NY player) | 0/52 | the harness's guava goes first on the class path (NOTE in the report) | 44/52 |
| App bundles bouncycastle; Robolectric registers its own provider and the app's copy broke it (VLC) | 0/101 | bcprov counts as runtime (app copy dropped, like conscrypt) | starts; 1 PASS, 34 WARN, 66 FAIL: VLC's widget receivers and native libvlc remain (use the emulator) |
| Python 3.12+ refuses APKs with overlapping zip entries ("possible zip bomb"); Android installs them (com.android.dialer) | tool crash | entry read from its local header | runs |
| Accessibility service / keyboard started like a normal service: `onServiceConnected` never ran, so `onDestroy` threw "Receiver not registered" (onelauncher); a keyboard's view was never built | FAIL | `bind_system_service`: onServiceConnected + 12 accessibility events + onInterrupt; keyboard: onCreateInputView + onStartInputView + PNG (`screens/N-keyboard.png`) | PASS, keyboard rendered |
| Every activity is opened with an empty Intent: an internal screen that needs extras (btchat chat id) or a library's screen (FacebookActivity) crashed and counted as FAIL | FAIL | WARN `launched-out-of-context` / `library-out-of-context`, with the reason. Exported/launcher activities stay FAIL | WARN |
| A system app from a phone maker's ROM (`com.sprd`) calls APIs stock Android lacks | unexplained FAIL | category `vendor-api` with the explanation | FAIL, explained |
| React Native (Facebook SoLoader needs Android's dex class loader and Hermes) | 7 FAIL | WARN `react-native`: use the emulator | WARN |
| `.xapk` / `.apkm` / `.apks` / a `.zip` with one APK inside (Waze, iRobot, EarFun, WeatherPro, VODOS) | refused | `py/bundle.py`. Robolectric runs the base APK (NOTE: splits not loaded); the emulator installs base + splits (`adb install-multiple`). Hebrew names in zips made on Windows are decoded | runs |

| App bundles an old gson; the harness parses its scenarios with gson before the sandbox exists (Nova Launcher: `JsonReader.getStrictness`) | 0/200 | gson joins guava in `harness_first()` | gets to Application.onCreate |
| A killed/timed-out enjarify left a 0-byte jar that was reused forever ("enjarify cross-check did not run (?)"), so R8 code threw InstantiationError | 0/339 | broken output discarded, written to `.part` and renamed on success; timeout reason reported (`APKRUN_ENJARIFY_TIMEOUT`) | enjarify runs again |
| An activity that calls `finish()` in onCreate still got onStart/onResume (Android skips them): File Manager Pro opens its first-launch onboarding and finishes, then NPE in onResume | FAIL | skip them like Android; follow the app screen it opened (NOTE "launch redirected") | PASS, onboarding screenshot |

OPEN: Nova Launcher 9.0.6 (re-upload) leaves the JVM during Application.onCreate without an exception after probing vendor
classes (Huawei/MIUI/LG/OnePlus...): not solved. Waze (split .apkm, 94 MB base) and VLC are too heavy for Robolectric's JVM
(crashes deep in their code); in the emulator Waze installs from its 28 splits, starts and stays alive with no crash.

Apps that ran clean from the start: the small `com.ogen.*` apps (Compose: at the time Robolectric only opened the screen; since 1.1.0 it also taps Compose
buttons and runs scenarios on them, see "Jetpack Compose" above), Phone/Wallet/Minyanim, SwiftKey installer, עוזר אישי אופליין. WebView apps (עזרה ראשונה, מרכז התוכן)
are WARN in Robolectric (no WebView there): check them in the emulator.

### WebView (1.1.23)
Robolectric's WebView loads no page: no HTML, CSS or JavaScript runs, so nothing inside the page can be tapped. Until
1.1.22 such a screen was a silent PASS. Now every scenario whose screen has a WebView is a WARN (category `webview`) that
says what the app gave it: `loadUrl(...)` (a web address is marked "not fetched here"), or `loadData` /
`loadDataWithBaseURL` with the size of the HTML, whether JavaScript is on, each JS bridge (`addJavascriptInterface`) with
its `@JavascriptInterface` methods, and the app's own WebViewClient / WebChromeClient. A WARN sends the app to the emulator
in GitHub's `backend: auto`. A `file:///android_asset/` page that is not in the APK is a FAIL (`webview-missing-page`):
a phone shows an error page there. Measured on `samples/webview.apk` (2026-12-12): on the emulator (real WebView 83) explore
tapped its HTML buttons and links, the JS bridge answered, and an external link opened the browser.

Since 1.1.24 the app's **Java side of the page** is run too (`-Dapkrun.webviewdrive=false` turns it off), and the WARN lists
what each part did:
* the page-load callbacks: the app's `WebViewClient.onPageStarted` / `onPageFinished` (and `WebChromeClient.onReceivedTitle`
  with the page's `<title>`);
* each `<a href>` of the page through the app's `shouldOverrideUrlLoading`: `true` with the intent it started (an external
  link opening the browser), or `false` (the WebView loads it). A local page it loads is read and run the same way, up to 5
  pages (`-Dapkrun.webviewpages`); one missing from the APK is a FAIL;
* each JS bridge call written in the page (`Android.showToast('hi')` in an `onclick` or a `<script>`) whose arguments are
  literals: the `@JavascriptInterface` method is called and its return value, toast or started activity is listed. A call
  whose argument is JavaScript code (`Store.save(document.title)`) is listed as not called. A bridge method that throws is a
  FAIL (`webview-java`): on a phone the page gets a JavaScript error and the button does nothing.

The page is read from the APK's assets or from the string given to `loadData` / `loadDataWithBaseURL`; a web page
(`https://...`) is not fetched. Still not run: the page's own JavaScript (DOM changes, other scripts), and how it looks.
On a phone bridge methods run on a background thread, here on the main thread. Measured on `samples/webview.apk`
(2026-12-12): the bridge's toast and return value, the external link's VIEW intent, page2 followed, and the planted
`Store.save('')` exception were all found.

### Emulator: accessibility services, keyboards, system dialogs
* `--a11y`: finds the app's AccessibilityService (`cmd package query-services`; dumpsys is unusable once the watchdog guard has
  deferred a kill), reads its config XML with aapt2 (event types, flags, can-perform-gestures, touch exploration, key filtering),
  runs a 12-gesture battery (edge swipes from all sides, centre swipes, double tap, long press, BACK, RECENTS) with the service
  OFF as a control, enables it exactly as Settings does (`enabled_accessibility_services` + `accessibility_enabled`), runs the same
  battery again and reports per gesture whether the result DIFFERS from the control (screenshot difference, app on top from
  `am stack list`). Only a difference is credited to the service. Then the previous settings are restored.
  4 of 40 apps had one: home-screen launchers, an emergency light, an offline assistant, Nova launcher.
  Measured on מסך הבית מתקדם (gesture launcher, emulator): 29/29 PASS. Its "set as default home app" dialog was answered
  (before: 0 taps), the service was enabled and bound, 12 gestures ran with no crash; 11 behaved as without the service,
  RECENTS differed only by thumbnails (reported as a weak signal, not an effect). Its config listens only to window events,
  so its gestures are probably switched on in its own settings first: the report says "no effect" is not proof of nothing.
* `--ime`: keyboard apps. Enables and selects the keyboard, opens Contacts' "new contact" field, screenshots the keyboard,
  TAPS ITS KEYS (not `input text`, which bypasses the keyboard) and checks that text arrived in the field. Restores the old keyboard.
* `--explore` answers system dialogs the app opens (runtime permission, "set as default home app"): picks the app in the list,
  then confirms, as a user who wants to use the app would; reported with a screenshot. Before, explore saw "left the app",
  pressed BACK 3x and stopped with 0 taps. Bidi marks (U+200E/202B...) around Hebrew names in English dialogs are stripped
  from all uiautomator text. If the app became the default home app, the previous home app is set back at the end
  (`cmd role remove-role-holder` alone does not do it on Android 11).

## 7 apps on the emulator + Robolectric (2026-12-11): what broke in the tool and what was fixed
Apps: Nova Launcher, VLC, iRobot Home (.xapk), EarFun Audio (.xapk), a Yiddish React Native app, OgenPlay, File Manager Pro (kosher).
Each row is a bug of the TOOL (not of the app), found on a real app, fixed, and checked by running again.
| Problem (app) | Before | Fix | After (verified) |
|---|---|---|---|
| Two `android run` at once on the one emulator: taps land in the other app, screenshots/reports mix | no guard | `flock` on `~/.apkrun-android-run.lock`; a 2nd run waits (`APKRUN_RUN_LOCK_WAIT`, 3600 s) then refuses | 2nd run waits, then exits 2 with a clear message |
| Robolectric builds the Application again for every scenario in ONE JVM; EarFun's `com.commond.Log.init` starts a static Thread -> `IllegalThreadStateException` the 2nd time | 1 PASS, 80 FAIL | app_start passed + later scenarios fail at start-up = WARN `harness-reentry`; the launcher/exported screens run alone in a new JVM (`APKRUN_REENTRY_MAX`; since 1.1.13 several at once, 12 per JVM slot) | 0 FAIL; 8 screens really ran (1.1.13: all of them, up to the limit) |
| A missing `.so` in `Application.onCreate` (iRobot `libcore_jni`) then "Could not initialize class" everywhere | 0 PASS, 279 FAIL | `UnsatisfiedLinkError` / `no X in java.library.path` at app start = SKIP(native) for all, with the library name | 279 SKIP, explained |
| The JVM itself aborted (Nova: GC oop map of converted `d80.a.run`), but an app thread's stack contained `callApplicationOnCreate`, so all scenarios were labeled "Application.onCreate threw" and the retry never ran | 339 FAIL `app_start` (wrong cause) | no break on that text when an `hs_err` file exists; when app_start itself aborts the JVM every scenario says so once | 3 `jvm_crash` + 336 `harness` with the true cause. OPEN: the converted method itself (passes ASM BasicVerifier) |
| ...the cause: ASM's Analyzer counts a long/double as ONE stack entry, the JVM as TWO; Nova's `d80.a.run` declared stack 6, needs 8 | JVM abort at every start | JarFix 7 raises maxStack to the real depth in slots | no abort |
| Nova's stdlib is obfuscated: `kotlin.LazyKt` (outside the sandbox) makes the renamed `d70.d`, so `d70.d` was loaded twice | 339 FAIL `loader constraint violation` | JarFix 6b: if a `kotlin/` class references an app class outside `kotlin/`, the whole `kotlin/` tree moves into the sandbox (`apkrun_relocated/kotlin`) | 86 PASS / 10 FAIL / 104 WARN |
| A widget configure screen (VLC `MiniPlayerConfigureActivity`) was opened with an empty Intent: no widget id, it finished at once | FAIL | an activity with an `APPWIDGET_CONFIGURE` filter is launched with that action and `appWidgetId` | PASS |
| VLC's `LibVLC.loadLibraries` calls `System.exit(1)` when libvlc cannot load, from a coroutine, at a random point: the JVM ended with no crash log, 72 times in one run | 1 PASS, 64 FAIL | (1) a shutdown hook prints the exit caller (`APKRUN_EXIT_CALLER`); (2) a SecurityManager (`-Djava.security.manager=allow`) refuses an app's `System.exit` and reports it (NOTE; WARN `app-exit` when its crash handler exits after an error) | 0 JVM deaths |
| R8 desugaring's `j$.util.DesugarCollections` reads `Collections$SynchronizedCollection.mutex` by reflection; Java 17+ modules refuse | 78 screens could not open | `--add-opens java.base/java.util=ALL-UNNAMED` | opens |
| A scenario that never returns (VLC `VideoPlayerActivity`) held the whole run until the 900 s timeout; all later scenarios lost | 66 FAIL `harness` | no new result for `APKRUN_SCENARIO_STALL` s (180; 3x before a JVM's first result) -> JVM stopped, WARN `hang`, the rest re-run | 3 hangs isolated, the rest ran |
| No shared storage in Robolectric: `Environment.isExternalStorageManager()` -> `ArrayIndexOutOfBounds` inside android.os | FAIL | `ShadowEnvironment` mounted + `/sdcard` dir | PASS |
| Robolectric calls `onServiceConnected(null, null)` for a bound service | FAIL | NPE "onServiceConnected ... parameter name/service" = `simulator-limit` | WARN |
| VLC in Robolectric overall | 1 PASS / 64 FAIL | all of the above | 59 PASS / 6 FAIL / 36 WARN: remaining FAILs are VLC's exported TV screens crashing on an empty Intent, and the blocked crash-handler exits |
| Emulator `--explore`: the app re-opened the same Settings screen ("Install unknown apps") after every answer: 6 identical lines, nothing else tried | 6x PASS | a system screen is answered once; a repeat is one WARN + BACK | 1 PASS |
| ...and the answer was BACK: the screen's switch ("Allow from this source", "All files access") stayed off | switch off | an unchecked Switch/Toggle is turned on, then BACK (before the app-name chooser rule, which tapped the header) | OgenPlay `REQUEST_INSTALL_PACKAGES: allow` |
| ...but radio rows are checkable too: "Set Nova Launcher as your default home app?" was answered with "turned on the switch, BACK" | default not set | only `Switch`/`Toggle` classes count as switches | (re-run) |
| Rows of a choice dialog (CheckedTextView) and of a ListView popup ("Group by name") are not `clickable` in uiautomator: "screen without buttons", 52 s wait, BACK | 0 options tried | checkable rows and direct children of a ListView/GridView/Spinner are tap targets | OgenPlay: filter changed נטספארק -> נטפרי |
| Robolectric's LauncherApps knows no app: `getActivityList()` empty, `resolveActivity()` null, so a home-screen app fails its own screens (Nova) | `samples/launcher.apk`: Home FAIL "getActivityList is empty" | `LauncherState` shadow: when no test added entries, answers from the PackageManager (launcher activities, enabled state, ApplicationInfo); builds `LauncherActivityInfo` for Android 9 to 16 | 3/3 PASS on API 28, 34, 36; scenario checks both labels |
| A splash/router screen that opens the next screen and finishes was reported "the app closed its own activity... protection check, do not bypass" (File Manager, VLC, Nova) | WARN, misleading | per activity instance: opened another screen of the app before finishing = PASS `app activity handed over` | VLC/Nova: PASS |
| A launcher test (Nova) left HOME with no default: HOME opened a "Use X as Home" chooser; the next app (iRobot) had it taken for its own dialog, BACK, "explore stopped" with 0 taps | 0 taps | at start a chooser HOME is set to the system launcher; at the end HOME is restored also when it became a chooser; explore opens the app again (2x) when BACK cannot get back | (re-run) |
| `--a11y`: with no default home the battery swiped on the chooser and on Chrome's welcome page; "98.5% different from the control" was noise | false effects | a launcher under test is the default home for the battery (restored after); a difference counts only if both runs started from the same screen | (re-run) |
| Speed: `uiautomator dump` waits for an idle UI | ~8 s per read | animations off in `run` (`APKRUN_KEEP_ANIMATIONS=1` keeps them), `--tap-wait 4` recommended (default stays 8). `--compressed` measured: same time, lost 6 of 10 buttons -> not used | OgenPlay 25 taps: 1511 s (with Robolectric in parallel) -> 673 s -> 522 s |

Emulator results (25 taps each, `--a11y` for Nova, the only one with an accessibility service; none of the 7 is a keyboard, so `--ime` did not apply):
| App | Emulator (last run) | Taps | Robolectric (final code) |
|---|---|---|---|
| OgenPlay 1.3 | 37 PASS / 0 FAIL / 0 WARN, 522 s | 25 | (not re-run; 24/26 on 2026-12-10) |
| File Manager Pro 0.4.0 (kosher) | 35 / 0 / 0 | 25 | 17 / 0 / 28 |
| Yiddish (React Native) | 38 / 0 / 0 | 25 | 0 / 0 / 7 WARN `react-native` (cannot run on the JVM: use the emulator) |
| VLC | 38 / 0 / 0 (`--tap-wait 4`; the "Group by" popup rows are tapped) | 25 | 59 / 6 / 36 (was 1 / 64) |
| Nova Launcher + `--a11y` | 54 / 0 / 1 (no gesture changed with the service: its config asks for no events) | 25 + 12 gestures | 86 / 10 / 104 (was 0 / 339) |
| iRobot Home (.xapk) | 13 / 0 / 2 (ANR WARN; the app stops at "check your internet connection": no network in the sandbox) | 3 | 279 SKIP(native) |
| EarFun Audio (.xapk) | 38 / 0 / 1 (20-min explore limit) | 23 (was 5) | 1 / 0 / 80 WARN (8 screens run alone) |

Nova's 10 Robolectric FAILs (`lateinit property appShortcutSearchManager has not been initialized` and a null
LauncherActivityInfo) were the TOOL's: Robolectric's LauncherApps knew no app, so a launcher saw an empty app list and a
null `resolveActivity()`. Since 1.1.1 `LauncherState` (a shadow) answers from the PackageManager; reproduced and fixed
on `samples/launcher.apk` (API 28/34/36), NOT yet re-run on Nova itself (its APK is not in this repo). VLC's 6 Robolectric FAILs are its exported TV and benchmark
screens crashing on an empty Intent (app behaviour, check with a real Intent); iRobot needs network (not testable here);
`apkrun selftest`: ALL OK (2026-12-11).

## Android dev kit: build, decompile, modify, rebuild, sign (`apkrun dev`, 1.1.26)

One loop: **`apkrun dev loop <project>`** builds the APK, runs it with apkrun and prints what failed and where in the
app's code. Fix, run the same command again. Code: `py/devkit.py`.

```
python3 apkrun dev setup                        # ~10 s after `apkrun setup`; nothing to accept
python3 apkrun dev status                       # what is installed, what each build needs
export PATH=$(python3 apkrun dev path):$PATH    # aapt2 apktool jadx smali baksmali d8 r8 kotlinc zipalign bundletool ...

python3 apkrun dev new myapp --lang kotlin --package com.me.app     # light: plain android.*, no Gradle
python3 apkrun dev new myapp --ui views --lang java                 # Gradle + AndroidX + Material 3 widgets (Kotlin or Java)
python3 apkrun dev new myapp --ui compose                           # Gradle + Jetpack Compose + Material 3
python3 apkrun dev warm                         # once per session: Material/AppCompat/Compose into Gradle's cache
python3 apkrun dev loop myapp --explore --locale he                 # build -> smoke --explore -> summary
python3 apkrun dev loop myapp --scenarios checks.json               # build -> scenarios that assert results
python3 apkrun dev loop myapp --emulator                            # build -> apkrun android run (boot it first)

python3 apkrun dev decompile app.apk            # apkrun-decompiled/app/{java/sources, apktool}
#   edit apkrun-decompiled/app/apktool/smali*/... or res/..., then:
python3 apkrun dev loop apkrun-decompiled/app/apktool --scenarios s.json   # apktool b -> zipalign -> sign -> run
python3 apkrun dev loop myapp --release        # Gradle assembleRelease with R8 (minify), signed with the debug key
python3 apkrun dev loop myapp --aab            # bundleDebug -> .aab -> bundletool universal APK -> run
python3 apkrun dev sign some.apk                # zipalign -p 4 + v1/v2/v3 signature (debug key, or --ks with $APKRUN_KS_PASS)
python3 apkrun dev verify some.apk
```

| project folder | how it builds | needs |
|---|---|---|
| `AndroidManifest.xml`, `res/`, `src/` (`.java`, `.kt`), optional `assets/`, `libs/*.jar`, `jniLibs/<abi>/*.so` | light: aapt2 -> kotlinc -> javac (`-source 8`, android.jar boot class path) -> d8, or R8 keeping all app classes and dropping unused library code -> zip -> zipalign -> sign | nothing to accept. No AndroidX/.aar (no dependency resolution): use plain `android.*` |
| `gradlew` or `build.gradle[.kts]` | the project's gradlew, else Gradle 8.14.3; `assembleDebug` (`--release`, `--task`, `--gradle-args`). Writes `local.properties` if missing. An unsigned release APK is aligned and signed | the Android SDK (below) |
| `apktool.yml` (from `dev decompile`) | `apktool b` -> zipalign -> sign | nothing to accept |

**Where each tool comes from** (pinned versions, sha256-checked): the deps release of this repository (aapt2 9.5.3,
android-28..34.jar, apktool 3.0.3, jadx 1.5.7, smali/baksmali 3.0.10, uber-apk-signer 1.3.0 with apksig, bundletool
1.18.3, APKEditor 1.4.9); AOSP zipalign 33.0.2 from inside uber-apk-signer; r8/d8 9.6.1 from Google's Maven repository
(BSD-3/Apache-2); kotlinc 2.5.0 from JetBrains' GitHub release (Apache-2); Gradle 8.14.3 from services.gradle.org when no
Gradle 8.14.3 is on PATH.

**Templates (`dev new`).** Each has English and Hebrew strings (`values-iw`), RTL on, and a `scenarios.json` that
types a name, taps the button and checks the log line, so `dev loop <dir> --scenarios <dir>/scenarios.json` passes from
the start. Library versions live in one place, `VERSIONS` in `py/devkit_templates.py`:
| `--ui` | what | needs |
|---|---|---|
| `light` (default) | `android.app.Activity`, platform widgets | nothing |
| `views` | AppCompat + Material Components 1.13 (Material 3 DayNight theme, MaterialToolbar, MaterialCardView, outlined TextInputLayout, MaterialButton, Snackbar), ConstraintLayout, R8 in release | SDK |
| `compose` | Jetpack Compose (BOM 2025.10.01) + Material 3 (Scaffold, TopAppBar, Card, OutlinedTextField, Button, SnackbarHost, light/dark scheme), Kotlin only | SDK |
Material, AndroidX and Compose need Gradle (they are .aar libraries with resources, resolved from Google's Maven
repository): the light build does not take them.

**With the SDK the dev kit also gives** (`apkrun dev path`): `apksigner`, `dexdump`, `aapt` (build-tools),
`apkanalyzer`, `lint`, `sdkmanager` (cmdline-tools). Not `adb`: the emulator (`apkrun android`) runs its own adb, and
an adb of another version kills that server. `dev warm` builds the two Gradle templates once (about 70 s each the first
time, then seconds), so later builds download nothing and work with `--gradle-args --offline`.

**The Android SDK** (platform 36, build-tools 35, platform-tools; for Gradle builds) is Google's, under the Android SDK
licence, which **the user** must accept. `apkrun dev setup --android-sdk` alone writes the licence to
`.apkrun/dev/android-sdk-license.txt` and stops. After the user agrees: `apkrun dev setup --android-sdk
--accept-android-sdk-license` (sdkmanager from dl.google.com; installs into `.apkrun/dev/android-sdk`, separate from the
emulator's `~/android-sdk`). An existing SDK is used as is: `$ANDROID_HOME`, `$ANDROID_SDK_ROOT` or `sdk.dir` in
`local.properties` (GitHub runners have one with the licences accepted).

**Measured in a Claude Code session (4 CPU, 15 GB, 2026-12-13):** `dev setup` 9 s. `samples/src/tipcalc` (Kotlin + Java):
build 10 s, scenarios 7 s; with a planted rounding bug the loop reports `text is 'Each pays 93.33', expected equals 'Each
pays 93.34'`, fixed -> 3/3. A real F-Droid app (RPN 2.0.4): decompile 3 s, a smali string and a resource changed, rebuild
+ align + sign 1 s, the scenario sees the patched code run. Android SDK (after the user accepted its licence): 25 s.
Gradle, first build with an empty cache: Material 3 views (Kotlin) 69 s, Compose Material 3 70 s; each template's
scenario passes, and `--explore --locale he` taps the MaterialButton and shows the Snackbar, right to left. Java views
`--release` (R8) 64 s, 2.2 MB; `--aab` -> universal APK 7 s, runs. A build with nothing changed: 1-2 s.

**Network.** In a Claude Code session every source above is reachable (github.com's web pages and API answer 403, but
release downloads work). A sandbox that blocks dl.google.com, JetBrains or Gradle: run `tools/colab_mirror.py` once in
Google Colab. It copies r8, kotlinc and Gradle, sha256-checked, into release `devkit-v1` of this repository (token from
Colab Secrets `GITHUB_TOKEN` or getpass, never printed), and `dev setup` falls back to that release. The Android SDK is
never mirrored (its licence is per user).

**Modifying apps.** Decompiling and rebuilding is for apps you build or may change (your own, open source). The rule of
this tool stays: never patch an app to get past its own protection or environment checks so that a test "passes".

## Samples
`samples/good.apk`, `samples/broken.apk`, `samples/simapp.apk` (+ `scenarios/sim_demo.json`) (sources + build script in `samples/src`) back `apkrun selftest`. `samples/r8.apk` imitates what R8 leaves in real apps (a removed constructor, a class merged into guava, a disabled provider); `.github/ci/check_samples.py` checks all of them.

## Pinned real apps (regression check)
`.github/ci/corpus_pinned.json` lists 10 real F-Droid apps pinned by versionCode and SHA-256, each with a measured baseline
(pass and fail counts) and, when it does not pass everything, a `knownFailure` reason. `.github/workflows/pinned.yml` runs
them on every change to the tool: fewer passes or more fails than the baseline is a regression and turns CI red; a better
result asks to raise the baseline. Download falls back from F-Droid's repo to its archive (old versions move there) and
to a mirror; every file's SHA-256 is checked. The nightly corpus (`corpus.yml`) keeps picking other apps each night.

## Unit tests for the tool itself
`python3 -m unittest discover -s apk-runner/tests` runs in about a second with no downloads, emulator or JVM: the manifest
parser, the binary manifest reader (`py/axml.py`) on every sample, split bundles (`.xapk`/`.apks`/`.zip`), the `he`->`iw`
resource patch, the sha256 check on downloads (a `file://` release stands in for GitHub), emulator scenario matching and
`report.html`. CI runs them on every PR (job "Unit tests"). Add a test when you fix a bug in one of these parts.

## Third way from a session: `apkrun github check|run|result`
`apkrun env` checks whether this session can run the app on GitHub Actions (a `gh` client or `GH_TOKEN`, and a repository
the session may push to; APK-Runner-tool itself only with `--repo`). With the user's yes, `apkrun github run app.apk
[--repo OWNER/REPO] [--backend auto|robolectric|emulator|both] [--emulator-api 30|34] [--animations] [--scenarios f.json]`
pushes a temporary branch `apkrun-test/<time>` (the app in `.apkrun/` and a one-off workflow that runs only on that branch
and calls `.github/workflows/apk-test.yml`), waits `--wait` s, writes each job's log, its report lines and the screenshots
(read back from the log) to `apkrun-report/<app>/github/`, and deletes the branch (`--keep-branch` keeps it). The temporary
commit is built from the default branch's trees only (no file contents are downloaded). Videos and logcat stay in the
run's artifacts. Full guide: `docs/GITHUB_ACTIONS.md`.

## Second way: real Android in the Google emulator (`apkrun android ...`)
Slow, optional. Robolectric stays the fast default. Needs ~6.5 GB free disk, ~4 GB RAM; works without KVM (software CPU, TCG).
```
python3 apkrun android setup            # downloads the android-v2 release (emulator, platform-tools, API 30 x86_64 default image), verifies sha256, makes AVD
                                        # --image google_apis: the android-v1 release instead (Play services, Chrome, ARM translation)
                                        # --for app.apk: picks google_apis when the app's native code is ARM only, else default
                                        # --api 34 (or APKRUN_EMU_API=34): Android 14 instead, via the SDK's sdkmanager; needs KVM
python3 apkrun android boot --wait 240  # starts emulator DETACHED; repeat this call until it prints BOOTED
                                        # (--fresh wipes /data, --full keeps all Google apps, --no-gms also disables Play services)
python3 apkrun android status
python3 apkrun android run app.apk [--observe 20] [--tap x,y] [--package pkg]
python3 apkrun android stop
```
`run` = watchdog guard check, adb install (600 s; skipped when the same APK is already installed and `--package` is given;
a different signing key is reported and the old copy uninstalled), HOME, monkey launch, wait until the process exists (up to 150 s),
process-alive check, **did the app close its own activity** (`wm_finish_activity ... app-request` -> WARN), logcat crash/ANR scan
(main, system, crash, events buffers), tap steps, screenshot, `su 0 id` check. Pass `--package` (from `apkrun inspect`): it makes
repeated runs fast. Use a tool-call timeout of 600 s: a first install + launch took 5-7 min. Report format as above (`report.txt`, `report.json`, `logcat.txt`, `screen.png`).

### Video (`--video`, `--animations`)
`apkrun android run app.apk --video` records the device screen with Android's `screenrecord` from the launch to the end
of the run (720 px wide, one part per 170 s, joined with ffmpeg) -> `video.mp4`, checked for length and for an all-black
picture; a recording longer than 135 s also gets `video-fast.mp4`, the same recording sped up evenly to about 90 s
(nothing cut). If that fails, `walkthrough.mp4` instead: a slideshow of the run's screenshots. `apkrun smoke/run ... --video`
(Robolectric, implies `--screens`) always makes the slideshow: Robolectric renders single frames, there is nothing to
record. Each slideshow frame is a real screenshot with a caption (what was tapped, what happened) and the line
"NOT a screen recording". `report.json` has `video` (`kind`: `recording` | `slideshow`). Needs ffmpeg for MP4 (else an
animated GIF with Pillow; else none, with the reason in the report). `--animations` keeps the emulator's animation scales at 1
(default: 0, faster taps) so the recording shows real transitions. `python3 py/video.py slideshow REPORT_DIR` makes the
slideshow again from an existing report folder of either backend.

### Scenarios on the emulator (`--scenarios file.json`)
`apkrun android run app.apk --scenarios file.json` runs the scenario format above on the real device, after the launch
check: each scenario starts with the app stopped, steps wait for the screen (or the device state) instead of a fixed
sleep, and the first failing step ends the scenario with a screenshot. Supported: `launch_main`, `launch`, `click`,
`long_click`, `set_text` (any language: pasted through the clipboard by `android/SetClip.java`), `assert_text`
(`equals`, `contains`, `regex` = whole text, `matches` = part), `assert_exists`, `assert_gone`,
`assert_activity_started`, `assert_log`, `start_service`, `broadcast`, `deliver_receiver`, `grant`, `back`, `home`,
`wait`, `screenshot`, `dump`, `rotate`, `fail`, and device simulation:

| op | fields | how | checked |
|---|---|---|---|
| sim_call | `number`, `action` ring / accept / end | emulator console `gsm call/accept/cancel` | telephony state RINGING / OFFHOOK / IDLE |
| sim_sms | `from`, `text` | console `sms send` | console answer |
| sim_network | `connected`, `wifi`, `mobile` | `svc wifi/data` | `dumpsys connectivity` active network |
| sim_location | `lat`, `lon` | console `geo fix` | console answer |
| sim_battery | `level`, `charging`, `plugged`, `temp`, `status` (`current_ua`, `voltage`: not settable, listed) | `dumpsys battery set/unplug` (reset after the run) | `dumpsys battery` |
| sim_telephony | `call_state`, `incoming_number` | the Robolectric step, mapped to sim_call | as sim_call |

Differences from Robolectric: the emulator reads what is on the screen, so after a click opens a new screen, check the
new screen (Robolectric can still read the old one). `call`, `assert_shell`, `assert_toast` and the lifecycle steps
do not run on the emulator: they are listed as NOT RUN and make the scenario a WARN. The file's `locale` is set as the
app's own language on Android 13+ (`cmd locale set-app-locales`, as Settings does); on Android 11 the emulator keeps
English (a WARN says so). `click`, `set_text`, `assert_text` and `assert_exists` scroll the screen's scrollable area to
find an element below the fold (`"scroll": false` to not). `assert_activity_started` also takes `action` /
`data_contains` (read from ActivityTaskManager's `START u0 {...}` log; Android 14 keeps only scheme://host/ of the data).
Each scenario starts with the app force-stopped, which also stops its services: a scenario cannot rely on a service the
previous one started. `start_service` reaches exported services only (adb runs as the shell user).
`scenarios/good_emulator.json` is the example CI runs.

### Workarounds baked in (needed in 1-CPU and 4-CPU sandboxes without KVM)
- Emulator refuses <2 host CPUs -> tiny LD_PRELOAD shim (`~/.apkrun-shim/libncpu.so`, needs gcc) reports 2 CPUs.
- No KVM -> `ANDROID_I_WANT_MY_TCG=yes` + `-accel off`.
- Emulator wants >7.3 GB free to create /data -> a SPARSE 6 GB ext4 `userdata-qemu.img` is pre-made with mke2fs.
  (A raw template without a filesystem leaves /data unmounted and system_server never starts: verified.)
- Tool calls die at 300 s and kill background jobs -> emulator started with `start_new_session` (setsid); `boot --wait` is resumable.
- Do NOT `pkill -f emulator` from a tool call: the pattern matches the calling shell. Kill by pid (the tool does).

- **Watchdog guard** (`android/WatchdogGuard.java`, prebuilt `android/wdguard.jar`, started by `boot` and `run`): Android's
  Watchdog kills system_server when its main thread is blocked 60 s (`watchdog: Blocked in handler on main thread`, seen in the
  events log). Under TCG that happens during normal boot -> framework restart loop -> `Can't find service: package`. The guard is an
  `IActivityController` (the hook `monkey` uses) run with `app_process`; it answers the watchdog "keep waiting". ANRs of the app under
  test are handled normally (reported); ANRs of every other process (SystemUI, Google apps) are waited out without the
  "isn't responding" dialog, which otherwise covers the app in the screenshot. The report lists both counts. Disable: `APKRUN_NO_GUARD=1`.
- **Lite mode** (default): after the first boot 20 Google apps that are not needed for testing (search, messaging, Docs, YouTube,
  Chrome, ...) are disabled with `pm disable-user`, and llkd is stopped. Measured: Google apps ranked right after system_server in CPU time.
- **Busy screens in `--explore`** (Windroid, 2026-12-10): `uiautomator dump` needs an idle UI, so a progress bar or animation
  makes the screen unreadable. explore used to treat that as "not in the app" and pressed BACK 4 times, which left Windroid in
  the middle of its engine install. Now it checks whether the app is the top app (`/proc/<pid>/oom_score_adj` == 0: `dumpsys`
  answers "Service dumps disabled due to hung system process" once the guard deferred a watchdog kill) and, while it is,
  waits and retries (screenshot `screens/busy-*.png`, a `busy screen` line in the report) until `--explore-minutes`.
- **Screens with nothing to tap** (Windroid's "installing the engine... 0%"): explore used to press BACK when a screen had no
  new buttons, also on a progress screen. A screen of the app with no clickable element at all is now waited on while its text
  changes or the app keeps using CPU (`/proc/<pid>/stat`, > 1 s per poll); BACK only after 3 polls with no change and no CPU.
  Reported as `wait screen` (PASS when buttons appear, WARN when it froze or `--explore-minutes` ran out), screenshot `screens/wait-*.png`.
- **Process start timeout**: Android kills a process that has not attached 10 s after its fork (`am_kill ... start timeout`).
  Under emulation a big APK misses it (Windroid, 227 MB, arm64 via ARM translation: the first start every time); the report
  said "the app process never appeared". `run` now detects it, launches again (up to 3 times) and reports a WARN.
- **Old log lines**: `logcat -c` does not clear the `events` buffer, so a previous run's `wm_finish_activity` (BACK presses)
  was reported as "the app closed its own activity". `run` clears all buffers and reads only lines since its own start (`-T`).
- **Visual change**: after a tap whose screen text stayed the same, the screenshot is compared with the previous one (Pillow, if
  installed; status bar ignored). More than 0.2% changed pixels -> "same text, but the picture changed" (Windroid: dark theme
  94%, wallpaper choice 0.7%), instead of "screen did not change".
- **Animations off** (2026-12-11): `run` sets window/transition/animator scales to 0 (as UI test runners do; `APKRUN_KEEP_ANIMATIONS=1`
  keeps them). With animations off `--tap-wait 4` is recommended (default stays 8 for slow apps). Measured on OgenPlay: one
  `uiautomator dump` 8.1 s before, 5.0-7.4 s after (the app was also running, so a rough figure). `uiautomator dump --compressed`
  was tried and NOT adopted: same 8.1 s, and it dropped 6 of 10 clickable nodes.
- **Two system images** (1.1.22). `default` (the default) is plain AOSP Android: no Google apps, boots faster (GitHub KVM,
  measured 2026-12-12: 33 s against 54 s for google_apis, same results on the samples), but **no ARM translation**
  (`ro.product.cpu.abilist` = `x86_64,x86` on API 30, `x86_64` on API 34): an app whose native code is ARM only does not
  install (`INSTALL_FAILED_NO_MATCHING_ABIS`; the report says to use google_apis), and Play services checks answer
  "missing". `google_apis` (release android-v1) has Google Play services, Chrome and ARM translation, no Play Store.
  `--image` / `APKRUN_EMU_IMAGE` picks one; `setup --for app.apk` and `apkrun android image-for app.apk` pick by the app's
  native code; GitHub's `apk-test.yml` does that by itself (`emulator-image: auto`). Until release android-v2 is published,
  setup takes the default image from the machine's sdkmanager (GitHub runners), else android-v1's google_apis image.
  How android-v2 is made: `docs/ANDROID_RELEASE.md`.
- ARM-only apps: the API 30 google_apis x86_64 image has ARM translation (`ro.product.cpu.abilist` =
  `x86_64,x86,arm64-v8a,armeabi-v7a,armeabi`, `libndk_translation.so`), so an arm64-only APK installs and its Java/Kotlin UI runs.
  Its ARM `.so` code runs translated on top of software CPU emulation: very slow (Windroid's zstd extraction of its engine).
- **Shell server, raw screenshots, faster boot detection** (1.1.26, measured 2026-12-13 without KVM): `uiautomator dump`
  and `input ...` run inside one long-lived `app_process` (`android/ShellServer.java`) instead of a new Java VM each
  (screen read 7.6 -> 2.4 s, tap ~5 -> ~0.6 s); screenshots are encoded on the host (~1 s less); `boot` notices
  `sys.boot_completed` within a few seconds. Off: `APKRUN_NO_SHELL_SERVER=1`, `APKRUN_DEVICE_PNG=1`.
- **Warm /data template** (optional): see docs/ANDROID_RELEASE.md. Not adopted: multi-thread TCG, more guest RAM, snapshots.
- `booted()` retries with a 30 s adb timeout: right after boot the guest load is 20+ and a 10 s check reported "not booted" wrongly.

### Honest status (measured 2026-12-10 in a 4 CPU / 15.7 GB / no-KVM sandbox, single-thread TCG)
- `boot --fresh` with the guard: `sys.boot_completed=1` after ~9 min, system_server never restarted during boot. VERIFIED.
- Full `run` on real APKs, all VERIFIED with screenshots: Phone Doctor 7.1 (install, launch, alive, no crash, root `su 0 id`),
  APKTranslatorAi 1.5.0 (8/8, its own storage-permission dialog on screen), HTransfer and HTransfer_fixed (the app closes its own
  activity right after launch: a protection check of the app; reported as WARN, not bypassed). HTransfer_fixed is signed with a
  different key than HTransfer (a phone refuses it as an update).
- First install + launch: 5-7 min (install/dex2oat alone > 200 s). Repeat runs with `--package`: ~1-2 min.
- OPEN: one system_server restart happened later (16:56), while 20 apps were being disabled at once under load; the dropbox entry is
  `system_server_watchdog` "Blocked in handler on PackageManager" and the guard logged no call for it. Cause not found. The system came
  back by itself and later runs passed. If `run` says `Can't find service: package`, wait for `boot` to print BOOTED again.
- Tried and NOT recommended: multi-thread TCG (`-qemu -accel tcg,thread=multi`, 4 cores). All 4 host CPUs were busy, but boot was
  slower and adb then stopped answering. The default stays single-thread TCG (one host core; the other cores stay free for Robolectric).
- Without KVM everything is roughly 10-50x slower than a phone: the emulator shows that the app starts and runs on real Android 11,
  not how fast it is.
