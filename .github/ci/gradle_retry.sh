#!/usr/bin/env bash
# Run an "apkrun dev" command that builds with Gradle, and run it again (up to 3 tries)
# only when Gradle failed to download its libraries (a network problem on the runner).
# Any other failure stops at once, so a real bug still turns CI red.
# What was downloaded stays in the Gradle cache, so a retry only fetches the rest.
#
# usage: gradle_retry.sh <project dir> <output file> <command...>
set -u
dir=$1; out=$2; shift 2
net='Could not resolve|Could not GET|Could not HEAD|Could not download|Read timed out|Connect timed out|Connection reset|Remote host terminated the handshake|status code 5[0-9][0-9]'
for try in 1 2 3; do
  rm -f "$dir/build-gradle.log"
  "$@" 2>&1 | tee "$out"
  rc=${PIPESTATUS[0]}
  [ "$rc" = 0 ] && exit 0
  if [ -f "$dir/build-gradle.log" ] && grep -Eq "$net" "$dir/build-gradle.log"; then
    if [ "$try" -lt 3 ]; then
      echo "::warning::Gradle could not download its libraries (try $try), retrying in $((try * 60)) s"
      sleep $((try * 60))
      continue
    fi
    echo "::error::Gradle could not download its libraries after 3 tries (network problem on the runner)"
  fi
  exit "$rc"
done
