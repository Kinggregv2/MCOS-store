#!/usr/bin/env bash
# Tests MCOS Updater on the running Android emulator: installing, updating with a tap and by
# itself, a damaged download, and updating itself. Used by .github/workflows/build.yml.
#   tools/test-android-updater.sh API   (needs test/updater-release.apk, test/updater.apk, test/updater-99.apk, test/tests.apk)
set -e
api=$1
me=org.mcos.updater
mkdir -p screens
collect() {
  adb pull /data/local/tmp/screens/. screens/ >/dev/null 2>&1 || true
  adb logcat -d > screens/logcat.txt || true
  grep -E 'PackageInstaller|SilentUpdate|org.mcos.updater' screens/logcat.txt | tail -60 || true
}
trap collect EXIT

curl -sSfL --retry 5 -o test/link.apk \
  https://github.com/MCOperatingSystem/Server-Link/releases/download/v0.0.18/server-link-0.0.18.apk
adb push test/link.apk /data/local/tmp/server-link-0.0.18.apk
adb shell chmod 644 /data/local/tmp/server-link-0.0.18.apk
# (on a slow emulator Android's own home screen hangs, and its "isn't responding" question covers the app)
adb shell settings put global hide_error_dialogs 1
adb shell cmd uimode night "$([ "$api" -ge 35 ] && echo yes || echo no)"

echo "The released build opens and shows the real app list"
adb install test/updater-release.apk
adb shell mkdir -p /data/local/tmp/screens
opened=
for _ in $(seq 30); do   # (a new emulator is sometimes without internet for its first minutes)
  adb shell am start -W -n $me/.MainActivity
  sleep 5
  adb shell uiautomator dump /data/local/tmp/ui.xml >/dev/null || true
  adb shell cat /data/local/tmp/ui.xml > test/ui.xml || true
  if grep -q 'text="Server Link"' test/ui.xml; then opened=yes; break; fi
  # (the question was there before the setting above: it goes away with the home screen that hangs)
  if grep -q "isn't responding\|isn&apos;t responding" test/ui.xml; then
    adb shell am force-stop com.google.android.apps.nexuslauncher
  fi
done
adb shell screencap -p /data/local/tmp/screens/0-released-build.png
adb shell am start -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:$me
sleep 4
adb shell screencap -p /data/local/tmp/screens/0-icon.png
[ -n "$opened" ] || { echo "The released build didn't show its list"; exit 1; }
adb uninstall $me

adb install -r test/updater.apk
adb install -r test/tests.apk
# (the person's one-time "Allow from this source")
adb shell appops set $me REQUEST_INSTALL_PACKAGES allow
[ "$api" -lt 33 ] || adb shell pm grant $me android.permission.POST_NOTIFICATIONS

adb shell am instrument -w $me.test/androidx.test.runner.AndroidJUnitRunner | tee test/result.txt
grep -q '^OK (' test/result.txt

if [ "$api" -ge 31 ]; then
  echo "Updating itself, without a question"
  sum=$(sha256sum test/updater-99.apk | cut -d' ' -f1)
  size=$(stat -c %s test/updater-99.apk)
  adb push test/updater-99.apk /data/local/tmp/updater-99.apk
  adb shell chmod 644 /data/local/tmp/updater-99.apk
  adb shell run-as $me cp /data/local/tmp/updater-99.apk files/updater-99.apk
  dir=/data/data/$me/files
  printf '{"android":[{"package":"%s","name":"MCOS Updater","description":"","version":"99.0.0","url":"file://%s/updater-99.apk","size":%s,"sha256":"%s"}]}' \
    $me $dir "$size" "$sum" > test/index.json
  adb push test/index.json /data/local/tmp/index.json
  adb shell chmod 644 /data/local/tmp/index.json
  adb shell run-as $me cp /data/local/tmp/index.json files/test-index.json
  adb shell "run-as $me sh -c 'echo file://$dir/test-index.json > files/index-url'"
  adb shell am start -W -n $me/.MainActivity
  adb shell input keyevent KEYCODE_HOME
  adb shell cmd jobscheduler run -f $me 2
  for _ in $(seq 60); do
    adb shell dumpsys package $me | grep -q 'versionName=99.0.0' && { echo "It updated itself."; exit 0; }
    sleep 1
  done
  echo "It didn't update itself"; exit 1
fi
