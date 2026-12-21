#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Installs every store app's newest release on this computer, the package the store itself
would pick for it, and checks its programs are made for this processor. Run as root in a
fresh Fedora or Debian container (.github/workflows/arm.yml does, on an ARM machine).
Apps with nothing for this computer are listed, and only fail the test with --all."""

import os
import struct
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import mcos_store_catalog as c  # noqa: E402

ELF_MACHINE = {"x86_64": 62, "aarch64": 183}[c.ARCH]
INSTALL = {"rpm": ["dnf", "-y", "-q", "install"], "deb": ["apt-get", "install", "-y", "-qq"]}[c.SYSTEM]
FILES = {"rpm": ["rpm", "-ql"], "deb": ["dpkg", "-L"]}[c.SYSTEM]


def foreign_programs(package):
    """The package's programs made for another processor."""
    found = []
    for path in subprocess.run(FILES + [package], capture_output=True, text=True).stdout.splitlines():
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, "rb") as f:
                head = f.read(20)
            if head[:4] == b"\x7fELF" and struct.unpack("<H", head[18:20])[0] != ELF_MACHINE:
                found.append(path)
    return found


missing, broken = [], []
for app in c.catalog():
    asset = app.get("asset")
    if not asset or "github.com/" not in asset["url"]:
        if app.get("tag"):
            missing.append(app["name"])
        continue
    print(f"== {app['name']}: {asset['name']}", flush=True)
    path = os.path.join("/tmp", asset["name"])
    urllib.request.urlretrieve(asset["url"], path)
    if subprocess.run(INSTALL + [path], stdout=subprocess.DEVNULL).returncode:
        broken.append(f"{app['name']}: {asset['name']} doesn't install")
        continue
    other = foreign_programs(app["package"])
    if other:
        broken.append(f"{app['name']}: made for another processor: {', '.join(other[:5])}")
print(f"\nNothing for {c.ARCH} ({c.SYSTEM}): {', '.join(missing) or 'none'}")
print("Broken: " + ("; ".join(broken) or "none"))
sys.exit(bool(broken or (missing and "--all" in sys.argv)))
