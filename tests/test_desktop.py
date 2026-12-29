import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import mcos_store_catalog as catalog  # noqa: E402
import mcos_store_desktop as desktop  # noqa: E402

RELEASE = [{"name": n, "browser_download_url": "https://github.com/x/" + n, "size": 1} for n in (
    "mcos-seed-map-0.1.33-1.fc45.x86_64.rpm", "mcos-seed-map-0.1.33-windows-setup.exe",
    "mcos-seed-map-0.1.33-windows-arm64-setup.exe", "mcos-seed-map-0.1.33-mac-intel-untested.dmg",
    "mcos-seed-map-0.1.33-mac-apple-silicon-untested.dmg", "seed-map-0.1.33.apk")]


class Pick(unittest.TestCase):
    def pick(self, system, arch, assets=RELEASE):
        with mock.patch.object(catalog, "PATTERNS", {system: catalog.DESKTOP_PATTERNS[system]}), \
                mock.patch.object(catalog, "SYSTEM", system), mock.patch.object(catalog, "ARCH", arch):
            found = catalog.pick_package(assets)
            self.assertEqual(catalog.package_names(assets), ["mcos-seed-map"])
            return found and (found[0]["name"], found[1], found[2])

    def test_each_computer_gets_its_own(self):
        for system, arch, name in (("windows", "x86_64", "windows-setup.exe"),
                                   ("windows", "aarch64", "windows-arm64-setup.exe"),
                                   ("mac", "x86_64", "mac-intel-untested.dmg"),
                                   ("mac", "aarch64", "mac-apple-silicon-untested.dmg")):
            self.assertEqual(self.pick(system, arch), ("mcos-seed-map-0.1.33-" + name, "mcos-seed-map", "0.1.33"))
            self.assertEqual(self.pick(system, arch, RELEASE[::-1])[0], "mcos-seed-map-0.1.33-" + name)

    def test_arm_windows_runs_the_other_one_when_there_is_no_arm_version(self):
        self.assertEqual(self.pick("windows", "aarch64", RELEASE[:2])[0], "mcos-seed-map-0.1.33-windows-setup.exe")

    def test_linux_stores_dont_see_them(self):
        if not catalog.DESKTOP:
            self.assertEqual(catalog.package_names(RELEASE), ["mcos-seed-map"])
            self.assertIsNone(catalog.pick_package(RELEASE[1:], "rpm"))

    def test_names(self):
        self.assertTrue(desktop._same("texture-pack-merger", "Texture Pack Merger"))
        self.assertTrue(desktop._same("mcos-local-ai", "MCOS AI"))
        self.assertFalse(desktop._same("mcos-server", "MCOS Store"))
        self.assertEqual(desktop.short("2.27.1.mcos14"), "2.27.1")

    def test_no_certificate_nothing_to_trust(self):
        with mock.patch.object(desktop, "signing_root", return_value=None):
            self.assertIsNone(desktop.trusted())
            self.assertEqual(desktop.trust(True), 0)


if __name__ == "__main__":
    unittest.main()
