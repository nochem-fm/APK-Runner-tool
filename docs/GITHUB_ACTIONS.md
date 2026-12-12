# Testing an app on GitHub Actions (the third way)

apkrun runs in three places. They share the same tool and the same report format.

| | Robolectric in the session | Emulator in the session | GitHub Actions (this page) |
|---|---|---|---|
| Where | the Claude sandbox | the Claude sandbox | a GitHub runner, from any repository |
| Device | JVM with the real Android framework, API 28 to 36 | real Android 11 (API 30) | both: Robolectric, then a real Android 11 with KVM |
| Needs | Java 17+, python3 | 4 CPU, 6 GB RAM, 7 GB disk; without KVM it boots in about 9 to 12 minutes | a GitHub repository; nothing in the session |
| Speed | seconds per app | slow without KVM | emulator boots in about 40 s with KVM |
| Best for | quick checks while developing | apps Robolectric cannot run, when the sandbox is strong | a real device run from a weak sandbox or the free plan; a check on every push |

## Choosing (auto)

1. Start with Robolectric in the session: it answers in seconds.
2. Use a real device when Robolectric reports a **FAIL** that may be the simulator, a **WARN** (simulator limit), a **SKIP**
   (native ARM code), or when the question is about real installation, real touch or system dialogs.
3. For a real device: the emulator in the session when `apkrun env` says `emulator`, otherwise GitHub Actions.

The workflow's `backend: auto` follows the same rule: Robolectric first, the emulator only when Robolectric reported a
FAIL, WARN or SKIP.

## Setup in your repository (once)

Copy [`templates/apk-test.yml`](../templates/apk-test.yml) to `.github/workflows/apk-test.yml` in your repository.
That is all: it calls the reusable workflow in this repository, which downloads apkrun and its dependencies by itself.

## Running a test

- **By push:** put the app at `apk-test/app.apk` (any branch) and push. The test starts by itself.
- **By hand:** Actions > APK test > Run workflow; choose the file, the backend, scenarios and locale.
- **From a Claude session, the short way:** `apkrun env` says whether the session can (`GITHUB ROUTE:`): a `gh` client or
  `GH_TOKEN`, and a repository of yours it may push to (a git checkout in the session, or `--repo OWNER/REPO`). With your
  yes, `python3 apkrun github run app.apk` pushes a temporary branch `apkrun-test/<time>` holding the app and a one-off
  workflow that calls this one, waits, reads the reports and screenshots back from the job logs and deletes the branch.
  Nothing has to be copied into your repository first. `apkrun github check` runs only the check; `apkrun github result`
  keeps waiting for a run that took longer than `--wait`.
- **From a Claude session, by hand** (with `gh` or the GitHub API):

```sh
gh api -X POST repos/OWNER/REPO/actions/workflows/apk-test.yml/dispatches \
  -f ref=BRANCH -f 'inputs[apk]=apk-test/app.apk' -f 'inputs[backend]=auto'
gh api "repos/OWNER/REPO/actions/runs?branch=BRANCH&per_page=1" --jq '.workflow_runs[0] | .id, .status'
gh api repos/OWNER/REPO/actions/runs/RUN_ID/jobs --jq '.jobs[] | .id, .name, .conclusion'
gh api repos/OWNER/REPO/actions/jobs/JOB_ID/logs | grep -E "\[(PASS|FAIL|WARN|SKIP)\]|SUMMARY|NOTE"
```

## Reading the result

- The run's **summary page** has each backend's `report.txt` and a one-line count (`pass=20 fail=0 warn=1`).
- The **job log** prints the same report. A Claude session whose network cannot download artifacts can still read the
  job log through the API (above), so it gets the whole report.
