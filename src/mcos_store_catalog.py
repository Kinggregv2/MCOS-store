# SPDX-License-Identifier: GPL-3.0-or-later
"""MCOS Store catalog: the apps of the MCOperatingSystem GitHub organization.

Every repository of the organization is one store entry:
  name         the repository's name
  description  the repository's description
  cover        the file named "cover image" in the repository's code (top folder;
               "cover image.png", ".jpg", ".jpeg", ".webp", also cover-image / cover_image)
  download     the .rpm of the repository's newest release (for this computer, or noarch)

Repositories that are Minecraft mods (topic "minecraft-mod", or a newest release with
.jar files and no .rpm) belong to the MCOS launcher and are left out here. The topic
"mcos-hidden" leaves a repository out of both.

No Qt in here, so it can be tested on its own.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import quote

ORG = "MCOperatingSystem"
API = "https://api.github.com"
USER_AGENT = "MCOS-Store"
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "mcos-store")
ARCH = os.uname().machine

COVER_RE = re.compile(r"^cover[ _-]?image(?:\.(png|jpe?g|webp|gif|bmp))?$", re.IGNORECASE)
COVER_ORDER = ["png", "jpg", "jpeg", "webp", "gif", "bmp", None]
RPM_RE = re.compile(r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<release>[^-]+)\.(?P<arch>[^.]+)\.rpm$")
ARCH_ALIASES = {"x86_64": {"x86_64", "amd64"}, "aarch64": {"aarch64", "arm64"}}

MOD_TOPIC = "minecraft-mod"
HIDDEN_TOPIC = "mcos-hidden"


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


def fetch(url, accept="application/vnd.github+json"):
    """The body behind url (bytes), or None for "not found".

    Answers are kept with their ETag: asking again costs GitHub nothing when nothing
    changed, and the store still opens offline or after GitHub's limit, from what it saw last.
    """
    global token
    meta, body = _read_cache(url)
    if meta is not None and not fresh_only and time.time() - meta.get("time", 0) < MAX_AGE:
        return None if meta.get("missing") else body
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    if token and url.startswith(API):
        headers["Authorization"] = "Bearer " + token
    if meta and meta.get("etag"):
        headers["If-None-Match"] = meta["etag"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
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
            return fetch(url, accept)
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


def fetch_json(path):
    body = fetch(API + path)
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
    return repos


def latest_release(repo_name):
    return fetch_json(f"/repos/{ORG}/{quote(repo_name)}/releases/latest")


def cover_url(repo_name):
    """The download link of the repository's "cover image" file, or None."""
    listing = fetch_json(f"/repos/{ORG}/{quote(repo_name)}/contents/")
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
    return arch == "noarch" or arch in ARCH_ALIASES.get(ARCH, {ARCH})


def pick_rpm(assets):
    """The release's .rpm for this computer: (asset, name, "version-release"), or None."""
    best = None
    for asset in assets or []:
        name = asset.get("name", "")
        if name.endswith(".src.rpm") or not asset.get("browser_download_url"):
            continue
        m = RPM_RE.match(name)
        if not m or not _arch_ok(m.group("arch")):
            continue
        found = (asset, m.group("name"), f"{m.group('version')}-{m.group('release')}")
        if best is None or m.group("arch") != "noarch":  # this computer's own build first
            best = found
    return best


def is_mod(repo, release):
    if MOD_TOPIC in (repo.get("topics") or []):
        return True
    names = [a.get("name", "") for a in (release or {}).get("assets", [])]
    return any(n.endswith(".jar") for n in names) and not any(n.endswith(".rpm") for n in names)


def entry(repo):
    """One store entry for a repository, or None when it doesn't belong in the store."""
    topics = repo.get("topics") or []
    if repo.get("archived") or repo.get("private") or HIDDEN_TOPIC in topics or MOD_TOPIC in topics:
        return None
    if repo["name"].startswith("."):  # .github: the organization's profile
        return None
    release = latest_release(repo["name"])
    if is_mod(repo, release):
        return None
    app = {
        "name": repo["name"],
        "repo": repo["full_name"],
        "description": repo.get("description") or "",
        "url": repo.get("html_url", ""),
        "cover_url": cover_url(repo["name"]),
        "tag": None, "asset": None, "rpm": None, "version": None,
    }
    if release:
        app["tag"] = release.get("tag_name")
        picked = pick_rpm(release.get("assets"))
        if picked:
            asset, app["rpm"], app["version"] = picked
            app["asset"] = {"name": asset["name"], "url": asset["browser_download_url"],
                            "size": asset.get("size", 0)}
    return app


def catalog(progress=None):
    """Every app of the organization, sorted by name."""
    repos = org_repos()
    apps = []
    for i, repo in enumerate(repos):
        if progress:
            progress(i, len(repos))
        try:
            app = entry(repo)
        except StoreError:
            raise
        except Exception:  # one odd repository mustn't hide the others
            continue
        if app:
            apps.append(app)
    apps.sort(key=lambda a: a["name"].lower())
    return apps


# ---------------------------------------------------------------------------- this computer

def installed_version(rpm_name):
    """"version-release" of the installed package, or None."""
    if not rpm_name:
        return None
    try:
        r = subprocess.run(["rpm", "-q", "--qf", "%{VERSION}-%{RELEASE}", "--", rpm_name],
                           capture_output=True, text=True)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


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


def compare_evr(a, b):
    """Compares two "version-release" strings."""
    va, _, ra = a.partition("-")
    vb, _, rb = b.partition("-")
    return rpmvercmp(va, vb) or rpmvercmp(ra, rb)


def state(app):
    """"unavailable", "install", "update" or "installed"."""
    if not app.get("asset"):
        return "unavailable"
    have = installed_version(app["rpm"])
    if have is None:
        return "install"
    return "update" if compare_evr(app["version"], have) > 0 else "installed"


def launchers(rpm_name):
    """The app menu entries the package brings (.desktop files)."""
    try:
        r = subprocess.run(["rpm", "-ql", "--", rpm_name], capture_output=True, text=True)
    except OSError:
        return []
    return [line for line in r.stdout.splitlines()
            if line.startswith("/usr/share/applications/") and line.endswith(".desktop")]


def download(app, progress=None):
    """Downloads the app's .rpm into the cache; returns its path."""
    asset = app["asset"]
    folder = os.path.join(CACHE, "downloads", app["rpm"])
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    target = os.path.join(folder, os.path.basename(asset["name"]))
    req = urllib.request.Request(asset["url"], headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(target + ".part", "wb") as f:
            total = int(r.headers.get("Content-Length") or asset.get("size") or 0)
            done = 0
            while True:
                block = r.read(1 << 16)
                if not block:
                    break
                f.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
    except (urllib.error.URLError, OSError) as err:
        raise StoreError(f"The download didn't finish ({err}).") from err
    os.replace(target + ".part", target)
    # Where it came from, like a browser would note it: MC-OS Update reads this to keep
    # the app updated from the same GitHub project (mcos-github-apps remember).
    try:
        os.setxattr(target, "user.xdg.origin.url", asset["url"].encode())
    except OSError:
        pass
    return target
