"""Opens the built app like a person would: the "not tested" note comes first, then the app's window."""
import base64
import os
import subprocess
import sys
import time

import Quartz

from common import APP, NAME, run


def windows():
    """(program, width, height) of every normal window on the screen."""
    found = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    return [(w.get("kCGWindowOwnerName", ""), w["kCGWindowBounds"]["Width"], w["kCGWindowBounds"]["Height"])
            for w in found if w.get("kCGWindowLayer") == 0]


def wait(what, seconds, check):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(1)
    picture("problem")
    print("Windows:", windows())
    logs = os.path.expanduser("~/Library/Logs/DiagnosticReports")
    for f in os.listdir(logs) if os.path.isdir(logs) else []:
        print("Crash report:", f)
    subprocess.run([os.path.join(APP, "Contents", "MacOS", NAME)], timeout=20)      # what it says itself
    sys.exit(f"{what} didn't show up")


def picture(name):
    """A look at the screen, in the log of pull requests (base64 of a .jpg)."""
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        subprocess.run(["screencapture", "-x", "-t", "jpg", "/tmp/look.jpg"])
        subprocess.run(["sips", "-Z", "1280", "/tmp/look.jpg"], capture_output=True)
        with open("/tmp/look.jpg", "rb") as f:
            print("PICTURE", name, base64.b64encode(f.read()).decode(), flush=True)


def running(pattern):
    return subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode == 0


os.environ.pop("QT_QPA_PLATFORM", None)     # a real window, whatever the tests before this used
run("open", APP)
wait("The note that the Mac version isn't tested", 90, lambda: running("osascript.*display dialog"))
time.sleep(3)
picture("note")
run("pkill", "-f", "osascript.*display dialog")
wait("The app's window", 90, lambda: any(o == NAME and w > 300 and h > 200 for o, w, h in windows()))
opened = os.environ.get("APP_OPEN")
if opened:                      # again, with a file
    run("pkill", "-f", APP)
    time.sleep(3)
    subprocess.Popen([os.path.join(APP, "Contents", "MacOS", NAME), os.path.abspath(opened)])
    wait("The app's window with a file", 60, lambda: any(o == NAME and w > 300 and h > 200 for o, w, h in windows()))
time.sleep(8)
picture("app")
if not running(APP):
    sys.exit("the app closed by itself")
print("Windows:", windows())
run("pkill", "-f", APP)