- The **artifacts** `apkrun-robolectric` and `apkrun-emulator` hold `report.json`, the screenshots (`screens/`) and logcat.
- **Videos** (input `video`, on by default) are in the same artifacts: the emulator's `video.mp4` is a real recording of
  its screen (Android's `screenrecord`); Robolectric's `walkthrough.mp4` is a captioned slideshow of its screenshots, not
  a recording. `report.json` says which (`video.kind`). Videos are not printed into the job log: a session that cannot
  download artifacts tells the user where to find them. Input `animations: true` keeps the emulator's animations on, so
  the recording shows real transitions (each tap is slower; ask the user first).
- The **screenshots are also in the job log**, as base64 lines (step "Screenshots in the log"), so a Claude session
  that cannot download artifacts still sees them:
  ```
  python3 apk-runner/py/log_screens.py fetch OWNER/REPO RUN_ID /tmp/screens
  ```
  writes `/tmp/screens/robolectric/*.png` and `/tmp/screens/emulator/*.png` (each picture is checked with its sha256;
  a cut log drops that picture instead of giving a broken one). Up to 3000 KB per job by default; input
  `screens-in-log` changes it, `0` turns it off.
- A job is red when its backend reported a FAIL. In `auto`, a Robolectric FAIL starts the emulator: when the emulator
  passes, the Robolectric FAIL was most likely a simulator or conversion limit; look at the FAIL's category in the
  Robolectric report before deciding.
- Apps run by a native engine (Flutter, Unity, React Native, ...) or with several ARM-only libraries skip Robolectric
  in `auto` and go straight to the emulator, since Robolectric cannot run native code (`py/engine.py`).
- When the emulator runs after Robolectric, each Robolectric FAIL/WARN of an exported screen is opened once more on the
  emulator, and the emulator summary ends with a table, screen by screen: "tool" (it opens on the device, so the
  Robolectric FAIL was a simulator limit) or "app" (it fails on the device too). Internal screens are listed as not
  checked. The table is also `recheck.md` in the emulator artifact.

## Calling it from your own workflow

To test the APK your build job just made, upload it as an artifact and pass its name:

```yaml
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - run: ./gradlew assembleDebug
      - uses: actions/upload-artifact@v4
        with: { name: app, path: app/build/outputs/apk/debug/app-debug.apk }
  test:
    needs: build
    uses: nochem-fm/APK-Runner-tool/.github/workflows/apk-test.yml@main
    with:
      apk-artifact: app
      apk: app-debug.apk
      backend: both
```

Inputs: `apk` (required), `apk-artifact`, `report-name` (artifact name prefix), `backend` (`auto`, `robolectric`, `emulator`, `both`), `scenarios`
(scenario JSON, run on both backends), `api` (Robolectric, 28 to 36), `emulator-api` (30 = Android 11, default; 34 = Android 14, its image installed by the
runner's own sdkmanager), `emulator-image` (`auto`, the default: google_apis when the app's native code is ARM only, else
the default AOSP image; `default`; `google_apis`: Play services, Chrome, ARM translation), `locale`, `explore` (emulator taps, 0 = launch only),
`explore-minutes`, `screens-in-log` (KB of screenshots printed in the log, 0 = off), `video` (default true),
`animations` (emulator, default false), `tool-ref` (branch, tag or
commit of this repository). Outputs: `robolectric` and `emulator`, the
one-line counts.

## Limits and costs

- **KVM:** GitHub gives hardware acceleration for the Android emulator on its standard Linux runners, including the
  2-CPU runners of private repositories (GitHub changelog, 2024-04-02). Measured: public repository (4 CPU) boot 32 to
  40 s; private repository (2026-12-11: 2 CPU, 7.7 GB RAM, 12 GB free disk, `/dev/kvm` present) boot 55 to 62 s, the
  sample app 20 pass / 1 warn, whole run (both backends) about 5 minutes.
- **Minutes:** free and unlimited on public repositories. Private repositories use the account's Actions minutes; a run
  with both backends takes about 6 to 10 minutes.
- Scenario JSON files run on both backends; the emulator also explores (taps, gestures, system dialogs).
- The app and its reports stay in your repository's run; artifacts are kept 14 days.
