#!/usr/bin/env bash
# Runs on the CI machine while the emulated phone is on.   try.sh PHONE_FOLDER API
set -e
here=$(cd "$(dirname "$0")" && pwd)
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$1/app.json")
mkdir -p screens
trap 'timeout 60 adb logcat -d > screens/logcat.txt; grep -E "AndroidRuntime|python.std|$id|chromium|DEBUG  " screens/logcat.txt | tail -80 || true; timeout 20 adb shell cat /data/data/$id/files/java.log 2>/dev/null | tail -150 || true' EXIT
# (a phone that has just started can drop the connection: again until it answers as root)
for _ in $(seq 20); do
  timeout 20 adb root || true
  timeout 60 adb wait-for-device || true
  sleep 2
  [ "$(timeout 20 adb shell id -u 2>/dev/null | tr -d '\r')" = 0 ] && break
done
[ "$(timeout 20 adb shell id -u | tr -d '\r')" = 0 ] || { echo "The emulated phone doesn't answer"; exit 1; }
adb shell settings put global hide_error_dialogs 1      # (a slow launcher's "isn't responding")
# (it may already say so by now, on top of the app: the test needs no launcher)
launcher=$(adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME | tail -1 | cut -d/ -f1 | tr -d '\r')
case $launcher in *launcher*) adb shell pm disable-user --user 0 "$launcher" || true; adb shell am force-stop "$launcher" || true;; esac
adb shell cmd uimode night "$([ "$2" -ge 35 ] && echo yes || echo no)"
timeout 300 adb install -g out/*.apk
SHOTS=screens timeout 1500 node "$here/run.mjs" "$1" --device "$id"
if timeout 60 adb logcat -d | grep -q "FATAL EXCEPTION"; then echo "The app crashed"; exit 1; fi
