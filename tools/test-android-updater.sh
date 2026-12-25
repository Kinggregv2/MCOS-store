#!/usr/bin/env bash
# Tests MCOS Updater on the running Android emulator: installing, updating with a tap and by
# itself, a damaged download, and updating itself. Used by .github/workflows/build.yml.
#   tools/test-android-updater.sh API   (needs test/updater.apk, test/updater-99.apk, test/tests.apk)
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
adb shell cmd uimode night "$([ "$api" -ge 35 ] && echo yes || echo no)"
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
