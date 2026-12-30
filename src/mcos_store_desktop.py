# SPDX-License-Identifier: GPL-3.0-or-later
"""The MCOS Store on Windows and Mac: which apps are here, putting one in, opening it, taking it out.

On Windows an app comes as its own installer (NAME-VERSION-windows-setup.exe, or
-windows-arm64-setup.exe for ARM computers), which the store runs without its questions. On a Mac it's a
.dmg (NAME-VERSION-mac-apple-silicon-untested.dmg, or -mac-intel-) whose app goes to Applications.
Nobody has tried the Mac versions on a real Mac, and the store says so there.

Command line, how the store's window starts its longer jobs:
  --helper install FILE | remove PACKAGE       --check   (the hourly look for updates)
  --helper trust add | remove                  (Windows: whether it knows the MCOS signature)
No Qt in here (except for the notification on Windows)."""

import glob
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"

# What each package is called once it's installed. (One that isn't here: any app whose name has the
# same letters, like "texture-pack-merger" and "Texture Pack Merger".)
NAMES = {
    "mcos-command-generator": "Command Generator", "mcos-seed-map": "Seed Map", "mcos-local-ai": "MCOS AI",
    "offline-wiki": "Offline Wikipedia", "mcos-server": "MC OS Server",
}
UNTESTED = "The Mac versions are not tested. Nobody has tried them on a real Mac, so parts may not work."


def blocked_folder():
    """Where an app says that it must not come back (the same place as in MCOS AI's paths.py)."""
    if WINDOWS:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "MC OS", "blocked")
    return os.path.expanduser("~/Library/Application Support/MC OS/blocked")


def name_of(package):
    return NAMES.get(package) or package


def _plain(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _same(package, name):
    return _plain(name) == _plain(name_of(package))


def short(version):
    """1.2.3 out of 1.2.3.mcos4: all a Mac app says about itself."""
    m = re.match(r"\d+(\.\d+){0,2}", version or "")
    return m[0] if m else version


# ---------------------------------------------------------------------------- Windows

UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"


def _windows_apps():
    """[{name, version, folder, uninstall}] from Windows' own list of installed programs."""
    import winreg
    out = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                listing = winreg.OpenKey(root, UNINSTALL, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with listing:
                for i in range(winreg.QueryInfoKey(listing)[0]):
                    try:
                        with winreg.OpenKey(listing, winreg.EnumKey(listing, i)) as k:
                            def get(name):
                                try:
                                    return str(winreg.QueryValueEx(k, name)[0])
                                except OSError:
                                    return ""
                            app = {"name": get("DisplayName"), "version": get("DisplayVersion"),
                                   "folder": get("InstallLocation").strip('"').rstrip("\\"), "uninstall": get("UninstallString"),
                                   "maker": get("URLInfoAbout")}
                    except OSError:
                        continue
                    if app["name"] and app["uninstall"] and app not in out:
                        out.append(app)
    return out


def _run_elevated(program, args, show=1):
    """For an installer that needs an administrator: Windows asks the person, then it runs."""
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40, lpVerb="runas", lpFile=program,
                lpParameters=subprocess.list2cmdline(args), nShow=show)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        print("the password wasn't entered")
        return 1
    kernel = ctypes.windll.kernel32
    process, code = ctypes.c_void_p(info.hProcess), wintypes.DWORD()
    kernel.WaitForSingleObject(process, 0xFFFFFFFF)
    kernel.GetExitCodeProcess(process, ctypes.byref(code))
    kernel.CloseHandle(process)
    return code.value


def _run(program, args):
    try:
        return subprocess.run([program] + args).returncode
    except OSError as err:
        if getattr(err, "winerror", None) != 740:  # 740: it needs an administrator
            raise
        return _run_elevated(program, args)


# The MCOS signature. Windows only believes signatures of companies on Microsoft's list, and of those this
# PC was told about. Adding MCOS (an administrator has to say yes) makes Windows show "Verified publisher:
# MCOS" for MCOS apps, next to everything it believed before. The certificate can only vouch for programs,
# not for websites. SmartScreen and Smart App Control don't listen to it, and stay as they are.

TRUST_TEXT = ("Windows doesn't know who makes the MCOS apps, so when one of them needs an administrator it warns about "
              "an unknown publisher. The store can add the MCOS signature to the ones Windows already trusts. Then it "
              "says \"Verified publisher: MCOS\".\n\n"
              "This adds the certificate \"MCOS Signing Root\" for everyone on this PC. It only counts for programs "
              "signed by MCOS. Nothing in Windows' own protection is turned off. Removing the store removes it again.")


def signing_root():
    """The certificate file that comes with the store (None: this store came without one)."""
    here = getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
    path = os.path.join(here, "mcos-signing-root.crt")
    return os.path.abspath(path) if os.path.isfile(path) else None


def _thumbprint(path):
    import hashlib
    import ssl
    with open(path, encoding="ascii") as f:
        return hashlib.sha1(ssl.PEM_cert_to_DER_cert(f.read().strip())).hexdigest().upper()


def trusted():
    """Whether Windows trusts the MCOS signature on this PC. None: that can't be set up here."""
    path = signing_root() if WINDOWS else None
    if not path:
        return None
    import winreg
    try:
        winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\SystemCertificates\ROOT\Certificates" + "\\"
                       + _thumbprint(path), 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY).Close()
        return True
    except OSError:
        return False


