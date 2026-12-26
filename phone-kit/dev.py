#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs an MCOS phone app in a computer's browser, with the same screens and the same Python:
    python3 phone-kit/dev.py path/to/phone [port]        (then http://localhost:8765)"""
import importlib, json, mimetypes, os, queue, shutil, sys, tempfile, threading, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KIT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(sys.argv[1])
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
info = json.load(open(os.path.join(APP, "app.json")))
home = os.environ.get("PHONE_HOME") or tempfile.mkdtemp(prefix="phone-")
for d in ("files", "cache", "data", "saved"):
    os.makedirs(os.path.join(home, d), exist_ok=True)
for src, name in (info.get("data") or {}).items():
    shutil.copytree(os.path.join(APP, src), os.path.join(home, "data", name), dirs_exist_ok=True)
sys.path[:0] = [APP, os.path.join(KIT, "python")]
for p in info.get("python", []):
    p = os.path.join(APP, p)
    sys.path.insert(1, os.path.dirname(p.rstrip("/")))
listeners = []


class Bridge:
    def emit(self, name, value):
        for q in list(listeners):
            q.put(json.dumps([name, json.loads(value)]))

    def save(self, a):
        a = json.loads(a)
        name = a.get("name") or os.path.basename(a["path"])
        shutil.copy(a["path"], os.path.join(home, "saved", name))
        if a.get("move"):
            os.remove(a["path"])
        return json.dumps({"where": "Download/" + info["name"], "uri": "content://" + name, "name": name,
                           "mime": a.get("mime") or mimetypes.guess_type(name)[0] or "application/octet-stream"})

    def redraw(self):
        wanted.set()

    def busy(self, text, part):
        print("busy:", text, part, flush=True)


import phone  # noqa: E402
libs = os.path.join(home, "libs")        # this computer's own programs, under their names on a phone
os.makedirs(libs, exist_ok=True)
for p in ("ffmpeg", "ffprobe", "qjs"):
    if shutil.which(p):
        os.symlink(shutil.which(p), os.path.join(libs, f"lib{p}.so"))
phone._setup(*[os.path.join(home, d) for d in ("files", "cache", "data")], libs, "0.0.1", Bridge())


# ---- "scene": true: what the phone would draw with OpenGL ES behind the screens, as pictures
wanted, fresh, picture = threading.Event(), threading.Condition(), [b""]


def scene(size=(393 * 2, 852 * 2)):
    import ctypes as c, io
    from PIL import Image
    egl, gl, p, i = c.CDLL("libEGL.so.1"), c.CDLL("libGLESv2.so.2"), c.c_void_p, c.c_int
    for name in ("eglGetPlatformDisplay", "eglCreateContext", "eglCreatePbufferSurface"):
        getattr(egl, name).restype = p
    def ints(*v): return (i * len(v))(*v)
    screen = p(egl.eglGetPlatformDisplay(0x31DD, None, None))
    egl.eglInitialize(screen, None, None)
    egl.eglBindAPI(0x30A0)
    config, many = p(), i()
    egl.eglChooseConfig(screen, ints(0x3040, 0x40, 0x3033, 1, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3038), c.byref(config), 1, c.byref(many))
    context = p(egl.eglCreateContext(screen, config, None, ints(0x3098, 3, 0x30FB, 1, 0x3038)))
    surface = p(egl.eglCreatePbufferSurface(screen, config, ints(0x3057, size[0], 0x3056, size[1], 0x3038)))
    if not egl.eglMakeCurrent(screen, surface, surface, context):
        return print("No OpenGL ES here: the scene stays empty", flush=True)
    phone._scene()
    pixels = c.create_string_buffer(size[0] * size[1] * 4)
    while True:
        wanted.clear()
        again = phone._frame(*size)
        gl.glBindFramebuffer(0x8D40, 0)
        gl.glReadPixels(0, 0, *size, 0x1908, 0x1401, pixels)
        out = io.BytesIO()
        Image.frombuffer("RGBA", size, pixels, "raw", "RGBA", 0, -1).convert("RGB").save(out, "JPEG", quality=88)
        with fresh:
            picture[0] = out.getvalue()
            fresh.notify_all()
        if not again:
            wanted.wait()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, code, body=b"", mime="application/json"):
        if isinstance(body, str):
            body = body.encode()
        rng = self.headers.get("Range")
        head = {}
        if rng and code == 200:
            a, _, b = rng.removeprefix("bytes=").partition("-")
            a, b = int(a), int(b) if b else len(body) - 1
            head["Content-Range"] = f"bytes {a}-{b}/{len(body)}"
            body, code = body[a:b + 1], 206
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in head.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path).lstrip("/")
        if path == "":
            self.send_response(302); self.send_header("Location", "/kit/index.html"); self.send_header("Content-Length", "0"); self.end_headers(); return
        if path == "__scene":
            with fresh:
                if picture[0] and u.query != "0":
                    fresh.wait(5)
                return self.answer(200, picture[0], "image/jpeg") if picture[0] else self.answer(404)
        if path == "__events":
            q = queue.Queue(); listeners.append(q)
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Connection", "close"); self.end_headers()
            try:
                while True:
                    try:
                        self.wfile.write(f"data: {q.get(timeout=5)}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(b": still here\n\n")
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                listeners.remove(q); self.close_connection = True
            return
        if path.startswith("~/"):
            try:
                got = phone._serve(path[2:], u.query)
            except Exception:
                traceback.print_exc(); got = None
            if got is None:
                return self.answer(404)
            return self.answer(200, got[2] if got[1] is None else open(got[1], "rb").read(), got[0])
        f = os.path.join(KIT, "web", path[4:]) if path.startswith("kit/") else os.path.join(APP, path)
        if not os.path.isfile(f):
            return self.answer(404)
        mime = "text/javascript" if f.endswith("js") else mimetypes.guess_type(f)[0] or "application/octet-stream"
        self.answer(200, open(f, "rb").read(), mime)

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if u.path == "/__upload":
            f = os.path.join(tempfile.mkdtemp(dir=phone.cache), q["name"])
            open(f, "wb").write(body)
            return self.answer(200, json.dumps({"path": f, "name": q["name"], "size": len(body), "mime": mimetypes.guess_type(f)[0]}))
        a = json.loads(body or b"{}")
        what = q["what"]
        if what.startswith("py:"):
            return self.answer(200, phone._call(what[3:], json.dumps(a)))
        if what == "save":
            return self.answer(200, Bridge().save(json.dumps(a)))
        if what == "allow":
            return self.answer(200, "true")
        if what == "paste":
            return self.answer(200, json.dumps(os.environ.get("PHONE_CLIPBOARD", "")))
        print("phone:", what, body.decode()[:300], flush=True)
        self.answer(200, "null")


if info.get("scene"):
    threading.Thread(target=scene, daemon=True).start()
print(f"http://localhost:{PORT}  (files in {home})", flush=True)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, address):
        if not isinstance(sys.exception(), ConnectionError):     # (the browser went away)
            super().handle_error(request, address)


Server(("127.0.0.1", PORT), Handler).serve_forever()
