"""Asking for the password: the system's window, and the store's own when that one never opens.
pkexec and sudo are stand-ins here."""
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
try:
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtWidgets import QApplication, QWidget
    import mcos_store_admin as admin
except ImportError:
    admin = None
import mcos_store_catalog as catalog  # noqa: E402

NOT_AUTHORIZED = "echo 'Error executing command as another user: Not authorized' >&2; exit 127"
DISMISSED = "echo 'Error executing command as another user: Request dismissed' >&2; exit 126"
SUDO = """while [ "$1" != -- ]; do [ "$1" = -p ] && prompt=$2; shift; done; shift
for i in 1 2 3; do
  printf %s "$prompt" >&2
  read -r p || { echo 'sudo: no password was provided' >&2; exit 1; }
  [ "$p" = right ] && exec "$@"
  echo 'Sorry, try again.' >&2
done
echo 'sudo: 3 incorrect password attempts' >&2; exit 1"""


@unittest.skipIf(admin is None or sys.platform == "win32", "needs PyQt6 on Linux")
class AsRoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def run_it(self, pkexec, passwords=(), sudo=SUDO, helper="echo '## Installing…'; echo done"):
        lines, codes, asked = [], [], []
        answers = iter(passwords)

        def ask(parent, wrong=False):
            asked.append(wrong)
            return next(answers)
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("pkexec", pkexec), ("sudo", sudo), ("helper", helper)):
                if text is not None:
                    with open(os.path.join(tmp, name), "w") as f:
                        f.write("#!/bin/sh\n" + text + "\n")
                    os.chmod(os.path.join(tmp, name), 0o755)
            have = lambda name: os.path.join(tmp, name) if os.path.exists(os.path.join(tmp, name)) else None
            window, loop = QWidget(), QEventLoop()
            with mock.patch.dict(os.environ, PATH=tmp + ":" + os.environ["PATH"]), \
                    mock.patch.object(admin, "ask_password", ask), mock.patch.object(admin.shutil, "which", have):
                job = admin.AsRoot(window, [os.path.join(tmp, "helper"), "install", "a b"])
                job.line.connect(lines.append)
                job.finished.connect(lambda code: (codes.append(code), loop.quit()))
                QTimer.singleShot(0, job.start)
                QTimer.singleShot(10000, loop.quit)
                loop.exec()
                self.app.processEvents()
        self.assertEqual(len(codes), 1, lines)
        return codes[0], lines, asked

    def test_the_systems_window(self):
        code, lines, asked = self.run_it('shift; exec "$@"')
        self.assertEqual((code, lines, asked), (0, ["## Installing…", "done"], []))

    def test_helper_failure_is_not_asked_again(self):
        code, lines, asked = self.run_it('shift; exec "$@"', helper="echo '## Installing…'; echo broken; exit 127")
        self.assertEqual((code, lines, asked), (127, ["## Installing…", "broken"], []))
        code, lines, asked = self.run_it('shift; exec "$@"', helper="echo 'not a package'; exit 2")
        self.assertEqual((code, lines, asked), (2, ["not a package"], []))

    def test_closed_by_the_person(self):
        self.assertEqual(self.run_it("sleep 1; " + DISMISSED), (admin.CANCELLED, [], []))

    def test_no_window(self):
        for pkexec in (NOT_AUTHORIZED, DISMISSED, "echo 'No authentication agent found.' >&2; exit 127", None):
            code, lines, asked = self.run_it(pkexec, ["right"])
            self.assertEqual((code, lines, asked), (0, ["## Installing…", "done"], [False]), pkexec)

    def test_wrong_then_right(self):
        code, lines, asked = self.run_it(NOT_AUTHORIZED, ["bad", "right"])
        self.assertEqual((code, lines, asked), (0, ["## Installing…", "done"], [False, True]))

    def test_wrong_three_times(self):
        code, lines, asked = self.run_it(NOT_AUTHORIZED, ["a", "b", "c"])
        self.assertEqual((code, asked), (1, [False, True, True]))
        self.assertIn("wrong 3 times", catalog.explain_failure("\n".join(lines)))

    def test_own_window_closed(self):
        self.assertEqual(self.run_it(NOT_AUTHORIZED, [None]), (admin.CANCELLED, [], [False]))

    def test_no_sudo(self):
        code, lines, asked = self.run_it(NOT_AUTHORIZED, sudo=None)
        self.assertEqual((code, asked), (1, []))
        self.assertIn("didn't open its password window", catalog.explain_failure("\n".join(lines)))

    def test_not_an_administrator(self):
        sudo = SUDO.replace('exec "$@"', "{ echo 'kid is not in the sudoers file.' >&2; exit 1; }")
        code, lines, asked = self.run_it(NOT_AUTHORIZED, ["right"], sudo=sudo)
        self.assertEqual(code, 1)
        self.assertIn("isn't an administrator", catalog.explain_failure("\n".join(lines)))


if __name__ == "__main__":
    unittest.main()
