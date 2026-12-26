"""Runs before the app in the Mac build (PyInstaller runtime hook)."""
import os
import runpy
import subprocess
import sys

here = sys._MEIPASS
library = os.path.join(os.path.expanduser("~"), "Library")
support = os.path.join(library, "Application Support", "MC OS")
# the app's own files: ~/Library/Application Support/MC OS and ~/Library/Caches/MC OS
for var, folder in (("XDG_CONFIG_HOME", os.path.join(support, "config")),
                    ("XDG_STATE_HOME", os.path.join(support, "state")),
                    ("XDG_DATA_HOME", os.path.join(support, "data")),
                    ("XDG_CACHE_HOME", os.path.join(library, "Caches", "MC OS"))):
    os.environ.setdefault(var, folder)
# programs that come along (ffmpeg...), then the ones from Homebrew: an app gets neither by itself
for folder in ("/usr/local/bin", "/opt/homebrew/bin", os.path.join(here, "tools")):
    if os.path.isdir(folder) and folder not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")

# "App -m MODULE ..." works like "python -m MODULE ...": how the app starts its helpers
if len(sys.argv) > 2 and sys.argv[1] == "-m":
    sys.path[:0] = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    module, sys.argv = sys.argv[2], sys.argv[2:]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    sys.exit()


def untested_note():
    """Says once, before the app's first window, that the Mac version isn't tested."""
    name = os.path.basename(sys.executable)
    seen = os.path.join(support, "untested-note", name)
    if len(sys.argv) > 1 or os.path.exists(seen):
        return
    text = (f"The Mac version of {name} is not tested.\n\n"
            "Nobody has tried it on a real Mac, so parts of it may not work. Keep a copy of anything important "
            "before you use it here.")
    try:
        subprocess.run(["osascript", "-e", "on run a", "-e",
                        'display dialog (item 1 of a) with title (item 2 of a) buttons {"OK"} default button 1 '
                        "with icon caution", "-e", "end run", text, name], capture_output=True)
        os.makedirs(os.path.dirname(seen), exist_ok=True)
        open(seen, "w").close()
    except OSError:
        pass


untested_note()
