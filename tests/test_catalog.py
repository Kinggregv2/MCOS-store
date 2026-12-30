import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import mcos_store_catalog as c  # noqa: E402


def asset(name):
    return {"name": name, "browser_download_url": "https://github.com/x/releases/download/v1/" + name, "size": 10}


class Versions(unittest.TestCase):
    def test_rpmvercmp(self):
        for a, b, want in [("1.0", "1.0", 0), ("1.0", "1.1", -1), ("1.10", "1.9", 1),
                           ("1.0~rc1", "1.0", -1), ("1.0^git1", "1.0", 1), ("2", "1.9.9", 1),
                           ("1.0a", "1.0", 1), ("1.a", "1.1", -1)]:
            self.assertEqual(c.rpmvercmp(a, b), want, (a, b))

    def test_evr(self):
        self.assertEqual(c.compare_evr("1.2-2.fc45", "1.2-1.fc45", "rpm"), 1)
        self.assertEqual(c.compare_evr("1.2-1.fc45", "1.10-1.fc45", "rpm"), -1)
        self.assertEqual(c.compare_evr("1:1.0-1", "2.0-1", "pacman"), 1)

    def test_deb(self):
        for a, b, want in [("1.0", "1.0", 0), ("1.0", "1.00", 0), ("1.0~rc1", "1.0", -1), ("1.10", "1.9", 1),
                           ("1.0a", "1.0", 1), ("1.0+b1", "1.0", 1), ("1.0-2", "1.0-10", -1), ("2.0", "1.9-9", 1)]:
            self.assertEqual(c.compare_evr(a, b, "deb"), want, (a, b))


class Blocked(unittest.TestCase):
    def test_blocked_app_is_left_out(self):
        d = tempfile.mkdtemp()
        item = {"name": "local-ai", "full_name": "MCOperatingSystem/local-ai", "release": None}
        with mock.patch.object(c, "BLOCK_DIR", d):
            self.assertIsNotNone(c.assemble(item))
            open(os.path.join(d, "local-ai"), "w").close()
            self.assertIsNone(c.assemble(item))
            self.assertIsNotNone(c.assemble(dict(item, name="other")))


class Assets(unittest.TestCase):
    def test_pick(self):
        with mock.patch.object(c, "ARCH", "x86_64"), mock.patch.object(c, "SYSTEM", "rpm"):
            got = c.pick_package([asset("app-1.0-1.src.rpm"), asset("app-1.0-1.aarch64.rpm"),
                              asset("app-1.0-1.noarch.rpm"), asset("app-1.0-1.x86_64.rpm")])
            self.assertEqual(got[0]["name"], "app-1.0-1.x86_64.rpm")
            self.assertEqual(got[1:], ("app", "1.0-1"))
            self.assertEqual(c.pick_package([asset("my-app-2.3-1.fc45.noarch.rpm")])[1:], ("my-app", "2.3-1.fc45"))
            self.assertIsNone(c.pick_package([asset("app-1.0-1.aarch64.rpm"), asset("app.jar")]))

    def test_pick_other_systems(self):
        assets = [asset("app-1.0-1.x86_64.rpm"), asset("app_1.0-1_amd64.deb"), asset("app_1.0-1_arm64.deb"),
                  asset("app-1.0-1-x86_64.pkg.tar.zst")]
        with mock.patch.object(c, "ARCH", "x86_64"):
            deb = c.pick_package(assets, "deb")
            self.assertEqual((deb[0]["name"],) + deb[1:], ("app_1.0-1_amd64.deb", "app", "1.0-1"))
            arch = c.pick_package(assets, "pacman")
            self.assertEqual((arch[0]["name"],) + arch[1:], ("app-1.0-1-x86_64.pkg.tar.zst", "app", "1.0-1"))
            self.assertEqual(c.pick_package([asset("tool_2.1_all.deb")], "deb")[1:], ("tool", "2.1"))
            self.assertEqual(c.pick_package([asset("tool-2.1-3-any.pkg.tar.zst")], "pacman")[1:], ("tool", "2.1-3"))

    def test_arm(self):
        assets = [asset("app-1.0-1.x86_64.rpm"), asset("app-1.0-1.aarch64.rpm"), asset("app-1.0-1.armv7hl.rpm"),
                  asset("app_1.0-1_amd64.deb"), asset("app_1.0-1_arm64.deb"),
                  asset("app-1.0-1-x86_64.pkg.tar.zst"), asset("app-1.0-1-aarch64.pkg.tar.zst")]
        for order in (assets, assets[::-1]):
            for arch, names in (
                    ("aarch64", {"rpm": "app-1.0-1.aarch64.rpm", "deb": "app_1.0-1_arm64.deb",
                                 "pacman": "app-1.0-1-aarch64.pkg.tar.zst"}),
                    ("x86_64", {"rpm": "app-1.0-1.x86_64.rpm", "deb": "app_1.0-1_amd64.deb",
                                "pacman": "app-1.0-1-x86_64.pkg.tar.zst"})):
                with mock.patch.object(c, "ARCH", arch):
                    for system, name in names.items():
                        self.assertEqual(c.pick_package(order, system)[0]["name"], name)

    def test_other_kind(self):
        with mock.patch.object(c, "ARCH", "aarch64"), mock.patch.object(c, "SYSTEM", "rpm"):
            self.assertEqual(c.other_kind([asset("app-1.0-1.x86_64.rpm")]), "Intel/AMD")
            self.assertIsNone(c.other_kind([asset("app-1.0-1.noarch.rpm")]))
            self.assertIsNone(c.other_kind([asset("app_1.0-1_amd64.deb")]))
            item = {"name": "App", "full_name": "MCOperatingSystem/App",
                    "release": {"tag_name": "v1", "assets": [asset("app-1.0-1.x86_64.rpm")]}}
            self.assertEqual(c.other_computer(c.assemble(item)), "Intel/AMD")

    def test_mod(self):
        jar = {"assets": [asset("mod-1.0+1.21-fabric.jar")]}
        self.assertTrue(c.is_mod({}, jar))
        self.assertTrue(c.is_mod({"topics": ["minecraft-mod"]}, None))
        self.assertFalse(c.is_mod({}, {"assets": [asset("a.jar"), asset("a-1-1.noarch.rpm")]}))
        self.assertFalse(c.is_mod({}, None))
        self.assertFalse(c.is_mod({}, {"assets": [asset("a.jar"), asset("a_1_all.deb")]}))


