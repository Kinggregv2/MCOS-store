# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs one of the store's helpers as root, and makes sure the person gets to type the password.

The system asks for it itself (pkexec: the desktop's own password window). On some computers that
window never comes: pkexec says "Not authorized" at once, or nothing on the desktop answers it.
The store then asks in a window of its own and hands the password to sudo."""
import re
import shutil
import time

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

CANCELLED = 126          # finished() without any line(): the person closed the password window
NO_WINDOW = "The system's password window didn't open."
WRONG = "The password was wrong 3 times."
PROMPT = "@@mcos-password@@"
STARTED = "@@mcos-started@@"
# a password window that a person closes is open for longer than this
TOO_FAST = 0.7


def was_cancelled(output, seconds):
    """pkexec didn't run the helper: did the person close the password window (or was there none)?"""
    return bool(re.search(r"request dismissed", output, re.IGNORECASE)) and seconds >= TOO_FAST


def ask_password(parent, wrong=False):
    """The store's own password window: the password, or None when it was closed."""
    box = QDialog(parent)
    box.setWindowTitle("Password needed")
    layout = QVBoxLayout(box)
    text = QLabel(("<b>That password was wrong. Try again.</b><br>" if wrong else "")
                  + "MCOS Store needs your password to change the apps on this computer.")
    text.setWordWrap(True)
    layout.addWidget(text)
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    field.setPlaceholderText("The password you log in with")
    field.setMinimumWidth(340)
    layout.addWidget(field)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(box.accept)
    buttons.rejected.connect(box.reject)
    layout.addWidget(buttons)
    box.setWindowModality(Qt.WindowModality.WindowModal)
    field.setFocus()
    ok = box.exec() == QDialog.DialogCode.Accepted
    password = field.text()
    field.clear()
    box.deleteLater()
    return password if ok else None


class AsRoot(QObject):
    """AsRoot(window, [helper, argument...]).start(): line(text) for each line the helper says,
    then finished(exit code) once."""
    line = pyqtSignal(str)
    finished = pyqtSignal(int)

    def __init__(self, parent, command):
        super().__init__(parent)
        self.window, self.command = parent, command
        self.over = False

    def start(self):
        if not shutil.which("pkexec"):
            self.with_sudo("pkexec isn't installed")
            return
        self.began = time.monotonic()
        # (its own agent would ask in the terminal the store was started from, where nobody looks)
        self.launch("pkexec", ["--disable-internal-agent"] + self.command, self.pkexec_read, self.pkexec_done)

    def launch(self, program, args, read, done):
        self.buffer, self.kept, self.running, ended = "", [], False, []
        self.proc = proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        if program == "sudo":  # (its questions and errors in English: they're read below)
            env.insert("LC_ALL", "C.UTF-8")
            env.remove("SUDO_PROMPT")
        proc.setProcessEnvironment(env)

        def take():
            self.buffer += bytes(proc.readAllStandardOutput()).decode(errors="replace")
            read()

        def end(code):
            if ended or self.over:
                return
            ended.append(True)
            take()
            if self.buffer:
                self.buffer += "\n"
                read()
            done(code)
        proc.readyReadStandardOutput.connect(lambda: None if self.over else take())
        proc.finished.connect(lambda code, status: end(code if status == QProcess.ExitStatus.NormalExit else 1))
        proc.errorOccurred.connect(lambda err: end(127) if err == QProcess.ProcessError.FailedToStart else None)
        proc.start(program, args)

    def lines(self):
        *whole, self.buffer = self.buffer.split("\n")
        return [text.rstrip("\r") for text in whole]

    def finish(self, code):
        self.over = True
        self.finished.emit(code)
        self.deleteLater()

    def pkexec_read(self):
        for text in self.lines():
            # what comes before the helper's first "## stage" can be pkexec's own: shown at the end
            if not self.running and text.startswith("## "):
                self.running = True
                self.flush()
            if self.running:
                self.line.emit(text)
            else:
                self.kept.append(text)

    def flush(self):
        for text in self.kept:
            self.line.emit(text)
        self.kept = []

    def pkexec_done(self, code):
        if self.running or code not in (126, 127):  # the helper ran
            self.flush()
            self.finish(code)
        elif was_cancelled("\n".join(self.kept), time.monotonic() - self.began):
            self.finish(CANCELLED)
        else:
            self.with_sudo("\n".join(self.kept))

    # the store's own password window

    def with_sudo(self, why):
        self.why = why.strip()
        if not shutil.which("sudo"):
            self.no_way("")
            return
        # asked before sudo starts: sudo counts a closed window as a wrong password, and 3 of those
        # lock the account for 10 minutes on many systems
        self.asked, self.password = 0, ask_password(self.window)
        if self.password is None:
            self.finish(CANCELLED)
            return
        self.launch("sudo", ["-k", "-S", "-p", PROMPT, "--", "/bin/sh", "-c", f'echo {STARTED}; exec "$@"', "sh"]
                    + self.command, self.sudo_read, self.sudo_done)
        # (a fingerprint reader may be asked first; it gives up after 30 seconds)
        QTimer.singleShot(45000, self.no_question)

    def no_question(self):
        if not self.over and not self.running and not self.asked:
            self.proc.closeWriteChannel()
            self.no_way("sudo didn't ask for the password")

    def sudo_read(self):
        if not self.running and PROMPT in self.buffer:
            self.buffer = self.buffer.replace(PROMPT, "", 1)
            self.asked += 1
            asking = self.proc
            password = self.password if self.asked == 1 else ask_password(self.window, wrong=True)
            self.password = None
            if self.over or asking.state() != QProcess.ProcessState.Running:
                return  # sudo gave up waiting
            if password is None:
                asking.closeWriteChannel()
                self.finish(CANCELLED)
                return
            asking.write(password.encode() + b"\n")
            return
        for text in self.lines():
            if self.running:
                self.line.emit(text)
            elif text.endswith(STARTED):
                self.running = True
                self.proc.closeWriteChannel()
            else:
                self.kept.append(text)

    def sudo_done(self, code):
        if self.running:
            self.finish(code)
        elif self.asked >= 3:
            self.line.emit(WRONG)
            self.finish(1)
        else:
            self.no_way("\n".join(self.kept))

    def no_way(self, output):
        for text in [NO_WINDOW] + self.why.splitlines() + output.splitlines():
            if text.strip():
                self.line.emit(text)
        self.finish(1)
