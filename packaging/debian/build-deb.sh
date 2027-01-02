#!/usr/bin/bash
# Builds the MCOS Store's .deb (Debian, Ubuntu) into out/.  Usage: build-deb.sh VERSION
set -euo pipefail
version=$1
root=$(mktemp -d)
chmod 755 "$root"
install -Dm755 src/mcos-store "$root/usr/bin/mcos-store"
install -Dm755 src/mcos-store-helper "$root/usr/libexec/mcos-store-helper"
install -Dm755 src/mcos-store-update-helper "$root/usr/libexec/mcos-store-update-helper"
install -Dm755 src/mcos-store-autoupdate "$root/usr/libexec/mcos-store-autoupdate"
install -Dm644 -t "$root/usr/share/mcos-store" src/mcos_store_admin.py src/mcos_store_catalog.py src/mcos_store_extensions.py src/mcos_store_github.py
echo deb > "$root/usr/share/mcos-store/system"
install -Dm755 src/mcos-store-check "$root/usr/share/mcos-store/mcos-store-check"
install -Dm644 -t "$root/usr/lib/systemd/user" data/mcos-store-check.service data/mcos-store-check.timer
mkdir -p "$root/usr/lib/systemd/user/timers.target.wants"
ln -s ../mcos-store-check.timer "$root/usr/lib/systemd/user/timers.target.wants/mcos-store-check.timer"
install -Dm644 data/no-cover.png "$root/usr/share/mcos-store/no-cover.png"
install -Dm644 data/mcos-store.desktop "$root/usr/share/applications/mcos-store.desktop"
install -Dm644 data/mcos-store.svg "$root/usr/share/icons/hicolor/scalable/apps/mcos-store.svg"
install -Dm644 data/org.mcos.store.policy "$root/usr/share/polkit-1/actions/org.mcos.store.policy"
install -Dm644 data/org.mcos.store.update.policy "$root/usr/share/polkit-1/actions/org.mcos.store.update.policy"
install -Dm644 LICENSE "$root/usr/share/doc/mcos-store/copyright"
mkdir -p "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<CONTROL
Package: mcos-store
Version: $version-1
Architecture: all
Maintainer: MC OS <noreply@github.com>
Depends: python3, python3-pyqt6, pkexec | policykit-1, libglib2.0-bin
Recommends: python3-keyring, libnotify-bin
Section: admin
Priority: optional
Homepage: https://github.com/Kinggregv2/MCOS-store
Description: App store for MC OS
 Install and update apps made for MC OS, from the MCOperatingSystem
 organization on GitHub.
CONTROL
mkdir -p out
dpkg-deb --root-owner-group --build "$root" "out/mcos-store_${version}-1_all.deb"
rm -rf "$root"
