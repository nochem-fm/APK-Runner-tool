# START HERE (instructions for Claude, every new session)

User: נוחעם, Hebrew speaker, phone only. Reply in Hebrew, short. Files and code in English.

## Step 1: before anything else, run
```
python3 apkrun env
```
It measures this sandbox (CPU, RAM, KVM, free disk) and prints which tool to use.

## Step 2: IMMEDIATELY tell the user, in Hebrew, which tool you use and why
Use the Hebrew sentence that `apkrun env` prints ("TELL THE USER FIRST"). Do this as the first message,
before downloads, builds or tests. One or two sentences, include the real numbers.

## Step 3: use the chosen tool
- `robolectric` (weak sandbox, the usual case): `apkrun smoke app.apk --locale he --screens` / `apkrun run app.apk scen.json`.
  Do NOT start the emulator. It does not work on a weak sandbox (measured: 1 CPU, no KVM -> framework restart loop, apps cannot launch).
- `emulator` (strong sandbox only): `apkrun android setup`, then `apkrun android boot --wait 240` repeatedly until BOOTED,
  then `apkrun android run app.apk --package <pkg>` (tool-call timeout 600 s). Boot ~9 min, first install+launch 5-7 min;
  background jobs die after each tool call (the tool handles it with setsid). The watchdog guard keeps system_server alive.
  Also run the Robolectric smoke so the user gets a fast result first.
- If the emulator was chosen but misbehaves (framework restarts, `Can't find service: package`, activity manager unreachable),
  say so and fall back to Robolectric. Never report "tested" for something that did not run.

## Practical
- `setup` runs automatically on the first `smoke`/`run`/`inspect` (about 20-40 s, downloads from the GitHub release). No need to call it.
- Reports and screenshots: `apkrun-report/<apk name>/` in the current directory (`report.txt` first, `screens/*.png`).
  Look at every PNG yourself (Read tool), then deliver them to the user (copy to the outputs folder / send them).
- THE GOAL IS TO USE THE APP (taps, flows), NOT ONLY TO OPEN IT. A launch-only result is partial: say so.
  Robolectric: `smoke --explore` (View and Compose buttons, then long press / drag / swipes as real touch events, screen by screen, follows the app's own activities, BACK when done) or a scenario (`apkrun run app.apk scen.json`).
  Emulator: `apkrun android run app.apk --package <pkg> --explore 25` (sees Compose too, screenshot per tap in `screens/tap-NN.png`);
  `--tap "text:<button text>"` for a specific flow (e.g. onboarding). Each tap costs ~30 s under emulation: run it in the background.
- If the report has `SIMULATED ROOT/SHELL`, anything the app shows about root ("root: active") is the simulator's answer.

## Final message to the user (Hebrew)
Say what really ran and what was only simulated, e.g.: "הרצתי את הקוד של האפליקציה ב-Robolectric (סימולציה של אנדרואיד 14):
X/Y עברו. פקודות root רק נרשמו ולא רצו באמת. לא נבדק: ...". Include the screenshots. Never call it "tested on a device".

## Never
Never bypass an app's own protection or environment checks (fake device files, patched APKs, faked root markers) to
make it open. If an app closes itself (report NOTE "activity called finish() during launch"), tell the user that and why.

## Always
State exactly what executed. Robolectric and the emulator are simulations/limited: read README.md "NOT TESTED" lists and repeat them.
