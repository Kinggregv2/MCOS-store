import base64
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "extension-kit"))
import mcos_store_catalog as c  # noqa: E402
import mcos_store_extensions as x  # noqa: E402
import sign  # noqa: E402


def packed(name, text):
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        z.writestr(name, text)
    return f.getvalue()


def xpi(version="1.0", ext_id="hello@mcos"):
    return packed("manifest.json", json.dumps({
        "name": "Hello", "version": version, "description": "Says hello",
        "browser_specific_settings": {"gecko": {"id": ext_id}}})) + x.SIGNED


BLENDER = packed("blender_manifest.toml", 'id = "packer"\nversion = "1.2.0"\nname = "Packer"\n'
                                          'tagline = "Packs"\nblender_version_min = "5.3.0"\n')


def item(files, name="thing"):
    return {"name": name, "full_name": "MCOperatingSystem/" + name, "description": "The repository", "html_url": "",
            "cover_url": None, "topics": [], "release": {"tag_name": "v9", "assets": [
                {"name": n, "browser_download_url": "https://github.com/x/" + n, "size": len(d)}
                for n, d in files.items()]}}


class Listing(unittest.TestCase):
    def gather(self, files):
        with mock.patch.object(c, "fetch", lambda url, **k: files[url.rsplit("/", 1)[1]]):
            return x.gather(item(files))

    def test_found_by_file(self):
        found = self.gather({"hello-1.0.xpi": xpi(), "packer-1.2.0.zip": BLENDER, "notes-1.0.zip": b"PK", "a.deb": b""})
        self.assertEqual([(e["kind"], e["id"]) for e in found["extensions"]],
                         [("browser", "hello@mcos"), ("blender", "packer")])
        apps = x.assemble(found)
        self.assertEqual([a["package"] for a in apps], ["ext:browser:hello@mcos", "ext:blender:packer"])
        self.assertEqual(apps[0]["version"], "1.0")
        self.assertEqual(len({c.key(a) for a in apps}), 2)

    def test_not_listed(self):
        unsigned = xpi()[:-len(x.SIGNED)]
        self.assertIsNone(self.gather({"hello-1.0.xpi": unsigned}))
        self.assertIsNone(self.gather({"hello-1.1.xpi": xpi("1.0")}))
        self.assertIsNone(self.gather({"hello-1.0.xpi": xpi(ext_id="../../evil")}))

    def test_platforms(self):
        release = item({f"svg-1.0.1-{p}.zip": b"" for p in ("linux_x64", "linux_arm64", "windows_x64")})["release"]
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(c, "ARCH", "aarch64"):
            self.assertEqual(x.pick(release, "blender", "svg")[0]["name"], "svg-1.0.1-linux_arm64.zip")
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsNone(x.pick(release, "blender", "svg"))

    def test_only_an_extension_is_no_app(self):
        self.assertIsNone(c.assemble(item({"packer-1.2.0.zip": BLENDER})))
        self.assertIsNotNone(c.assemble(item({"hello-1.0.xpi": b"", "app_1.0-1_all.deb": b""})))


class Browser(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        p = mock.patch.object(c, "DATA", self.dir)
        p.start()
        self.addCleanup(p.stop)

    def test_in_and_out(self):
        app = {"package": "ext:browser:hello@mcos", "extension": "browser", "asset": {"name": "f"}, "version": "1.0"}
        path = os.path.join(self.dir, "download")
        self.assertEqual(c.state(app), "install")
        with open(path, "wb") as f:
            f.write(xpi())
        x.install(app, path)
        self.assertEqual(c.state(app), "installed")
        self.assertEqual(c.state(dict(app, version="1.1")), "update")
        self.assertIn("as soon as", x.note(app["package"]))
        size = os.path.getsize(os.path.join(x.browser_folder(), "hello@mcos.xpi"))
        with open(os.path.join(x.browser_folder(), "status.json"), "w") as f:
            json.dump({"hello@mcos": {"state": "refused", "reason": "signature", "file": size}}, f)
        self.assertIn("refused", x.note(app["package"]))
        x.remove(app["package"])
        self.assertEqual(c.state(app), "install")

    def test_wrong_file(self):
        app = {"package": "ext:browser:other@mcos"}
        path = os.path.join(self.dir, "download")
        for data in (xpi(), xpi(ext_id="other@mcos")[:-len(x.SIGNED)], b"nothing"):
            with open(path, "wb") as f:
                f.write(data)
            self.assertRaises(c.StoreError, x.install, app, path)

    def test_odd_names(self):
        for package in ("ext:browser:../../x", "ext:blender:--help", "ext:other:x"):
            self.assertRaises(c.StoreError, x.remove, package)


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class Signing(unittest.TestCase):
    def test_sign(self):
        with tempfile.TemporaryDirectory() as d:
            key, cert, p12 = (os.path.join(d, n) for n in ("k", "c", "p"))
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=test",
                            "-keyout", key, "-out", cert], check=True, capture_output=True)
            subprocess.run(["openssl", "pkcs12", "-export", "-inkey", key, "-in", cert, "-passout", "pass:",
                            "-out", p12], check=True, capture_output=True)
            with open(p12, "rb") as f:
                secret = base64.b64decode(base64.b64encode(f.read()))
            plain = xpi()[:-len(x.SIGNED)]
            signed = sign.sign(plain, secret)
            self.assertTrue(signed.endswith(x.SIGNED))
            self.assertEqual(sign.sign(signed, secret), signed)  # (signing again replaces the signature)
            self.assertIsNone(zipfile.ZipFile(io.BytesIO(signed)).testzip())
            cert_size, size = struct.unpack(">II", signed[-16:-8])
            body = signed[:-(cert_size + size + 16)]
            self.assertEqual(body[:-2], plain[:-2])
            for name, data in (("s", signed[-16 - size:-16]), ("b", sign.PREFIX + body)):
                with open(os.path.join(d, name), "wb") as f:
                    f.write(data)
            pub = subprocess.run(["openssl", "x509", "-in", cert, "-pubkey", "-noout"], check=True, capture_output=True)
            with open(os.path.join(d, "pub"), "wb") as f:
                f.write(pub.stdout)
            subprocess.run(["openssl", "dgst", "-sha256", "-verify", os.path.join(d, "pub"), "-signature",
                            os.path.join(d, "s"), os.path.join(d, "b")], check=True, capture_output=True)
        self.assertRaises(ValueError, sign.unsigned, b"nope")


if __name__ == "__main__":
    unittest.main()
