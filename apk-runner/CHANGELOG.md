# Changelog

The version is in `VERSION`; `apkrun --version` prints it, and every `report.json` carries it as `tool_version`
together with `schema_version` (the report format). `schema_version` goes up only when a field of `report.json`
changes meaning or is removed; new fields keep the number.

## Unreleased

- **`apkrun live` (prototype):** keeps an app open on Robolectric and uses it one command at a time, with no new start
  per step: `live start app.apk [--api N]`, `live do "screen" "tap Save" "type milk" "shot"`, `live status`, `live stop`.
  Works on every API level of the Robolectric backend. `stop` writes the usual report and `recorded.json`, the same
  steps as a scenario. README: "Live session".
- New scenario ops: `touch`, `long_press`, `swipe` (real touch events at x,y, also on a dialog or popup), `type`, `enter`
  (the focused field) and `back_press` (BACK to the dialog on top, else the activity).
- Permissions a phone grants at install time are granted: the "normal" ones the app requests (INTERNET) and the ones it
  declares itself ("normal" or "signature"). Robolectric granted none; androidx's `ContextCompat.registerReceiver` then
  threw in onResume below Android 13 (NoNonsense Notes on API 28 and 30). CAMERA and the like still need the `grant` step.
- `android.util.Xml.parse` (SAX) works: its native parser is replaced by the JVM's, with the same handlers. Such apps were
  SKIP native (billthefarmer's Currency). Nothing outside the document is loaded unless the app sets an EntityResolver.
  Both are checked by `samples/install.apk` + `scenarios/install.json`.
- `set_text` leaves the cursor after the text, and `click` on an EditText gives it the focus, as on a phone.

## 1.1.39 (2026-12-31)

- `setup` no longer depends on apt-get alone for a JDK. Where apt is blocked, hangs or has no root, it downloads Temurin 21
  from Adoptium into `.apkrun/jdk` (x64 / aarch64), and every later command uses it. A failed `apt-get update` is not
  followed by an install attempt on the same archive. `APKRUN_SKIP_APT=1` goes straight to the download,
  `APKRUN_JDK_URL` / `APKRUN_JDK_SHA256` set another source and its checksum.

## 1.1.38 (2026-12-30)

Tool bugs from the nightly F-Droid corpus run of 2026-12-30 (read from the branch nightly-results).

- ServiceWorkerController.getInstance() asked WebViewFactory for a provider Robolectric does not have
  (UnsupportedOperationException). Capacitor apps call it first thing in onCreate (app.solyto, dev.margani.ghest).
  A harness controller keeps the settings and client; no service worker runs.
- Every start has a back camera with a flash and a front camera, in camera2 and the old Camera API: camera and
  flashlight apps read element 0 of an empty list (vectorcamera, flashlighttiramisu). Frames are not simulated.
- ApplicationInfo.nativeLibraryDir is an empty directory, not null: SoLoader did new File(null) in
  Application.onCreate and the app never started (com.rootmyandroid). Loading an ARM .so from it is still SKIP native,
  including SoLoader's own "couldn't find DSO to load: libreactnative.so".
- A service whose class has no constructor without arguments is started through the app's AppComponentFactory, as on
  a phone; when nothing can make it, it is WARN no-default-constructor (Android cannot start it either), not a tool
  suspect (treehouses' GPSService).

## 1.1.37 (2026-12-29)

Tool bugs from the nightly F-Droid corpus run of 2026-12-29 (read from the branch nightly-results).

- OpenGL ES's EGL (javax.microedition.khronos.egl) ran the API stub, since Robolectric never takes javax.* into its
  sandbox: "RuntimeException: Stub!" in EGLContext.getEGL on 17 screens of Mupen64Plus, which reads the GL version as
  each screen starts. apkrun now has an EGL outside the sandbox that answers like a phone with a GPU (one display, one
  RGBA8888 config, contexts and surfaces) but draws nothing; glGetString names an "apkrun, no GPU" renderer. JarFix
  routes the app's EGLContext.getGL() calls so they link (Robolectric takes the GL interface itself into the sandbox).
- Bitmap.createBitmap(DisplayMetrics, w, h, Config, hasAlpha, ColorSpace), the overload Compose's ImageBitmap uses, is
  not shadowed by Robolectric's legacy graphics and returned null ("bm is null" in app.brix). JarFix points the app's
  calls at a harness method that makes the bitmap with the shadowed overload; with --screens the real method runs.
- An internal (not exported) service started with an empty Intent that throws is WARN launched-out-of-context, as for
  internal activities (Mupen64Plus's CacheRomInfoService: "Invalid parameters").
- corpus_summary: an app's code under another package than its id (Mupen64Plus: paulscode.android.mupen64plusae) counts
  as app code, so its exceptions are not "no app frame in the stack".

## 1.1.36 (2026-12-28)

Tool bugs from the nightly F-Droid corpus run of 2026-12-28 (read from the branch nightly-results).

- A default uncaught-exception handler exists before the app starts, as Android's process always has one. ACRA's
  ErrorReporterImpl chains to it with `!!` and threw a bare NullPointerException in attachBaseContext, so the app never
  started (HardWhere, AndStatus).
- The `android` and WebView system packages carry a (made-up) signature: Retro Music's PackageValidator threw
  "Platform signature not found" when it read the platform's.
- A class whose static initialiser loads a .so fails later with "Could not initialize class" whose text carries the
  UnsatisfiedLinkError; that is SKIP native now, not a tool suspect (sshd's SshdService, jni-dropbear).

## 1.1.35 (2026-12-28)

Tool bugs from the nightly F-Droid corpus run of 2026-12-27 (read from the branch nightly-results).

- Own-service binding was off since 1.1.33: Robolectric keeps one shadow per class, and `ActivityDisplay` (a second
  ContextImpl shadow listed after `OwnServiceBinding`) replaced it. `getDisplay()` now lives in `OwnServiceBinding`,
  the one ContextImpl shadow.
- A binding to another app's service that no installed package provides returns false and never connects, as on a
  phone. Robolectric called `onServiceConnected(null, null)` and fr.kanis.foldio's MainActivity crashed on the null
  ComponentName.
- android.util.Log outside the sandbox: an app class that a JDK service loads with the system class loader (MAXS's
  java.util.logging Handler) saw only the API stub and the app never started ("Stub!", MAXS Bluetooth and
  ContactsRead). A small `android.util.Log` that writes to stderr now comes before the stub on the class path
  (`harness/outside`); the sandbox still uses Robolectric's.
- JarFix 12: calls to methods Android's libcore adds to java.* (`InetAddress.parseNumericAddress`, `isNumeric`) go to
  `apkrun.LibcoreJvm`. Checked on a generated class; net.stargw.fok's VPN service still fails the same way in the
  corpus and JarFix found no such call in its classes, so where its call comes from is still open.
- Koin's global context is reset with the other process singletons ("A Koin Application has already been started",
  F-Droid client com.machiav3lli.fdroid, FLAKY).
- A component the manifest declares whose class is in no dex of the APK (R8 removed Compose tooling's PreviewActivity
  in goodtime) is SKIP declaration-only, not a simulator limit. `PREP_VERSION` 34.
- androidx.webkit's "not supported by the current version of the framework and the current WebView APK" is a
  simulator limit (Robolectric has no WebView APK), not an app FAIL (FOSS Browser, 3 screens).
- Corpus summary: the prepare notes also come under an app's first tool-suspect stack when its start passed.

## 1.1.34 (2026-12-24)

Tool bugs that came back in the nightly F-Droid corpus runs of 2026-12-18..23.

- AndroidKeyStore: the JVM has no such provider, so `KeyStore.getInstance("AndroidKeyStore")` threw (openHAB: every
  scenario, Readeck). New provider `JvmKeyStore` keeps keys in memory: KeyStore, KeyGenerator (AES, HMAC) and
  KeyPairGenerator (RSA, EC) with Android's `KeyGenParameterSpec`; a key pair gets a self-signed X.509 certificate;
  `getEntry(alias, null)` works without a password, as on a phone. No hardware protection or attestation.
- The APK's Java resources (files outside res/, assets/, lib/, META-INF/ and kotlin/) are copied into the converted jar.
  threetenbp reads its time-zone database `org/threeten/bp/TZDB.dat` that way: "No time-zone rules found for 'TZDB'"
  (two Fahrplan apps). `PREP_VERSION` 33.
- androidx.test: an app that ships a shrunk copy (Play Notepad, One List) replaced the monitor Robolectric runs on:
  "NoSuchMethodError Checks.checkNotNull" at every activity launch. The harness's androidx.test now comes first.
- An app's own AppComponentFactory that builds receivers from a DI graph (Metro in Burkan) threw while Robolectric
  installed the app, before onCreate, so the app never started (14 of 14). Such a receiver is now created when a
  broadcast arrives, as on a phone, and `deliver_receiver` goes through the app's factory too (a receiver with no
  no-arg constructor failed there). Burkan now starts (6 of 14 pass); its services and receivers still need the
  factory to have built the Application, which Robolectric does itself, so they stay WARN simulator-limit.
- "Call while result is not pending" in ProfileInstallReceiver came back (Lotus). The cause: the app ships an R8-shrunk
  copy of guava's `failureaccess` (InternalFutureFailureAccess without its constructor), so every guava future failed,
  Robolectric's PendingResult with it. guava's failureaccess jar now comes first together with guava. A receiver that
  sets a result with no PendingResult still gets one, as a phone always provides; the log says so, and when none can
  be made the error says why.
- A receiver declared disabled whose class is abstract (androidx.tracing's StartupTracingConfigStoreIsEnabledGate, a
  switch read through the package manager) is SKIP declaration-only, not FAIL (Play Notepad). The receiver fallback
  constructor ignores Java access, as ART does for manifest components.
- Corpus workflow: an APK download that fails with a server error, a rate limit or a dropped connection is tried again
  (5, 15, 45 s), then from a mirror (ftp.fau.de). On 2026-12-18 f-droid.org answered 502 for 31 of 40 apps. The
  SHA-256 from the index is still checked.

## 1.1.33 (2026-12-18)

Tool bugs found by the nightly F-Droid corpus runs of 2026-12-16 and 2026-12-17 (Robolectric and emulator).

- State between scenarios:
  - WorkManager stayed uninitialised from the 2nd scenario on (5 apps; passed only when run again alone): the tool
    reset WorkManager's singleton but not androidx.startup's `AppInitializer`, so `InitializationProvider` skipped
    `WorkManagerInitializer`. `AppInitializer` is now reset with the other process singletons.
  - An app whose 2nd start fails in `attachBaseContext` (K-9 Mail: Koin "already started", 59 scenarios) is now
    handled like one that fails in onCreate: those scenarios run alone in a new JVM or are reported as
    `harness-reentry` (WARN), not FAIL. Any result written in that JVM counts as proof of a first start (it used to
    need the JVM's first scenario to pass).
- Gson clash: an app that ships only part of gson (One List: `TypeToken` without `JsonReader`) still came first and
  the harness died writing every result (`NoSuchMethodError TypeToken.get`). Any shipped gson or guava class now puts
  the harness's copy first.
- Android 15/16 classes: JarFix 11 adds an empty stand-in for each `android.*` class the app names that API 34 does
  not have (`ComponentCaller` in `onNewIntent(Intent, ComponentCaller)`, `DevicePresenceEvent`), so listing an
  activity's methods no longer throws `NoClassDefFoundError` (Translate You, rotate). Calling one throws
  UnsupportedOperationException; the report notes which were added.
- An app that declares `<permission android:name="android.permission.BLUETOOTH">` (EDL Dashboard) made Robolectric
  refuse the package before any scenario: platform permission names are allowed now.
- Simulations:
  - The system package `android` and the WebView package (`com.google.android.webview`) are installed, so
    `getPackageInfo("android")` and `WebView.getCurrentWebViewPackage()` answer as on a phone.
  - `getDisplay()` from an Activity: Robolectric gives activities the Application's context, which has no display,
    and Sky Map failed every launch. While an Activity callback runs, the default display is returned.
- Reporting:
  - "The JVM exited with code 1 with no crash report" (Simple Time Tracker, Mastodon) now includes the JVM's last
    output lines, and a start failure keeps every "Caused by" that was past the 2500-character cut.
  - `org.lsposed.hiddenapibypass` frames count as a simulator limit (Fold Switcher).
  - "RuntimeException: Stub!" counts as a simulator limit: an app class that a JDK service loads itself (MAXS
    ContactsRead's java.util.logging Handler, which calls android.util.Log) runs outside Robolectric's sandbox.
  - Corpus summary: a Robolectric FAIL/WARN screen that the emulator stage opened fine counts as tool-suspect,
    whatever its stack shows (One List, AndStatus).
- Emulator: an app with no launcher screen (MAXS ContactsRead) was "launch failed" after 150 s of waiting for a
  process nobody starts; it is now a WARN "no launcher screen" and the wait is skipped.

## 1.1.32 (2026-12-16)

Tool bugs found by the nightly F-Droid corpus runs of 2026-12-13..15 (Robolectric and emulator).

- Quick Settings tiles: a TileService crashed when the tool ended it (`ClassCastException: ShadowTileService cannot be
  cast to ShadowService` in `TileService.onDestroy`). New shadow `TileShadow` (a ShadowService, with getQsTile,
  unlockAndRun, startActivityAndCollapse, isLocked/isSecure). A `BIND_QUICK_SETTINGS_TILE` service now gets its own
  scenario: tile added, listening, clicked, stopped, with the tile's state in the events.
- Binding to the app's own service: Robolectric connected with `onServiceConnected(null, null)`. `OwnServiceBinding`
  creates the service (BIND_AUTO_CREATE), calls onBind and connects with the real ComponentName and binder, later on
  the main thread as on a phone (creating it inside bindService ran the service's onCreate inside the caller: Hilt
  "Scoped provider was invoked recursively" in LittleRelay). unbindService calls onUnbind and ends a service that was
  only bound; stopService/stopSelf leave a still-bound service running. `APKRUN_NO_OWN_BIND=1` turns it off.
- "The JVM died at start" was four different conversion problems:
  - MultiDex.install fails on the JVM (`Field pathList not found`) in attachBaseContext: JarFix 10 makes it do
    nothing, as on Android 5+ (legacyphotoframe, dsbdirect). A failure in attachBaseContext is now reported as
    `app_start` "the Application failed to start", not as a dead JVM.
  - An app that ships JUnit (diditakemymeds bundles junit 4.12) replaced the harness's own JUnit runner: the
    harness's JUnit now comes first on the class path.
  - ACRA 4.x needs `com.android.internal.util.Predicate`, which API 34 no longer has (gps2): added to the harness.
  - The "NOT CONVERTED" note counted the Kotlin classes JarFix moves to `apkrun_relocated/` as lost (the hint in the
    report): they are now counted under their new name.
- Simulator limits shown as app failures:
  - SD Maid SE: `IllegalAccessError ImmutableSet.construct`: R8 made a private static method of the app's guava
    public, the harness's grafted guava kept it private. JarFix opens private static members too, and only guava/gson
    are grafted (`first-g4`). External storage is set up before Application.onCreate.
  - Blocker: LSPosed HiddenApiBypass renamed by R8 (class `d62`) was not recognised; JarFix 8b now finds it by its
    contents (Unsafe in the static initialiser plus the library's strings) and maps its methods by descriptor.
    A failure that still comes from ART internals (Unsafe/HiddenApiBypass/VMRuntime exemptions) is WARN
    `simulator-limit` (a tool suspect in the corpus summary), not an app FAIL.
- Kotlin coroutines "Module with the Main dispatcher is missing": the APK's `META-INF/services/*` were not copied into
  the converted jar. They are now (names of relocated classes mapped).
- Compose `IncompatibleClassChangeError ... is in an indirect superinterface` (R8 retargets `super.m()` to the
  interface that declares the default method; ART accepts it, the JVM does not): JarFix 5c declares that interface on
  the class directly (cloudsound).
- 180 s hangs: an endless animation made Robolectric's paused looper run Choreographer frames back to back and advance
  its clock forever (`ActivityController.visible` never returned). A watchdog (`FrameLoopGuard`) sees the main thread
  stuck in frames while the clock runs ahead and switches frames to real-time pacing (`ShadowChoreographer.setPaused`),
  with a note in the report (subtracks, sinceus, comfychair). `APKRUN_NO_FRAME_GUARD=1` turns it off.
- State between scenarios: a content provider already started with the app is reused instead of created again
  (muzei: WorkManager "already initialized"), and services still running when a scenario ends are destroyed (squeezer:
  "Session ID must be unique"). WorkManager's process singleton is cleared at each start, as a new process would have
  it (muzei: "WorkManager is already initialized" from the scenario before).
- The stub of `media_metrics` answered `getPlaybackSessionId` with null: ExoPlayer's playback thread died on it and every
  later player call failed ("sending message to a Looper thread that has died"; podcasts, subtracks). It now answers a
  new id each time, as a phone does.
- Emulator: "the app process never appeared" while the app's screen was resumed (rootmyandroid on google_apis). The
  process check now asks `pidof`, then `ps -A`, then the system's own am_proc_start/am_proc_died records.
- `PREP_VERSION` 31: converted jars are rebuilt.

## 1.1.31 (2026-12-13)

- `apkrun dev` build with Gradle: when it fails, the error now shows Gradle's whole cause chain (which library, from
  which address, and the network error), not only "Could not resolve all artifacts".
- CI dev kit job: a Gradle build runs again (up to 3 tries) only when Gradle could not download its libraries
  (`.github/ci/gradle_retry.sh`); any other failure still stops at once. Gradle's downloads are cached between runs,
  and the Gradle logs are kept as an artifact when a build fails.
- CI dev kit job: the cause of the failures was Maven Central answering GitHub's runners with HTTP 429 (Too Many
  Requests). A Gradle init script (`.github/ci/maven-mirror.init.gradle`, CI only) puts Google's official mirror of
  Maven Central first; the projects' own repositories stay after it.
- Releases of the tool: workflow `tool-release.yml` (by hand, on main) publishes release `V<version>` with the notes in
  `docs/releases/V<version>.md`, after `.github/ci/release_check.py` checks the tag against `VERSION` and the notes file.
  It stops when the tag or release exists. CI runs the same check on the current version's notes.

## 1.1.30 (2026-12-13)

Warm /data template for the google_apis image too (the image apps with only ARM native code run on).

- `apkrun android setup` looks for its image's template in release `android-data-v2`, then `android-data-v1` (published
  2026-12-13 with the default image's template). A release is never changed, so google_apis goes into the new tag.
  `APKRUN_ANDROID_DATA_RELEASE` still replaces the list with one release.
- Workflow `android-data-release.yml`: defaults to tag `android-data-v2` and image `google_apis`; on google_apis its check
  also runs `samples/arm64only.apk`; timeout 240 min; a warning when a template was saved while the guest was still busy.
- `make-data` waits up to 45 min (was 15; `APKRUN_SETTLE_MAX`) for the guest to be idle, and records `settled` in the
  manifest. google_apis stayed 100% busy for ~15 min after its first boot: a template saved at the old 15 min cap left
  that work to every boot from it (the first app run was as slow as without a template).
- Measured in a 4-CPU sandbox without KVM, google_apis (setup, boot, then `run --explore 4 --tap-wait 4`):

  | /data | boot | arm64only.apk | good.apk after it | boot to first report |
  |---|---|---|---|---|
  | empty (before) | 800 s | 673 s | 210 s | 1473 s |
  | template saved at the 15 min cap | 290 s | 687 s | 163 s | 977 s |
  | template saved idle (this version) | 296 s | 437 s | 145 s | 733 s |

  What remains after a boot from the template is the work every boot of this image does (Play services, phone, launcher):
  a second boot of an already idle /data was also 100% busy until ~9 min after the start.

## 1.1.29 (2026-12-13)

Emulator without KVM: faster screen reads, taps and boot detection; optional warm /data template.

- **Shell server** (`android/ShellServer.java`, in `wdguard.jar`): one long-lived `app_process` in the emulator runs Android's
  own `DumpCommand` (uiautomator dump) and `Input` classes for each request, instead of a new Java VM per `uiautomator dump`
  or `input tap|swipe|keyevent|motionevent`. Measured without KVM: a screen read 7.6 s -> 2.4 s (same nodes), a tap ~5 s ->
  ~0.6 s. Falls back to the plain adb commands when it is not usable; `APKRUN_NO_SHELL_SERVER=1` turns it off. A dump
  that fails now reads as "screen not readable" instead of the previous screen's file.
- **Screenshots** are taken raw (`screencap` without `-p`) and encoded as PNG on the host: same pixels, ~1 s less each.
  `APKRUN_DEVICE_PNG=1` brings back `screencap -p`.
- **Boot detection**: polls every 3 s (was 10), checks the watchdog guard every 30 s once it runs, and skips the two
  `pm list packages` calls of lite mode on the default image (it has no Google apps). Measured: `boot` returned 27 s after
  `sys.boot_completed=1` before, 1-4 s now.
- **Warm /data template** (optional, release `android-data-v1`): `apkrun android make-data` and the
  workflow `android-data-release.yml`; `setup` downloads it when it exists. See docs/ANDROID_RELEASE.md.
- Tried and NOT adopted: multi-thread TCG (boot much slower), 4 GB guest RAM (no change), emulator snapshots (do not load
  with this emulator without KVM: `Length mismatch ... error while loading state for instance 0x0 of device 'ram'`).

## 1.1.28 (2026-12-13)

From a report of a free Claude chat session (1 CPU, 3.9 GB, no KVM, ~10 GB free disk; Google Maven, Maven Central,
Gradle's hosts and dl.google.com do not resolve there) that ran `env`, `selftest`, `smoke`, `dev setup`, `dev loop` and
`android setup`/`boot` on 1.1.24.

- **`apkrun env` says what the network and the disk allow.** New lines: `NETWORK` (which download hosts answer: GitHub,
  dl.google.com, Google Maven, Maven Central, Gradle's portal and distributions; all at once, at most ~6 s), `GRADLE`
  (`unavailable` with the missing hosts: use the light build or GitHub Actions, do not try `--ui`/`dev warm`/`--gradle`),
  `DISK` (what setup, the dev kit and the emulator take: ~0.6 / ~0.3 / ~4 GB) and, under 6 GB of RAM, `MEMORY` (the booted
  emulator holds ~3.2 GB: a Robolectric JVM next to it runs out of memory). `--json` has `network` and `gradle`.
  `--no-net` or `APKRUN_NO_NET_CHECK=1` skips the check.
- **The emulator on a weak sandbox, as measured.** START_HERE said it does not work there (framework restart loop). With
  the watchdog guard it BOOTED after 6.7 min on the free chat sandbox; running an app there was not measured. `env` still
  chooses Robolectric there, and its sentence to the user now gives the real reasons (slow boot, memory, 12-30 s per tap)
  instead of "the system crashes in a loop".
- **`apkrun android boot` sets itself up** when the SDK or the image is missing, as `smoke`/`run`/`inspect` do (it
  stopped with "not set up").
- **`apkrun dev setup` does not try a dead host twice.** A host that gave no answer (DNS, proxy, timeout) is skipped for the
  rest of the run, straight to the devkit-v1 mirror. `APKRUN_DEV_MIRROR_FIRST=1` tries the mirror first, for a network
  where the original hosts hang. `dev setup --gradle`/`--android-sdk` and `dev new --ui` warn at once when the hosts a
  Gradle build needs do not answer (the mirror holds Gradle, not the SDK or the Maven libraries).
- **START_HERE is short** (17 KB -> 5 KB): first command, the message to the user, running, reading the report, `dev`,
  and the Never/Always rules. The rest moved to `docs/CLAUDE_DETAILS.md`, with a table of which section to read when.
  It now says: a JDK is installed with apt-get on the first run (root + archive.ubuntu.com, ~1 min); `time` exists only
  in bash (`bash -c "time ..."`); the `dev loop` is tried with `dev new` (no sample project in the repository).
- A `START_HERE.md` at the repository root points to `apk-runner/START_HERE.md`.

## 1.1.27 (2026-12-13)

From a report of a free Claude session that built a Hebrew notes app (ListView, an edit screen, a delete dialog) and
tested it with the tool. `samples/screens.apk` + `scenarios/screens.json` (in `expected.json`) check each item.

- **Screens follow as on a device.** After `click`, `back`, `set_text`, `wait` and `idle`, the app's own screen that it
  opened is shown, and a screen that called `finish()` is closed with onPause/onStop/onDestroy; the screen under it gets
  onActivityResult (when it asked) and onRestart/onStart/onResume. Before, a scenario needed a `launch` step for the new
  screen and a `pause` step so that the app saved its note. `"follow": false` on a scenario keeps the old way. **A scenario that checked the first screen right after a tap that
  opens another one now sees the new screen**: add `back` before those checks (as `selftest`'s good-flow does now), or
  `"follow": false`.
  `scenarios/good_emulator.json` (written for the emulator: click -> second screen -> back) now passes in Robolectric too.
- **List rows.** `click` on a row of a ListView/GridView, or on a text in it, runs the list's OnItemClickListener (it
  called performClick() on the TextView, which has no handler, and nothing happened). A view with no click handler passes
  the tap to the nearest view around it that has one. `explore` taps the first 3 rows of such a list (before, it did not
  see them and still said "every element found was tried").
- **Dialogs.** `click`/`assert_*` find views in an open dialog or popup first; `screenshot` draws it on top of the screen
  with the dim behind it (the delete confirmation was missing from the picture); `dump` lists its views. By `text`, the
  best match wins: exact text before "contains", a view with a click handler before one without ("Delete" found the
  dialog's message "Delete this item?" before its button).
- **Right-aligned one-line fields in screenshots.** A singleLine EditText with `gravity="right"` was drawn left of the
  right edge: its text is scrolled into place in onPreDraw, which a screenshot skipped. The pre-draw pass runs first now.
  (The report asked whether the app or the simulation was wrong: the simulation.)
- `explore` with no `activity` explores the screen the scenario is on (or the launcher activity); it failed with "step is
  missing 'activity'" after `launch_main`.
- The `Invalid ID ...` NOTE is printed once per run, with the count over every JVM (the retry run added a 2nd and 3rd copy).
- `apkrun dev setup` when dl.google.com is blocked: the `devkit-v1` release (mirror of r8, kotlinc, Gradle) did not exist yet,
  so the fallback answered 404. The error now says so, how the owner fills it (`GITHUB_TOKEN=... python3
  tools/colab_mirror.py` from Colab or any machine that reaches the sources), and what works meanwhile. The release is now filled
  (r8, kotlinc, Gradle; checked from a sandbox with the original hosts blocked). Gradle's sha256 is pinned like the
  others: reading its `.sha256` from services.gradle.org first stopped setup there before it reached the mirror.

## 1.1.26 (2026-12-13)

**Android dev kit: `apkrun dev`.** Build, decompile, modify, rebuild, align, sign, and one loop that runs the result with
apkrun. `py/devkit.py`; the existing commands and the emulator code are unchanged.

- `apkrun dev setup`: every tool, with no licence to accept: aapt2, android.jar, apktool 3.0.3, jadx 1.5.7, smali/baksmali
  3.0.10, uber-apk-signer, bundletool, APKEditor (the deps release, as before), AOSP zipalign (taken out of
  uber-apk-signer), d8/r8 9.6.1 (Google's Maven repository) and kotlinc 2.5.0 (JetBrains' release), pinned by sha256.
  About 10 s after `apkrun setup`. `apkrun dev path` gives one command per tool (`export PATH=$(apkrun dev path):$PATH`).
- `apkrun dev build <folder>`: a light build with no Gradle and no Android SDK (`AndroidManifest.xml`, `res/`, `src/` with
  `.java` and `.kt`, `assets/`, `libs/*.jar`, `jniLibs/`): aapt2, kotlinc, javac against android.jar (lambdas work: a
  small LambdaMetafactory stub plays the SDK's core-lambda-stubs.jar), d8, or R8 that drops unused library code (the
  Kotlin stdlib: 768 KB -> 12 KB) and keeps every class of the app; zipalign -p 4 and v1+v2+v3 signing, both checked.
  A Gradle project (gradlew or build.gradle[.kts]) builds with Gradle and the Android SDK; an apktool folder is rebuilt
  with apktool.
- The Android SDK has Google's licence, which the USER must accept: `apkrun dev setup --android-sdk` alone writes the text
  to a file and stops; `--accept-android-sdk-license` is given only after the user said yes. It goes to `.apkrun/dev/android-sdk`,
  not the emulator's `~/android-sdk`.
- `apkrun dev loop <project>`: build -> `apkrun smoke` (or `run` with `--scenarios`, or `android run` with `--emulator`) ->
  the result line and, for each FAIL/WARN, the failed step, the error, the app's own stack frames and its last log lines.
  Fix, run the same command again; `loop-history.txt` keeps one line per round.
- `apkrun dev decompile app.apk`: Java source (jadx) for reading, and smali + decoded resources (apktool) for editing;
  `apkrun dev build|loop <out>/apktool` rebuilds, aligns, signs and runs it. Also `dev sign`, `dev verify`, `dev smali`,
  `dev baksmali`, `dev new` (a light or Gradle project in Kotlin or Java).
- `apkrun dev new --ui views|compose`: Gradle templates with Material 3: AppCompat + Material Components 1.13 (Kotlin or
  Java), or Jetpack Compose + Material 3 (Compose BOM 2025.10.01). English + Hebrew strings and a scenario that passes.
  Versions in one place (`py/devkit_templates.py`). `--release` builds with R8; `--aab` builds the App Bundle and runs
  bundletool's universal APK; `dev warm` puts Material, AppCompat and Compose into Gradle's cache once.
- With the SDK, `dev path` also has apksigner, dexdump, aapt, apkanalyzer, lint and sdkmanager (not adb: it would kill the
  emulator's adb server).
- `samples/src/tipcalc` (Kotlin activity + Java class, Hebrew strings) and `scenarios/tipcalc.json` (expected results).
- CI job `devkit`: setup, light build + scenarios, the loop catching a planted bug, decompile -> patch smali -> rebuild ->
  sign -> run, the three Gradle templates, a release build and an App Bundle, with the runner's SDK.
- `tools/colab_mirror.py`: for a sandbox that cannot reach dl.google.com / JetBrains / Gradle, copies r8, kotlinc and Gradle
  into release `devkit-v1` from Google Colab (token from Colab Secrets or getpass, never printed); `dev setup` falls back
  to that release. Not needed in a Claude Code session (measured: every source is reachable).

## 1.1.25 (2026-12-13)

- **Nightly corpus: each app on the image it needs.** The emulator stage of the F-Droid run sends an app whose native code
  is ARM only to `google_apis` (ARM translation) and every other app to `default`, one boot per image. Before, after
  `default` became the default, ARM-only apps would have been "not installable on this image" and left untested. The
  summary table names the image of each app.

## 1.1.24 (2026-12-12)

The Java side of a WebView page runs in Robolectric.

- **WebView drive.** After a scenario, each WebView's page is read (from the APK's assets or the `loadData` string) and the
  app's own Java code for it is run: `onPageStarted` / `onPageFinished` / `onReceivedTitle`, `shouldOverrideUrlLoading`
  for each link (with the intent it started; local pages are followed, up to 5), and each JS bridge call in the page with
  literal arguments (its return value, toast or intent). A bridge method that throws is a FAIL (`webview-java`). The
  page's own JavaScript and its look are still not run; the WARN says so and points to the emulator.
- `samples/webview.apk` has an inline-HTML screen (`InlineActivity`) whose bridge method throws on purpose.

## 1.1.23 (2026-12-12)

WebView screens are no longer a silent PASS in Robolectric.

- **WebView report.** Robolectric's WebView runs no page (no HTML, CSS or JavaScript). A scenario whose screen has a
  WebView is now a WARN (category `webview`) that lists what the app gave it: the URL or the size of the inline HTML,
  JavaScript on/off, each JS bridge with its `@JavascriptInterface` methods, and the app's WebViewClient /
  WebChromeClient. In GitHub's `backend: auto` the WARN sends the app to the emulator, where the real WebView runs and
  explore taps the page's buttons and links (measured on the new sample). A `file:///android_asset/` page missing from
  the APK is a FAIL (`webview-missing-page`). Before: `samples/webview.apk` gave 3 PASS and 0 WARN with nothing tried.
- `samples/webview.apk` (local HTML pages, a JS bridge, an external link, and a help screen whose page is missing on
  purpose); `build_sample.sh` packs a sample's `assets/`.
- A cached APK run again from another folder no longer fails at the end (the report looked for the old path).
- `assert_toast` waits up to 1.5 s (`-Dapkrun.toastwait`) for a toast that a background thread posts late, and a
  thread waiting for a lock counts as still working. CI on a slow runner had missed ChargeGuard's "root granted" toast.

## 1.1.22 (2026-12-12)

The emulator's system image can be plain AOSP Android.

- **Two images: `default` and `google_apis`.** `default` (the new default) is AOSP Android 11 x86_64 with no Google apps;
  on GitHub's KVM runners it booted in 33 s against 54 s and gave the same sample results (measured 2026-12-12). It has
  no ARM translation: an app whose native code is ARM only does not install on it, and the report says to use
  `google_apis`. `--image` / `APKRUN_EMU_IMAGE` picks one; `android setup --for app.apk` and `android image-for app.apk`
  pick by the app's native code; `apk-test.yml` has `emulator-image: auto` (the default) and `apkrun github run
  --emulator-image`. An SDK set up from android-v1 keeps using google_apis until asked otherwise; a changed image remakes
  the AVD at boot. The report names the image, and NOT TESTED lists what the default image cannot show (Play services,
  ARM-only apps). Lite mode skips Google apps an image does not have.
- **Release android-v2.** The default image comes from a new release, android-v2, made by a new manual workflow
  (`Android emulator release`) with `tools/make_android_release.py`; it attaches the packages' licence texts and NOTICE
  files. android-v1 is unchanged. Until android-v2 is published, setup uses the machine's sdkmanager (GitHub runners) or
  falls back to android-v1. Steps: `docs/ANDROID_RELEASE.md`.
- `samples/arm64only.apk` (good.apk with an ARM-only native library): CI checks that the default image refuses it with
  the hint, and a new CI job runs it on the google_apis image from android-v1.
- `assert_toast` waits up to 1.5 s (`-Dapkrun.toastwait`) for a toast that a background thread posts late, and a
  thread waiting for a lock counts as still working. CI on main had missed ChargeGuard's "root granted" toast.

## 1.1.21 (2026-12-12)

The third way, from the session itself.

- **`apkrun env` checks GitHub access.** It looks for a GitHub client (`gh`, or `GH_TOKEN` / `GITHUB_TOKEN`) and a
  repository the session may push to (git checkouts here, or `--repo`; the tool's own repository only when named), and
  prints `GITHUB ROUTE: AVAILABLE` or why not. When it is available, the Hebrew sentence for the user offers the GitHub
  emulator and asks for a yes; when the sandbox is weak and it is not, the sentence says why. `--no-github` skips the
  check; nothing is checked inside GitHub Actions.
- **`apkrun github check|run|result`.** `run` pushes a temporary branch `apkrun-test/<time>` with the app in `.apkrun/`
  and a one-off workflow that runs only on that branch and calls `apk-test.yml` (options: `--backend`, `--emulator-api`,
  `--animations`, `--scenarios`, `--locale`, `--explore`, `--no-video`), waits `--wait` s, and writes each job's log, its
  report lines (boot errors included) and the screenshots read back from the log to `apkrun-report/<app>/github/`.
  `result` keeps waiting for a longer run. The commit is built from the default branch's trees only, so a big
  repository costs nothing to download. The branch is deleted at the end where the session may delete branches;
  where it may not (a Claude Code session's git proxy refuses deletes), the report says so and links the branches page.
- README, START_HERE.md and docs/GITHUB_ACTIONS.md describe it.

## 1.1.20 (2026-12-12)

From a field report (ChargeGuard, a root app that limits the charging current: built with the deps' toolchain, tested on
Robolectric and on a GitHub Actions Android 14 emulator). `samples/guard.apk` + `scenarios/guard.json` reproduce each gap.

- **Services the app starts run.** startService / startForegroundService of the app's own service (a "Start" button)
  only recorded the Intent: onStartCommand never ran, the 2nd tap read as "no visible effect" and explore could not reach
  any screen that depends on the service. Now it is created and started (again on a 2nd start), stopService / stopSelf
  destroy it, and a crash there fails the step. `APKRUN_RUN_SERVICES=0` brings back record-only.
- **Explore taps a Switch / CheckBox with only an OnCheckedChangeListener**, and reports `checked false -> true`.
- **A toast under its own tap.** Explore taps and `click` steps wait (up to 1.5 s) while a thread the app started still
  works: the "root granted" toast of tap #0 was reported under tap #1. The busy-thread check also missed every sleeping
  thread on JDK 21 (top frame `Thread.beforeSleep`) and a thread waiting for a `su` process; `waitShell` gains the same.
- **Scriptable fake `su`.** `--su deny` / `APKRUN_SU=deny`: su exits 1 with no output (root refused). `--su-answers
  file.json` / `APKRUN_SU_ANSWERS` and the step `sim_su` (`match`, `stdout`, `exit`; `deny`, `grant`): a sysfs probe can
  answer, without a test hook in the app. The stdin form (`su` + script) honours `exit N`.
- **`sim_battery` on Robolectric** (same op as the emulator): the sticky ACTION_BATTERY_CHANGED Intent, BatteryManager
  CAPACITY / CURRENT_NOW / CURRENT_AVERAGE / STATUS, isCharging, POWER_CONNECTED / DISCONNECTED and the fake `dumpsys
  battery`. Every scenario now starts with a battery (80 %, unplugged): Robolectric had no battery Intent at all.
- **`assert_activity_started` by `action` / `data_contains`** (a browser link), on both backends.
- **Report:** `screens/` of the `--out` folder is cleared first (an earlier run's PNGs stayed); Robolectric's
  `Unknown element under <service>: property` (Android 14's PROPERTY_SPECIAL_USE_FGS_SUBTYPE) is one NOTE, not a log line
  per result; the root NOTE says when root was refused.
- **Emulator:** scenario steps scroll to find an element below the fold; explore reports a toggle (uiautomator's
  `checked`) and an Intent to another app (`START u0 {act=... dat=...}`, with a note when lite mode disabled Chrome)
  instead of "screen did not change"; a scenario file's `locale` is set as the app's language on Android 13+;
  `sim_battery` takes `plugged`, `temp`, `status`. `log_screens.py fetch` skips jobs that were skipped (no 404 line).
- **Building an app here:** START_HERE.md has the section; `build_sample.sh` stops on a javac or dex error (a pipe to
  grep hid it and built an APK without code).

## 1.1.19 (2026-12-12)

- **Fake answers from Robolectric's own simulation**: since 1.1.15 the report listed calls to the 13 empty service stubs
  apkrun adds itself, but not to services whose answers come from Robolectric's shadows. An app that read the SIM state,
  the operator, the network, Wi-Fi, the last location, the Bluetooth adapter, the sensors or the cameras got a made-up
  answer (SIM ready, a connected mobile network, no last location) and its PASS rested on that without the report saying so.
  `harness/src/apkrun/RecordingShadows.java` extends Robolectric's shadows for telephony, connectivity, Wi-Fi, location,
  Bluetooth (adapter and manager), sensors and cameras (41 methods, each checked with javap against
  shadows-framework 4.16.1 and against the framework on API 28, 34 and 36; each override keeps its parent's
  minSdk/maxSdk). Each records the call (`telephony.getSimState`, `location.getLastKnownLocation`, ...) and returns
  super's answer: what the app gets does not change. Only calls the app's code (or a library it bundles) makes
  directly are listed; the framework's own are not (two pinned apps: `Linkify` reads the SIM country for a TextView's
  `autoLink`).
  `APKRUN_NO_SHADOW_RECORDING=1` turns it off.
- **`SET BY THE SCENARIO`**: an answer a `sim_telephony` / `sim_network` step set before the app asked is not fake from the
  user's point of view: it gets its own line per scenario and `scenario_answers` in `report.json`, and is not counted in
  the `FAKE ANSWERS` summary.
- Calls the app makes in `Application.onCreate` (before the first step) are now kept: the list was cleared at the start
  of each scenario, it is now cleared after the previous scenario's result was written.
- **JarFix read the wrong Android version once API 28 was downloaded**: `runtime_jars()` took the last framework jar by
  name, and `android-all-instrumented-9-...` (API 28) sorts after `-14-` and `-16-`. JarFix then looked up classes in
  Android 9, did not know `PackageManager$PackageInfoFlags` (API 33), and androidx `ProfileInstallReceiver` failed with
  "must be Methodref constant" in 6 of the 10 pinned apps on API 34 (found while checking the shadows on 28/34/36; CI,
  which has only API 34, never saw it). API 34's jar is used when present, else the newest; `PREP_VERSION` 29 rebuilds
  cached work dirs.
- simapp: `Probe.device()` reads the SIM state and the last GPS location with no sim_* step; `sim_demo.json` expects both
  as fake answers and the telephony/network scenarios as `SET BY THE SCENARIO` (7 pass + 1 MUST FAIL).
## 1.1.18 (2026-12-12)

Videos of a run (`--video`), for the person who asked for the test. Every frame comes from the app under test;
nothing is drawn from the source code.

- **Emulator: a real screen recording.** `apkrun android run ... --video` runs Android's own `screenrecord` on the
  device from the launch to the end of the run (one file per 170 s, its limit is 180 s; 720 px wide), stops it with
  SIGINT so the MP4 is finished properly, joins the parts with ffmpeg (no re-encoding) and checks the result: a
  recording shorter than 1 s or more than 95% black is refused. Result `screen recording` PASS -> `video.mp4`.
  Measured without KVM (good.apk, 3 taps): 712 s in 5 parts, 0.7 MB, the app's screens and the tapped field visible.
  A recording longer than 135 s also gets `video-fast.mp4`: the same recording sped up evenly to about 90 s
  (`APKRUN_VIDEO_FAST_TARGET`), nothing cut, the factor in the report.
- **Robolectric: a slideshow, said to be one.** `apkrun smoke ... --video` (implies `--screens`) makes
  `walkthrough.mp4` from the run's real screenshots, 2.5 s each (`APKRUN_SLIDE_SECONDS`), captioned with what explore
  tapped and what happened (`tap Button "OK" -> opened SettingsActivity`). Every frame says "NOT a screen recording".
  Hebrew captions are drawn in the right order (a small bidi step, Pillow's basic layout on every machine).
  The emulator falls back to the same slideshow when its recording fails.
- **`--animations`** (emulator) keeps the animations on (scale 1, as on a phone) instead of turning them off, so the
  recording shows real transitions; taps are slower. The setting persists on the device, so it is now set either way.
  START_HERE tells Claude to ask the user before the run, and only where the choice is real (the session's emulator,
  or a GitHub workflow it dispatches), never for Robolectric.
- `report.txt`, `report.json` (`video`: `kind` recording/slideshow, `path`, `ok`, `detail`) and `report.html` (a
  player at the top) say which kind of video it is. Without ffmpeg the slideshow is an animated GIF (Pillow); without
  both, no video, and the report says why.
- GitHub workflow: inputs `video` (default true) and `animations` (default false); ffmpeg and Pillow are installed on
  the runner; the videos are in the artifacts. CI checks both kinds.

## 1.1.17 (2026-12-12)

What the F-Droid corpus still found after 1.1.14, in the six apps it was re-run on: now 91 pass, 3 fail (was 68 and
26), and every app starts (Neo Store 0 of 16 is now 16 of 16, wa_logger mobile 0 of 7 is 7 of 7). `samples/r8.apk`
reproduces each case.

- **Graft only what the app uses, never final.** The harness's guava/gson copy now gets exactly the members the app's
  code uses and it lacks (`first-g3-*.jar` in the work dir). Copying every extra member broke the test runner itself
  (Keep it up: R8 had made a method final that the harness's own subclass overrides). A static field added this way
  is set by the app's own static initialiser, run after the harness's in try/catch.
- **Opened as R8 opened it.** When the app's copy of a library class or method is public and the harness's is not
  (wa_logger's okhttp `ConnectionPool` implemented guava's private `Splitter.Strategy`: `IllegalAccessError`), the
  harness's copy is opened too.
- **LSPosed HiddenApiBypass** writes into ART's own objects. Its static initialiser does nothing here, the exemption
  methods answer true, and `invoke`, `newInstance`, `getDeclaredMethods` and the rest do the same job with plain
  reflection (`apkrun.HiddenApiJvm`), also when R8 dropped or narrowed their parameters (Neo Store: R8 inlined
  `setHiddenApiExemptions` into the app and left `invoke` without its class argument).
- **Emulator: a screen marked secure** (`FLAG_SECURE`) cannot be captured, on a phone either. The screenshot step
  says so instead of "screencap failed", and a scenario's screenshot step does not fail on it.
- **Corpus summary:** stacks skip the JUnit preamble, and an app that does not start shows its prepare notes.

## 1.1.16 (2026-12-12)

- **Launcher screens open as a launcher opens them**: smoke started every activity with an empty Intent; a launcher icon
  sends `ACTION_MAIN` + `CATEGORY_LAUNCHER`. Editor 1.98 (`org.billthefarmer.editor`, one of the pinned apps) switches
  on `getIntent().getAction()` in `onCreate` and failed on the null action: a tool gap, not an app bug. Every activity
  with a MAIN/LAUNCHER filter is now launched that way. The `launch` step takes `categories` (a list).

## 1.1.15 (2026-12-12)

Ideas taken from Gesher (an Android-on-Windows runtime; its own code is not used): its notes on packed apps, its list of
stand-in methods each app called, its retry rule (a check that passes only on retry is intermittent, never a pass), its
pinned e2e apps, its first-frame pixel checks and its `not_tested` functional status.

- **Packed apps**: `py/engine.py` recognizes 360 Jiagu, Ijiami, Tencent Legu, Bangcle/SecNeo, Baidu, Alibaba mobisec, NQ
  and APKProtect by their shell libraries (also in `assets/`) or stub classes in the dex. Such an app is `device_first`
  (the workflow goes straight to the emulator) and its Robolectric failures are `SKIP [packed]`: its real code is
  encrypted and only a native shell unpacks it. apkrun never unpacks, patches or bypasses it. `packer` in the JSON output.
- **Fake answers in the report**: the service stubs of 1.1.11 now record each call the app makes; `report.txt` has a
  `FAKE ANSWERS` line per scenario and in the summary, `report.json` a `fake_answers` field. Binds of Play services client
  code to the simulated Play services are listed too. simapp calls `ConsumerIrManager.hasIrEmitter()` to cover it.
- **Retry of failures**: each FAIL runs once more, alone in a new JVM (`APKRUN_RETRY_MAX`, default 8; `--no-retry`). Fails
  again: FAIL, "reproducible". Passes: `WARN [flaky]` with the first failure kept, and a `FLAKY` line. The nightly corpus
  lists `flaky` with the tool-suspect results.
- **Coverage level**: a `COVERAGE` line and `coverage` in `report.json`: `launch`, `explored` or `functional` (a check of an
  expected result passed); `functional_status` is `not_tested` below `functional`.
- **Almost-empty screenshots** get a NOTE (under 0.5% non-background pixels, or under 150 text-like pixels). In
  `--explore --screens` a tap that changes no text but 0.2%+ of the pixels (a caret alone is ~100 pixels) is "same text, but the picture changed", as on the emulator.
- **Pinned apps** (`.github/ci/corpus_pinned.json`, `.github/workflows/pinned.yml`): 10 F-Droid apps pinned by version and
  SHA-256 run on every change to the tool and are compared with a measured baseline; a regression turns CI red.
- `check_samples.py` takes `report_contains` (lines a sample's report must have).
## 1.1.14 (2026-12-12)

Fixes for what the F-Droid corpus run found in real apps (Shelter, wa_logger mobile, Forkyz). `samples/r8.apk`
reproduces each one; before this version it had 1 pass, 2 fail and 3 warn, now 4 pass and 2 skip.

- **Constructors R8 removed.** R8 drops a constructor that only calls its superclass's (a Kotlin `object`, a
  subclass of androidx FileProvider) and keeps the call: Android resolves it to the superclass, the JVM threw
  `NoSuchMethodError: ... method 'void <init>()' not found` (Shelter: every screen). JarFix now adds the missing
  constructor, which passes its arguments to the nearest superclass that has one.
- **Classes R8 merged into a library class.** When the app bundles guava or gson, the harness puts its own copy
  first (the test runner needs it). R8 had merged other classes into the app's guava `Joiner`, so the app's code
  called a constructor only the app's copy had, and `Application.onCreate` failed (wa_logger mobile: 0 of 7). The
  harness's copy now gets the app's extra members added (`first-*.jar` in the work dir, built once per app).
- **A provider declared `android:enabled="false"`** (the app turns it on itself) got a default ProviderInfo, so
  `DocumentsProvider` threw `Provider must be exported`. Its own manifest entry is used now.
- **Components that do not run on this Android are SKIP, not WARN:** one declared disabled whose class is not in
  the app (Play services' `ModuleDependencies`: a declaration only), and a service built on a framework class only a
  newer Android has (Forkyz: Android 16's `AppFunctionService`, which the app carries itself).
- **`vendor-api` only when the missing method belongs to the framework.** An `android.` parameter type in the
  message (`'void w.g.<init>(android.content.Context)'`) was enough before, so a tool problem read as a phone maker's API.
- **Corpus workflow:** a nightly emulator stage (KVM) runs up to 10 of the night's apps on the real emulator: those
  Robolectric failed or sends to the emulator first, plus 2 that passed, as a control. Its summary says for each
  whether the emulator itself ran the app (install, start, screen) and whether the app crashed there, and which failed
  Robolectric screens open on the device. The summary also prints the stack of each tool-suspect result and of every
  app that did not start, and `apps` (workflow input) re-runs chosen packages.

## 1.1.13 (2026-12-12)

- **Much faster Robolectric runs.** Measured on ApiDemos (354 scenarios, 4 CPU, same results 345 pass / 8 fail / 1 warn):
  616 s before, 107 s with one JVM, 38 s now.
  - Each scenario waited 1.5 s at its end for background shell commands, even in apps that never run one. It now
    waits only while a thread the scenario started is still running or sleeping (at most 1.5 s, as before).
  - The scenarios run in several JVMs at once: one per CPU, as many as the free memory holds (about the `-Xmx` plus
    0.7 GB each), and at least 6 scenarios per JVM. `APKRUN_JOBS=N` sets the number (`1` = one JVM, as before).
    Each JVM has its own shell log, crash folder and `jvm-pN.log`; a crash or a hang re-runs only that JVM's rest.
  - JVM flags for short runs: client JIT only (`-XX:TieredStopAtLevel=1`) and the serial GC (`APKRUN_FULL_JIT=1`
    brings back the full JIT). ApiDemos: 59 s with the full JIT, 38 s without.
  - Preparing a new APK: enjarify (single-threaded Python) now translates each dex in shares of about 1 MB at the
    same time and merges them (byte-for-byte the same jar). ApiDemos cold prepare: 29 s before, 18 s now.
- **Services and receivers of apps that refuse a second Application start** (WorkManager, Room and more: F-Droid
  corpus 2026-12-12): those scenarios ran alone in a new JVM only for the first 8; now up to 12 per JVM slot (48 on
  4 CPU), several at once. A 17-scenario test app: 1 PASS + 15 WARN `harness-reentry` before, 17 PASS now.
- **An activity that closes itself in onCreate** (an import, share or shortcut screen) is no longer started after it
  was destroyed: that threw `FragmentHostCallback.getHandler() because this.mHost is null` inside the framework
  (forkyz `ForkyzSettingsImporter`, farebot, metajammer). It PASSes with a NOTE, and the smoke steps after the launch
  (rotate, pause, screenshot, explore) are skipped for it. `broken.apk` has such a screen now (`ImportActivity`).
- **`--add-opens` for java.io, java.lang, java.lang.reflect, java.net, java.nio, sun.nio.ch, java.util.concurrent**:
  `androidx.profileinstaller.ProfileInstallReceiver` (in most apps) reads `FileDescriptor.fd` by reflection and got
  `InaccessibleObjectException`; on a phone nothing is closed.
- **Emulator with KVM: no fixed wait after each tap.** The screen is read as soon as it is idle and two reads in a
  row are the same, at most `--tap-wait` seconds (before: always `--tap-wait`). Without KVM (a uiautomator read alone
  takes about 15 s) the fixed wait stays; `APKRUN_FIXED_WAIT=1` brings it back anywhere. With KVM, a screen with
  nothing to tap is polled every 3 s instead of 10 (good.apk's static second screen cost 34 s in CI), and the app is
  watched 10 s after its start instead of 20 (`--observe` sets it). `apkrun android setup` downloads the image parts
  4 at a time.

## 1.1.12 (2026-12-11)

- **Simulated Google Play services**: a phone has the Play services and Play Store apps, Robolectric had neither, so
  apps took their "no Play services" path. Now both are registered as installed (Play services 24.39), and the
  availability check (`GoogleApiAvailability(Light)` / `GooglePlayServicesUtil(Light).isGooglePlayServicesAvailable`)
  answers SUCCESS (JarFix fix 8; apps with obfuscated names keep the original check). Calls into Play services still
  get no answer here, so a FAIL whose crash starts inside `com.google.android.gms` or `com.google.firebase` code is now
  a WARN of category `play-services` that says to check it on the emulator (which has the real Play services).
  `--no-gms-fake` simulates a phone without Play services. New sample `gms.apk` with `scenarios/gms.json`.

## 1.1.11 (2026-12-11)

- **System services a phone has**: Robolectric answered `getSystemService()` with null for 13 services that a phone
  gives every app (text services/spell checker, MIDI, consumer IR, hardware properties, people, game, domain
  verification, media metrics, lights, network stats, ethernet, Health Connect, grammatical inflection), so an app
  crashed on its first call and it read as an app bug. They now get an empty stub (every call answers 0, false or null,
  like a phone with nothing to report). `APKRUN_NO_SERVICE_STUBS=1` turns it off; `APKRUN_PROBE_SERVICES=1` writes the
  services still missing as a NOTE. CI checks it on API 28, 34 and 36.

## 1.1.10 (2026-12-11)

- **Native-engine apps go straight to the emulator**: `py/engine.py` looks at the library names inside the package
  (no Java needed) and recognizes Flutter, Unity, Unreal, Godot, Cocos, React Native, .NET (Xamarin/MAUI) and Qt apps,
  and apps with three or more native libraries for ARM only. Robolectric cannot run their native code, so in
  `backend: auto` the reusable workflow skips Robolectric for them and runs the emulator (which runs ARM code through
  Android's ARM translation). `apkrun smoke/run` reports say the same in a NOTE, and `inspect --json` has
  `device_first`. CI checks it with a Flutter-like sample (good.apk plus a libflutter.so).

## 1.1.9 (2026-12-11)

- **Android 14 emulator**: `apkrun android setup|boot|run --api 34` (or `APKRUN_EMU_API=34`) runs the app on Android 14
  (API 34, x86_64 google_apis, 3 GB RAM). Its image is installed by the Android SDK's own `sdkmanager`, as found on
  GitHub runners (licences accepted by the runner image, not by apkrun), and it needs KVM. The default stays Android 11,
  which also works in a sandbox. The reusable workflow and the template take `emulator-api: 34`; CI runs good.apk on it.

## 1.1.8 (2026-12-11)

- **Robolectric failures checked on the real device**: when the reusable workflow (`apk-test.yml`) runs the emulator
  after Robolectric, every Robolectric FAIL/WARN of an exported screen is opened once more on the emulator (launch,
  wait 3 s, screenshot). The emulator summary ends with a table that says, screen by screen, whose fault it was:
  "tool" when the screen opens on the device, "app" when it fails there too. Internal screens cannot be started from
  the shell and are listed as not checked. Script: `py/recheck.py` (`make` and `compare`, also usable by hand).

## 1.1.7 (2026-12-11)

- **Corpus run** (`.github/workflows/corpus.yml`): each night apkrun runs on 40 apps picked from F-Droid (other apps
  each night; `workflow_dispatch` takes a count, a seed and explore). The summary page has one line per app and lists
  every result that points at the tool rather than the app (hang, harness, JVM crash, simulator limit, not run, or a
  FAIL with no app frame in the stack). Scripts: `.github/ci/corpus_pick.py`, `.github/ci/corpus_summary.py`.

## 1.1.6 (2026-12-11)

- **Big apps on a weak sandbox** (ApiDemos, 685 scenarios, 1 CPU): scenarios that the whole-run limit cut off are
  `SKIP` with category `not_run` and one `NOT RUN` line in the report, not 234 `FAIL [harness]` lines.
- `--timeout` now defaults to an estimate from the number of scenarios (2 s each, 4 s per explore, x1.5, at least
  900 s), printed before the run starts.
- `--resume` (smoke and run): keeps the results of an earlier run of the same command and runs only the missing
  scenarios, e.g. after a sandbox restart.
- A `progress:` line every few percent of the scenarios (or every minute), and a last `RESULT:` line with the counts.

## 1.1.5 (2026-12-11)

- **Where a hung screen waits:** before a hung scenario is stopped, the JVM prints every thread's stack (SIGQUIT).
  The report says what the app's main thread was doing (sleeping in a loop, waiting for another thread or a lock,
  waiting for the network, inside native code, or a busy loop), names the app's own frame and shows the stack.
  A hang in the app's own code no longer gets the "probably a Robolectric limitation" line.

## 1.1.4 (2026-12-11)

- **File names in any language:** an APK named in Hebrew failed on a sandbox with an empty locale (the JVM read the
  path as `?????` and Robolectric could not open `res.apk`). The work folder is now ASCII (`<name>-<hash>`), `apkrun`
  runs Java with `LC_ALL=C.UTF-8` when the locale is not UTF-8, and prints its own output as UTF-8. When Robolectric
  still cannot read the resources, the report says so under the FAIL.
- **A hung screen costs once:** when launching an activity hangs, its `explore` scenario is skipped (WARN, category
  `hang`, "SKIPPED") instead of hanging for another `APKRUN_SCENARIO_STALL` seconds.
- **`Invalid ID 0x00000000.`** lines from the resource table are counted in one NOTE that says what they mean.
- **START_HERE.md:** how to run on a weak sandbox (background + poll, stop by process group, no `/usr/bin/time`,
  reading logs with `errors="replace"`).

## 1.1.3 (2026-12-11)

- **Screenshots through the job log:** the reusable workflow prints the screenshots into the job log as base64
  (input `screens-in-log`, KB per job, default 3000, 0 = off), and `py/log_screens.py fetch OWNER/REPO RUN_ID DIR`
  writes them back as PNG files, checked by sha256. A Claude session can read job logs but not download artifacts.

## 1.1.2 (2026-12-11)

- **Compose screenshots in Robolectric:** on Android 12+ (API 31+) the window is rendered the way the GPU draws it
  (Robolectric's hardware rendering), so Jetpack Compose screens are no longer white. Older APIs keep the software
  Canvas. Every screenshot line says which path drew it, and a screenshot of one plain color gets a NOTE. CI job
  "Compose screenshots are drawn" checks the Compose sample.

## 1.1.1 (2026-12-11)

- **Launchers in Robolectric:** `LauncherApps` now knows the installed apps (`getActivityList`, `resolveActivity`,
  `isActivityEnabled`), so a home-screen app no longer fails on an empty app list (Nova Launcher). New sample
  `samples/launcher.apk` + `scenarios/launcher.json`, checked in CI.

## 1.1.0 (2026-12-11)

- **Unit tests:** `apk-runner/tests` (21 tests, about a second, no downloads); CI job "Unit tests".
- **Scenarios on the emulator:** `apkrun android run app.apk --scenarios file.json` runs the same scenario files as
  Robolectric on the real device, with typing in any language and device simulation (incoming call, SMS, network
  off and on, GPS fix, battery). Steps wait for the screen or the device instead of fixed sleeps.
- **Compose in Robolectric scenarios:** `click`, `set_text`, `assert_text` and `assert_exists` find Jetpack Compose
  elements by text, content description or testTag.
- **GitHub Actions:** the reusable workflow runs scenario files on both backends, takes the APK from a build job's
  artifact, and CI builds and tests a Compose sample app.
- The emulator reads the package name from the APK itself when aapt2 is not there.
- `report.html` next to every report: the counts, each result (failures open) and the screenshots on one page.

## 1.0.0 (2026-12-11)

First numbered version. What it holds:

- **Robolectric backend** (`apkrun smoke`, `run`, `selftest`, `inspect`): runs an APK, XAPK/APKM/APKS on the host
  JVM with the real Android framework (API 28 to 36); explore, screenshots, scenarios, simulated root shell.
- **Emulator backend** (`apkrun android setup|boot|status|run|stop`): real Android 11 (API 30, x86_64). Uses KVM
  when `/dev/kvm` is usable (boot in about 40 s) and software CPU emulation otherwise.
- **CI** (`.github/workflows/ci.yml`): selftest on API 28, 34 and 36, the sample apps with their expected counts,
  and a real emulator run of `good.apk` and `gestures.apk` with KVM.
- Downloads from the `deps-v1` release are checked against their sha256 before use.
- `report.json` has `tool`, `tool_version` and `schema_version` (1).