class Catalog(unittest.TestCase):
    def setUp(self):
        self.system = mock.patch.object(c, "SYSTEM", "rpm")
        self.system.start()
        self.addCleanup(self.system.stop)
        tag = mock.patch.object(c, "latest_tag", return_value=None)
        tag.start()
        self.addCleanup(tag.stop)
        repos = [
            {"name": "Cool-App", "full_name": "MCOperatingSystem/Cool-App", "description": "Does things", "topics": []},
            {"name": "some-mod", "full_name": "MCOperatingSystem/some-mod", "description": "A mod", "topics": []},
            {"name": "tagged-mod", "full_name": "MCOperatingSystem/tagged-mod", "topics": ["minecraft-mod"]},
            {"name": "secret", "full_name": "MCOperatingSystem/secret", "topics": ["mcos-hidden"]},
            {"name": ".github", "full_name": "MCOperatingSystem/.github", "topics": []},
            {"name": "old", "full_name": "MCOperatingSystem/old", "archived": True},
            {"name": "upcoming", "full_name": "MCOperatingSystem/upcoming", "description": None, "topics": []},
            {"name": "Their-Tool", "full_name": "MCOperatingSystem/Their-Tool", "description": "ARR", "topics": []},
            {"name": "Their-Pkg", "full_name": "MCOperatingSystem/Their-Pkg", "description": "ARR too", "topics": []},
            {"name": "new-mod", "full_name": "MCOperatingSystem/new-mod", "description": "Unreleased", "topics": []},
            {"name": "zip-mod", "full_name": "MCOperatingSystem/zip-mod", "description": "Zips", "topics": []},
            {"name": "mcos-launcher", "full_name": "MCOperatingSystem/mcos-launcher", "description": "Launcher", "topics": []},
            {"name": "Server-Link", "full_name": "MCOperatingSystem/Server-Link", "description": "Home servers", "topics": []},
        ]
        answers = {
            "/orgs/MCOperatingSystem/repos?type=public&sort=full_name&per_page=100&page=1": repos,
            "/repos/MCOperatingSystem/Cool-App/releases/latest":
                {"tag_name": "v1.2", "assets": [asset("cool-app-1.2-1.fc45.noarch.rpm")]},
            "/repos/MCOperatingSystem/Cool-App/contents": [
                {"name": "README.md", "type": "file", "download_url": "u/readme"},
                {"name": "Cover Image.jpg", "type": "file", "download_url": "u/cover.jpg"},
                {"name": "cover image.png", "type": "file", "download_url": "u/cover.png"},
            ],
            "/repos/MCOperatingSystem/some-mod/releases/latest": {"tag_name": "v1", "assets": [asset("m.jar")]},
            "/repos/MCOperatingSystem/some-mod/contents": [],
            "/repos/MCOperatingSystem/upcoming/releases/latest": None,
            "/repos/MCOperatingSystem/upcoming/contents": [{"name": "cover-image", "type": "file", "download_url": "u/c"}],
            "/repos/MCOperatingSystem/Their-Tool/releases/latest": None,
            "/repos/MCOperatingSystem/Their-Tool/contents": [{"name": "mcos-store.json", "type": "file", "download_url": "u/m1"}],
            "/repos/MCOperatingSystem/Their-Pkg/releases/latest": None,
            "/repos/MCOperatingSystem/Their-Pkg/contents": [{"name": "mcos-store.json", "type": "file", "download_url": "u/m2"}],
            "/repos/MCOperatingSystem/new-mod/releases/latest": None,
            "/repos/MCOperatingSystem/new-mod/contents": [{"name": "stonecutter.gradle.kts", "type": "file"}],
            "/repos/MCOperatingSystem/zip-mod/releases/latest": {"tag_name": "v1", "assets": [asset("pack.zip")]},
            "/repos/MCOperatingSystem/zip-mod/contents": [{"name": "build.gradle", "type": "file"},
                                                         {"name": "gradle.properties", "type": "file"}],
            "/repos/MCOperatingSystem/mcos-launcher/releases/latest": None,
            "/repos/MCOperatingSystem/mcos-launcher/contents": [{"name": "mcos-store.json", "type": "file", "download_url": "u/m3"}],
            "/repos/Kinggregv2/MCOS-launcher/releases/latest": {"tag_name": "v3.4", "assets": [
                asset("mcos-launcher.jar"), asset("mcos-launcher-3.4-1.x86_64.rpm"), asset("mcos-launcher_3.4_amd64.deb")]},
        }
        answers["/repos/MCOperatingSystem/Server-Link/releases/latest"] = {"tag_name": "v0.1.1", "assets": [
            asset("server-link-0.1.1-1.fc45.noarch.rpm"), asset("server-link-server-0.1.1-1.fc45.noarch.rpm"),
            asset("server-link_0.1.1-1_all.deb"), asset("server-link-server_0.1.1-1_all.deb"),
            asset("server-link-0.1.1-1-any.pkg.tar.zst"), asset("server-link-server-0.1.1-1-any.pkg.tar.zst")]}
        answers["/repos/MCOperatingSystem/Server-Link/contents"] = [
            {"name": "mcos-store.json", "type": "file", "download_url": "u/m4"}]
        files = {
            "u/m4": {"apps": {"server-link": {"name": "Server Link", "description": "Use a home server"},
                              "server-link-server": {"name": "Server Link Server", "description": "Be a home server"}}},
            "u/m1": {"author": "Someone", "link": "https://someone.example/download"},
            "u/m3": {"releases": "Kinggregv2/MCOS-launcher"},
            "u/m2": {"link": "https://maker.example/", "package": "their-pkg", "version": "2.0-1",
                     "packages": {"rpm": "https://maker.example/get?id=7", "deb": "https://maker.example/their-pkg_2.0-1_amd64.deb"}},
        }
        self.fetch = mock.patch.object(c, "fetch", side_effect=lambda url, accept=None, fresh=False: json.dumps(files[url]).encode())
        self.fetch.start()
        self.addCleanup(self.fetch.stop)
        # MC OS's own apps outside the organization
        for name in ("MC-Browser", "MCOS-media-writer"):
            answers[f"/repos/Kinggregv2/{name}"] = {"name": name, "full_name": f"Kinggregv2/{name}", "topics": []}
            answers[f"/repos/Kinggregv2/{name}/contents"] = [{"name": "README.md", "type": "file"}]
        answers["/repos/Kinggregv2/MC-Browser/releases/latest"] = {
            "tag_name": "v162.0-2", "assets": [asset("mcbrowser-162.0-1.x86_64.rpm"), asset("mcbrowser_162.0-1_amd64.deb"),
                                               asset("mcbrowser-162.0-1.en-US.linux-x86_64.tar.xz")]}
        answers["/repos/Kinggregv2/MCOS-media-writer/releases/latest"] = {
            "tag_name": "v5.3.52", "assets": [asset("mcos-mediawriter-5.3.52-1.fc45.x86_64.rpm"),
                                              asset("mcos-mediawriter-5.3.52-1-x86_64.pkg.tar.zst"),
                                              asset("mcos-mediawriter-5.3.52-windows-setup.exe")]}
        answers["/repos/Kinggregv2/MCOS-store/releases/latest"] = {
            "tag_name": "v0.2.0", "assets": [asset("mcos-store-0.2.0-1.noarch.rpm")]}
        self.patch = mock.patch.object(c, "fetch_json", side_effect=lambda p, fresh=False: answers[p])
        self.patch.start()
        self.index = mock.patch.object(c, "read_index", return_value=None)  # straight from the API
        self.index.start()
        self.addCleanup(self.index.stop)

    def tearDown(self):
        self.patch.stop()

    def test_catalog(self):
        apps = c.catalog()
        self.assertEqual([a["name"] for a in apps], ["Cool-App", "MC-Browser", "mcos-launcher", "MCOS-media-writer",
                                                     "Server Link", "Server Link Server",
                                                     "Their-Pkg", "Their-Tool"])
        cool, browser, launcher, writer, link, link_server, pkg, tool = apps  # ("upcoming" has no release yet: not shown)
        self.assertEqual((browser["repo"], browser["package"], browser["version"]),
                         ("Kinggregv2/MC-Browser", "mcbrowser", "162.0-1"))
        self.assertEqual((writer["repo"], writer["package"], writer["version"]),
                         ("Kinggregv2/MCOS-media-writer", "mcos-mediawriter", "5.3.52-1.fc45"))
        # one repository, two apps: each its own package, name, description and key
        self.assertEqual((link["package"], link["asset"]["name"], link["description"], c.key(link)),
                         ("server-link", "server-link-0.1.1-1.fc45.noarch.rpm", "Use a home server",
                          "MCOperatingSystem/Server-Link#server-link"))
        self.assertEqual((link_server["package"], link_server["asset"]["name"], link_server["repo"]),
                         ("server-link-server", "server-link-server-0.1.1-1.fc45.noarch.rpm", "MCOperatingSystem/Server-Link"))
        self.assertEqual(c.key(cool), "MCOperatingSystem/Cool-App")
        with mock.patch.object(c, "SYSTEM", "pacman"):
            arch = [a for a in c.catalog() if a["repo"].endswith("Server-Link")]
        self.assertEqual([a["asset"]["name"] for a in arch],
                         ["server-link-0.1.1-1-any.pkg.tar.zst", "server-link-server-0.1.1-1-any.pkg.tar.zst"])
        self.assertEqual((launcher["package"], launcher["version"], launcher["tag"], launcher["release_repo"]),
                         ("mcos-launcher", "3.4-1", "v3.4", "Kinggregv2/MCOS-launcher"))
        self.assertEqual(c.state(tool), "link")
        self.assertEqual((tool["author"], tool["link"]), ("Someone", "https://someone.example/download"))
        self.assertEqual((pkg["package"], pkg["version"], pkg["asset"]["name"], pkg["asset"]["url"]),
                         ("their-pkg", "2.0-1", "their-pkg.rpm", "https://maker.example/get?id=7"))
        with mock.patch.object(c, "installed_version", return_value="1.0-1"):
            self.assertEqual(c.state(pkg), "update")
        self.assertEqual(cool["cover_url"], "u/cover.png")
        self.assertEqual(cool["description"], "Does things")
        self.assertEqual((cool["package"], cool["version"], cool["tag"]), ("cool-app", "1.2-1.fc45", "v1.2"))

    def test_from_index_file(self):
        index = json.loads(json.dumps(c.build_index()))  # as published
        self.assertEqual(index["store"]["tag_name"], "v0.2.0")
        self.assertNotIn("some-mod", [it["name"] for it in index["apps"]])
        self.assertIn("some-mod", [it["name"] for it in index["mods"]])
        direct = c.catalog()
        with mock.patch.object(c, "read_index", return_value=index), \
                mock.patch.object(c, "fetch_json", side_effect=AssertionError("asked the API")):
            self.assertEqual(c.catalog(), direct)
            with mock.patch.object(c, "installed_version", return_value="0.1.9-1"):
                apps, store = c.catalog(with_store=True)
            self.assertEqual(store["version"], "0.2.0-1")
            with mock.patch.object(c, "SYSTEM", "deb"):
                launcher = [a for a in c.catalog() if a["name"] == "mcos-launcher"][0]
            self.assertEqual(launcher["asset"]["name"], "mcos-launcher_3.4_amd64.deb")

    def test_android_apps(self):
        def apk(name, digest="sha256:" + "a" * 64):
            return dict(asset(name), digest=digest, size=5)
        releases = [{"assets": [apk("mcos-updater-1.0.0.apk"), apk("mcos-updater.apk")]}, None,
                    {"assets": [apk("server-link-0.0.20.apk"), apk("server-link-0.0.20-1.fc45.noarch.rpm")]},
                    {"assets": [apk("stranger-1.0.0.apk")]},
                    {"assets": [apk("mcos-local-ai-0.0.21.apk", digest=None)]}]
        apps = c.android_apps(releases)
        self.assertEqual([(a["package"], a["version"], a["sha256"], a["size"]) for a in apps],
                         [("org.mcos.serverlink", "0.0.20", "a" * 64, 5), ("org.mcos.updater", "1.0.0", "a" * 64, 5)])
        self.assertEqual(c.build_index()["android"], [])  # (no APK in any of these releases)

    def test_app_only_for_phones(self):
        release = {"tag_name": "v0.0.1", "assets": [dict(asset("openfy-0.0.1.apk"), digest="sha256:" + "a" * 64)]}
        files = [{"name": "build.gradle.kts", "type": "file"}, {"name": "gradle.properties", "type": "file"}]
        repo = {"name": "Openfy", "full_name": "MCOperatingSystem/Openfy"}
        with mock.patch.object(c, "org_repos", return_value=[repo]), \
                mock.patch.object(c, "_api_release", side_effect=lambda name, full_name=None: release if name else None), \
                mock.patch.object(c, "latest_release", return_value=release), \
                mock.patch.object(c, "repo_files", return_value=files):
            index = c.build_index()
            self.assertIsNone(c.gather(repo))
        self.assertEqual([a["package"] for a in index["android"]], ["org.mcos.openfy"])
        self.assertEqual((index["apps"], index["mods"], index["launcher_mods"]), ([], [], []))

    def test_index_new_release_asked_once(self):
        index = json.loads(json.dumps(c.build_index()))
        newer = {"tag_name": "v1.3", "assets": [asset("cool-app-1.3-1.fc45.noarch.rpm")]}

        def tag(full_name):
            return "v1.3" if full_name.endswith("Cool-App") else None
        with mock.patch.object(c, "read_index", return_value=index), mock.patch.object(c, "latest_tag", side_effect=tag), \
                mock.patch.object(c, "fetch_json", return_value=newer) as f:
            cool = c.catalog()[0]
        self.assertEqual(f.call_count, 1)
        self.assertEqual(cool["version"], "1.3-1.fc45")

    def test_index_api_limited_keeps_file(self):
        index = json.loads(json.dumps(c.build_index()))
        with mock.patch.object(c, "read_index", return_value=index), mock.patch.object(c, "latest_tag", return_value="v9"), \
                mock.patch.object(c, "fetch_json", side_effect=c.StoreError("limit")), \
                mock.patch.object(c, "web_release", return_value=None):
            self.assertEqual(c.catalog()[0]["version"], "1.2-1.fc45")

    def test_index_api_limited_reads_web_page(self):
        index = json.loads(json.dumps(c.build_index()))
        page = {"tag_name": "v1.3", "assets": [asset("cool-app-1.3-1.fc45.noarch.rpm")]}

        def tag(full_name):
            return "v1.3" if full_name.endswith("Cool-App") else None
        with mock.patch.object(c, "read_index", return_value=index), mock.patch.object(c, "latest_tag", side_effect=tag), \
                mock.patch.object(c, "fetch_json", side_effect=c.StoreError("limit")), \
                mock.patch.object(c, "web_release", return_value=page) as w:
            self.assertEqual(c.catalog()[0]["version"], "1.3-1.fc45")
        w.assert_called_once_with("MCOperatingSystem/Cool-App", "v1.3")

    def test_state(self):
        cool = c.catalog()[0]
        with mock.patch.object(c, "installed_version", return_value=None):
            self.assertEqual(c.state(cool), "install")
        with mock.patch.object(c, "installed_version", return_value="1.1-1.fc45"):
            self.assertEqual(c.state(cool), "update")
        with mock.patch.object(c, "installed_version", return_value="1.2-1.fc45"):
            self.assertEqual(c.state(cool), "installed")


