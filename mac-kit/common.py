"""What the Mac kit's steps share."""
import os
import platform
import subprocess

NAME = os.environ["APP_NAME"]
SLUG = os.environ["APP_SLUG"]
VERSION = os.environ["APP_VERSION"]
CHIP = "apple-silicon" if platform.machine() == "arm64" else "intel"
APP = os.path.abspath(os.path.join("dist", NAME + ".app"))
DMG = os.path.join("out", f"{SLUG}-{VERSION}-mac-{CHIP}-untested.dmg")


def run(*cmd, **kw):
    print("+", *cmd, flush=True)
    return subprocess.run(cmd, check=True, **kw)
