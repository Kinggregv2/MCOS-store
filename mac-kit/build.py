"""Makes dist/NAME.app from the app's PyInstaller spec, the one its Windows version is made with."""
import os
import re
import sys

from common import APP, NAME, SLUG, VERSION, run

kit = os.path.dirname(os.path.abspath(__file__))
spec = os.environ["APP_SPEC"]
with open("VERSION", "w") as f:
    f.write(VERSION)
with open(spec, encoding="utf-8") as f:
    text = f.read()
# its own start-up part instead of the Windows one, and an .app around the folder
text, found = re.subn(r"runtime_hooks=\[.*?\]", lambda m: f"runtime_hooks=[{os.path.join(kit, 'runtime.py')!r}]", text)
if not found:
    sys.exit(f"{spec} has no runtime_hooks")
short = re.match(r"\d+(\.\d+){0,2}", VERSION)[0]
text += f"""
app = BUNDLE(coll, name={NAME + '.app'!r}, icon=None if icon == "NONE" else icon,
             bundle_identifier={'io.github.mcoperatingsystem.' + SLUG!r}, version={short!r},
             info_plist={{"LSMinimumSystemVersion": "14.0", "NSHighResolutionCapable": True,
                         "NSRequiresAquaSystemAppearance": False}})
"""
mac_spec = os.path.join(os.path.dirname(spec), "mac-build.spec")
with open(mac_spec, "w", encoding="utf-8") as f:
    f.write(text)
run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", "dist", "--workpath", "build-mac", mac_spec)
os.remove(mac_spec)
# Signed again from the inside out: signing it all at once can leave a program inside a
# framework (Qt's web engine has one) changed after its framework was sealed, and a Mac calls
# an app like that "damaged".
frameworks = [os.path.join(d, n) for d, names, _ in os.walk(APP) for n in names
              if n.endswith(".framework") and not os.path.islink(os.path.join(d, n))]
for framework in sorted(frameworks, key=len, reverse=True):
    for d, names, _ in os.walk(framework):
        for n in names:
            if n.endswith(".app") and not os.path.islink(os.path.join(d, n)):
                run("codesign", "--force", "--sign", "-", os.path.join(d, n))
    run("codesign", "--force", "--sign", "-", framework)
run("codesign", "--force", "--sign", "-", APP)
run("codesign", "--verify", "--deep", "--strict", "--verbose=2", APP)
