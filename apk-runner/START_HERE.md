# START HERE (instructions for Claude, every new session)

User: נוחעם, Hebrew speaker, phone only. Reply in Hebrew, short. Files and code in English.
This is the core. The rest is in `docs/CLAUDE_DETAILS.md` (repository root): read the section named below when you need it.

## 1. First command
```
cd apk-runner && python3 apkrun env
```
It measures the sandbox and prints: `CHOSEN TOOL` (robolectric / emulator), `GITHUB ROUTE` (can this session run the app
on GitHub Actions), `NETWORK` (which download hosts answer), `GRADLE` (whether Gradle builds can work here), `DISK` and
`MEMORY` (what each way costs against what is free). Believe these lines; do not retry what they call unavailable.

## 2. Tell the user, in Hebrew, before anything else
Send the sentence `apkrun env` prints under "TELL THE USER FIRST" (one or two sentences, with the real numbers), before
downloads, builds or tests. When `GITHUB ROUTE: AVAILABLE` it also offers GitHub's emulator: push nothing before the
user's yes (then: details, "GitHub Actions from the session").

## 3. Run the app
- `robolectric` (the usual case): `python3 apkrun smoke app.apk --locale he --screens --explore`, or a scenario:
  `python3 apkrun run app.apk scen.json`. Setup is automatic on the first run (~0.6 GB, 20-50 s; on an image with no
  `javac` it also installs a JDK: with apt-get, or, where apt is blocked or there is no root, Temurin 21 from Adoptium
  into `.apkrun/jdk`, ~200 MB. If apt is known to be blocked, `APKRUN_SKIP_APT=1` saves its timeout of up to 300 s).
- To try a flow step by step without a new start each time (prototype): `python3 apkrun live start app.apk`, then
  `python3 apkrun live do screen "tap Save" shot`, then `live stop`. Commands: `apkrun live -h`.
- `emulator` (strong sandbox): `python3 apkrun android boot --wait 240` until BOOTED (it sets itself up first, ~4 GB),
  then `python3 apkrun android run app.apk --package <pkg> --explore 25`. Run the Robolectric smoke first for a fast result.
- Weak sandbox and the user needs a real device: GitHub Actions (`GITHUB ROUTE`), not this session's emulator. Measured
  on a free chat sandbox (1 CPU, 3.9 GB, no KVM): it boots in ~7 min and then holds ~3.2 GB, so each tap costs 12-30 s and
  Robolectric next to it runs out of memory; running an app there was not measured. Details: "Emulator in this session".
- A tool call is cut after ~300 s. Long runs: `setsid nohup python3 apkrun smoke ... > /tmp/smoke.out 2>&1 &`, then poll;
  `--resume` after a cut. `time` exists only in bash: `bash -c "time python3 apkrun ..."`. Details: "Weak sandbox".

## 4. Read the report, then tell the user
- `apkrun-report/<apk name>/report.txt` first, then every `screens/*.png` (look at each one), then send them.
- THE GOAL IS TO USE THE APP (taps, flows), NOT ONLY TO OPEN IT. Repeat the `COVERAGE` line: `LAUNCH ONLY` / `EXPLORED`
  means nothing checked that a feature works.
- `FAKE ANSWERS` (SIM, network, location, Play services ... were simulated), `SIMULATED ROOT/SHELL`, `WARN [flaky]`,
  `SKIP [packed]`, `NOT TESTED`: say each one. Details: "Practical".
- Final message, e.g.: "הרצתי את הקוד של האפליקציה ב-Robolectric (סימולציה של אנדרואיד 14): X/Y עברו. פקודות root רק
  נרשמו ולא רצו באמת. לא נבדק: ...". Include the screenshots. Never call it "tested on a device".

## 5. Building or changing an app: `apkrun dev`
```
python3 apkrun dev setup                              # ~5-10 s, nothing to accept
python3 apkrun dev new myapp --lang kotlin            # light project: no Gradle, plain android.* widgets
python3 apkrun dev loop myapp --explore --locale he   # build -> smoke -> FAILs with the app's stack frames; fix, repeat
```
- `GRADLE: unavailable` (e.g. the free chat): light build only. Otherwise `--ui views|compose` makes a Gradle project.
- **The Android SDK (Gradle) has Google's licence: THE USER accepts it.** Never pass `--accept-android-sdk-license` on your
  own: ask in Hebrew first. Decompile, other options, signing: details, "Building, decompiling and changing apps".

## Where the rest is (`docs/CLAUDE_DETAILS.md`)
| when | section |
|---|---|
| GitHub route available, or a real device is needed | GitHub Actions from the session; also `docs/GITHUB_ACTIONS.md` |
| `CHOSEN TOOL: emulator`, or the user asks for the emulator | Emulator in this session |
| explore, dialogs, split APKs (.xapk/.apks), accessibility/keyboard apps, report lines | Practical |
| root, battery, service apps | Root, battery and service apps |
| decompile, Gradle, signing, blocked downloads | Building, decompiling and changing apps |
| the user asks for a video or screenshots (**read before `--video`**: when to ask about animations) | Video |
| 1 CPU, long runs, big apps, stopping a run, logs with odd bytes | Weak sandbox |

## Never
- Never bypass an app's own protection or environment checks (fake device files, patched APKs, faked root markers) to
  make it open. If an app closes itself (NOTE "activity called finish() during launch"), tell the user that and why.
- Never make a screenshot or video from anything but the app running (no screens drawn from the source code).
- Never push to the user's repository, or accept a licence, without their yes.

## Always
State exactly what executed. Robolectric and the emulator are simulations/limited: read README.md "NOT TESTED" lists and repeat them.