def trust(on):
    """Adds the MCOS signature to the ones Windows trusts, or takes it out. Windows asks for an administrator."""
    now = trusted()
    if now is None or now == on:
        return 0
    path = signing_root()
    tool = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "certutil.exe")
    code = _run_elevated(tool, ["-f", "-addstore", "Root", path] if on else ["-delstore", "Root", _thumbprint(path)],
                         show=0)
    return code if code else (0 if trusted() == on else 1)


def tampered(path):
    """Whether a signed file was changed after it was signed. (Unsigned: that can't be known.)"""
    shell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")
    # (started from PowerShell 7, this older one would pick up the newer one's modules and fail)
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    r = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                        "(Get-AuthenticodeSignature -LiteralPath $env:MCOS_FILE).Status"],
                       capture_output=True, text=True, env=dict(env, MCOS_FILE=path))
    return r.stdout.strip() == "HashMismatch"


# (/S: the same for MC OS Media Writer's installer, which is made with NSIS, not Inno Setup)
QUIET = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/S"]


def _install_windows(path, package):
    if tampered(path):
        print("The file was changed after MCOS signed it: its signature doesn't match.")
        return 1
    log = os.path.join(tempfile.gettempdir(), "mcos-store-setup.log")
    if package == "mcos-store":
        # it closes this program to replace it, and opens the new one
        subprocess.Popen([path] + QUIET + ["/RELAUNCH=1"], creationflags=subprocess.DETACHED_PROCESS
                         | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
        return 0
    code = _run(path, QUIET + [f"/LOG={log}"])
    if code:
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                print("".join(f.readlines()[-25:]))
        except OSError:
            pass
    return code


def _remove_windows(package):
    app = _find(package)
    if not app:
        return 0
    m = re.match(r'"([^"]+)"|(\S.*?\.exe)', app["uninstall"], re.IGNORECASE)
    if not m:
        print("Windows doesn't say how to remove it")
        return 1
    code = _run(m[1] or m[2], QUIET)
    until = time.time() + 120  # (the uninstaller goes on in a copy of itself)
    while not code and time.time() < until and _find(package):
        time.sleep(0.5)
    return code or (1 if _find(package) else 0)


# ---------------------------------------------------------------------------- Mac

def _mac_folders():
    return ["/Applications", os.path.expanduser("~/Applications")]


def _mac_apps():
    out = []
    for folder in _mac_folders():
        for bundle in glob.glob(os.path.join(folder, "*.app")):
            try:
                with open(os.path.join(bundle, "Contents", "Info.plist"), "rb") as f:
                    info = plistlib.load(f)
            except (OSError, ValueError, plistlib.InvalidFileException):
                continue
            out.append({"name": os.path.basename(bundle)[:-4], "version": str(info.get("CFBundleShortVersionString", "")),
                        "folder": bundle, "maker": str(info.get("CFBundleIdentifier", ""))})
    return out


def _versions_file():
    import mcos_store_catalog as catalog
    return os.path.join(catalog.DATA, "versions.json")


def _whole_versions():
    """{app name: the version the store put in}, since a Mac app only knows the short one."""
    try:
        with open(_versions_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _install_mac(path, package, version):
    mount = tempfile.mkdtemp(prefix="mcos-store-")
    r = subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount, path],
                       capture_output=True, text=True, input="Y\n")
    if r.returncode:
        print(r.stderr)
        return r.returncode
    try:
        bundles = glob.glob(os.path.join(mount, "*.app"))
        if len(bundles) != 1:
            print("the file isn't a readable package")
            return 1
        name = os.path.basename(bundles[0])
        have = _find(package)
        folder = os.path.dirname(have["folder"]) if have else next(
            (f for f in _mac_folders() if os.access(f, os.W_OK)), _mac_folders()[1])
        os.makedirs(folder, exist_ok=True)
        target, new = os.path.join(folder, name), os.path.join(folder, f".{name}.new")
        shutil.rmtree(new, ignore_errors=True)
        r = subprocess.run(["ditto", bundles[0], new], capture_output=True, text=True)
        if r.returncode:
            print(r.stderr)
            shutil.rmtree(new, ignore_errors=True)
            return r.returncode
        old = os.path.join(folder, f".{name}.old")
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(target):
            os.rename(target, old)
        os.rename(new, target)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        subprocess.run(["hdiutil", "detach", "-force", mount], capture_output=True)
    versions = dict(_whole_versions(), **{name[:-4]: version})
    os.makedirs(os.path.dirname(_versions_file()), exist_ok=True)
    with open(_versions_file(), "w", encoding="utf-8") as f:
        json.dump(versions, f)
    return 0