class NewRelease(unittest.TestCase):
    def test_new_tag_asks_again(self):
        calls = []

        def fetch_json(path, fresh=False):
            calls.append(fresh)
            return {"tag_name": "v0.1.4" if fresh else "v0.1.2"}
        with mock.patch.object(c, "fetch_json", side_effect=fetch_json), \
                mock.patch.object(c, "latest_tag", return_value="v0.1.4"):
            self.assertEqual(c.latest_release("seed-map")["tag_name"], "v0.1.4")
        self.assertEqual(calls, [False, True])

    def test_same_tag_uses_cache(self):
        with mock.patch.object(c, "fetch_json", return_value={"tag_name": "v1"}) as f, \
                mock.patch.object(c, "latest_tag", return_value="v1"):
            c.latest_release("x")
        self.assertEqual(f.call_count, 1)

    def test_store_update(self):
        rel = {"tag_name": "v0.1.5", "assets": [asset("mcos-store-0.1.5-1-any.pkg.tar.zst")]}
        with mock.patch.object(c, "latest_release", return_value=rel), mock.patch.object(c, "SYSTEM", "pacman"):
            with mock.patch.object(c, "installed_version", return_value="0.1.3-1"):
                self.assertEqual(c.store_update()["version"], "0.1.5-1")
                self.assertEqual(c.state(c.store_update()), "update")
            with mock.patch.object(c, "installed_version", return_value="0.1.5-1"):
                self.assertEqual(c.state(c.store_update()), "installed")
            with mock.patch.object(c, "installed_version", return_value=None):
                self.assertIsNone(c.store_update())


