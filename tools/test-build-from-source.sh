#!/usr/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs the store's "Build from source" end to end for one app, the way the store does it:
# install the build's needs with mcos-store-helper, download the newest code, run its
# mcos-build.json build as a normal user, install the package it made.
# Run as root in a fresh container: archlinux, fedora or debian.
#   tools/test-build-from-source.sh OWNER/REPO [PACKAGE]
set -euo pipefail
here=$(cd "$(dirname -- "$0")/.." && pwd)
repo=${1:?usage: $0 OWNER/REPO [PACKAGE]}
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
    *" arch "*) system=pacman; pacman -Syu --noconfirm --needed python sudo >/dev/null ;;
    *" fedora "*) system=rpm; dnf -y -q install python3 sudo ;;
    *" debian "* | *" ubuntu "*) system=deb; apt-get -qq update; DEBIAN_FRONTEND=noninteractive apt-get -qq install -y python3 sudo ;;
    *) echo "unknown system"; exit 2 ;;
esac
export MCOS_STORE_SYSTEM=$system
id builder >/dev/null 2>&1 || useradd -m builder
cp -r "$here" /home/builder/store && chown -R builder /home/builder/store
# MCOS_STORE_BUILD_REF: test a branch of the app instead of its newest code
py() { sudo -u builder env MCOS_STORE_SYSTEM=$system MCOS_STORE_BUILD_REF="${MCOS_STORE_BUILD_REF:-}" HOME=/home/builder python3 - "$@"; }

echo "== $repo on $system: what the build needs"
mapfile -t deps < <(py "$repo" <<'PY'
import sys; sys.path.insert(0, "/home/builder/store/src")
import mcos_store_catalog as c
recipe = c.build_recipe({"repo": sys.argv[1]})
if not recipe:
    sys.exit(f"{sys.argv[1]} has no {c.BUILD_FILE}")
print("\n".join(c.build_deps(recipe)))
PY
)
echo "${deps[*]}"
bash "$here/src/mcos-store-helper" deps "${deps[@]}"

echo "== building"
package=$(py "$repo" <<'PY'
import os, subprocess, sys; sys.path.insert(0, "/home/builder/store/src")
import mcos_store_catalog as c
app = {"repo": sys.argv[1], "version": "0.0.1-1"}
recipe = c.build_recipe(app)
code = c.fetch_code(app)
env = dict(os.environ, MCOS_SYSTEM=c.SYSTEM, MCOS_VERSION=c.build_version(app),
           MCOS_OUT=os.path.join(c.build_folder(app), "out"))
r = subprocess.run(["bash", "-c", recipe["build"]], cwd=code, env=env, stdout=sys.stderr, stderr=sys.stderr)
if r.returncode:
    sys.exit(f"build failed ({r.returncode})")
package = c.built_package(app)
if not package:
    sys.exit("the build left no package for " + c.SYSTEM)
print(package)
PY
)
echo "built: $package"

echo "== installing"
bash "$here/src/mcos-store-helper" install "$package"
if [[ -n ${2:-} ]]; then
    case $system in
        pacman) pacman -Q "$2" ;;
        rpm) rpm -q "$2" ;;
        deb) dpkg-query -W "$2" ;;
    esac
fi
echo "== OK: $repo builds from source and installs on $system"
