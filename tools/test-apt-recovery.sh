#!/usr/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Breaks a real Debian's apt in the ways that used to need a terminal, and checks that
# mcos-store-helper installs Local AI all the same. Run as root in a fresh debian container.
#   tools/test-apt-recovery.sh old-copy | no-qemu | interrupted
set -uo pipefail
here=$(cd "$(dirname -- "$0")/.." && pwd)
helper=$here/src/mcos-store-helper
export DEBIAN_FRONTEND=noninteractive
fail() { echo "FAILED: $*"; exit 1; }
have() { dpkg-query -W -f '${db:Status-Abbrev}' "$1" 2>/dev/null | grep -q '^ii'; }

apt-get -qq update && apt-get -qq install -y curl ca-certificates python3 >/dev/null || fail "setup"
work=$(mktemp -d); chmod 755 "$work"
url=$(curl -fsSL https://raw.githubusercontent.com/Kinggregv2/MCOS-store/index/index.json |
      grep -oE 'https://[^"]*/mcos-local-ai_[^"]*_all\.deb' | head -1)
[[ -n $url ]] || fail "no Local AI .deb in the app list"
curl -fsSL -o "$work/${url##*/}" "$url" || fail "download"
deb=$work/${url##*/}

proxy() {  # plain http goes through the old copy; https as it is given
    python3 -I "$here/tools/old-copy-proxy.py" ${2:-} & sleep 2
    # shellcheck disable=SC2064
    trap "kill $!" EXIT
    printf 'Acquire::http::Proxy "http://127.0.0.1:8765";\nAcquire::https::Proxy "%s";\nAcquire::Check-Valid-Until "false";\n' "$1" > /etc/apt/apt.conf.d/99test
}

case ${1:?} in
    old-copy)
        proxy DIRECT
        # as on a computer that has always been behind it: old lists, and apt says all is well
        rm -rf /var/lib/apt/lists/*
        apt-get update || fail "the old lists"
        ! apt-get install -y --download-only "$deb" >/tmp/plain 2>&1 && grep -q '404' /tmp/plain || fail "plain apt should get 404s here"
        bash "$helper" install "$deb" || fail "install"
        have qemu-system-x86 || fail "qemu is missing" ;;
    no-qemu)
        proxy http://127.0.0.1:9 --no-qemu  # and https doesn't work at all
        bash "$helper" install "$deb" || fail "install"
        have qemu-system-x86 && fail "qemu can't be there"
        have xorriso || fail "the other optional packages should be there" ;;
    interrupted)
        (cd "$work" && apt-get download hello) && dpkg --unpack "$work"/hello_*.deb || fail "setup"
        dpkg --force-depends --unpack "$deb"  # half installed, its dependencies missing
        echo garbage > "/var/lib/apt/lists/$(basename "$(ls /var/lib/apt/lists/*Packages* | head -1)")"
        bash "$helper" install "$deb" || fail "install"
        have hello || fail "the interrupted install wasn't finished" ;;
esac
have mcos-local-ai || fail "Local AI isn't installed"
[[ -z $(dpkg --audit) ]] || fail "something is left half installed"
apt-get check || fail "broken dependencies"
bash "$helper" upgrade || fail "update everything"
echo "== OK: $1"
