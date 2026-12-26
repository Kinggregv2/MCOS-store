# SPDX-License-Identifier: GPL-3.0-or-later
"""What an MCOS phone app's Python can use. The app's own functions are in phone_app.py; the
screens call them with phone.call("name", {...}).

  phone.files, phone.cache   folders to keep things in (cache: Android may empty it)
  phone.data                 the app's data files
  phone.libs                 programs the app brought along: phone.program("ffmpeg")
  phone.java(jars, main)     starts a Java program ("programs": ["java"]) and gives its subprocess.Popen
  phone.emit(name, value)    tells the screens something: phone.on("name", value => ...)
  phone.busy(text, part)     shows a notification and keeps the app going in the background
                             (part: 0 to 1 or None); phone.busy(None) when done
  phone.save(path)           moves a finished file to where the person finds it
  phone.redraw()             draws the scene again ("scene": true, see the README)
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


def _scene():
    """The phone's graphics are ready (again: Android can take them away). Runs on the drawing thread."""
    try:
        _app().scene_start()
    except Exception:  # noqa: BLE001 (an error here would end the app)
        traceback.print_exc()


def _frame(wide, high):
    """Draws one picture; true: the next one right away."""
    try:
        return bool(_app().scene_frame(wide, high))
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return False


def redraw():
    if _bridge:
        _bridge.redraw()


_streams = None


def _stream(path):
    """An address on this phone where the player gets serve(path); only this app knows it."""
    global _streams
    import http.server
    import secrets
    import threading

    class Answer(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            word, _, rest = self.path.lstrip("/").partition("/")
            got = word == _streams[1] and _serve(urllib.parse.unquote(rest.partition("?")[0]), rest.partition("?")[2])
            if not got or not got[1]:
                self.send_error(404)
                return
            whole = os.path.getsize(got[1])
            first, last, ranged = 0, whole - 1, self.headers.get("Range", "").removeprefix("bytes=")
            if ranged:
                a, _, b = ranged.partition("-")
                first, last = (int(a), min(int(b), last) if b else last) if a else (max(0, whole - int(b)), last)
            self.send_response(206 if ranged else 200)
            for k, v in {"Content-Type": got[0], "Content-Length": last - first + 1, "Accept-Ranges": "bytes"}.items():
                self.send_header(k, str(v))
            if ranged:
                self.send_header("Content-Range", f"bytes {first}-{last}/{whole}")
            self.end_headers()
            try:
                with open(got[1], "rb") as f:
                    f.seek(first)
                    while first <= last and (part := f.read(min(1 << 18, last - first + 1))):
                        self.wfile.write(part)
                        first += len(part)
            except OSError:      # (the player jumped somewhere else)
                self.close_connection = True

    if _streams is None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        _streams = (server.server_port, secrets.token_hex(16))
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_streams[0]}/{_streams[1]}/{path}"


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


def java(jars, main, *args, memory=512, options=(), **popen):
    """Starts a Java 17 program with these .jar files; memory: the most it may use, in MB. The first time takes a few seconds."""
    import subprocess
    keep = ["-Djava.awt.headless=true", f"-Duser.home={files}", f"-Djava.io.tmpdir={cache}", f"-Xmx{memory}m", "-XX:+UseSerialGC",
            *options, "-cp", os.pathsep.join(jars), main, *args]
    if not android():
        return subprocess.Popen(["java", *keep], **popen)
    home = _java_home()
    env = {**os.environ, "JAVA_HOME": home, "LD_LIBRARY_PATH": f"{home}/lib:{home}/lib/server:{libs}"}
    if "stderr" not in popen:       # (Android throws away what programs say: it's in java.log)
        popen["stderr"] = open(os.path.join(files, "java.log"), "wb")
    return subprocess.Popen([program("javarun"), home, *keep], env=env, **popen)


def _java_home():
    import shutil
    import tarfile
    packed, home = program("jre"), os.path.join(files, "java")
    stamp, done = str(os.path.getsize(packed)), os.path.join(files, "java", ".whole")
    if os.path.exists(done) and open(done).read() == stamp:
        return home
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)
    with tarfile.open(packed, "r:xz") as t:
        t.extractall(home, filter="data")
    with open(done, "w") as f:
        f.write(stamp)
    return home


def android():
    """The app's android.content.Context, or None on a computer."""
    return _bridge.context() if _bridge and hasattr(_bridge, "context") else None