class Refresh(unittest.TestCase):
    def test_refresh_app_takes_newest(self):
        app = {"repo": "MCOperatingSystem/seed-map", "package": "seed-map", "version": "0.1.2-1", "tag": "v0.1.2",
               "asset": {"name": "seed-map-0.1.2-1-x86_64.pkg.tar.zst", "url": "https://github.com/a", "size": 1}}
        rel = {"tag_name": "v0.1.4", "assets": [asset("seed-map-0.1.4-1-x86_64.pkg.tar.zst")]}
        with mock.patch.object(c, "fetch_json", return_value=rel) as f, mock.patch.object(c, "SYSTEM", "pacman"), \
                mock.patch.object(c, "ARCH", "x86_64"):
            c.refresh_app(app)
        self.assertEqual(f.call_args.kwargs, {"fresh": True})
        self.assertEqual((app["version"], app["tag"], app["asset"]["name"]),
                         ("0.1.4-1", "v0.1.4", "seed-map-0.1.4-1-x86_64.pkg.tar.zst"))


class BuiltFor(unittest.TestCase):
    def test_package_kind_file_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "system"), "w") as f:
                f.write("pacman\n")
            with mock.patch.object(c, "__file__", os.path.join(tmp, "mcos_store_catalog.py")):
                self.assertEqual(c._built_for(), "pacman")
            with open(os.path.join(tmp, "system"), "w") as f:
                f.write("nonsense")
            with mock.patch.object(c, "__file__", os.path.join(tmp, "mcos_store_catalog.py")):
                self.assertIsNone(c._built_for())


