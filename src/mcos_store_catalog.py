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
import json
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
API = "https://api.github.com"
USER_AGENT = "MCOS-Store"
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "mcos-store")
ARCH = os.uname().machine

COVER_RE = re.compile(r"^cover[ _-]?image(?:\.(png|jpe?g|webp|gif|bmp))?$", re.IGNORECASE)
COVER_ORDER = ["png", "jpg", "jpeg", "webp", "gif", "bmp", None]
# name, "version-release" and processor out of each kind of package's file name
PATTERNS = {
    "rpm": re.compile(r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<release>[^-]+)\.(?P<arch>[^.]+)\.rpm$"),
    "deb": re.compile(r"^(?P<name>[^_]+)_(?P<version>[^_]+?)(?:-(?P<release>[^-_]+))?_(?P<arch>[^_.]+)\.deb$"),
    "pacman": re.compile(r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<release>[^-]+)-(?P<arch>[^-.]+)"
                         r"\.pkg\.tar\.(?:zst|xz|gz)$"),
}
PACKAGE_ENDINGS = (".rpm", ".deb", ".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz")
FOR_ALL = ("noarch", "all", "any")
ARCH_ALIASES = {"x86_64": {"x86_64", "amd64"}, "aarch64": {"aarch64", "arm64"}}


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
SYSTEM = os.environ.get("MCOS_STORE_SYSTEM") or _built_for() or _system()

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


def repo_files(repo_name):
    """The repository's top folder: GitHub's list of its files."""
    listing = fetch_json(f"/repos/{ORG}/{quote(repo_name)}/contents")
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
EXTENSIONS = {"rpm": ".rpm", "deb": ".deb", "pacman": ".pkg.tar.zst"}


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
    return arch in FOR_ALL or arch in ARCH_ALIASES.get(ARCH, {ARCH})


def pick_package(assets, system=None):
    """The release's package for this system and computer: (asset, name, version), or None."""
    pattern = PATTERNS[system or SYSTEM]
    best = None
    for asset in assets or []:
        name = asset.get("name", "")
        if name.endswith(".src.rpm") or not asset.get("browser_download_url"):
            continue
        m = pattern.match(name)
        if not m or not _arch_ok(m.group("arch")):
            continue
        version = m.group("version") + (f"-{m.group('release')}" if m.group("release") else "")
        found = (asset, m.group("name"), version)
        if best is None or m.group("arch") not in FOR_ALL:  # this computer's own build first
            best = found
    return best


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


def _slim(release):
    """Only what the store needs from a release."""
    if not isinstance(release, dict):
        return None
    return {"tag_name": release.get("tag_name"),
            "assets": [{"name": a.get("name", ""), "browser_download_url": a.get("browser_download_url"),
                        "size": a.get("size", 0)} for a in release.get("assets") or []]}


def _source(data):
    source = (data or {}).get("releases")
    if isinstance(source, str) and re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", source):
        return source
    return None


def gather(repo, check_tag=True):
    """Everything GitHub knows about one repository that the store needs (an "item" of the
    app list file), or None when the repository doesn't belong in the store."""
    topics = repo.get("topics") or []
    if repo.get("archived") or repo.get("private") or HIDDEN_TOPIC in topics or MOD_TOPIC in topics:
        return None
    if repo["name"].startswith("."):  # .github: the organization's profile
        return None
    get = latest_release if check_tag else _api_release
    release = get(repo["name"])
    item = {"name": repo["name"], "full_name": repo["full_name"], "description": repo.get("description") or "",
            "html_url": repo.get("html_url", ""), "topics": topics, "release": _slim(release),
            "cover_url": None, "manifest": None, "source": None}
    if is_mod(repo, release):
        return None
    files = repo_files(repo["name"])
    packaged = any(a.get("name", "").endswith(PACKAGE_ENDINGS) for a in (release or {}).get("assets") or [])
    has_manifest = any((f.get("name") or "").lower() == MANIFEST for f in files)
    if not packaged and not has_manifest and looks_like_mod(files):
        return None  # a mod with no release yet (or one with only zips): the launcher's
    item["cover_url"] = cover_url(files)
    if not any(pick_package((release or {}).get("assets"), system) for system in PATTERNS):
        item["manifest"] = manifest(files)
        source = _source(item["manifest"])
        if source:
            item["source"] = _slim(get(None, source))
    return item


def _api_release(repo_name, full_name=None):
    return fetch_json(f"/repos/{full_name or ORG + '/' + repo_name}/releases/latest")


