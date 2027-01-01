# Details for Claude (read the section you need; the core is `apk-runner/START_HERE.md`)

Every rule in START_HERE.md still holds here. Paths are relative to the repository root unless they start with `apkrun`.

## GitHub Actions from the session (the third way)
When `GITHUB ROUTE: AVAILABLE`, that sentence already offers the GitHub emulator and asks for a yes. Do not push before
the user's yes. After it: `python3 apkrun github run app.apk --repo OWNER/REPO` (from `env`; add `--backend emulator`,
`--emulator-api 34`, `--animations`, `--scenarios f.json`, `--locale he` as asked). It pushes a temporary branch
`apkrun-test/...` with the app and a one-off workflow, waits up to `--wait` s (default 240), then reads the reports and the
screenshots back from the job logs into `apkrun-report/<app>/github/` and deletes the branch. If it prints STILL RUNNING,
call `python3 apkrun github result` again (each call waits again). Look at the PNGs and send them, as for the other ways.
Videos and logcat stay in the run's artifacts: give the user the run's link for them.

## Emulator in this session
- `emulator` (strong sandbox only): `apkrun android boot --wait 240` repeatedly until BOOTED (the first call runs
  `apkrun android setup` itself: ~4 GB download, needs 6.5 GB free disk while it runs),
  then `apkrun android run app.apk --package <pkg>` (tool-call timeout 600 s). Boot ~9 min, first install+launch 5-7 min;
  background jobs die after each tool call (the tool handles it with setsid). The watchdog guard keeps system_server alive.
  Also run the Robolectric smoke so the user gets a fast result first. Set up with `apkrun android setup --for app.apk`:
  an app whose native code is ARM only needs the google_apis image (ARM translation); the default image cannot install it.
- If the emulator was chosen but misbehaves (framework restarts, `Can't find service: package`, activity manager unreachable),
  say so and fall back to Robolectric. Never report "tested" for something that did not run.
- What was measured on a WEAK sandbox (free Claude chat, 1 CPU, 3.9 GB, no KVM, 2026-12-13, with the watchdog guard):
  `android setup` 36 s (+4 GB of disk), BOOTED after 6.7 min (two `boot --wait 240` calls), then ~3.2 GB of the 3.9 GB RAM
  in use and 112 MB free. Installing and using an app there was NOT measured. So the emulator does boot without KVM, but
  `env` still chooses Robolectric there: each tap costs 12-30 s, and a Robolectric JVM next to the booted emulator runs out
  of memory. Use it there only when the user asks for a real Android and GitHub Actions is not available; `apkrun android
  stop` before any Robolectric run. (Before the watchdog guard, such a sandbox stuck in a framework restart loop.)

- A real device is needed but `apkrun env` says `robolectric` (weak sandbox): use **GitHub Actions** instead of the
  session's emulator, with `apkrun github run` (section above) when `GITHUB ROUTE: AVAILABLE`. GitHub's runners have KVM, so
  Android 11 boots in about 40 s. Pushing to the user's repository needs their yes. When the route is not available,
  say why (the `GITHUB ROUTE` line) and that the user can copy `templates/apk-test.yml` to their own repository, or open
  the session on one of their repositories too. Details: `docs/GITHUB_ACTIONS.md`.

## Practical
- `setup` runs automatically on the first `smoke`/`run`/`inspect` (about 20-40 s, ~0.6 GB from the GitHub release). No need to call it.
- No `javac` (images with a JRE only, e.g. the free Claude chat): the first run installs `openjdk-21-jdk-headless` with
  apt-get. That needs root and access to archive.ubuntu.com and adds about a minute (the whole first `selftest` took 52 s).
  Without root or apt, setup stops with apt's message: tell the user a JDK 17+ is missing.
- Disk, measured on the free chat: 10 GB free at the start, ~5 GB left after deps (~0.6 GB) + dev kit (~0.3 GB) + android
  setup (~4 GB). `apkrun env` prints the same in its `DISK:` line; a second system image or a Gradle cache would not fit.
- Reports and screenshots: `apkrun-report/<apk name>/` in the current directory (`report.txt` first, `screens/*.png`).
  Look at every PNG yourself (Read tool), then deliver them to the user (copy to the outputs folder / send them).