class Mods(unittest.TestCase):
    def mod(self):
        item = {"name": "multi-keybinds", "full_name": "MCOperatingSystem/multi-keybinds", "description": "Keys",
                "release": {"tag_name": "v1.2.1", "assets": [
                    asset("multi-keybinds-1.2.1+1.21.11-fabric.jar"), asset("keybind-profiles-1.2.1+1.21.11-fabric.jar"),
                    asset("multi-keybinds-1.2.1+26.4-fabric.jar"), asset("multi-keybinds-1.2.1+1.20.1-forge.jar")]}}
        return c.assemble_mod(item)

    def test_from_jar_names(self):
        mod = self.mod()
        self.assertEqual(mod["minecraft"], ["1.20.1", "1.21.11", "26.4"])
        builds = c.mod_builds(mod)
        b = c.build_for(builds, "1.21.11", "fabric")
        self.assertEqual(sorted(f["name"] for f in b["files"]), ["keybind-profiles-1.2.1+1.21.11-fabric.jar",
                                                                 "multi-keybinds-1.2.1+1.21.11-fabric.jar"])
        self.assertEqual(c.build_for(builds, "26.4", "quilt")["loader"], "fabric")
        self.assertIsNone(c.build_for(builds, "26.4", "neoforge"))
        self.assertIsNone(c.build_for(builds, "1.19", "fabric"))

    def test_builds_json_wins(self):
        mod = self.mod()
        mod["builds_url"] = "u/builds"
        data = {"builds": [{"minecraft": "26.4", "loader": "fabric", "modrinth_requires": ["fabric-api"],
                            "files": [{"name": "multi-keybinds-1.2.1+26.4-fabric.jar"}]}]}
        with mock.patch.object(c, "fetch", return_value=json.dumps(data).encode()):
            builds = c.mod_builds(mod)
        self.assertEqual(len(builds), 1)
        self.assertEqual(builds[0]["requires"], ["fabric-api"])
        self.assertTrue(builds[0]["files"][0]["url"].startswith("https://github.com/"))

    def test_add_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "DATA", os.path.join(tmp, "data")), \
                mock.patch.object(c, "LAUNCHER_DIR", os.path.join(tmp, "launcher")):
            game_dir = os.path.join(tmp, "launcher", "instances", "MyWorld")
            os.makedirs(os.path.join(game_dir, "mods"))
            with open(os.path.join(game_dir, "instance.json"), "w") as f:
                json.dump({"id": "1.21.11", "launcher": {"name": "My World", "loaderVersion": {"type": "Fabric"}}}, f)
            game = c.games()[0]
            self.assertEqual((game["name"], game["minecraft"], game["loader"]), ("My World", "1.21.11", "fabric"))

            def fake_download(url, target):
                open(target, "w").close()
            with mock.patch.object(c, "_download_to", side_effect=fake_download), \
                    mock.patch.object(c, "_modrinth_file", return_value=("fabric-api-0.1.jar", "u")):
                mod = self.mod()
                builds = c.mod_builds(mod)
                builds[0]["requires"] = ["fabric-api"]
                old = os.path.join(game_dir, "mods", "multi-keybinds-1.2.0+1.21.11-fabric.jar")
                c.add_mod(mod, game, [dict(builds[0], files=[{"name": os.path.basename(old), "url": "u"}])])
                self.assertTrue(os.path.exists(old))
                c.add_mod(mod, game, builds)
                self.assertFalse(os.path.exists(old))  # the older version went
                self.assertEqual(len(c.mod_in_game(mod, game)), 2)
                self.assertTrue(os.path.exists(os.path.join(game_dir, "mods", "fabric-api-0.1.jar")))
                with self.assertRaises(c.StoreError):
                    c.add_mod(mod, dict(game, minecraft="1.8.9"), builds)
                c.remove_mod(mod, game)
                self.assertEqual(c.mod_in_game(mod, game), [])
                self.assertEqual(sorted(os.listdir(os.path.join(game_dir, "mods"))), ["fabric-api-0.1.jar"])


