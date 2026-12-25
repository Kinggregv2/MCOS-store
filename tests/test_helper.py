# SPDX-License-Identifier: GPL-3.0-or-later
"""mcos-store-helper on Debian, with stand-ins for apt-get and dpkg."""

import os
import shutil
import subprocess
import tempfile
import unittest

HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "mcos-store-helper")

# like a computer whose package lists are old: installing gives 404s until they're refreshed
APT_GET = """#!/usr/bin/bash
echo "$*" >> "$STATE/calls"
case $1 in
    update) [[ -e $STATE/broken-repo ]] && { echo "E: The repository is not signed."; exit 100; }
            touch "$STATE/fresh" ;;
    install) [[ -e $STATE/fresh ]] || { echo "E: Failed to fetch qemu.deb  404  Not Found"; exit 100; } ;;
esac
"""


class DebianInstall(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for d in ("bin", "libexec", "share/mcos-store"):
            os.makedirs(os.path.join(self.dir, d))
        self.helper = shutil.copy(HELPER, os.path.join(self.dir, "libexec"))
        self.write("share/mcos-store/system", "deb\n")
        self.write("bin/apt-get", APT_GET)
        self.write("bin/dpkg-deb", "#!/usr/bin/bash\necho app\n")
        self.write("bin/dpkg-query", "#!/usr/bin/bash\nexit 1\n")
        self.write("app_1.0-1_all.deb", "")

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, 0o755)
        return path

    def run_helper(self, *args):
        env = dict(os.environ, STATE=self.dir, PATH=os.path.join(self.dir, "bin") + ":" + os.environ["PATH"])
        done = subprocess.run(["bash", self.helper, *args], env=env, capture_output=True, text=True)
        with open(os.path.join(self.dir, "calls"), encoding="utf-8") as f:
            return done, f.read().splitlines()

    def test_old_package_lists(self):
        for args in (["install", os.path.join(self.dir, "app_1.0-1_all.deb")], ["deps", "qemu-utils"]):
            with self.subTest(args[0]):
                for f in ("fresh", "calls"):
                    if os.path.exists(os.path.join(self.dir, f)):
                        os.remove(os.path.join(self.dir, f))
                done, calls = self.run_helper(*args)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual([c.split()[0] for c in calls], ["update", "install"])

    def test_broken_extra_repository(self):
        self.write("fresh", "")
        self.write("broken-repo", "")
        done, calls = self.run_helper("install", os.path.join(self.dir, "app_1.0-1_all.deb"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(calls[-1].startswith("install "))


if __name__ == "__main__":
    unittest.main()