- THE GOAL IS TO USE THE APP (taps, flows), NOT ONLY TO OPEN IT. A launch-only result is partial: say so.
  Robolectric: `smoke --explore` (View and Compose buttons, then long press / drag / swipes as real touch events, screen by screen, follows the app's own activities, BACK when done) or a scenario (`apkrun run app.apk scen.json`).
  To find your way in an app first, `apkrun live` (prototype) keeps it open and takes one command at a time (`live do screen
  "tap Save" shot`, well under a second each); `live stop` writes `recorded.json`, the same steps as a scenario. Add asserts to it.
  Emulator: `apkrun android run app.apk --package <pkg> --explore 25` (sees Compose too, screenshot per tap in `screens/tap-NN.png`);
  `--tap "text:<button text>"` for a specific flow (e.g. onboarding); `--scenarios file.json` runs a scenario file
  (same format as Robolectric; typing in any language, simulated call/SMS/network/GPS/battery) on the device. Each tap costs ~12-30 s under emulation: run it in the background.
  `run` turns animations off; add `--tap-wait 4` (recommended, default 8) for faster taps. Run apps ONE AFTER ANOTHER on the emulator
  (a lock makes a 2nd run wait); Robolectric runs in parallel slow the emulator down.
- `.xapk` / `.apkm` / `.apks` (split bundles from APKPure/APKMirror/SAI) and a `.zip` that holds one APK are accepted as is:
  pass the file. Robolectric runs the base APK only (the report says what that leaves out); the emulator installs base + splits.
  A zip with no APK (an .exe, a guide) is refused with the list of what it holds: tell the user it is not an Android app.
- Accessibility apps (gesture launchers, back-button / auto-click / app-hiding tools: `apkrun inspect` lists the service) do
  their work in an AccessibilityService that only runs after the user enables it: in the emulator add `--a11y`
  (enables it as Settings does, runs edge swipes / swipes / double tap / long press / BACK / RECENTS with and without the
  service and reports what changed). Keyboard apps: add `--ime` (selects the keyboard, taps its keys in a real text field).
  Robolectric binds both kinds as the system does and renders a keyboard to `screens/N-keyboard.png`.
- `--explore` answers system dialogs the app opens (permission, "set as default home app") the way a user who wants the app
  would, and reports each with a screenshot. Tell the user which dialogs appeared and what was answered.
- If the report has `SIMULATED ROOT/SHELL`, anything the app shows about root ("root: active") is the simulator's answer.
- Read the `COVERAGE` line and repeat it to the user: `LAUNCH ONLY` / `EXPLORED` means nothing checked that a feature works.
- `FAKE ANSWERS`: the app got a simulated answer from a system service or Play services (0/false/null from apkrun's stubs,
  or a made-up SIM, network, Wi-Fi, location, Bluetooth, sensor or camera from Robolectric: `telephony.*`, `location.*`, ...):
  say that those screens' PASS rests on the simulation, and name what was made up (e.g. "the SIM and the location were
  simulated"). `SET BY THE SCENARIO`: a sim_* step chose that answer on purpose; not a fake answer. `WARN [flaky]`: failed once, passed on retry: not a pass, not a proven bug.
- `SKIP [packed]` / "packed with 360 Jiagu ...": the app's code is encrypted; Robolectric cannot test it. Use the emulator or
  GitHub Actions. Do not unpack, patch or bypass it; if it refuses the emulator, tell the user that is its own protection.

## Root, battery and service apps (Robolectric)
- A service the app starts itself (a "Start" button calling startForegroundService) RUNS: onStartCommand, stopService,
  stopSelf. Explore and click steps wait for the app's background threads, so a toast is reported under its own tap.
- Fake root: `--su deny` tests the no-root path (su exits 1, no output). `--su-answers answers.json`
  (`[{"match":"cat .*current_max","stdout":"2000000","exit":0}]`) or the step `{"op":"sim_su",...}` makes a sysfs probe
  answer. Do not add a test hook to the app for this.
- Battery: `{"op":"sim_battery","level":41,"charging":true,"plugged":"ac","current_ua":1620000,"temp":315,"voltage":4180}`
  (same op on the emulator, where current and voltage cannot be set).

## Building, decompiling and changing apps: `apkrun dev` (the build -> run -> fix loop)
When the user asks to write, build, fix, decompile or change an app, use `apkrun dev` (details: README.md "Android dev kit").
```
python3 apkrun dev setup                                  # ~10 s, nothing to accept
python3 apkrun dev new myapp --lang kotlin --package com.me.app   # light project (no Gradle, plain android.*)
python3 apkrun dev new myapp --ui views    # Gradle + Material 3 widgets (Kotlin or --lang java); --ui compose: Compose + Material 3
python3 apkrun dev warm                    # once, with the SDK: Material/AppCompat/Compose into Gradle's cache
python3 apkrun dev loop myapp --explore --locale he       # build -> apkrun smoke -> FAILs with the app's own stack frames
python3 apkrun dev loop myapp --scenarios checks.json     # better: scenarios that assert the expected results
python3 apkrun dev decompile app.apk                      # java/sources (read) + apktool/ (smali + res: edit these)
python3 apkrun dev loop apkrun-decompiled/app/apktool     # apktool b -> zipalign -> sign -> run
export PATH=$(python3 apkrun dev path):$PATH              # jadx apktool smali baksmali d8 r8 kotlinc zipalign aapt2 ...
```
- THE LOOP: fix the code, run the SAME `dev loop` command again, until the result is what the user wants. Look at the
  screenshots before you say it works. A launch-only smoke is not proof that a feature works: write a scenario with
  `assert_text` / `assert_log` for what the user asked for.
- No sample project for `dev loop` is in the repository (`samples/src` holds the old sample apps): try the loop with
  `apkrun dev new myapp --lang kotlin` (measured on the free chat: light build 15 s, 16 KB APK, `--explore` 3 pass).
- **`GRADLE: unavailable` in `apkrun env`** (free Claude chat: Google Maven, Maven Central, Gradle's portal and
  dl.google.com do not resolve): only the light build works. Do not try `--ui views|compose`, `dev warm`, `--gradle` or
  `dev setup --android-sdk`: the devkit-v1 mirror holds Gradle, kotlinc and r8, NOT the Android SDK, build-tools or the
  AndroidX/Material libraries. Offer the light build, or a Gradle build on GitHub Actions (runners have the SDK).
- Light build: `AndroidManifest.xml`, `res/`, `src/` (.java + .kt), `assets/`, `libs/*.jar`, `jniLibs/`. Lambdas and Kotlin
  work (d8/R8 desugar). No AndroidX / Material / Compose / .aar: those need a Gradle project (`--ui views|compose`).
- Gradle: `--release` (R8), `--aab` (App Bundle -> universal APK to run), `--task`, `--gradle-args --offline`. A first
  build downloads the libraries (~70 s); run long builds in the background if a tool call could be cut.
- Never put `adb` from the dev kit's SDK on PATH next to the emulator: two adb versions kill each other's server.
- **Gradle needs the Android SDK, whose licence the USER must accept.** Never pass `--accept-android-sdk-license` on your
  own. First `apkrun dev setup --android-sdk` (writes the licence text, installs nothing), tell the user in Hebrew that the
  Android SDK has Google's licence (https://developer.android.com/studio/terms) and ask; only after their yes run it with
  `--accept-android-sdk-license`. If they say no: the light build, or GitHub Actions (runners have the SDK).
- Signing: the debug key of uber-apk-signer (the same in every session, so updates install over each other). A release
  key: `--ks file.jks --ks-alias a` with the password in `$APKRUN_KS_PASS`; never put a password on the command line or in a file.
- Decompile/patch only apps the user builds or may change (their own, open source). The "Never" rule of START_HERE.md still holds.
- A download blocked by the sandbox's network: `dev setup` tries release `devkit-v1` of this repository (a host that did
  not answer once is skipped for the rest of the run; `APKRUN_DEV_MIRROR_FIRST=1` tries the mirror first, for a network
  where the original hosts hang instead of failing at once); if that is empty too, tell the user to run `apk-runner/tools/colab_mirror.py` in Google Colab (README "Android dev kit").