class Build(unittest.TestCase):
    def test_version_and_deps(self):
        with mock.patch.object(c.time, "strftime", return_value="202612142250"):
            v = c.build_version({"version": "0.1.17-1"})
        self.assertEqual(v, "0.1.17.202612142250")
        self.assertEqual(c.compare_evr("0.1.18-1", v + "-1", "pacman"), 1)  # the next release wins
        self.assertEqual(c.compare_evr(v + "-1", "0.1.17-1", "rpm"), 1)
        recipe = {"build": "x", "deps": {"pacman": ["jdk21-openjdk", "bad name;rm"], "rpm": ["java"]}}
        self.assertEqual(c.build_deps(recipe, "pacman"), ["base-devel", "jdk21-openjdk"])

    def test_built_package(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "CACHE", tmp), \
                mock.patch.object(c, "SYSTEM", "pacman"), mock.patch.object(c, "ARCH", "x86_64"):
            app = {"repo": "o/app"}
            self.assertIsNone(c.built_package(app))
            out = os.path.join(c.build_folder(app), "out")
            os.makedirs(out)
            for n in ("app-1.0.2026-1-x86_64.pkg.tar.zst", "app-1.0.2026-1.x86_64.rpm", "log.txt"):
                open(os.path.join(out, n), "w").close()
            self.assertTrue(c.built_package(app).endswith("app-1.0.2026-1-x86_64.pkg.tar.zst"))


