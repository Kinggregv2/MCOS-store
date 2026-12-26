"""On Windows and Mac: reads the store's real list, installs one of its apps, finds it, and removes it.
MCOS_STORE_PROGRAM: the packed store, whose own helper does the work then."""
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "src"))
import mcos_store_catalog as catalog  # noqa: E402

desktop = catalog.desktop
program = os.environ.get("MCOS_STORE_PROGRAM")
helper = [program] if program else [sys.executable, os.path.join(here, "..", "src", "mcos-store")]


def run(*args):
    code = subprocess.run(helper + ["--helper", *args], timeout=900).returncode
    assert code == 0, (args, code)


apps = catalog.catalog()
for a in apps:
    print(f"{a['name']}: {catalog.state(a)} {(a.get('asset') or {}).get('name')} {a.get('other_computer') or ''}")
assert len(apps) > 10
ready = [a for a in apps if a["package"] in ("mcos-command-generator", "mcos-seed-map", "offline-wiki")]
assert ready, "no app for this computer in the list"
app = min(ready, key=lambda a: a["asset"]["size"])
assert catalog.state(app) == "install", catalog.state(app)
path = catalog.download(app)
run("install", path)
print("installed:", catalog.installed_version(app["package"]), catalog.launchers(app["package"]))
assert catalog.state(app) == "installed"
assert catalog.launchers(app["package"])
assert not desktop.running(app["package"])
older = dict(app, version="999.0.0")
assert catalog.state(older) == "update"
run("install", path)  # over itself, like an update
assert catalog.state(app) == "installed"
run("remove", app["package"])
assert catalog.state(app) == "install", "it's still there"
print("ok")