- `samples/src/build_sample.sh` (the old dx + aapt2 script for the sample apps) still works; for new work use `apkrun dev`.

## Video (`--video`)
The user can get a video of the run, next to the screenshots. Add `--video` when they ask for a video, and offer it
when they ask for screenshots. Two kinds, and the user must be told which one they got:
- **Emulator** (`apkrun android run ... --video`): a REAL recording of the device screen (Android's `screenrecord`,
  from the launch to the end of the run) -> `video.mp4`. Software rendering: frames can be few or jumpy. A long
  recording (slow emulator) also gets `video-fast.mp4`, the same recording sped up (the report gives the factor):
  send that one first, and say it is sped up.
- **Robolectric** (`apkrun smoke ... --video`, implies `--screens`): `walkthrough.mp4`, the run's real screenshots
  one after another, each captioned with what was tapped and what happened. It is NOT a recording, and every frame
  says so. Robolectric draws single frames, so there is nothing moving to record.
- If the emulator recording fails (no `screenrecord`, all black), the emulator also falls back to `walkthrough.mp4`,
  and the report says why (`screen recording` WARN).
- `report.txt`, `report.json` (`video.kind`: `recording` or `slideshow`) and `report.html` say which kind it is. Send the
  file to the user and say it in Hebrew, e.g. "זו הקלטה אמיתית של מסך האמולטור" or "זה רצף של צילומי המסך מההרצה, לא הקלטה".
