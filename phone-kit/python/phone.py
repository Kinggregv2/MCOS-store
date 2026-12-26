# SPDX-License-Identifier: GPL-3.0-or-later
"""What an MCOS phone app's Python can use. The app's own functions are in phone_app.py; the
screens call them with phone.call("name", {...}).

  phone.files, phone.cache   folders to keep things in (cache: Android may empty it)
  phone.data                 the app's data files
  phone.libs                 programs the app brought along: phone.program("ffmpeg")
  phone.emit(name, value)    tells the screens something: phone.on("name", value => ...)
  phone.busy(text, part)     shows a notification and keeps the app going in the background
                             (part: 0 to 1 or None); phone.busy(None) when done
  phone.save(path)           moves a finished file to where the person finds it
  phone.Problem("...")       raised: the screens show just this sentence
"""

import importlib
import json
import os
import traceback
import urllib.parse

files = cache = data = libs = version = ""
_bridge = None


class Problem(Exception):
    """Something the person should read as it is."""


def _setup(files_, cache_, data_, libs_, version_, bridge):
    global files, cache, data, libs, version, _bridge
    files, cache, data, libs, version, _bridge = files_, cache_, data_, libs_, version_, bridge
    os.environ.setdefault("HOME", files)
    os.environ["TMPDIR"] = cache
    os.chdir(files)


def _app():
    return importlib.import_module("phone_app")


def _call(name, args):
    if name.startswith("_"):
        raise ValueError(name)
    try:
        return json.dumps({"ok": getattr(_app(), name)(**json.loads(args))}, ensure_ascii=False)
    except Problem as e:
        return json.dumps({"problem": str(e)}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001 (shown under "Details")
        traceback.print_exc()
        return json.dumps({"problem": "Something went wrong.", "details": f"{type(e).__name__}: {e}\n" + traceback.format_exc()[-1500:]})


def _serve(path, query):
    """(mime, file or None, bytes or None)"""
    got = _app().serve(path, dict(urllib.parse.parse_qsl(query, keep_blank_values=True)))
    if got is None:
        return None
    mime, body = got
    return [mime, body, None] if isinstance(body, str) else [mime, None, bytes(body)]


def emit(name, value=None):
    if _bridge:
        _bridge.emit(name, json.dumps(value, ensure_ascii=False))


def busy(text, part=None):
    if _bridge:
        _bridge.busy(text, -1 if part is None else int(part * 100))


def save(path, name="", mime="", move=True):
    """Puts a finished file into Movies, Pictures, Music or Download. {where, uri, mime, name}"""
    return json.loads(_bridge.save(json.dumps({"path": path, "name": name, "mime": mime, "move": move})))


def program(name):
    """A program from the app's libs folder. Android only runs files named lib*.so from there."""
    return os.path.join(libs, f"lib{name}.so")


def android():
    """The app's android.content.Context, or None on a computer."""
    return _bridge.context() if _bridge and hasattr(_bridge, "context") else None
