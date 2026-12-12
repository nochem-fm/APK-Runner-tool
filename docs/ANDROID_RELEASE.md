# The Android emulator releases (android-v1, android-v2)

`apkrun android setup` downloads Android 11 (API 30) from this repository's own releases, so it works in a sandbox that
cannot reach Google's servers. Each release holds three packages from Google's Android SDK repository, unchanged, packed
as `<name>.tar.gz.partNN` (gzip tars relative to the SDK root, split below GitHub's 2 GB limit), plus
`android-manifest.json` (names, sizes, sha256) and the packages' licence texts and NOTICE files.

| release | system image | what it has |
|---|---|---|
| android-v1 | `system-images;android-30;google_apis;x86_64` | Google Play services, Chrome, Google apps, ARM translation; no Play Store |
| android-v2 | `system-images;android-30;default;x86_64` | plain AOSP Android: no Google apps, no ARM translation; boots faster |

Both have `emulator` and `platform-tools`. `apkrun` 1.1.22 and later use android-v2 for the default image and android-v1
for `--image google_apis`. android-v1 stays as it is, for older versions of apkrun.

## Publishing android-v2 (one click)

1. On GitHub: **Actions** -> **Android emulator release** -> **Run workflow** (branch `main`, tag `android-v2`, image `default`).
2. The workflow installs the packages with the runner's sdkmanager, packs them with `apk-runner/tools/make_android_release.py`,
   checks the files with apkrun itself (setup from them, boot, run `samples/good.apk`), and only then creates the release.
   It stops if the tag already exists: it never changes or deletes a release.
3. About 15 minutes. The new release is not marked "Latest", so the tool's own releases stay on top.

Until android-v2 exists, `apkrun android setup` takes the default image from the machine's sdkmanager where there is one
(GitHub runners), and otherwise falls back to android-v1's google_apis image and says so.

## By hand (any Linux machine with the Android SDK and its licences accepted)

```
python3 apk-runner/tools/make_android_release.py --api 30 --image default --tag android-v2 --out dist
gh release create android-v2 --title "Android emulator (android-v2)" --notes-file dist/RELEASE_NOTES.md --latest=false \
  dist/*.part* dist/android-manifest.json dist/NOTICE-*.txt dist/LICENSE-*.txt
```
The script accepts no licence itself: it uses the ones already accepted next to the machine's sdkmanager.

## Licences

The packages are Google's and keep their own terms: the licence text sdkmanager shows for each package is attached as
`LICENSE-<package>-<id>.txt`, and the emulator's and platform-tools' NOTICE files (Apache, GPL, LGPL, MIT, BSD and other
components) as `NOTICE-<package>.txt`; both are also inside the archives. The default image is built from AOSP but is still
Google's prebuilt package. A release built from AOSP sources (ci.android.com or your own build) would be the fully open
alternative; it is not done here.
