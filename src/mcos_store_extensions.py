# SPDX-License-Identifier: GPL-3.0-or-later
"""Extensions for other programs in the MCOS Store: MC-Browser (.xpi) and Blender (.zip).

They need no password: they go into the person's own MC-Browser and Blender.

  MC-Browser  The .xpi is put in DATA/browser-extensions/<extension id>.xpi. The browser watches that
              folder (extensions/mcstore in the MC-Browser repository) and adds it within seconds,
              only when it has an MCOS signature (extension-kit/ makes those). What the browser did
              is in status.json there. Without the file, the browser takes the extension out.
  Blender     Blender's own command puts it in and turns it on.

In the store, such an app's "package" is "ext:browser:<id>" or "ext:blender:<id>", so everything that
asks for an installed version by package works for them too.

No Qt in here."""

import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

import mcos_store_catalog as catalog

KINDS = {"browser": "MC-Browser", "blender": "Blender"}
SECTIONS = {"browser": "Browser extensions", "blender": "Blender extensions"}
CATEGORY = {"browser": "General", "blender": "Artist"}
BROWSER_PACKAGE = "mcbrowser"
BROWSER_SINCE = "162.0-3"  # the first MC-Browser that takes MCOS signatures and watches the folder
BROWSER_PAGE = "https://github.com/Kinggregv2/MC-Browser/releases/latest"
SIGNED = b"MCOSSIG1"  # (how a file with an MCOS signature ends)
BIGGEST = 200_000_000

