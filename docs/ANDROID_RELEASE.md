# The Android emulator releases (android-v1, android-v2, android-data-v1, android-data-v2)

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

## Warm /data templates (android-data-v1, android-data-v2, optional)

Without KVM the first boot on an empty /data does Android's one-time first-boot work (package scan without a cache, dex2oat
of the boot and system server jars, providers' first start): measured 2026-12-13 in a 4-CPU sandbox, `sys.boot_completed`
came after 7-8.5 min and the guest then stayed 100% busy for about 5 more minutes, so the first app's install and launch
were slow too. The google_apis image is heavier: measured the same way, its first boot took 10.5-13.5 min and the guest
then stayed busy for another ~15 min. A template is the AVD's /data files after that work (default ~80 MB, google_apis
~130 MB). With it, measured on google_apis (4 CPUs, no KVM): boot 800 s -> 296 s, then the first run of
`samples/arm64only.apk` 673 s -> 437 s (the rest is work every boot of that image does). `make-data` waits up to 45 min
(`APKRUN_SETTLE_MAX`) for the guest to be idle before it saves the template, and records whether it was (`settled`).
Files:

| file | what |
|---|---|
| `android-data-api30-<image>.tar.gz` | `userdata-qemu.img` (the pre-made sparse ext4 /data), `userdata-qemu.img.qcow2` (the emulator's overlay with everything Android wrote), `encryptionkey.img` + `.qcow2` (the metadata-encryption key disk), `template.json` |
| `android-data-manifest.json` | name, size, sha256 and the system image's build fingerprint of each template |

| release | template |
|---|---|
| `android-data-v1` | `default` (published 2026-12-13) |
| `android-data-v2` | `google_apis`, the image apps with only ARM native code run on (published 2026-12-13) |

A release is never changed, so a template for another image goes into a new tag. `apkrun android setup` searches
`android-data-v2`, then `android-data-v1`, and downloads the first template for its image whose fingerprint matches;
otherwise nothing changes (an empty /data, as before). It is only used without KVM (with KVM the emulator makes /data
itself, and the pre-made image does not boot there). `boot --fresh` goes back to the template. `APKRUN_NO_DATA_TEMPLATE=1`
turns it off. android-v1 and android-v2 are not touched: the template is a separate release.

Publishing: **Actions** -> **Android /data template release** -> **Run workflow**. android-data-v1 was made with tag
`android-data-v1`, image `default`; android-data-v2 with tag `android-data-v2`, image `google_apis` (the workflow's
defaults). Both tags exist now, so a run with the defaults stops at once: a new or remade template needs a new tag, and that
tag added to `DATA_RELEASES` in `apk-runner/py/android_emu.py` first. The workflow makes each template with
`apkrun android make-data` on the runner WITHOUT enabling KVM (a first boot under software emulation, then it waits until
the guest is idle: on the runner default 4 + 4 min, google_apis 9 + 8.5 min), checks it (setup from the files, boot, run `samples/good.apk`, and on
google_apis also `samples/arm64only.apk`), and only then creates the release. It stops if the tag exists. By hand, on
Linux without KVM: `APKRUN_NO_DATA_TEMPLATE=1 python3 apkrun android make-data --out dist`.

## Licences

The packages are Google's and keep their own terms: the licence text sdkmanager shows for each package is attached as
`LICENSE-<package>-<id>.txt`, and the emulator's and platform-tools' NOTICE files (Apache, GPL, LGPL, MIT, BSD and other
components) as `NOTICE-<package>.txt`; both are also inside the archives. The default image is built from AOSP but is still
Google's prebuilt package. A release built from AOSP sources (ci.android.com or your own build) would be the fully open
alternative; it is not done here.