def _remove_mac(package):
    app = _find(package)
    if app:
        shutil.rmtree(app["folder"])
    return 0


# ---------------------------------------------------------------------------- both

def _ours(app):
    """Not another maker's program with the same name."""
    maker = app["maker"].lower()
    return "mcoperatingsystem" in maker or "kinggregv2" in maker or not maker or "server-link" in maker


def _find(package):
    if not package:
        return None
    apps = _windows_apps() if WINDOWS else _mac_apps()
    return next((a for a in apps if _same(package, a["name"]) and _ours(a)), None)


def installed_version(package):
    app = _find(package)
    if not app:
        return None
    if MAC:
        whole = _whole_versions().get(app["name"], "")
        if whole and short(whole) == app["version"]:
            return whole
    return app["version"] or "0"


def is_update(offered, have):
    """Whether a version that only says 1.2.3 is older than 1.2.3.mcos4 can't be known: it isn't offered."""
    return not (MAC and have == short(offered))


def launchers(package):
    """What to open for the package: its Start menu entry or its program, or the Mac app."""
    app = _find(package)
    if not app:
        return []
    if MAC:
        return [app["folder"]]
    menus = [os.path.join(os.environ.get(v, ""), r"Microsoft\Windows\Start Menu\Programs")
             for v in ("APPDATA", "ProgramData")]
    found = [p for m in menus for p in glob.glob(os.path.join(glob.escape(m), "**", glob.escape(app["name"]) + ".lnk"),
                                               recursive=True)]
    program = os.path.join(app["folder"], app["name"] + ".exe")
    return found + ([program] if os.path.isfile(program) else [])


def open_app(what):
    if WINDOWS:
        os.startfile(what)
    else:
        subprocess.Popen(["open", what])


def running(package):
    """Whether the app is open: an update by itself waits then, since it would close it."""
    app = _find(package)
    if not app:
        return False
    if MAC:
        r = subprocess.run(["ps", "-axo", "pid=,comm="], capture_output=True, text=True)
        lines = [line.split(None, 1) for line in r.stdout.splitlines()]
        return any(len(p) == 2 and p[1].startswith(app["folder"] + "/") and int(p[0]) != os.getpid() for p in lines)
    import ctypes
    from ctypes import wintypes
    ids, needed = (wintypes.DWORD * 8192)(), wintypes.DWORD()
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(needed))
    folder = os.path.normcase(app["folder"]) + "\\"
    for pid in ids[:needed.value // 4]:
        if pid in (0, os.getpid(), os.getppid()):  # (the program that starts Python counts as this one)
            continue
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            continue
        text, size = ctypes.create_unicode_buffer(2000), wintypes.DWORD(2000)
        ok = kernel.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, text, ctypes.byref(size))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        if ok and os.path.normcase(text.value).startswith(folder):
            return True
    return False


def package_of(path):
    """(package, version) out of a downloaded file's name."""
    import mcos_store_catalog as catalog
    m = catalog.PATTERNS[catalog.SYSTEM].match(os.path.basename(path))
    return (m["name"], m["version"]) if m else (None, None)


