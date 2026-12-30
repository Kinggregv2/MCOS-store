# SPDX-License-Identifier: GPL-3.0-or-later
"""MCOS Store catalog: the apps of the MCOperatingSystem GitHub organization.

Every repository of the organization is one store entry:
  name         the repository's name
  description  the repository's description
  cover        the file named "cover image" in the repository's code (top folder;
               "cover image.png", ".jpg", ".jpeg", ".webp", also cover-image / cover_image)
  download     the newest release's package for this system: .rpm (MC OS, Fedora),
               .deb (Debian, Ubuntu) or .pkg.tar.zst (Arch), for this computer's
               processor or for all (noarch / all / any)

Apps the organization can't host itself (All Rights Reserved: only their makers may
hand out the files) get a repository with just a cover image, a description and a file
named "mcos-store.json" (see MANIFEST below): the store links to the maker's own download
page, or installs straight from the maker's links when the file gives them.

Repositories that are Minecraft mods (topic "minecraft-mod", or a newest release with
.jar files and no package) belong to the MCOS launcher and are left out here. The topic
"mcos-hidden" leaves a repository out of both.

No Qt in here, so it can be tested on its own.
"""

import hashlib
import errno
import json
import platform
import sys
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import quote

ORG = "MCOperatingSystem"
# MC OS's own apps that live outside the organization (the maintainer asked for these two, Dec 30). Also in
# UPDATE_URL (mcos-store) and mcos-store-update-helper, which update apps without a password.
OUTSIDE_REPOS = ("Kinggregv2/MC-Browser", "Kinggregv2/MCOS-media-writer")
API = "https://api.github.com"
USER_AGENT = "MCOS-Store"
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "mcos-store")
# Windows ("windows") and Mac ("mac") have no packages: see mcos_store_desktop
DESKTOP = {"win32": "windows", "darwin": "mac"}.get(sys.platform)
ARCH = platform.machine()
if DESKTOP:
    import mcos_store_desktop as desktop
    ARCH = {"amd64": "x86_64", "arm64": "aarch64"}.get(ARCH.lower(), ARCH.lower())

COVER_RE = re.compile(r"^cover[ _-]?image(?:\.(png|jpe?g|webp|gif|bmp))?$", re.IGNORECASE)
COVER_ORDER = ["png", "jpg", "jpeg", "webp", "gif", "bmp", None]
# name, "version-release" and processor out of each kind of package's file name
PATTERNS = {
    "rpm": re.compile(r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<release>[^-]+)\.(?P<arch>[^.]+)\.rpm$"),
    "deb": re.compile(r"^(?P<name>[^_]+)_(?P<version>[^_]+?)(?:-(?P<release>[^-_]+))?_(?P<arch>[^_.]+)\.deb$"),
    "pacman": re.compile(r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<release>[^-]+)-(?P<arch>[^-.]+)"
                         r"\.pkg\.tar\.(?:zst|xz|gz)$"),
}
DESKTOP_PATTERNS = {
    # texture-pack-merger-0.0.8-windows-setup.exe (Intel/AMD) and -windows-arm64-setup.exe
    "windows": re.compile(r"^(?P<name>.+?)-(?P<version>\d[^-]*)(?P<release>(?!))?-windows(?:-(?P<arch>arm64|x64))?-setup\.exe$"),
    # texture-pack-merger-0.0.8-mac-apple-silicon-untested.dmg and -mac-intel-untested.dmg
    "mac": re.compile(r"^(?P<name>.+?)-(?P<version>\d[^-]*)(?P<release>(?!))?-mac-(?P<arch>apple-silicon|intel)(?:-untested)?\.dmg$"),
}
if DESKTOP:  # (one kind only: the names of the others' packages mustn't count as other apps)
    PATTERNS = {DESKTOP: DESKTOP_PATTERNS[DESKTOP]}
PACKAGE_ENDINGS = (".rpm", ".deb", ".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz")
FOR_ALL = ("noarch", "all", "any")
ARCH_ALIASES = {"x86_64": {"x86_64", "amd64", "x64", "intel"},
                "aarch64": {"aarch64", "arm64", "apple-silicon"}}


def _system():
    """Which kind of package this computer installs: "rpm", "deb" or "pacman"."""
    ids = []
    try:
        with open("/etc/os-release") as f:
            info = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        ids = (info.get("ID", "") + " " + info.get("ID_LIKE", "")).replace('"', "").split()
    except OSError:
        pass
    for os_id, system in (("arch", "pacman"), ("debian", "deb"), ("ubuntu", "deb"),
                          ("fedora", "rpm"), ("rhel", "rpm"), ("suse", "rpm")):
        if os_id in ids:
            return system
    for tool, system in (("pacman", "pacman"), ("dpkg", "deb"), ("rpm", "rpm")):
        if shutil.which(tool):
            return system
    return "rpm"


def _built_for():
    """The kind of package this build of the store was packaged as (written by each package's build)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "system")) as f:
            kind = f.read().strip()
        return kind if kind in PATTERNS else None
    except OSError:
        return None


# The store's own package decides: the Arch build installs Arch packages, the .rpm build
# .rpm and the .deb build .deb. Run from the source, it goes by the system it runs on.
SYSTEM = os.environ.get("MCOS_STORE_SYSTEM") or DESKTOP or _built_for() or _system()

MOD_TOPIC = "minecraft-mod"
STORE_HIDDEN_TOPIC = "mcos-store-hidden"  # left out of the store only (the launcher still has it)
NOT_IN_STORE = {"settlements-2.0"}
KNOWN_MODS = {"multi-keybinds", "flashclips", "screenshot-size", "kinggregcrown", "settlements-2.0"}  # always mods  # not ready for the store yet (the maintainer's call, Dec 14)
HIDDEN_TOPIC = "mcos-hidden"
# An app can block itself from this computer by writing /var/lib/mcos-blocked/<repo name>
# (Local AI does when asked for AI art). Blocked apps never show up or install again.
BLOCK_DIR = os.environ.get("MCOS_BLOCK_DIR") or (desktop.blocked_folder() if DESKTOP else "/var/lib/mcos-blocked")


def blocked(name):
    return bool(name) and os.path.exists(os.path.join(BLOCK_DIR, os.path.basename(name).lower()))


# What a failed install/remove usually means, in plain words (first match wins). The raw
# package-manager output still goes under "Show Details" for anyone who wants it.
_FAILURES = [
    (r"not in the sudoers|not allowed to (run|execute)|may not run sudo",
     "This account isn't an administrator of this computer. Log in with the account that is, "
     "and install it there."),
    (r"password was wrong 3 times",
     "The password was wrong 3 times, so nothing was changed. Wait 10 minutes and try again."),
    (r"password window didn't open",
     "Your computer didn't open its password window, so nothing was changed. Restart the computer "
     "and try again."),
    (r"no space left on device|not enough free (disk )?space|insufficient space|need .* more space",
     "The disk is full. Free up some space (empty the Trash, remove apps or old Minecraft "
     "worlds you don't need) and try again."),
    (r"could not (lock|get lock)|unable to lock database|database is locked|"
     r"waiting for (cache )?lock|is another process using it|resource temporarily unavailable.*lock|"
     r"failed to obtain the transaction lock",
     "Another update is running right now. Wait until it's finished, then try again."),
    (r"failed retrieving file|could not resolve host|temporary failure in name resolution|"
     r"cannot download|curl error|failed to download|network is unreachable|connection timed out",
     "The internet connection dropped. Check that you're online and try again."),
    (r"target not found|unable to satisfy dependency|could not satisfy dependencies|"
     r"nothing provides|unmet dependencies|depends on .* but it is not",
     "The app needs something your system doesn't have yet. Update your system first "
     "(MC OS: open MC-OS Update; Arch: sudo pacman -Syu; Debian/Ubuntu: sudo apt update "
     "&& sudo apt upgrade), then try again."),
    (r"conflicting files|exists in filesystem|trying to overwrite|conflicts with file",
     "The app clashes with something already installed. Remove the other copy of it first, "
     "then try again."),
    (r"signature|gpg|invalid or corrupted package|checksum|digest|not a debian format archive|"
     r"the file isn't a readable package",
     "The download was damaged. Press Install again to download it fresh."),
    (r"the password wasn't entered|not authorized|authentication (failed|dismissed)|"
     r"request dismissed",
     "The password wasn't entered, so nothing was changed."),
]


def explain_failure(output):
    """One plain sentence for what went wrong, or None when it's nothing we recognise."""
    text = (output or "").lower()
    for pattern, sentence in _FAILURES:
        if re.search(pattern, text):
            return sentence
    return None


class StoreError(Exception):
    """Something the store window shows to the player as it is."""


