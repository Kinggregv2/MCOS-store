#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""For test-apt-recovery.sh: a proxy for plain http, like a cache between a computer and
Debian. Package lists come from an old day (snapshot.debian.org), files from today's server;
with --no-qemu the lists are today's and only qemu's files are missing."""

import http.server
import shutil
import sys
import urllib.error
import urllib.request

OLD = "http://snapshot.debian.org/archive/debian/20260601T000000Z/dists/"
NO_QEMU = "--no-qemu" in sys.argv


class Proxy(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = self.path
        if NO_QEMU and "/pool/main/q/qemu/" in url:
            return self.send_error(404)
        if not NO_QEMU and "/debian/dists/" in url:
            url = OLD + url.split("/debian/dists/", 1)[1]
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                self.send_response(200)
                for h in ("Content-Length", "Last-Modified"):
                    if r.headers.get(h):
                        self.send_header(h, r.headers[h])
                self.end_headers()
                shutil.copyfileobj(r, self.wfile)
        except urllib.error.HTTPError as err:
            self.send_error(err.code)

    def log_message(self, *args):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", 8765), Proxy).serve_forever()