class Saved(unittest.TestCase):
    def test_saved_list_and_installed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "DATA", tmp), mock.patch.object(c, "SYSTEM", "pacman"):
            self.assertIsNone(c.saved_list())
            app = {"name": "A", "repo": "o/a", "package": "a"}
            c.save_list([app], None)
            self.assertEqual(c.saved_list()[:2], ([app], None))
            c.save_list([app], None, [{"name": "M", "repo": "o/m"}])
            c.save_list([app], None)
            self.assertEqual(c.saved_list()[3], [{"name": "M", "repo": "o/m"}])
            with mock.patch.object(c, "SYSTEM", "rpm"):
                self.assertIsNone(c.saved_list())  # another kind of build: not its list
            c.remember_installed(app)
            c.remember_installed(dict(app, name="A2"))
            # two apps of one repository are both remembered
            c.remember_installed({"name": "B", "repo": "o/b", "package": "b", "key": "o/b#b"})
            c.remember_installed({"name": "B2", "repo": "o/b", "package": "b2", "key": "o/b#b2"})
            self.assertEqual(sorted(a["name"] for a in c._load_json("installed.json")), ["A2", "B", "B2"])
            with mock.patch.object(c, "installed_version", return_value="1-1"):
                self.assertEqual([a["name"] for a in c.known_installed()], ["A2", "B", "B2"])
            with mock.patch.object(c, "installed_version", return_value=None):
                self.assertEqual(c.known_installed(), [])


class Cache(unittest.TestCase):
    def test_offline_uses_cache(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "CACHE", tmp):
            c._write_cache("https://api.github.com/x", {"etag": "e", "missing": False, "time": 0}, b'{"a": 1}')
            with mock.patch("urllib.request.urlopen", side_effect=c.urllib.error.URLError("offline")):
                self.assertEqual(json.loads(c.fetch("https://api.github.com/x")), {"a": 1})
                with self.assertRaises(c.StoreError):
                    c.fetch("https://api.github.com/never-seen")

    def test_recent_answer_reused(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "CACHE", tmp):
            c._write_cache("https://api.github.com/y", {"etag": "e", "missing": False, "time": c.time.time()}, b"1")
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("asked GitHub")):
                self.assertEqual(c.fetch("https://api.github.com/y"), b"1")


