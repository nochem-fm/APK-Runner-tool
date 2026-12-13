#!/bin/sh
# Build android/wdguard.jar from the .java files here (WatchdogGuard, SetClip, ShellServer) with the tools `apkrun setup` downloaded.
# Usage: sh android/build_wdguard.sh [out.jar]     (default: android/wdguard.jar)
# CI builds it on every run and the emulator job uses the fresh build, so the checked-in jar cannot drift from the source.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
deps="${APKRUN_HOME:-$here/../.apkrun}/deps"
out="${1:-$here/wdguard.jar}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
javac -nowarn -source 8 -target 8 -cp "$deps/android-platforms/android-30.jar" -d "$tmp/classes" "$here"/*.java 2>&1 | grep -v "^warning\|^Picked up\|^[0-9] warning" || true
(cd "$tmp/classes" && jar cf "$tmp/classes.jar" . 2>/dev/null)
sh "$deps/tools/dex-tools-2.4.39/d2j-jar2dex.sh" -f -o "$tmp/classes.dex" "$tmp/classes.jar" >/dev/null 2>&1
(cd "$tmp" && rm -f out.jar && jar cfM out.jar classes.dex 2>/dev/null)
mv "$tmp/out.jar" "$out"
unzip -l "$out" | grep -q classes.dex
echo "built $out"