def install(path):
    package, version = package_of(path)
    if not package:
        print("the file isn't a readable package")
        return 1
    return _install_windows(path, package) if WINDOWS else _install_mac(path, package, version)


def remove(package):
    return _remove_windows(package) if WINDOWS else _remove_mac(package)


def helper(args):
    """--helper install FILE | remove PACKAGE | trust add | trust remove"""
    if len(args) == 2 and args[0] == "trust" and args[1] in ("add", "remove"):
        return trust(args[1] == "add")
    if len(args) == 2 and args[0] == "install":
        print("## Installing…", flush=True)
        return install(args[1])
    if len(args) == 2 and args[0] == "remove":
        print("## Removing…", flush=True)
        return remove(args[1])
    print("install FILE | remove PACKAGE | trust add | trust remove")
    return 2


def helper_command():
    """This same program, for its longer jobs."""
    return [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(sys.argv[0])]


# ---------------------------------------------------------------------------- the hourly look for updates

AGENT = "io.github.mcoperatingsystem.mcos-store.check"


def every_hour():
    """The Mac's own clock starts "--check" every hour. (On Windows the installer sets that up.)"""
    if not MAC or not getattr(sys, "frozen", False) or sys.executable.startswith("/Volumes/"):
        return
    path = os.path.expanduser(f"~/Library/LaunchAgents/{AGENT}.plist")
    want = {"Label": AGENT, "ProgramArguments": [sys.executable, "--check"], "StartInterval": 3600,
            "ProcessType": "Background"}
    try:
        with open(path, "rb") as f:
            if plistlib.load(f) == want:
                return
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        plistlib.dump(want, f)
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", path], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", path], capture_output=True)


def tell(title, text):
    if MAC:
        script = "on run a\ndisplay notification (item 2 of a) with title (item 1 of a)\nend run"
        subprocess.run(["osascript", "-e", script, title, text], capture_output=True)
        return
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QStyle, QSystemTrayIcon
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MCOS Store")
    tray = QSystemTrayIcon(app.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown))
    tray.setToolTip("MCOS Store")

    def show():
        subprocess.Popen(helper_command() + ["--updates"])
        app.quit()
    tray.messageClicked.connect(show)
    tray.activated.connect(show)
    tray.show()
    tray.showMessage(title, text)
    QTimer.singleShot(60 * 1000, app.quit)
    app.exec()


def check():
    """New versions of the apps that are here: put in by itself (unless that's off, the app is open or
    it needs an administrator), otherwise announced once."""
    import mcos_store_catalog as catalog
    try:
        apps, store_app = catalog.catalog(with_store=True)
    except Exception:  # offline, GitHub trouble: next hour
        return 0
    catalog.save_list(apps, store_app)
    ready = [a for a in apps if catalog.state(a) == "update"]
    done = []
    if catalog.auto_update():
        for app in list(ready):
            here = _find(app["package"]) or {}
            if running(app["package"]) or (WINDOWS and not _writable(here.get("folder", ""))):
                continue
            try:
                if install(catalog.download(app)) == 0 and catalog.state(app) == "installed":
                    done.append(app["name"])
                    ready.remove(app)
            except Exception as err:
                print(app["name"], err)
        # last, since it ends this program
        if store_app and catalog.state(store_app) == "update" and not running(store_app["package"]):
            try:
                path = catalog.download(store_app)
                if done:
                    tell("Apps updated", ", ".join(done))
                return install_store(path)
            except Exception as err:
                print("the store", err)
    if done:
        tell("1 app updated" if len(done) == 1 else f"{len(done)} apps updated", ", ".join(done))
    keys = [f"{catalog.key(a)}@{a['version']}" for a in ready]
    seen = catalog._load_json("notified.json") or []
    try:
        catalog._save_json("notified.json", keys)
    except OSError:
        pass
    if any(k not in seen for k in keys):
        tell("1 update ready" if len(ready) == 1 else f"{len(ready)} updates ready",
             ", ".join(a["name"] for a in ready) + ". Open the MCOS Store to get them.")
    return 0


def install_store(path):
    """A newer store in the background: put in, without opening its window."""
    if MAC:
        return install(path)
    if tampered(path):
        return 1
    subprocess.Popen([path] + QUIET, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                     close_fds=True)
    return 0


def _writable(folder):
    """Whether this person can change the app's folder without an administrator."""
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False