class Failures(unittest.TestCase):
    def test_plain_words(self):
        cases = {
            "error: failed to commit transaction (No space left on device)": "disk is full",
            "error: failed to init transaction (unable to lock database)": "Another update",
            "E: Could not get lock /var/lib/dpkg/lock-frontend": "Another update",
            "error: failed retrieving file 'x.pkg.tar.zst' from mirror": "internet",
            "error: target not found: libfoo": "Update your system",
            "nothing provides libbar needed by app-1.0": "Update your system",
            "app: /usr/bin/app exists in filesystem": "clashes",
            "The password wasn't entered.": "password",
        }
        for output, words in cases.items():
            self.assertIn(words, c.explain_failure(output) or "", output)
        self.assertIsNone(c.explain_failure("something odd happened"))
        self.assertIsNone(c.explain_failure(""))

    def test_full_disk_download(self):
        import errno
        self.assertIn("disk is full", c._download_problem(OSError(errno.ENOSPC, "full")))
        self.assertIn("internet", c._download_problem(OSError(errno.ECONNRESET, "reset")))


if __name__ == "__main__":
    unittest.main()


class ModIndex(unittest.TestCase):
    BUILDS = b'{"builds": [{"minecraft": "26.3", "loader": "fabric", "files": [{"name": "a-1+26.3-fabric.jar"}]}]}'

    def release(self, tag):
        return {"tag_name": tag, "assets": [asset("builds.json"), asset("a-1+26.3-fabric.jar")]}

    def test_builds_json_in_index_used_without_fetching(self):
        with mock.patch.object(c, "fetch", return_value=self.BUILDS):
            data = c._builds_json(self.release("v1"))
        item = {"name": "a", "full_name": "O/a", "release": self.release("v1"), "builds_json": data,
                "builds_tag": "v1"}
        with mock.patch.object(c, "fetch", side_effect=AssertionError("fetched")):
            builds = c.mod_builds(c.assemble_mod(item))
        self.assertEqual([b["minecraft"] for b in builds], ["26.3"])

    def test_stale_builds_json_ignored(self):
        item = {"name": "a", "full_name": "O/a", "release": self.release("v2"), "builds_json": {"builds": []},
                "builds_tag": "v1"}
        self.assertIsNone(c.assemble_mod(item)["builds_json"])


class AutoUpdate(unittest.TestCase):
    def test_on_by_default_and_saved(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(c, "DATA", d):
            self.assertTrue(c.auto_update())
            c.set_auto_update(False)
            self.assertFalse(c.auto_update())
            c.set_auto_update(True)
            self.assertTrue(c.auto_update())
            with open(os.path.join(d, "settings.json"), "w") as f:
                f.write("not json")
            self.assertTrue(c.auto_update())


class Categories(unittest.TestCase):
    def test_opendex_is_for_artists(self):
        self.assertEqual(c.categories("opendex", []), ["Artist"])
        self.assertEqual(c.categories("simulated", []), ["Artist"])

    def test_topics_win_then_list_then_general(self):
        self.assertEqual(c.categories("Anything", ["mcos-artist", "mcos-minecraft"]), ["Minecraft", "Artist"])
        self.assertEqual(c.categories("WorldPainter", []), ["Minecraft"])
        self.assertEqual(c.categories("local-ai"), ["General"])
        self.assertEqual(c.categories("brand-new-app", ["other"]), ["General"])


class CanOpener(unittest.TestCase):
    def test_kinds_and_problems(self):
        with tempfile.TemporaryDirectory() as d:
            def make(name, data=b"x"):
                p = os.path.join(d, name)
                with open(p, "wb") as f:
                    f.write(data)
                return p
            self.assertEqual(c.file_kind(make("a-1.x86_64.rpm")), "rpm")
            self.assertEqual(c.file_kind(make("a_1_amd64.deb")), "deb")
            self.assertEqual(c.file_kind(make("a-1-1-x86_64.pkg.tar.zst")), "pacman")
            self.assertEqual(c.file_kind(make("Thing.AppImage")), "appimage")
            self.assertEqual(c.file_kind(make("thing", b"\x7fELF\x02\x01\x01\x00AI\x02")), "appimage")
            self.assertEqual(c.file_kind(make("org.x.flatpakref")), "flatpakref")
            self.assertIsNone(c.file_kind(make("notes.txt")))
            with mock.patch.object(c, "SYSTEM", "pacman"):
                self.assertIn("Arch", c.file_problem(make("b_1_amd64.deb")))
                self.assertIsNone(c.file_problem(make("b-1-1-any.pkg.tar.zst")))
                self.assertIn("doesn't know", c.file_problem(make("notes.txt")))

    def test_appimage_gets_menu_entry(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "Cool_Tool-1.2.3-x86_64.AppImage")
            with open(src, "wb") as f:
                f.write(b"\x7fELF")
            with mock.patch.object(c, "APPIMAGES", os.path.join(d, "Applications")), \
                    mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(d, "share")}):
                program, desktop = c.install_appimage(src)
            self.assertTrue(os.access(program, os.X_OK))
            with open(desktop) as f:
                text = f.read()
            self.assertIn("Name=Cool Tool", text)
            self.assertIn(program, text)