IDS = {"browser": re.compile(r"[A-Za-z0-9._{}@-]{1,80}"), "blender": re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")}


def _platform():
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    return system + ("_arm64" if catalog.ARCH == "aarch64" else "_x64")


def match(name):
    """("browser" or "blender", what its file name says) for a release's file, or (None, None)."""
    for kind, pattern in catalog.EXTENSION_FILES.items():
        m = pattern.match(name or "")
        if m:
            return kind, m
    return None, None


# ---------------------------------------------------------------------------- the list

def _toml(text):
    import tomllib
    return tomllib.loads(text)


def read_file(kind, data):
    """{id, version, name, description, min} out of an extension's file (its bytes), or None when
    it isn't one."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if kind == "blender":
                m = _toml(z.read("blender_manifest.toml").decode())
                out = {"id": m.get("id"), "version": m.get("version"), "name": m.get("name"),
                       "description": m.get("tagline"), "min": m.get("blender_version_min")}
            else:
                m = json.loads(z.read("manifest.json").decode("utf-8-sig"))
                gecko = (m.get("browser_specific_settings") or m.get("applications") or {}).get("gecko") or {}
                out = {"id": gecko.get("id"), "version": m.get("version"), "name": m.get("name"),
                       "description": m.get("description"), "min": gecko.get("strict_min_version")}
    except (KeyError, ValueError, OSError, zipfile.BadZipFile, AttributeError, NotImplementedError, RuntimeError):
        return None
    if not isinstance(out["id"], str) or not IDS[kind].fullmatch(out["id"]) or not isinstance(out["version"], str):
        return None
    for k in ("name", "description", "min"):
        # ("__MSG_name__": a translated name, which is somewhere else in the file)
        if not isinstance(out[k], str) or out[k].startswith("__MSG_"):
            out[k] = ""
    return out


def gather(item):
    """The extensions list's entry for one repository (made by tools/build-index.py), or None. Reads the
    files themselves, so an extension needs no registering anywhere."""
    found = {}
    for a in ((item or {}).get("release") or {}).get("assets") or []:
        kind, m = match(a.get("name"))
        if not kind or m["stem"] in found or (a.get("size") or 0) > BIGGEST:
            continue
        data = catalog.fetch(a["browser_download_url"], accept="*/*")
        info = read_file(kind, data) if data else None
        if not info:
            continue
        if kind == "browser" and not data.endswith(SIGNED):
            print(f"{item['name']}: {a['name']} has no MCOS signature, so it isn't listed", file=sys.stderr)
            continue
        if info["version"] != m["version"]:
            print(f"{item['name']}: {a['name']} is version {info['version']} inside, so it isn't listed", file=sys.stderr)
            continue
        found[m["stem"]] = dict(info, kind=kind, stem=m["stem"])
    if not found:
        return None
    return {k: item.get(k) for k in ("name", "full_name", "description", "html_url", "cover_url", "release", "topics")
            } | {"extensions": list(found.values())}


def pick(release, kind, stem):
    """(the release's file of this extension for this computer, its version), or None."""
    best = None
    for a in (release or {}).get("assets") or []:
        k, m = match(a.get("name"))
        if k == kind and m["stem"] == stem and a.get("browser_download_url") and m["platform"] in (None, _platform()):
            if best is None or m["platform"]:
                best = (a, m["version"])
    return best


def assemble(item):
    """The store entries of one item of the extensions list."""
    apps = []
    if catalog.blocked(item.get("name")):
        return apps
    release = item.get("release") or {}
    alone = len(item["extensions"]) == 1 and not catalog.package_names(release.get("assets"))
    for e in item["extensions"]:
        kind = e.get("kind")
        if kind not in KINDS or not IDS[kind].fullmatch(e.get("id") or ""):
            continue
        app = {"name": e.get("name") or item["name"], "repo": item["full_name"],
               "description": (alone and item.get("description")) or e.get("description") or "",
               "url": item.get("html_url", ""), "cover_url": item.get("cover_url") if alone else None,
               "tag": release.get("tag_name"), "asset": None, "version": None, "author": None, "link": None,
               "package": f"ext:{kind}:{e['id']}", "key": f"{item['full_name']}#ext:{kind}:{e['id']}",
               "extension": kind, "stem": e.get("stem"), "min": e.get("min") or "",
               "categories": [CATEGORY[kind], SECTIONS[kind]]}
        point_at(app, release)
        apps.append(app)
    return apps


def point_at(app, release):
    picked = pick(release, app["extension"], app["stem"])
    if picked:
        a, app["version"] = picked
        app["tag"] = release.get("tag_name")
        app["asset"] = {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size", 0),
                        "digest": a.get("digest")}


# ---------------------------------------------------------------------------- the programs

def _number(version):
    return [int(n) for n in re.findall(r"\d+", version or "")[:3]]


_blender = {}  # the command found: what it answered


def blender():
    """{"command": [...], "version": "5.3.1", "folder": its settings} of the Blender here, or None."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        programs = sorted(glob.glob(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                                 "Blender Foundation", "Blender *", "blender.exe")),
                          key=lambda p: _number(os.path.basename(os.path.dirname(p))), reverse=True)
        settings = os.path.join(os.environ.get("APPDATA") or home, "Blender Foundation", "Blender")
    elif sys.platform == "darwin":
        programs = [os.path.join(d, "Blender.app/Contents/MacOS/Blender") for d in ("/Applications", home + "/Applications")]
        settings = home + "/Library/Application Support/Blender"
    else:
        programs = [shutil.which("blender"), "/opt/blender/blender"]
        settings = os.path.join(os.environ.get("XDG_CONFIG_HOME") or home + "/.config", "blender")
    tries = [([p], settings) for p in programs if p and os.path.exists(p)]
    if sys.platform.startswith("linux") and shutil.which("flatpak") and (
            os.path.isdir("/var/lib/flatpak/app/org.blender.Blender")
            or os.path.isdir(home + "/.local/share/flatpak/app/org.blender.Blender")):
        # (the store's folder isn't one Flatpak apps see by themselves)
        tries.append((["flatpak", "run", "--filesystem=" + catalog.CACHE, "org.blender.Blender"],
                      home + "/.var/app/org.blender.Blender/config/blender"))
    for command, settings in tries:
        try:
            made = os.stat(shutil.which(command[0]) or command[0]).st_mtime if len(command) == 1 else 0
        except OSError:
            continue
        known = _blender.get((command[0], made))
        if known is None:
            try:
                r = subprocess.run(command + ["--version"], capture_output=True, text=True, timeout=60,
                                   stdin=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                continue
            m = re.search(r"^Blender (\d+\.\d+(?:\.\d+)?)", r.stdout, re.MULTILINE)
            if not m:
                continue
            known = _blender[(command[0], made)] = {
                "command": command, "version": m[1],
                "folder": os.path.join(settings, ".".join(m[1].split(".")[:2]))}
        return known
    return None


def blender_running():
    """Whether a Blender window is open (not one working in the background)."""
    try:
        if sys.platform == "win32":
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq blender.exe", "/NH"], capture_output=True, text=True,
                               timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            return "blender.exe" in r.stdout.lower()
        if sys.platform == "darwin":
            return subprocess.run(["pgrep", "-x", "Blender"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    for path in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            if os.stat(path).st_uid != os.getuid():
                continue
            with open(path, "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if os.path.basename(args[0]) == b"blender" and not {b"--command", b"-b", b"--background"} & set(args):
            return True
    return False


def missing(app):
    """What this extension still needs on this computer: (button text, explanation, link or None), or None."""
    if app["extension"] == "blender":
        have = blender()
        if not have:
            return "Get Blender first", "Blender isn't installed yet. It's in this store too.", None
        if _number(app.get("min")) > _number(have["version"]):
            return ("Needs a newer Blender", f"Needs Blender {app['min']} or newer (you have {have['version']}).", None)
        return None
    have = catalog.installed_version(BROWSER_PACKAGE)
    if not have:
        return "Get MC-Browser first", "MC-Browser isn't installed yet.", BROWSER_PAGE
    if catalog.compare_evr(have, BROWSER_SINCE) < 0:
        return "Update MC-Browser first", f"Needs MC-Browser {BROWSER_SINCE} or newer (you have {have}).", BROWSER_PAGE
    return None


# ---------------------------------------------------------------------------- in and out

def browser_folder():
    return os.path.join(catalog.DATA, "browser-extensions")


def _split(package):
    _, kind, name = package.split(":", 2)
    if kind not in KINDS or not IDS[kind].fullmatch(name):
        raise catalog.StoreError("That isn't an extension the store knows.")
    return kind, name


def _blender_folder(name):
    have = blender()
    return os.path.join(have["folder"], "extensions", "user_default", name) if have else None


def installed_version(package):
    """The version that's in, or None."""
    kind, name = _split(package)
    try:
        if kind == "browser":
            with open(os.path.join(browser_folder(), name + ".xpi"), "rb") as f:
                info = read_file("browser", f.read())
            return info["version"] if info else None
        folder = _blender_folder(name)
        if not folder:
            return None
        with open(os.path.join(folder, "blender_manifest.toml"), encoding="utf-8") as f:
            return str(_toml(f.read()).get("version") or "") or None
    except (OSError, ValueError):
        return None


def _run_blender(*args):
    have = blender()
    if not have:
        raise catalog.StoreError("Blender isn't installed.")
    try:
        r = subprocess.run(have["command"] + ["--command", "extension", *args], capture_output=True, text=True,
                           timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as err:
        raise catalog.StoreError(f"Blender didn't answer: {err}") from err
    return r.returncode, (r.stdout + r.stderr).strip()


def _pending(change=None):
    names = set(catalog._load_json("blender-pending.json") or [])
    if change is not None and change != names:
        catalog._save_json("blender-pending.json", sorted(change))
        names = change
    return names


def install(app, path):
    """Puts a downloaded extension in, or its new version. Returns what to tell the person, if anything."""
    kind, name = _split(app["package"])
    with open(path, "rb") as f:
        data = f.read()
    info = read_file(kind, data)
    if kind == "browser" and not data.endswith(SIGNED):
        raise catalog.StoreError("It has no MCOS signature, so MC-Browser wouldn't take it.")
    if not info or info["id"] != name:
        raise catalog.StoreError("The download isn't the extension it should be, so nothing was changed.")
    if kind == "browser":
        folder = browser_folder()
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(folder, name + ".xpi")
        shutil.copyfile(path, target + ".part")
        os.replace(target + ".part", target)  # (the browser only ever sees a whole file)
        return None
    new = installed_version(app["package"]) is None
    was_open = blender_running()
    # (-e turns it on: only the first time, so an update doesn't turn on what the person turned off)
    code, output = _run_blender("install-file", "-r", "user_default", *(["-e"] if new else []), path)
    if installed_version(app["package"]) != info["version"]:
        raise catalog.StoreError("Blender didn't take it.\n\n" + (output or f"It answered {code}."))
    if was_open:
        if new:
            # an open Blender may save its settings when it closes, without the new extension
            # in them: it's turned on again after that (finish_pending)
            _pending(_pending() | {name})
        return "Close Blender and open it again to see it."
    return None


def remove(package):
    kind, name = _split(package)
    if kind == "browser":
        try:
            os.remove(os.path.join(browser_folder(), name + ".xpi"))
        except FileNotFoundError:
            pass
        except OSError as err:
            raise catalog.StoreError(f"It couldn't be removed: {err}") from err
        return
    _pending(_pending() - {name})
    code, output = _run_blender("remove", name)
    if installed_version(package) is not None:
        raise catalog.StoreError("Blender didn't remove it.\n\n" + (output or f"It answered {code}."))


def finish_pending():
    """Turns on what was installed while Blender was open, once it's closed."""
    names = _pending()
    have = blender() if names else None
    if not have or blender_running():
        return
    code = ("import bpy, addon_utils\n"
            f"for name in {sorted(n for n in names if IDS['blender'].fullmatch(n))!r}:\n"
            "    addon_utils.enable('bl_ext.user_default.' + name, default_set=True)\n"
            "bpy.ops.wm.save_userpref()\n")
    try:
        subprocess.run(have["command"] + ["-b", "--python-expr", code], capture_output=True, timeout=600,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return  # (again next time)
    _pending(set())


REFUSED = {
    "signature": "MC-Browser refused it: its MCOS signature isn't right.",
    "no-mcos-signatures": "This MC-Browser doesn't take MCOS signatures yet. Update MC-Browser.",
    "incompatible": "MC-Browser refused it: it isn't made for this version of the browser.",
}


def note(package):
    """How an installed extension is doing, in a few words."""
    kind, name = _split(package)
    if kind == "blender":
        return "Close Blender and open it again to see it" if name in _pending() else "In Blender"
    path = os.path.join(browser_folder(), name + ".xpi")
    try:
        with open(os.path.join(browser_folder(), "status.json"), encoding="utf-8") as f:
            answer = json.load(f).get(name) or {}
        if answer.get("file") == os.path.getsize(path):
            if answer.get("state") == "installed" and answer.get("version") == installed_version(package):
                return "In MC-Browser"
            if answer.get("state") == "refused":
                return REFUSED.get(answer.get("reason"), "MC-Browser refused it.")
    except (OSError, ValueError, AttributeError):
        pass
    return "MC-Browser adds it as soon as it's open"