# ---------------------------------------------------------------------------- HTTP with a cache

def _cache_paths(url):
    key = hashlib.sha256(url.encode()).hexdigest()
    folder = os.path.join(CACHE, "http")
    return os.path.join(folder, key + ".meta"), os.path.join(folder, key + ".body")


def _read_cache(url):
    meta_path, body_path = _cache_paths(url)
    try:
        with open(meta_path) as f:
            meta = json.load(f)
        with open(body_path, "rb") as f:
            return meta, f.read()
    except (OSError, ValueError):
        return None, None


def _write_cache(url, meta, body):
    meta_path, body_path = _cache_paths(url)
    os.makedirs(os.path.dirname(meta_path), exist_ok=True)
    for path, data, mode in ((body_path, body, "wb"), (meta_path, json.dumps(meta).encode(), "wb")):
        with open(path + ".tmp", mode) as f:
            f.write(data)
        os.replace(path + ".tmp", path)


# Without a GitHub account GitHub answers 60 questions an hour, and the store asks two
# per app, so what it saw in the last half hour is used as it is (Refresh asks again).
MAX_AGE = 30 * 60
fresh_only = False  # set by Refresh
token = None  # GitHub sign-in (mcos_store_github), if any: 5000 questions an hour instead


def fetch(url, accept="application/vnd.github+json", fresh=False):
    """The body behind url (bytes), or None for "not found".

    Answers are kept with their ETag: asking again costs GitHub nothing when nothing
    changed, and the store still opens offline or after GitHub's limit, from what it saw last.
    """
    global token
    meta, body = _read_cache(url)
    if meta is not None and not (fresh or fresh_only) and time.time() - meta.get("time", 0) < MAX_AGE:
        return None if meta.get("missing") else body
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    if token and url.startswith(API):
        headers["Authorization"] = "Bearer " + token
    if meta and meta.get("etag"):
        headers["If-None-Match"] = meta["etag"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            new_body = r.read()
            _write_cache(url, {"etag": r.headers.get("ETag"), "missing": False, "time": time.time()}, new_body)
            return new_body
    except urllib.error.HTTPError as err:
        if err.code == 304 and meta is not None:
            meta["time"] = time.time()
            _write_cache(url, meta, body)
            return None if meta.get("missing") else body
        if err.code == 401 and token and url.startswith(API):
            token = None  # signed out on GitHub: ask without it
            return fetch(url, accept, fresh)
        if err.code == 404:
            _write_cache(url, {"etag": err.headers.get("ETag"), "missing": True, "time": time.time()}, b"")
            return None
        if meta is not None:  # rate limit or GitHub trouble: what we saw last time
            return None if meta.get("missing") else body
        if err.code in (403, 429):
            reset = err.headers.get("X-RateLimit-Reset")
            when = ""
            if reset and reset.isdigit():
                when = " Try again after " + time.strftime("%H:%M", time.localtime(int(reset))) + "."
            raise StoreError("GitHub is getting too many questions from this computer." + when) from err
        raise StoreError(f"GitHub answered with an error ({err.code}).") from err
    except (urllib.error.URLError, OSError) as err:
        if meta is not None:
            return None if meta.get("missing") else body
        raise StoreError("Can't reach GitHub. Check the internet connection.") from err


def fetch_json(path, fresh=False):
    body = fetch(API + path, fresh=fresh)
    return None if body is None else json.loads(body)


# ---------------------------------------------------------------------------- reading GitHub

def org_repos():
    repos, page = [], 1
    while True:
        batch = fetch_json(f"/orgs/{ORG}/repos?type=public&sort=full_name&per_page=100&page={page}")
        if not batch:
            break
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    if repos:
        for full_name in OUTSIDE_REPOS:
            repo = fetch_json(f"/repos/{full_name}")
            if repo:
                repos.append(repo)
    return repos


def latest_tag(full_name):
    """The newest release's tag, asked from github.com itself (not GitHub's API, so it
    doesn't count against the 60-an-hour limit): "" when there's no release, None when
    it can't be told."""
    req = urllib.request.Request(f"https://github.com/{full_name}/releases/latest", method="HEAD",
                                 headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            final = urllib.parse.urlparse(r.geturl()).path
    except (urllib.error.URLError, OSError, ValueError):
        return None
    marker = "/releases/tag/"
    return urllib.parse.unquote(final.split(marker, 1)[1]) if marker in final else ""


def web_release(full_name, tag):
    """A release's files, read from its github.com page (not GitHub's API, so it works
    while the API's 60-an-hour limit is used up), or None."""
    url = f"https://github.com/{full_name}/releases/expanded_assets/{quote(tag)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            page = r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    prefix = f"/{full_name}/releases/download/"
    assets, seen = [], set()
    for href in re.findall(r'href="([^"]+)"', page):
        if href.lower().startswith(prefix.lower()) and href not in seen:
            seen.add(href)
            assets.append({"name": urllib.parse.unquote(href.rsplit("/", 1)[1]),
                           "browser_download_url": "https://github.com" + href, "size": 0})
    return {"tag_name": tag, "assets": assets} if assets else None


def latest_release(repo_name, full_name=None):
    """The newest release. What GitHub's API said in the last half hour is used, unless
    github.com already shows a newer release: then it's asked again right away, so a new
    version shows up (with its Update button) as soon as it's out."""
    path = f"/repos/{full_name or ORG + '/' + repo_name}/releases/latest"
    release = fetch_json(path)
    tag = latest_tag(full_name or f"{ORG}/{repo_name}")
    if tag is not None and tag != ((release or {}).get("tag_name") or ""):
        release = fetch_json(path, fresh=True)
    return release


def repo_files(full_name):
    """The repository's top folder: GitHub's list of its files."""
    listing = fetch_json(f"/repos/{quote(full_name)}/contents")
    return listing if isinstance(listing, list) else []


# MANIFEST: mcos-store.json, for an app whose files the organization doesn't host.
#   {
#     "author": "Who made it",                          (optional, shown on the card)
#     "releases": "owner/repo",                         (optional) a GitHub repository outside the
#                                                       organization whose newest release has the
#                                                       packages: installed and updated like an
#                                                       app of the organization
#     "link": "https://their.site/download",            the maker's download page
#     "package": "their-app",                           (with "packages") the package's name
#     "version": "1.2.0-1",                             (with "packages") the version they link to
#     "packages": {                                     (optional) direct links to the files
#       "rpm": "https://their.site/their-app-1.2.0-1.x86_64.rpm",
#       "deb": "https://their.site/their-app_1.2.0-1_amd64.deb",
#       "pacman": "https://their.site/their-app-1.2.0-1-x86_64.pkg.tar.zst"
#     }
#   }
# With a direct link for this system, Install installs it, and Update shows when
# "version" is raised. Without one, the button opens "link" in the web browser.
MANIFEST = "mcos-store.json"
EXTENSIONS = {"rpm": ".rpm", "deb": ".deb", "pacman": ".pkg.tar.zst", "windows": "-windows-setup.exe",
              "mac": "-mac-untested.dmg"}


def manifest(listing):
    """The repository's mcos-store.json, or None."""
    for entry in listing:
        if entry.get("name", "").lower() == MANIFEST and entry.get("download_url"):
            try:
                body = fetch(entry["download_url"], accept="*/*")
                data = json.loads(body) if body else None
            except (StoreError, ValueError):
                return None
            return data if isinstance(data, dict) else None
    return None


def _web_link(url):
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else None


def external_package(data, system=None):
    """(package name, version, file name, link) from a manifest's direct link for this system, or None."""
    system = system or SYSTEM
    url = _web_link((data.get("packages") or {}).get(system))
    if not url:
        return None
    file_name = os.path.basename(urllib.parse.urlparse(url).path)
    m = PATTERNS[system].match(file_name)
    name = data.get("package") or (m.group("name") if m else None)
    version = data.get("version")
    if not version and m:
        version = m.group("version") + (f"-{m.group('release')}" if m.group("release") else "")
    if not name or not version or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", name):
        return None
    if not m:  # a link like ".../download?id=3": give the file a name the helper accepts
        file_name = f"{name}{EXTENSIONS[system]}"
    return name, str(version), file_name, url


def cover_url(listing):
    """The download link of the repository's "cover image" file, or None."""
    if not isinstance(listing, list):
        return None
    covers = []
    for entry in listing:
        m = COVER_RE.match(entry.get("name", ""))
        if m and entry.get("type") == "file" and entry.get("download_url"):
            ext = (m.group(1) or "").lower() or None
            covers.append((COVER_ORDER.index(ext) if ext in COVER_ORDER else len(COVER_ORDER), entry))
    if not covers:
        return None
    covers.sort(key=lambda c: c[0])
    return covers[0][1]["download_url"]


def cover_file(url):
    """The cover image saved on this computer (downloaded once per change), or None."""
    try:
        body = fetch(url, accept="*/*")
    except StoreError:
        return None
    if not body:
        return None
    path = os.path.join(CACHE, "covers", hashlib.sha256(url.encode()).hexdigest())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "rb") as f:
            if f.read() == body:
                return path
    except OSError:
        pass
    with open(path + ".tmp", "wb") as f:
        f.write(body)
    os.replace(path + ".tmp", path)
    return path


def _arch_ok(arch):
    return arch in FOR_ALL or arch in ARCH_ALIASES.get(ARCH, {ARCH}) or _emulated(arch)


def _emulated(arch):
    """Windows on ARM runs programs for Intel and AMD too, for an app without its own ARM version."""
    return SYSTEM == "windows" and ARCH == "aarch64" and arch in ARCH_ALIASES["x86_64"]


def _arch_of(m):
    return m.group("arch") or "x86_64"  # (Windows installers only name ARM)


def pick_package(assets, system=None, package=None):
    """The release's package for this system and computer: (asset, name, version), or None.
    package: only that package (a release can carry several apps' packages)."""
    pattern = PATTERNS[system or SYSTEM]
    best = None
    for asset in assets or []:
        name = asset.get("name", "")
        if name.endswith(".src.rpm") or not asset.get("browser_download_url"):
            continue
        m = pattern.match(name)
        if not m or not _arch_ok(_arch_of(m)) or (package and m.group("name") != package):
            continue
        version = m.group("version") + (f"-{m.group('release')}" if m.group("release") else "")
        found = (asset, m.group("name"), version)
        if best is None or not (_arch_of(m) in FOR_ALL or _emulated(_arch_of(m))):  # this computer's own build first
            best = found
    return best


def other_kind(assets, package=None):
    """When a release has this system's package, but only for another processor: which kind of
    computer it is for ("ARM", "Intel/AMD"), else None."""
    kinds = set()
    for asset in assets or []:
        m = PATTERNS[SYSTEM].match(asset.get("name", ""))
        if m and (not package or m.group("name") == package):
            if _arch_ok(_arch_of(m)):
                return None
            for arch, kind in (("x86_64", "Intel/AMD"), ("aarch64", "ARM")):
                if _arch_of(m) in ARCH_ALIASES[arch]:
                    kinds.add(kind)
    return " and ".join(sorted(kinds)) or None


def other_computer(app):
    """Which kind of computer an app is for when it isn't for this one, or None."""
    return app.get("other_computer")


def package_names(assets):
    """Every package name in a release (any system), in the order first seen."""
    names = []
    for asset in assets or []:
        name = asset.get("name", "")
        if name.endswith(".src.rpm"):
            continue
        for pattern in PATTERNS.values():
            m = pattern.match(name)
            if m and m.group("name") not in names:
                names.append(m.group("name"))
                break
    return names


def key(app):
    """What tells store entries apart: the repository, plus the package when one
    repository has several apps (like Server-Link's app and its server part)."""
    return app.get("key") or app["repo"]


def is_mod(repo, release):
    if MOD_TOPIC in (repo.get("topics") or []):
        return True
    names = [a.get("name", "") for a in (release or {}).get("assets", [])]
    return any(n.endswith(".jar") for n in names) and not any(n.endswith(PACKAGE_ENDINGS) for n in names)


# Top-folder files that only a Minecraft mod's source has (the store never needs them).
MOD_BUILD_FILES = {"stonecutter.gradle", "stonecutter.gradle.kts", "stonecutter.properties.toml",
                   "fabric.mod.json", "quilt.mod.json", "neoforge.mods.toml", "mods.toml"}


def looks_like_mod(files):
    """A mod's source: its build files, a Gradle build without any package, or a jar on its own."""
    names = {(f.get("name") or "").lower() for f in files if isinstance(f, dict)}
    if names & MOD_BUILD_FILES:
        return True
    if "gradle.properties" in names and names & {"build.gradle", "build.gradle.kts"}:
        return True
    return any(n.endswith(".jar") for n in names) and not any(n.endswith(PACKAGE_ENDINGS) for n in names)


def has_manifest_file(files):
    return any((f.get("name") or "").lower() == MANIFEST for f in files if isinstance(f, dict))


def _slim(release):
    """Only what the store needs from a release."""
    if not isinstance(release, dict):
        return None
    return {"tag_name": release.get("tag_name"),
            "assets": [{"name": a.get("name", ""), "browser_download_url": a.get("browser_download_url"),
                        "size": a.get("size", 0), "digest": a.get("digest")} for a in release.get("assets") or []]}


def _source(data):
    source = (data or {}).get("releases")
    if isinstance(source, str) and re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", source):
        return source
    return None


def gather(repo, check_tag=True, keep_store_hidden=False):
    """Everything GitHub knows about one repository that the store needs (an "item" of the
    app list file), or None when the repository doesn't belong in the store.

    keep_store_hidden: also mods left out of the store only (marked "store_hidden"), for the launcher,
    and apps only for phones (marked "phone_only"), for MCOS Updater."""
    topics = repo.get("topics") or []
    if repo.get("archived") or repo.get("private") or HIDDEN_TOPIC in topics:
        return None
    if repo["name"].startswith("."):  # .github: the organization's profile
        return None
    store_hidden = STORE_HIDDEN_TOPIC in topics or repo["name"].lower() in NOT_IN_STORE
    if store_hidden and not keep_store_hidden:
        return None
    get = latest_release if check_tag else _api_release
    release = get(repo["name"], repo["full_name"])
    item = {"name": repo["name"], "full_name": repo["full_name"], "description": repo.get("description") or "",
            "html_url": repo.get("html_url", ""), "topics": topics, "release": _slim(release),
            "cover_url": None, "manifest": None, "source": None}
    files = repo_files(repo["full_name"])
    if not files and not release:
        return None  # an empty repository: nothing to show yet
    item["cover_url"] = cover_url(files)
    if not release and not has_manifest_file(files):
        return None  # nothing to install yet: it appears with its first release
    packaged = any(a.get("name", "").endswith(PACKAGE_ENDINGS) for a in (release or {}).get("assets") or [])
    if not packaged and android_apps([release]):
        # an app that only phones have (its Gradle files look like a mod's): nothing for the store or
        # the launcher, only for MCOS Updater
        item["phone_only"] = True
        return item if keep_store_hidden else None
    has_manifest = any((f.get("name") or "").lower() == MANIFEST for f in files)
    if (MOD_TOPIC in topics or repo["name"].lower() in KNOWN_MODS or is_mod(repo, release)
            or (not packaged and not has_manifest and looks_like_mod(files))):
        item["mod"] = True  # a Minecraft mod: the store's Mods tab (and the launcher)
        # the release's builds.json itself, so the launcher's MC OS mod list is this one file
        # (builds_tag: which release it's from, since the store and launcher may see a newer release first)
        item["builds_json"] = _builds_json(release)
        item["builds_tag"] = (release or {}).get("tag_name") if item["builds_json"] else None
        if store_hidden:
            item["store_hidden"] = True
        return item
    if store_hidden:
        return None
    if has_manifest or not any(pick_package((release or {}).get("assets"), system) for system in PATTERNS):
        # (the maker's links, an outside repository, or the names of a repository's several apps)
        item["manifest"] = manifest(files) if has_manifest else None
        source = _source(item["manifest"])
        if source:
            item["source"] = _slim(get(None, source))
    return item


def _builds_json(release):
    url = next((a.get("browser_download_url") for a in (release or {}).get("assets") or []
                if a.get("name") == "builds.json"), None)
    if not url:
        return None
    try:
        body = fetch(url, accept="*/*")
        data = json.loads(body) if body else None
    except (StoreError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _api_release(repo_name, full_name=None):
    return fetch_json(f"/repos/{full_name or ORG + '/' + repo_name}/releases/latest")


def _several(item):
    """{package: {"name", "description"}} when the repository's release carries several
    apps' packages, from mcos-store.json's "apps" (or just the package names), else None.

    mcos-store.json for a repository with two apps (e.g. a client and its server part):
      {"apps": {"server-link": {"name": "Server Link", "description": "…"},
                "server-link-server": {"name": "Server Link Server", "description": "…"}}}
    """
    names = package_names(((item or {}).get("release") or {}).get("assets"))
    if len(names) < 2:
        return None
    listed = ((item.get("manifest") or {}).get("apps")) if isinstance(item.get("manifest"), dict) else None
    listed = listed if isinstance(listed, dict) else {}
    out = {}
    for name in [n for n in listed if n in names] + [n for n in names if n not in listed]:
        info = listed.get(name) if isinstance(listed.get(name), dict) else {}
        out[name] = {"name": str(info.get("name") or name), "description": str(info.get("description") or "")}
    return out


def assemble_all(item):
    """Every store entry for one item of the app list: usually one, one per app when the
    repository's release carries several apps' packages."""
    several = _several(item) if item and not item.get("mod") else None
    if not several:
        app = assemble(item)
        return [app] if app else []
    apps = []
    for package, info in several.items():
        if blocked(package):
            continue
        app = assemble(item, package)
        if app:
            app["name"] = info["name"]
            app["description"] = info["description"] or app["description"]
            app["key"] = f"{app['repo']}#{package}"
            app["only_package"] = package
            apps.append(app)
    return apps


# The store's sections (the dropdown in the top right). A repository picks its own with the
# topics mcos-minecraft, mcos-general and mcos-artist (any number); without one, the list below
# decides, and anything else is General.
CATEGORIES = ("Minecraft", "General", "Artist")
CATEGORY_TOPICS = {"mcos-minecraft": "Minecraft", "mcos-general": "General", "mcos-artist": "Artist"}
DEFAULT_CATEGORIES = {
    "command-generator": ["Minecraft"], "jolt-cracker": ["Minecraft"], "mc-launcher": ["Minecraft"],
    "mcos-server": ["Minecraft"], "mcshare": ["Minecraft"], "screenshotfinder": ["Minecraft"],
    "seed-map": ["Minecraft"], "splicefinder": ["Minecraft"],
    "texture-pack-merger": ["Minecraft"], "worldpainter": ["Minecraft"],
    "audio-nodes": ["General"], "local-ai": ["General"], "offlinewiki": ["General"],
    "server-link": ["General"], "mc-browser": ["General"], "mcos-media-writer": ["General"],
    "mcos-store": ["General"], "openfy": ["General"],
    "opendex": ["Artist"], "blender": ["Artist"], "simulated": ["Artist"],
}


def categories(name, topics=None):
    """The store sections an app is in: from its repository's topics, else the list above."""
    picked = [CATEGORY_TOPICS[t] for t in topics or [] if t in CATEGORY_TOPICS]
    if picked:
        return [c for c in CATEGORIES if c in picked]
    return DEFAULT_CATEGORIES.get((name or "").lower(), ["General"])


# Extensions for other programs (mcos_store_extensions has the rest), by their file's name in a release:
EXTENSION_FILES = {
    # mcos-ai-link-1.0.0.xpi
    "browser": re.compile(r"^(?P<stem>.+?)-(?P<version>\d+(?:\.\d+)*)(?P<platform>(?!))?\.xpi$"),
    # gravity_pack-1.3.0.zip, or svg_textures-1.0.1-linux_x64.zip (as Blender's own build command names them)
    "blender": re.compile(r"^(?P<stem>[A-Za-z0-9_]+)-(?P<version>\d+(?:\.\d+)+)"
                          r"(?:-(?P<platform>(?:linux|windows|macos)_(?:x64|arm64)))?\.zip$"),
}


def only_extensions(release):
    """A release with extensions for MC-Browser or Blender and no app."""
    names = [a.get("name", "") for a in (release or {}).get("assets") or []]
    return any(p.match(n) for n in names for p in EXTENSION_FILES.values()) \
        and not any(n.endswith(PACKAGE_ENDINGS) for n in names)


def assemble(item, package=None):
    """The store entry (an app) for one item of the app list, for this computer, or None.
    package: the entry for that package of the release (a repository with several apps)."""
    if not item or item.get("mod") or is_mod(item, item.get("release")):
        return None
    if blocked(item.get("name")):
        return None
    app = {
        "name": item["name"],
        "repo": item["full_name"],
        "description": item.get("description") or "",
        "url": item.get("html_url", ""),
        "cover_url": item.get("cover_url"),
        "tag": None, "asset": None, "package": None, "version": None,
        "author": None, "link": None,
        "categories": categories(item["name"], item.get("topics")),
    }
    release = item.get("release")
    if release:
        app["tag"] = release.get("tag_name")
        picked = pick_package(release.get("assets"), package=package)
        if picked:
            asset, app["package"], app["version"] = picked
            app["asset"] = {"name": asset["name"], "url": asset["browser_download_url"],
                            "size": asset.get("size", 0)}
        elif only_extensions(release):
            return None  # (in the list of extensions instead)
        else:
            app["other_computer"] = other_kind(release.get("assets"), package)
    if package:
        return app
    data = item.get("manifest") if not app["asset"] else None
    source = _source(data)
    if source:
        release = item.get("source")
        picked = pick_package((release or {}).get("assets"))
        if picked:
            asset, app["package"], app["version"] = picked
            app["tag"] = release.get("tag_name")
            app["release_repo"] = source
            app["asset"] = {"name": asset["name"], "url": asset["browser_download_url"],
                            "size": asset.get("size", 0)}
    if not app["asset"] and isinstance(data, dict):
        app["author"] = data.get("author") if isinstance(data.get("author"), str) else None
        app["link"] = _web_link(data.get("link"))
        direct = external_package(data)
        if direct:
            app["package"], app["version"], file_name, url = direct
            app["asset"] = {"name": file_name, "url": url, "size": 0}
            app["tag"] = app["version"]
    return app


def entry(repo):
    """The store entries for a repository (none when it doesn't belong in the store)."""
    return assemble_all(gather(repo))


def refresh_app(app):
    """Points an app from a GitHub release at the newest release right now (asks GitHub
    again, past the saved answer). Apps from a maker's own links stay as they are."""
    if not app.get("asset") or "github.com/" not in app["asset"]["url"]:
        return app
    owner, _, name = (app.get("release_repo") or app["repo"]).partition("/")
    tag = latest_tag(f"{owner}/{name}")
    if tag is not None and tag == app.get("tag"):
        return app  # already the newest: no need to ask GitHub's API
    try:
        release = fetch_json(f"/repos/{owner}/{quote(name)}/releases/latest", fresh=True)
    except StoreError:
        release = web_release(f"{owner}/{name}", tag) if tag else None
        if not release:
            return app
    if is_extension(app):
        import mcos_store_extensions as extensions
        extensions.point_at(app, release or {})
        return app
    picked = pick_package((release or {}).get("assets"), package=app.get("only_package"))
    if picked and picked[1] == app["package"]:
        asset, _, app["version"] = picked
        app["tag"] = release.get("tag_name")
        app["asset"] = {"name": asset["name"], "url": asset["browser_download_url"], "size": asset.get("size", 0)}
    return app


STORE_REPO = "Kinggregv2/MCOS-store"
STORE_PACKAGE = "mcos-store"


def store_update(release=None):
    """The MCOS Store itself as an app entry (when it's installed as a package), or None.
    Its card shows Update when a newer store is out."""
    if release is None:
        try:
            release = latest_release(None, STORE_REPO)
        except StoreError:
            return None
    picked = pick_package((release or {}).get("assets"))
    if not picked or picked[1] != STORE_PACKAGE:
        return None
    asset, package, version = picked
    if not installed_version(package):
        return None
    return {"name": "MCOS Store", "repo": STORE_REPO, "description": "This app store.", "url": "", "cover_url": None,
            "tag": release.get("tag_name"), "package": package, "version": version, "author": None,
            "link": None, "asset": {"name": asset["name"], "url": asset["browser_download_url"],
                                    "size": asset.get("size", 0)}}


# ---------------------------------------------------------------------------- the app list file
#
# GitHub's API answers a computer only 60 questions an hour, and a store with many apps
# needs dozens. So a scheduled job of the store's own repository (.github/workflows/index.yml,
# tools/build-index.py) asks them for everybody every few minutes and publishes the answers
# as one file. The store reads that file (raw.githubusercontent.com: not part of the limit),
# then asks github.com itself (also not part of it) whether a release came out since.

INDEX_URL = os.environ.get("MCOS_STORE_INDEX",
                           "https://raw.githubusercontent.com/Kinggregv2/MCOS-store/index/index.json")
INDEX_VERSION = 1


# The MCOS apps for Android, by the name their release's APK starts with (NAME-VERSION.apk).
# MCOS Updater (android/) shows the ones in the app list file, so a new app is only a line here
# (one without a release for phones yet isn't in the file).
ANDROID_APPS = {
    "server-link": ("org.mcos.serverlink", "Server Link", "Messages, files and a NAS with your own devices"),
    "mcos-local-ai": ("org.mcos.localai", "MCOS AI", "Your assistant, run by your own PC at home"),
    "mcos-updater": ("org.mcos.updater", "MCOS Updater", "Keeps the MCOS apps on this phone up to date"),
    "offline-wiki": ("org.mcos.offlinewiki", "Offline Wikipedia", "All of Wikipedia, with no internet"),
    "yt-downloader": ("org.mcos.ytdownloader", "YT Downloader", "Save any video, in full quality"),
    "command-generator": ("org.mcos.commands", "Command Generator", "Minecraft commands without typing them"),
    "seed-map": ("org.mcos.seedmap", "Seed Map", "Map of a Minecraft seed, and a finder for the seed you want"),
    "texture-pack-merger": ("org.mcos.texturepackmerger", "Texture Pack Merger", "One Minecraft texture pack out of several"),
    "jolt-cracker": ("org.mcos.joltcracker", "Jolt Cracker", "Finds hidden cuts in Minecraft videos"),
    "opendex": ("org.mcos.opendex", "OpenDex", "Your textures, models and pictures in one library"),
    "screenshotfinder": ("org.mcos.screenshotfinder", "ScreenshotFinder", "Finds where a Minecraft screenshot was taken"),
    "simulated": ("org.mcos.simulated", "Simulated", "Air, water and heat around your 3D models"),
    "mcshare": ("org.mcos.mcshare", "MC Share", "Torrents, made simple"),
    "mcos-server": ("org.mcos.server", "MC OS Server", "Your Minecraft servers"),
    "audio-nodes": ("org.mcos.audionodes", "Audio Nodes", "Connect sound the way you want"),
    "worldpainter": ("org.mcos.worldpainter", "WorldPainter", "Paint Minecraft worlds"),
    "openfy": ("org.mcos.openfy", "Openfy", "Music from YouTube, with a small AI as your DJ"),
    "blender-android": ("org.mcos.blender", "Blender", "The full Blender, for phones and tablets"),
    "mcos-launcher": ("org.mcos.launcher", "MCOS Launcher", "Minecraft"),
}
APK = re.compile(r"^(?P<name>.+)-(?P<version>\d+\.\d+\.\d+)\.apk$")


def android_apps(releases):
    """What MCOS Updater needs from these releases, in ANDROID_APPS' order."""
    found = {}
    for release in releases:
        for a in (release or {}).get("assets") or []:
            m = APK.match(a.get("name") or "")
            digest = a.get("digest") or ""
            # (the phone checks the file against GitHub's checksum: without one it can't be offered)
            if not m or m["name"] not in ANDROID_APPS or not digest.startswith("sha256:"):
                continue
            package, name, description = ANDROID_APPS[m["name"]]
            found[m["name"]] = {"package": package, "name": name, "description": description, "version": m["version"],
                                "url": a.get("browser_download_url"), "size": a.get("size", 0),
                                "sha256": digest.removeprefix("sha256:")}
    return [found[k] for k in ANDROID_APPS if k in found]


def build_index(progress=None):
    """The app list file's contents (made by the scheduled job, signed in with its token)."""
    items = []
    repos = org_repos()
    print(f"{len(repos)} repositories: " + ", ".join(r.get("name", "?") for r in repos), file=sys.stderr)
    for i, repo in enumerate(repos):
        if progress:
            progress(i, len(repos))
        try:
            item = gather(repo, check_tag=False, keep_store_hidden=True)
        except StoreError:
            raise
        except Exception as err:  # one odd repository mustn't hide the others
            print(f"skipped {repo.get('name')}: {err!r}", file=sys.stderr)
            continue
        if item:
            items.append(item)
        else:
            print(f"not listed: {repo.get('name')}", file=sys.stderr)
    items.sort(key=lambda it: it["name"].lower())
    import mcos_store_extensions
    extensions = []
    for it in items:
        try:
            found = None if it.get("mod") else mcos_store_extensions.gather(it)
        except StoreError as err:  # (one file that can't be had)
            print(f"extensions of {it['name']}: {err}", file=sys.stderr)
            continue
        if found:
            extensions.append(found)
    # (a repository with only an extension isn't an app: stores from before extensions would show
    # it as "Not for this computer")
    only = {e["name"] for e in extensions if only_extensions(e["release"])}
    items = [it for it in items if it["name"] not in only]
    store = _slim(_api_release(None, STORE_REPO))
    # (mods in a list of their own: stores from before the Mods tab only read "apps";
    # "launcher_mods" are the mods left out of the store, which only the MCOS launcher reads)
    return {"version": INDEX_VERSION, "org": ORG, "apps": [it for it in items if not it.get("mod") and not it.get("phone_only")],
            "mods": [it for it in items if it.get("mod") and not it.get("store_hidden")],
            "launcher_mods": [it for it in items if it.get("mod") and it.get("store_hidden")],
            "extensions": extensions,
            "store": store,
            "android": android_apps([it.get("release") for it in items if not it.get("mod")] + [store])}


def read_index(fresh=True):
    """The published app list file, or None when it can't be had."""
    try:
        body = fetch(INDEX_URL, accept="application/json", fresh=fresh)
        data = json.loads(body) if body else None
    except (StoreError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != INDEX_VERSION or not isinstance(data.get("apps"), list):
        return None
    return data


def _newer(items):
    """Asks github.com (not the API) for each app's newest release, in parallel; the few
    that changed since the file was made are read from the API right away. When the API
    can't answer (limit, offline), the file's answer stays."""
    from concurrent.futures import ThreadPoolExecutor

    def one(pair):
        item, key, full_name = pair
        old = item.get(key)
        tag = latest_tag(full_name)
        if tag is None or tag == ((old or {}).get("tag_name") or ""):
            return
        try:
            item[key] = _slim(fetch_json(f"/repos/{full_name}/releases/latest", fresh=True))
        except StoreError:  # the API's limit: the release's own page instead
            item[key] = web_release(full_name, tag) or old

    jobs = []
    for item in items:
        if not isinstance(item, dict) or not item.get("full_name"):
            continue
        jobs.append((item, "release", item["full_name"]))
        source = _source(item.get("manifest"))
        if source:
            jobs.append((item, "source", source))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, jobs))


def catalog(progress=None, with_store=False, with_mods=False):
    """Every app of the organization, sorted by name (and, with with_store, the store's
    own entry). From the app list file; straight from GitHub's API only when the file
    can't be had. StoreError when neither can be read."""
    index = read_index()
    if index is not None:
        items = [it for it in index["apps"] if isinstance(it, dict)]
        mod_items = [it for it in index.get("mods") or [] if isinstance(it, dict) and it.get("full_name")]
        store_item = {"full_name": STORE_REPO, "release": index.get("store")}
        _newer(items + mod_items + [store_item])
        # (a mod shows up once it has a release with jars)
        mods = sorted((m for m in map(assemble_mod, mod_items) if m["jars"]), key=lambda m: m["name"].lower())
        store_release = store_item["release"]
        apps = []
        for item in items:
            try:
                apps += assemble_all(item)
            except Exception:
                continue
    else:
        repos = org_repos()
        apps = []
        for i, repo in enumerate(repos):
            if progress:
                progress(i, len(repos))
            try:
                apps += entry(repo)
            except StoreError:
                raise
            except Exception:  # one odd repository mustn't hide the others
                continue
        store_release = None
        mods = []
    apps.sort(key=lambda a: a["name"].lower())
    if not with_store:
        return apps
    listed = any(a.get("package") == STORE_PACKAGE for a in apps)
    store = None if listed else store_update(store_release)
    return (apps, store, mods) if with_mods else (apps, store)


def extensions():
    """The extensions for MC-Browser and Blender, sorted by name (from the same file, which catalog()
    just read). Apart from the apps, because everything that installs apps by their package can't
    install these. None when the list can't be had."""
    import mcos_store_extensions
    index = read_index(fresh=False)
    if index is None:
        return None
    items = [it for it in index.get("extensions") or [] if isinstance(it, dict) and it.get("full_name")
             and isinstance(it.get("extensions"), list)]
    _newer(items)
    found = []
    for item in items:
        try:
            found += mcos_store_extensions.assemble(item)
        except Exception:  # one odd entry mustn't hide the others
            continue
    return sorted(found, key=lambda a: a["name"].lower())


# ---------------------------------------------------------------------------- saved on this computer
#
# The last list that loaded, and every app the store installed: the store opens with them
# at once, and installed apps can be opened and removed with no internet at all.

DATA = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "mcos-store")


