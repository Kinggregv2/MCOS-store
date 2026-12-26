"""Packs dist/NAME.app into out/SLUG-VERSION-mac-CHIP-untested.dmg, with a note next to it."""
import os
import shutil
import subprocess
import sys
import time

from common import APP, DMG, NAME, run

folder = "build-mac/dmg"
shutil.rmtree(folder, ignore_errors=True)
os.makedirs(folder)
os.makedirs("out", exist_ok=True)
run("ditto", APP, os.path.join(folder, NAME + ".app"))
os.symlink("/Applications", os.path.join(folder, "Applications"))
with open(os.path.join(folder, "NOT TESTED ON MAC - read me.txt"), "w") as f:
    f.write(f"""The Mac version of {NAME} is not tested.
Nobody has tried it on a real Mac, so parts of it may not work.

To install it, drag {NAME} onto Applications.

The first time, macOS says it can't check the app. Close that message, open System Settings,
go to Privacy & Security, scroll down and click Open Anyway.
""")
for attempt in range(5):        # "Resource busy" now and then
    if subprocess.run(["hdiutil", "create", "-volname", NAME, "-srcfolder", folder, "-ov", "-format", "UDZO",
                       DMG]).returncode == 0:
        break
    time.sleep(10)
else:
    sys.exit("hdiutil couldn't make the .dmg")
run("ls", "-l", "out")