- ffmpeg makes the MP4 (without it: an animated GIF, if Pillow is installed). If the report says no video was made, say so.
- NEVER make a video, or a screenshot, from anything but the app running: no screens drawn from the source code
  (HTML, mockups, the app's icons), even labelled. If the app could not run, say so: there is no video.

**Animations: ask the user, but only where they really can choose.** `run` turns animations off (faster taps), so in
the recording screens jump instead of sliding. `--animations` keeps them on, as on a phone: real transitions in the
video, but every tap is slower. Ask the user BEFORE the run, once, ONLY when both are true:
1. the video will be a real recording: the emulator in this session, or the GitHub workflow you dispatch
   (input `animations`, `-f 'inputs[animations]=true'`), and
2. the user has not already said.
Do NOT ask for Robolectric (no animations exist there: there is nothing to choose), nor for a workflow run started by a
push (it takes no inputs). Example question (Hebrew, with the real cost):
"רוצה שאשאיר את האנימציות פועלות? הסרטון ייראה כמו בטלפון (מעברי מסך חלקים), אבל כל לחיצה תיקח יותר זמן
(בלי KVM: כמה שניות נוספות לכל מעבר, וההרצה כולה עלולה להתארך בהרבה). ברירת המחדל: כבויות, מהיר יותר."
No answer, or they want speed: run without `--animations`.

## Weak sandbox (1 CPU, free tier): how to run without losing the session
- One tool call is cut after about 300 s. On 1 CPU a smoke with `--explore` can take longer (a hung screen costs
  `APKRUN_SCENARIO_STALL`, default 180 s). Start it in the background and poll:
  `setsid nohup python3 apkrun smoke app.apk --explore > /tmp/smoke.out 2>&1 & echo $! > /tmp/smoke.pid` then check `report.txt` / `tail /tmp/smoke.out`
  every minute or two. `APKRUN_SCENARIO_STALL=60` shortens the wait for a hung screen (a slow but healthy screen may then be cut).
- Big apps (hundreds of screens): the whole-run limit is set from the number of scenarios (about 2 s per screen and
  4 s per explore on 1 CPU, at least 900 s); `--timeout N` overrides it. The run prints a `progress:` line every few
  percent and ends with one `RESULT:` line. Scenarios the limit cut off are `NOT RUN` (not FAIL).
- If the sandbox restarts or the run is cut: run the same command again with `--resume`. It keeps the results on disk
  and runs only the missing scenarios.
- Background jobs started with `setsid nohup ... &` survive between tool calls (measured on the free chat: the emulator
  kept running across two `boot` calls).
- Speed (1.1.13): scenarios run in several JVMs at once, one per CPU when the memory allows (`APKRUN_JOBS=N` to
  set the number, `APKRUN_JOBS=1` for the old single JVM). On 1 CPU nothing changes. Each scenario no longer waits 1.5 s
  at its end for background shell commands unless an app thread is still working.
- For a big app, first run `smoke` without `--explore` (fast, every screen opens), then `--explore --only 'NAME'` for
  the screens that matter.
- An activity whose launch hung is not explored again (WARN "SKIPPED"), so a hang costs once, not twice.
- `time` is a bash keyword, not a program: `/bin/sh` has no `time` and `/usr/bin/time` may be missing. Use
  `bash -c "time python3 apkrun ..."` or the `wall` time in `report.txt`.
- Read logs with Python and `errors="replace"` (`jvm-output.txt`, `jvm-p0.log`, one `jvm-*.log` per JVM): an app's non-UTF-8 bytes can break the
  bash tool's output. `apkrun` writes its own output as UTF-8 since 1.1.4.
- To stop a run started that way: `kill -- -$(cat /tmp/smoke.pid)` (its whole process group, the JVM included).
  Never `pkill -f apkrun`: it also matches the shell that runs the command and kills it.
- File names in Hebrew or any other language work since 1.1.4 (the work folder is ASCII, Java runs with a UTF-8 locale).
- `Invalid ID 0x00000000.` lines in the JVM log are the resource table's message for a lookup of resource 0; the report
  counts them in a NOTE. Harmless unless a scenario shows `Resources$NotFoundException`.