def _save_json(name, data):
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, name)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


def _load_json(name):
    try:
        with open(os.path.join(DATA, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def auto_update():
    """Whether the hourly check installs updates by itself (on unless the player turned it off)."""
    data = _load_json("settings.json")
    return not isinstance(data, dict) or data.get("auto_update", True) is not False


def set_auto_update(on):
    data = _load_json("settings.json")
    data = data if isinstance(data, dict) else {}
    data["auto_update"] = bool(on)
    _save_json("settings.json", data)


def save_list(apps, store_app, mods=None):
    if mods is None:  # (keep the saved mods)
        mods = (_load_json("apps.json") or {}).get("mods") or []
    try:
        _save_json("apps.json", {"system": SYSTEM, "apps": apps, "store": store_app, "mods": mods,
                                 "time": time.time()})
    except OSError:
        pass


def saved_list():
    """(apps, store entry, when) as last loaded, or None."""
    data = _load_json("apps.json")
    if not isinstance(data, dict) or data.get("system") != SYSTEM or not isinstance(data.get("apps"), list):
        return None
    apps = [a for a in data["apps"] if isinstance(a, dict) and a.get("repo") and a.get("name")
            and not blocked(a["name"])]
    store = data.get("store") if isinstance(data.get("store"), dict) else None
    mods = [m for m in data.get("mods") or [] if isinstance(m, dict) and m.get("repo") and m.get("name")]
    return apps, store, data.get("time", 0), mods


def save_extensions(found):
    try:
        _save_json("extensions.json", found)
    except OSError:
        pass


def saved_extensions():
    data = _load_json("extensions.json")
    return [a for a in data if isinstance(a, dict) and a.get("repo") and a.get("name") and a.get("extension")
            and a.get("package") and not blocked(a["repo"].rpartition("/")[2])] if isinstance(data, list) else []


def remember_installed(app):
    known = [a for a in (_load_json("installed.json") or []) if isinstance(a, dict) and a.get("repo")
             and key(a) != key(app)]
    try:
        _save_json("installed.json", known + [app])
    except OSError:
        pass


def known_installed():
    """Apps the store installed that are still on this computer (also those since gone from the list)."""
    known = _load_json("installed.json")
    if not isinstance(known, list):
        return []
    return [a for a in known if isinstance(a, dict) and a.get("repo") and a.get("package")
            and installed_version(a["package"])]


def saved_cover(url):
    """The cover image saved earlier, without asking the internet, or None."""
    path = os.path.join(CACHE, "covers", hashlib.sha256(url.encode()).hexdigest()) if url else None
    return path if path and os.path.exists(path) else None


# ---------------------------------------------------------------------------- this computer

def is_extension(app):
    """For another program (MC-Browser, Blender): mcos_store_extensions installs it, without a password."""
    return bool(app.get("extension"))


def installed_version(package):
    """The installed package's version ("version-release"), or None."""
    if not package:
        return None
    if package.startswith("ext:"):
        import mcos_store_extensions as extensions
        return extensions.installed_version(package)
    if DESKTOP:
        return desktop.installed_version(package)
    cmd = {"rpm": ["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", "--", package],
           "deb": ["dpkg-query", "-W", "-f", "${db:Status-Abbrev} ${Version}", "--", package],
           "pacman": ["pacman", "-Q", "--", package]}[SYSTEM]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return None
    out = r.stdout.strip()
    if r.returncode != 0 or not out:
        return None
    if SYSTEM == "deb":
        status, _, version = out.partition(" ")
        return version.strip() if status.startswith("ii") else None  # (removed packages linger)
    return out.split()[-1] if SYSTEM == "pacman" else out


def _segments(s):
    return re.findall(r"\d+|[a-zA-Z]+|~|\^", s)


def rpmvercmp(a, b):
    """rpm's own version comparison: -1, 0 or 1 (same rules as `rpm --eval '%{lua:...}'`)."""
    if a == b:
        return 0
    sa, sb = _segments(a), _segments(b)
    while sa or sb:
        if sa and sa[0] == "~" or sb and sb[0] == "~":
            if not (sa and sa[0] == "~"):
                return 1
            if not (sb and sb[0] == "~"):
                return -1
            sa, sb = sa[1:], sb[1:]
            continue
        if sa and sa[0] == "^" or sb and sb[0] == "^":
            if not sa:
                return -1
            if not sb:
                return 1
            if sa[0] != "^":
                return 1
            if sb[0] != "^":
                return -1
            sa, sb = sa[1:], sb[1:]
            continue
        if not sa or not sb:
            return 1 if sa else -1
        x, y = sa.pop(0), sb.pop(0)
        if x.isdigit() != y.isdigit():
            return 1 if x.isdigit() else -1
        if x.isdigit():
            x, y = int(x), int(y)
        if x != y:
            return 1 if x > y else -1
    return 0


def debvercmp_part(a, b):
    """dpkg's comparison of one upstream version or revision."""
    def order(ch):
        if ch == "~":
            return -1
        if ch.isalpha():
            return ord(ch)
        return ord(ch) + 256 if ch else 0
    i = j = 0
    while i < len(a) or j < len(b):
        first_diff = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = order(a[i]) if i < len(a) and not a[i].isdigit() else 0
            bc = order(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if ac != bc:
                return 1 if ac > bc else -1
            i += 1
            j += 1
        ni = i
        while ni < len(a) and a[ni].isdigit():
            ni += 1
        nj = j
        while nj < len(b) and b[nj].isdigit():
            nj += 1
        x, y = int(a[i:ni] or 0), int(b[j:nj] or 0)
        if x != y:
            first_diff = 1 if x > y else -1
        if first_diff:
            return first_diff
        i, j = ni, nj
    return 0


def compare_evr(a, b, system=None):
    """Compares two "[epoch:]version-release" strings the way this system's package manager does."""
    ea, _, a = a.rpartition(":") if ":" in a else ("", "", a)
    eb, _, b = b.rpartition(":") if ":" in b else ("", "", b)
    epoch = rpmvercmp(ea or "0", eb or "0")
    if epoch:
        return epoch
    va, _, ra = a.rpartition("-") if "-" in a else (a, "", "")
    vb, _, rb = b.rpartition("-") if "-" in b else (b, "", "")
    if (system or SYSTEM) == "deb":
        return debvercmp_part(va, vb) or debvercmp_part(ra, rb)
    return rpmvercmp(va, vb) or rpmvercmp(ra, rb)


def state(app):
    """"unavailable", "link" (the maker's download page), "install", "update" or "installed"."""
    if not app.get("asset"):
        if app.get("package") and installed_version(app["package"]):
            return "installed"  # (its download is gone, but it can still be opened and removed)
        return "link" if app.get("link") else "unavailable"
    have = installed_version(app["package"])
    if have is None:
        return "install"
    if is_extension(app):
        return "update" if compare_evr(app["version"], have, "rpm") > 0 else "installed"
    newer = compare_evr(app["version"], have) > 0 and (not DESKTOP or desktop.is_update(app["version"], have))
    return "update" if newer else "installed"


# ---------------------------------------------------------------------------- the Can Opener
#
# Any app's install file, dropped on the store: installed the way this computer installs
# things, then opened.

KIND_NAMES = {"rpm": "Fedora / MC OS (.rpm)", "deb": "Debian / Ubuntu (.deb)", "pacman": "Arch (.pkg.tar.zst)"}


def file_kind(path):
    """"rpm", "deb", "pacman", "appimage", "flatpak", "flatpakref" or None."""
    low = os.path.basename(path).lower()
    if low.endswith(".rpm"):
        return "rpm"
    if low.endswith(".deb"):
        return "deb"
    if re.search(r"\.pkg\.tar(\.(zst|xz|gz|bz2))?$", low):
        return "pacman"
    if low.endswith(".flatpakref"):
        return "flatpakref"
    if low.endswith(".flatpak"):
        return "flatpak"
    try:
        with open(path, "rb") as f:
            head = f.read(11)
    except OSError:
        return None
    if low.endswith(".appimage") or (head[:4] == b"\x7fELF" and head[8:11] in (b"AI\x01", b"AI\x02")):
        return "appimage"
    return None


def file_problem(path):
    """Why this file can't be opened on this computer, in one plain sentence, or None."""
    if not os.path.isfile(path):
        return "That isn't a file."
    kind = file_kind(path)
    if kind is None:
        return ("The Can Opener doesn't know this kind of file. It takes app install files: "
                f"{KIND_NAMES[SYSTEM]}, AppImage and Flatpak.")
    if kind in KIND_NAMES and kind != SYSTEM:
        return (f"This install file is for {KIND_NAMES[kind]} computers, and this one is "
                f"{KIND_NAMES[SYSTEM].split(' (')[0]}. Look for the {KIND_NAMES[SYSTEM]} version "
                "of the app on its download page (or an AppImage or Flatpak).")
    if kind in ("flatpak", "flatpakref") and not shutil.which("flatpak"):
        return "Flatpak isn't installed on this computer, so Flatpak files can't be opened."
    return None


def package_file_name(path):
    """The package name inside a .rpm/.deb/Arch package file (this computer's kind), or None."""
    cmd = {"rpm": ["rpm", "-qp", "--qf", "%{NAME}", "--", path],
           "deb": ["dpkg-deb", "-f", "--", path, "Package"],
           "pacman": ["pacman", "-Qp", "--", path]}.get(SYSTEM)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError, TypeError):
        return None
    name = r.stdout.strip().split(" ")[0] if r.returncode == 0 else ""
    return name or None


APPIMAGES = os.path.expanduser("~/Applications")


def install_appimage(path):
    """Copies an AppImage to ~/Applications, makes it runnable and gives it an app menu entry.
    Returns (program path, .desktop path)."""
    base = os.path.basename(path)
    name = re.sub(r"(?i)\.appimage$", "", base)
    pretty = re.sub(r"[-_ ]?(x86_64|amd64|aarch64|arm64|v?\d[\w.]*)+$", "", name).replace("_", " ").strip() or name
    os.makedirs(APPIMAGES, exist_ok=True)
    target = os.path.join(APPIMAGES, base if base.lower().endswith(".appimage") else base + ".AppImage")
    if os.path.abspath(path) != os.path.abspath(target):
        shutil.copyfile(path, target)
    os.chmod(target, 0o755)
    menu = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "applications")
    os.makedirs(menu, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", pretty).strip("-").lower() or "app"
    desktop = os.path.join(menu, f"appimage-{slug}.desktop")
    with open(desktop, "w") as f:
        f.write("[Desktop Entry]\nType=Application\n"
                f"Name={pretty}\nExec=\"{target}\" %F\nIcon=application-x-executable\n"
                "Comment=AppImage opened with the MCOS Store's Can Opener\nTerminal=false\n")
    return target, desktop


def flatpak_apps():
    try:
        r = subprocess.run(["flatpak", "list", "--app", "--columns=application"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.strip() for line in r.stdout.splitlines() if line.strip()}


def launchers(package):
    """The app menu entries the package brings (.desktop files)."""
    if (package or "").startswith("ext:"):
        return []
    if DESKTOP:
        return desktop.launchers(package)
    cmd = {"rpm": ["rpm", "-ql", "--", package], "deb": ["dpkg", "-L", "--", package],
           "pacman": ["pacman", "-Qlq", "--", package]}[SYSTEM]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return []
    return [line for line in r.stdout.splitlines()
            if line.startswith("/usr/share/applications/") and line.endswith(".desktop")]


def _download_problem(err):
    """A download error in plain words: a full disk isn't an internet problem."""
    if isinstance(err, OSError) and err.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return ("The disk is full. Free up some space (empty the Trash, remove apps or old "
                "Minecraft worlds you don't need) and try again.")
    if isinstance(err, PermissionError):
        return f"The store can't write to its download folder ({CACHE}). Restart the computer and try again."
    return "The download didn't finish. Check the internet connection and try again."


def download(app, progress=None):
    """Downloads the app's package into the cache; returns its path."""
    asset = app["asset"]
    folder = os.path.join(CACHE, "downloads", app["package"].replace(":", "-"))
    shutil.rmtree(folder, ignore_errors=True)
    target = os.path.join(folder, os.path.basename(asset["name"]))
    req = urllib.request.Request(asset["url"], headers={"User-Agent": USER_AGENT})
    try:
        os.makedirs(folder, exist_ok=True)
        with urllib.request.urlopen(req, timeout=60) as r, open(target + ".part", "wb") as f:
            total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
            done, shown = 0, 0.0
            while True:
                block = r.read(1 << 16)
                if not block:
                    break
                f.write(block)
                done += len(block)
                now = time.monotonic()
                if progress and (now - shown >= 0.1 or done == total):  # ~10 updates a second is plenty
                    shown = now
                    progress(done, total)
    except urllib.error.HTTPError as err:
        raise StoreError(f"The download didn't work (GitHub answered {err.code}). Try again in a few minutes.") from err
    except (urllib.error.URLError, OSError) as err:
        _drop(target + ".part")
        raise StoreError(_download_problem(err)) from err
    digest = asset.get("digest") or ""
    if is_extension(app) and digest.startswith("sha256:"):
        with open(target + ".part", "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != digest.removeprefix("sha256:"):
                f.close()
                _drop(target + ".part")
                raise StoreError("The download was damaged. Press Install again to download it fresh.")
    os.replace(target + ".part", target)
    # Where it came from, like a browser would note it: MC-OS Update reads this to keep
    # the app updated from the same GitHub project (mcos-github-apps remember).
    try:
        os.setxattr(target, "user.xdg.origin.url", asset["url"].encode())
    except (OSError, AttributeError):
        pass
    return target


def download_source(repo, tag, target, ref=None):
    """Saves the repository's source code (of release tag, or the newest code) as a .zip."""
    ref = ref or (f"refs/tags/{quote(tag)}" if tag else "HEAD")
    url = f"https://github.com/{repo}/archive/{ref}.zip"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(target + ".part", "wb") as f:
            shutil.copyfileobj(r, f, 1 << 16)
    except urllib.error.HTTPError as err:
        _drop(target + ".part")
        raise StoreError(f"GitHub answered {err.code}. Try again in a few minutes.") from err
    except (urllib.error.URLError, OSError) as err:
        _drop(target + ".part")
        raise StoreError(_download_problem(err)) from err
    os.replace(target + ".part", target)
    return target


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------- mods
#
# The organization's Minecraft mods, for the store's Mods tab. "Add to a game" copies the
# mod's file for that game's Minecraft version and loader into the game's mods folder.
# Games are the MCOS launcher's instances. Each release has builds.json:
#   {"mod_version": "1.2.1", "builds": [{"minecraft": "1.21.11", "loader": "fabric",
#     "files": [{"name": "multi-keybinds-1.2.1+1.21.11-fabric.jar", ...}], "modrinth_requires": ["fabric-api"]}]}
# Without it the jars' names say it: NAME-VERSION+MINECRAFT-LOADER.jar.

JAR_RE = re.compile(r"^(?P<mod>.+?)-(?P<version>[^-+]+)\+(?P<mc>[^-]+(?:-(?:pre|rc|snapshot)[^-]*)?)-(?P<loader>[a-z]+)\.jar$")
LAUNCHER_DIR = os.environ.get("MCOS_LAUNCHER_DIR") or os.path.join(
    os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "mcos-launcher")
MODRINTH = "https://api.modrinth.com/v2"


def assemble_mod(item):
    release = item.get("release") or {}
    jars = [a for a in release.get("assets") or [] if a.get("name", "").endswith(".jar")]
    builds = next((a["browser_download_url"] for a in release.get("assets") or [] if a.get("name") == "builds.json"), None)
    versions = sorted({m.group("mc") for a in jars for m in [JAR_RE.match(a["name"])] if m}, key=_mc_key)
    return {"name": item["name"], "repo": item["full_name"], "description": item.get("description") or "",
            "url": item.get("html_url", ""), "cover_url": item.get("cover_url"), "mod": True,
            "tag": release.get("tag_name"), "package": None, "version": None, "asset": None,
            "author": None, "link": None, "builds_url": builds,
            "builds_json": item.get("builds_json") if item.get("builds_tag") == release.get("tag_name") else None,
            "jars": [{"name": a["name"], "url": a["browser_download_url"]} for a in jars], "minecraft": versions}


def _mc_key(version):
    return [int(p) if p.isdigit() else 0 for p in re.split(r"[.-]", version)]


def mod_builds(mod):
    """[{"minecraft", "loader", "files": [{"name", "url"}], "requires": [modrinth ids]}] of a mod's newest release."""
    urls = {j["name"]: j["url"] for j in mod.get("jars") or []}
    data = mod.get("builds_json")
    if data is None and mod.get("builds_url"):
        try:
            body = fetch(mod["builds_url"], accept="*/*")
            data = json.loads(body) if body else None
        except (StoreError, ValueError):
            data = None
    builds = []
    if isinstance(data, dict) and isinstance(data.get("builds"), list):
        for b in data["builds"]:
            if not isinstance(b, dict):
                continue
            files = [{"name": f["name"], "url": urls.get(f["name"]) or
                      f"https://github.com/{mod['repo']}/releases/download/{quote(mod['tag'] or '')}/{quote(f['name'])}"}
                     for f in b.get("files") or [] if isinstance(f, dict) and f.get("name")]
            if files and b.get("minecraft") and b.get("loader"):
                builds.append({"minecraft": str(b["minecraft"]), "loader": str(b["loader"]).lower(), "files": files,
                               "requires": [r for r in b.get("modrinth_requires") or [] if isinstance(r, str)]})
        if builds:
            return builds
    grouped = {}
    for name, url in urls.items():
        m = JAR_RE.match(name)
        if m:
            grouped.setdefault((m.group("mc"), m.group("loader")), []).append({"name": name, "url": url})
    return [{"minecraft": mc, "loader": loader, "files": files, "requires": []}
            for (mc, loader), files in grouped.items()]


def build_for(builds, minecraft, loader):
    """The build for a game, or None. (Quilt also runs Fabric mods.)"""
    loader = (loader or "").lower()
    for wanted in [loader] + (["fabric"] if loader == "quilt" else []):
        for b in builds:
            if b["minecraft"] == minecraft and b["loader"] == wanted:
                return b
    return None


def games():
    """The MCOS launcher's games: [{"name", "folder", "minecraft", "loader"}], by name."""
    found = []
    root = os.path.join(LAUNCHER_DIR, "instances")
    try:
        folders = sorted(os.listdir(root))
    except OSError:
        return []
    for folder in folders:
        path = os.path.join(root, folder)
        try:
            with open(os.path.join(path, "instance.json")) as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        launcher = data.get("launcher") or {}
        loader = ((launcher.get("loaderVersion") or {}).get("type") or "vanilla").lower()
        found.append({"name": launcher.get("name") or folder, "folder": path,
                      "minecraft": str(data.get("id") or launcher.get("minecraft") or ""), "loader": loader})
    found.sort(key=lambda g: g["name"].lower())
    return found


def _mods_record():
    data = _load_json("mods.json")
    return data if isinstance(data, dict) else {}


def mod_in_game(mod, game):
    """The mod's files the store put in that game (that are still there)."""
    files = (_mods_record().get(game["folder"]) or {}).get(mod["repo"]) or []
    return [f for f in files if os.path.exists(os.path.join(game["folder"], "mods", f))]


def _download_to(url, target):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(target + ".part", "wb") as f:
            shutil.copyfileobj(r, f, 1 << 16)
    except (urllib.error.URLError, OSError) as err:
        _drop(target + ".part")
        raise StoreError("The download didn't finish. Check the internet connection and try again.") from err
    os.replace(target + ".part", target)


def _modrinth_file(project, minecraft, loader):
    """(file name, url) of a Modrinth project's newest file for this game, or None."""
    query = urllib.parse.urlencode({"game_versions": json.dumps([minecraft]), "loaders": json.dumps([loader])})
    try:
        body = fetch(f"{MODRINTH}/project/{quote(project)}/version?{query}", accept="application/json")
        versions = json.loads(body) if body else []
    except (StoreError, ValueError):
        return None
    for version in versions or []:
        files = version.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if primary and primary.get("url") and primary.get("filename", "").endswith(".jar"):
            return primary["filename"], primary["url"]
    return None


def add_mod(mod, game, builds=None):
    """Puts the mod (and the Modrinth mods it needs) into the game's mods folder, in place of
    an older version of it. StoreError when there's no build for that game."""
    build = build_for(builds if builds is not None else mod_builds(mod), game["minecraft"], game["loader"])
    if not build:
        raise StoreError(f"{mod['name']} isn't made for Minecraft {game['minecraft']} ({game['loader']}) yet.")
    folder = os.path.join(game["folder"], "mods")
    os.makedirs(folder, exist_ok=True)
    old = mod_in_game(mod, game)
    added = []
    for f in build["files"]:
        name = os.path.basename(f["name"])
        _download_to(f["url"], os.path.join(folder, name))
        added.append(name)
    have = set(os.listdir(folder))
    for project in build["requires"]:
        found = _modrinth_file(project, game["minecraft"], "fabric" if game["loader"] == "quilt" else game["loader"])
        if found and found[0] not in have and not any(n.startswith(project + "-") for n in have):
            _download_to(found[1], os.path.join(folder, found[0]))
    for name in old:
        if name not in added:
            _drop(os.path.join(folder, name))
    record = _mods_record()
    record.setdefault(game["folder"], {})[mod["repo"]] = added
    _save_json("mods.json", record)
    return added


def remove_mod(mod, game):
    for name in mod_in_game(mod, game):
        _drop(os.path.join(game["folder"], "mods", name))
    record = _mods_record()
    (record.get(game["folder"]) or {}).pop(mod["repo"], None)
    _save_json("mods.json", record)


# ---------------------------------------------------------------------------- building from source
#
# Advanced mode's "Build from source": builds an app's newest code on this computer, for
# when a change is in but its release isn't out yet. The app's repository says how, in
# a file "mcos-build.json" at the top:
#   {
#     "deps": {"pacman": ["jdk21-openjdk"], "rpm": ["java-21-openjdk-devel"], "deb": ["openjdk-21-jdk"]},
#     "build": "packaging/mcos-build.sh"
#   }
# "deps" (installed first, with the system's tools for building packages) and "build", a
# command run in the code's folder as the player, with MCOS_SYSTEM (rpm, deb or pacman),
# MCOS_VERSION (a version just above the newest release) and MCOS_OUT (the folder it puts
# the package in). The store then installs that package.

BUILD_FILE = "mcos-build.json"
BUILD_REF = os.environ.get("MCOS_STORE_BUILD_REF") or "HEAD"  # (tests: a branch instead of the newest code)
BUILD_TOOLS = {"pacman": ["base-devel"], "rpm": ["rpm-build", "rpmdevtools"], "deb": ["dpkg-dev", "build-essential"]}


def source_repo(app):
    return app.get("release_repo") or app["repo"]


def build_recipe(app):
    """The app's mcos-build.json (newest code), or None when it can't be built here."""
    try:
        body = fetch(f"https://raw.githubusercontent.com/{source_repo(app)}/{BUILD_REF}/{BUILD_FILE}",
                     accept="*/*", fresh=True)
        data = json.loads(body) if body else None
    except (StoreError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("build"), str) or not data["build"].strip():
        return None
    return data


def build_deps(recipe, system=None):
    system = system or SYSTEM
    wanted = list(BUILD_TOOLS[system]) + [d for d in (recipe.get("deps") or {}).get(system) or []
                                          if isinstance(d, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+:@-]*", d)]
    return list(dict.fromkeys(wanted))


def build_version(app):
    """Just above the newest release, below the next one: 0.1.17-1 -> 0.1.17.202612142240."""
    base = re.sub(r"^\d+:", "", app.get("version") or "").split("-")[0] or "0.0"
    base = re.sub(r"[^A-Za-z0-9.]", ".", base)
    return f"{base}.{time.strftime('%Y%m%d%H%M')}"


def build_folder(app):
    return os.path.join(CACHE, "build", source_repo(app).replace("/", "_"))


def fetch_code(app):
    """Downloads and unpacks the newest code; returns its folder."""
    import zipfile
    folder = build_folder(app)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    archive = download_source(source_repo(app), None, os.path.join(folder, "code.zip"),
                              None if BUILD_REF == "HEAD" else f"refs/heads/{BUILD_REF}")
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            if member.filename.startswith("/") or ".." in member.filename.split("/"):
                raise StoreError("The code archive looks wrong.")
        z.extractall(os.path.join(folder, "src"))
        modes = {m.filename: (m.external_attr >> 16) & 0o777 for m in z.infolist()}
    for name, mode in modes.items():  # (zipfile drops the "can run" bit)
        if mode & 0o111:
            try:
                os.chmod(os.path.join(folder, "src", name), mode)
            except OSError:
                pass
    os.remove(archive)
    tops = os.listdir(os.path.join(folder, "src"))
    code = os.path.join(folder, "src", tops[0]) if len(tops) == 1 else os.path.join(folder, "src")
    os.makedirs(os.path.join(folder, "out"), exist_ok=True)
    return code


def built_package(app):
    """The package the build left in its out folder (for this system), or None."""
    out = os.path.join(build_folder(app), "out")
    try:
        names = sorted(os.listdir(out))
    except OSError:
        return None
    assets = [{"name": n, "browser_download_url": os.path.join(out, n)} for n in names]
    picked = pick_package(assets, package=app.get("only_package"))
    return os.path.join(out, picked[0]["name"]) if picked else None


def newest_code(app):
    """When the newest code was pushed (from github.com's feed, not the API), or None."""
    try:
        body = fetch(f"https://github.com/{source_repo(app)}/commits.atom", accept="*/*", fresh=True)
    except StoreError:
        return None
    m = re.search(rb"<updated>([^<]+)</updated>", body or b"")
    return m.group(1).decode() if m else None
