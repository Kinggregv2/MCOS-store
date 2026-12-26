# MCOS phone kit

The shared part of the MCOS apps for Android: the window (a WebView), files, notifications, the
look (web/kit.css, web/kit.js) and Python (Chaquopy), so an app reuses its engine from the computer
version. An app's repository only has a `phone/` folder:

    phone/app.json       id, name, apk (file name), python (files or folders to take along), pip,
                         data (folder -> name, unpacked to phone.data), share/open (what other apps
                         can send it), permissions, kotlin (folder), cmake (CMakeLists.txt), libs (folder with ABI/*.so),
                         dependencies (Maven), programs (ffmpeg, quickjs, java: see programs/build.sh)
                         scene (true: phone_app.scene_start() and scene_frame(width, height) draw with OpenGL ES behind
                         the screens made with through: true; scene_frame answers true to go on, phone.redraw() starts it)
                         service (["mediaPlayback", "microphone", "camera"]: what goes on behind other apps while phone.busy(...)
                         shows its notification; without it: dataSync, six hours a day)
    phone/main.js        the screens, made from kit.js
    phone/style.css      optional
    phone/phone_app.py   functions the screens call: phone.call("name", {arg: 1})
    phone/icon.png       512x512, transparent or full
    phone/test.mjs       export default async (page, t): uses the app like a person would

Try one on a computer: `python3 phone-kit/dev.py path/to/phone` and open http://localhost:8765 .
Test it there: `node phone-kit/test/run.mjs path/to/phone`; CI runs the same test.mjs in the real app
on emulated phones. In a workflow:

    - uses: Kinggregv2/MCOS-store/phone-kit@main
      with: {version: 1.2.3}
    - uses: Kinggregv2/MCOS-store/phone-kit/test@main      # needs the APK in out/

Every app is signed with android/release-key.jks (like the other MCOS apps; see android/app/build.gradle.kts).
Changes here reach an app at its next release.
