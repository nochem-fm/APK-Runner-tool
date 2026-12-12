#!/bin/sh
# usage: make_arm64only.sh   (from apk-runner/samples/src)
# arm64only.apk = good.apk plus one placeholder lib/arm64-v8a/libdummy.so: an app with ARM-only native code, as many store
# apps are. On an x86_64 emulator image it installs only where the image translates ARM (google_apis), not on the default
# AOSP image (INSTALL_FAILED_NO_MATCHING_ABIS). The .so is never loaded: only the install is the test.
set -e
D=${APKRUN_DEPS:-$(cd "$(dirname "$0")/../.." && pwd)/.apkrun/deps}
W=$(mktemp -d); cp ../good.apk $W/arm64only.apk
mkdir -p $W/lib/arm64-v8a; { printf '\177ELF\002\001\001\000'; head -c 4000 /dev/zero; } > $W/lib/arm64-v8a/libdummy.so
(cd $W && zip -q -d arm64only.apk 'META-INF/*' && zip -q -0 arm64only.apk lib/arm64-v8a/libdummy.so)
java -jar $D/tools/uber-apk-signer-1.3.0.jar -a $W/arm64only.apk --allowResign --overwrite 2>&1 | grep -E "VERIFIED|ERROR|SUCCESS" | head -3
cp $W/arm64only.apk ../arm64only.apk; rm -rf $W