def assemble(item):
    """The store entry (an app) for one item of the app list, for this computer, or None."""
    if not item or is_mod(item, item.get("release")):
        return None
    app = {
        "name": item["name"],
        "repo": item["full_name"],
        "description": item.get("description") or "",
        "url": item.get("html_url", ""),
        "cover_url": item.get("cover_url"),
        "tag": None, "asset": None, "package": None, "version": None,
        "author": None, "link": None,
    }
    release = item.get("release")
    if release:
        app["tag"] = release.get("tag_name")
        picked = pick_package(release.get("assets"))
        if picked:
            asset, app["package"], app["version"] = picked
            app["asset"] = {"name": asset["name"], "url": asset["browser_download_url"],
                            "size": asset.get("size", 0)}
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
    """One store entry for a repository, or None when it doesn't belong in the store."""
    return assemble(gather(repo))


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
    picked = pick_package((release or {}).get("assets"))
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


def build_index(progress=None):
    """The app list file's contents (made by the scheduled job, signed in with its token)."""
    items = []
    repos = org_repos()
    for i, repo in enumerate(repos):
        if progress:
            progress(i, len(repos))
        try:
            item = gather(repo, check_tag=False)
        except StoreError:
            raise
        except Exception:  # one odd repository mustn't hide the others
            continue
        if item:
            items.append(item)
    items.sort(key=lambda it: it["name"].lower())
    return {"version": INDEX_VERSION, "org": ORG, "apps": items,
            "store": _slim(_api_release(None, STORE_REPO))}


def read_index():
    """The published app list file, or None when it can't be had."""
    try:
        body = fetch(INDEX_URL, accept="application/json", fresh=True)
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


def catalog(progress=None, with_store=False):
    """Every app of the organization, sorted by name (and, with with_store, the store's
    own entry). From the app list file; straight from GitHub's API only when the file
    can't be had. StoreError when neither can be read."""
    index = read_index()
    if index is not None:
        items = [it for it in index["apps"] if isinstance(it, dict)]
        store_item = {"full_name": STORE_REPO, "release": index.get("store")}
        _newer(items + [store_item])
        store_release = store_item["release"]
        apps = []
        for item in items:
            try:
                app = assemble(item)
            except Exception:
                continue
            if app:
                apps.append(app)
    else:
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
        store_release = None
    apps.sort(key=lambda a: a["name"].lower())
    if not with_store:
        return apps
    listed = any(a.get("package") == STORE_PACKAGE for a in apps)
    return apps, (None if listed else store_update(store_release))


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


def save_list(apps, store_app):
    try:
        _save_json("apps.json", {"system": SYSTEM, "apps": apps, "store": store_app, "time": time.time()})
    except OSError:
        pass


def saved_list():
    """(apps, store entry, when) as last loaded, or None."""
    data = _load_json("apps.json")
    if not isinstance(data, dict) or data.get("system") != SYSTEM or not isinstance(data.get("apps"), list):
        return None
    apps = [a for a in data["apps"] if isinstance(a, dict) and a.get("repo") and a.get("name")]
    store = data.get("store") if isinstance(data.get("store"), dict) else None
    return apps, store, data.get("time", 0)


def remember_installed(app):
    known = [a for a in (_load_json("installed.json") or []) if isinstance(a, dict) and a.get("repo") != app["repo"]]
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

def installed_version(package):
    """The installed package's version ("version-release"), or None."""
    if not package:
        return None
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
    return "update" if compare_evr(app["version"], have) > 0 else "installed"


def launchers(package):
    """The app menu entries the package brings (.desktop files)."""
    cmd = {"rpm": ["rpm", "-ql", "--", package], "deb": ["dpkg", "-L", "--", package],
           "pacman": ["pacman", "-Qlq", "--", package]}[SYSTEM]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return []
    return [line for line in r.stdout.splitlines()
            if line.startswith("/usr/share/applications/") and line.endswith(".desktop")]


def download(app, progress=None):
    """Downloads the app's package into the cache; returns its path."""
    asset = app["asset"]
    folder = os.path.join(CACHE, "downloads", app["package"])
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
    except urllib.error.HTTPError as err:
        raise StoreError(f"The download didn't work (GitHub answered {err.code}). Try again in a few minutes.") from err
    except (urllib.error.URLError, OSError) as err:
        raise StoreError("The download didn't finish. Check the internet connection and try again.") from err
    os.replace(target + ".part", target)
    # Where it came from, like a browser would note it: MC-OS Update reads this to keep
    # the app updated from the same GitHub project (mcos-github-apps remember).
    try:
        os.setxattr(target, "user.xdg.origin.url", asset["url"].encode())
    except OSError:
        pass
    return target


def download_source(repo, tag, target):
    """Saves the repository's source code (of release tag, or the newest code) as a .zip."""
    ref = f"refs/tags/{quote(tag)}" if tag else "HEAD"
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
        raise StoreError("The download didn't finish. Check the internet connection and try again.") from err
    os.replace(target + ".part", target)
    return target


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass
