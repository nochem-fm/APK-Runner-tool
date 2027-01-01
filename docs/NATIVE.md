# `--native`: running an app's own native code on the JVM (experimental)

Off by default. `apkrun smoke APP --native` and `apkrun run APP scen.json --native` first do the normal run. The scenarios
that came out `SKIP [native]` (the app needs a `.so`) then run once more with the APK's **x86_64** libraries loaded into the JVM.

## What changes in the report
| second run | reported |
|---|---|
| passes | `PASS`, with a note that `--native` ran it |
| the library does not load, the JVM crashes, the scenario hangs | stays `SKIP [native]`; a note says why |
| another failure | `WARN`, never `FAIL` (`native-unverified` unless the tool has a more exact reason): the fault may be the loader's. Check it on the emulator |

No other result can change. `report.json` has the totals in `meta.native_pass`, and `"native": "ran"` / `"not run"` per scenario.

## What it cannot do
- APKs with ARM libraries only: nothing translates ARM code here. Use the emulator.
- Flutter, React Native and game engines: they also need graphics and a full Android runtime. Use the emulator.
- Android system libraries without a stand-in (`libandroid.so`, `libjnigraphics.so`: assets, bitmaps). The app's library
  loads, but the process ends when it calls one of those functions, and the scenario stays SKIP.
- A `PASS` means what it means in any smoke run: the screen or service started without a crash.

The native code runs as your user, with your permissions and network, and is not sandboxed. Use `--native` only with apps you trust.

## The loader is not included
An Android library cannot be opened by Linux's own loader. `--native` uses
[bionic_translation](https://gitlab.com/android_translation_layer/bionic_translation) for that. That project has no license
file yet ([issue 2](https://gitlab.com/android_translation_layer/bionic_translation/-/work_items/2)), so none of its code or
binaries are in this repository or its releases: **do not add them** until its authors have settled the license. You build it yourself
(Ubuntu 24.04, x86_64; measured 2027-01-01 with commit 764bd6c):

```sh
sudo apt-get install -y gcc meson pkg-config libelf-dev libbsd-dev libegl-dev libgles-dev libunwind-dev
P=$HOME/bionic        # where it is installed
# libunwind 1.8 or newer (Ubuntu 24.04 has 1.6)
curl -fLO https://github.com/libunwind/libunwind/releases/download/v1.8.1/libunwind-1.8.1.tar.gz
tar xzf libunwind-1.8.1.tar.gz
(cd libunwind-1.8.1 && ./configure --prefix=$P --disable-tests --disable-documentation && make -j4 && make install)
git clone https://gitlab.com/android_translation_layer/bionic_translation
PKG_CONFIG_PATH=$P/lib/pkgconfig meson setup bt-build bionic_translation --prefix=$P
ninja -C bt-build install

export APKRUN_BIONIC=$P
python3 apkrun smoke app.apk --native
```

## Measured (F-Droid apps, API 34, 2027-01-01)
| app | without | with `--native` |
|---|---|---|
| v2rayNG | 73 SKIP | 70 PASS, 3 WARN |
| SQRL | 35 SKIP | 33 PASS, 2 WARN |
| RHVoice | 22 SKIP | 22 PASS with 2 JVMs; 13 PASS, 9 SKIP with 1 (it refuses a second start in one JVM, see `APKRUN_REENTRY_MAX`) |
| Kabelwacht | 13 SKIP | 13 PASS |
| Pagan | 5 SKIP | 5 PASS |
| sshd | 3 SKIP | 3 PASS |
| foss_wallet, sgtpuzzles | 1 SKIP each | 1 PASS each |

These eight were chosen because x86_64 native code was their reason for SKIP; most apps have no such scenario.

## How it works
1. `harness/src/apkrun/NativeCalls.java` copies `app.jar` with `System.loadLibrary` / `load` (and `Runtime`'s) pointed at `NativeBridge`.
2. `harness/src/apkrun/NativeBridge.java` and `native/bridge.c` open the `.so` with the external loader, register its `Java_*`
   functions and call its `JNI_OnLoad`. The bridge is compiled into `.apkrun/native` on first use.
3. `native/log.c` is Android's `liblog.so`; its lines are in the second run's `jvm-*.log`, in the app's work folder.
4. `py/native_pass.py` decides what the second run may change (`merge`).
