#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Puts the MCOS signature on a browser extension (.xpi), for MC-Browser.

  sign.py FILE.xpi [OUT.xpi]     $MCOS_SIGNING_KEY: base64 of the code signing .p12 (no password)

The signature goes in the zip's comment field; mcos-signing/McosSignature.sys.mjs in the MC-Browser
repository describes it and checks it. Needs only Python and the openssl command."""

import base64
import os
import struct
import subprocess
import sys
import tempfile

MAGIC = b"MCOSSIG1"
PREFIX = b"MCOS extension signature v1\0"


def unsigned(data):
    """The .xpi with an empty comment (an MCOS signature that is there already comes off)."""
    end = data.rfind(b"PK\x05\x06")
    if not data.startswith(b"PK") or end < 0 or len(data) < end + 22:
        raise ValueError("this isn't a zip file")
    size = struct.unpack("<H", data[end + 20:end + 22])[0]
    if end + 22 + size != len(data):
        raise ValueError("this zip file is damaged")
    return data[:end + 20] + b"\0\0"


def openssl(*args, data=None):
    r = subprocess.run(["openssl", *args], input=data, capture_output=True)
    if r.returncode:
        raise ValueError("openssl: " + r.stderr.decode(errors="replace").strip())
    return r.stdout


def sign(data, p12):
    with tempfile.TemporaryDirectory() as d:  # (only this user can look in it)
        store, key, cert = (os.path.join(d, n) for n in ("key.p12", "key.pem", "cert.pem"))
        with open(store, "wb") as f:
            f.write(p12)
        openssl("pkcs12", "-in", store, "-passin", "pass:", "-nocerts", "-nodes", "-out", key)
        openssl("pkcs12", "-in", store, "-passin", "pass:", "-clcerts", "-nokeys", "-out", cert)
        der = openssl("x509", "-in", cert, "-outform", "DER")
        length = len(openssl("dgst", "-sha256", "-sign", key, data=b""))
        body = unsigned(data)[:-2] + struct.pack("<H", len(der) + length + 16)
        signature = openssl("dgst", "-sha256", "-sign", key, data=PREFIX + body)
    if b"PK\x05\x06" in der + signature:
        raise ValueError("the signature looks like the end of a zip: raise the version and sign again")
    return body + der + signature + struct.pack(">II", len(der), len(signature)) + MAGIC


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    secret = os.environ.get("MCOS_SIGNING_KEY", "").strip()
    if not secret:
        sys.exit("MCOS_SIGNING_KEY isn't set")
    with open(sys.argv[1], "rb") as f:
        data = f.read()
    try:
        signed = sign(data, base64.b64decode(secret))
    except ValueError as err:
        sys.exit(f"{sys.argv[1]} wasn't signed: {err}")
    with open(sys.argv[-1], "wb") as f:
        f.write(signed)
    print(f"signed {sys.argv[-1]}")


if __name__ == "__main__":
    main()
