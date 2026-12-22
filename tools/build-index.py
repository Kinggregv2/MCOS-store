#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes the store's app list file (index.json) from GitHub, signed in with $GITHUB_TOKEN.

Run every few minutes by .github/workflows/index.yml, which publishes the file on the
"index" branch: the store reads it from raw.githubusercontent.com, which isn't part of
GitHub's 60-questions-an-hour limit.
"""

import json
import os
import sys
import tempfile

os.environ.setdefault("XDG_CACHE_HOME", tempfile.mkdtemp())
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import mcos_store_catalog as catalog  # noqa: E402

catalog.token = os.environ.get("GITHUB_TOKEN") or None
catalog.MAX_AGE = 0

try:
    index = catalog.build_index()
except catalog.StoreError as err:
    sys.exit(f"build-index: {err}")
if not index["apps"]:
    sys.exit("build-index: no apps found; not publishing an empty list")
# Stores that are already installed only know their own section list: send the section along as
# a topic, so a new app is in the right one without waiting for a store update.
for app in index["apps"]:
    if not any(t in catalog.CATEGORY_TOPICS for t in app.get("topics") or []):
        sections = catalog.DEFAULT_CATEGORIES.get(app["name"].lower(), [])
        app["topics"] = (app.get("topics") or []) + [
            t for t, section in catalog.CATEGORY_TOPICS.items() if section in sections]
out = sys.argv[1] if len(sys.argv) > 1 else "index.json"
with open(out, "w") as f:
    json.dump(index, f, indent=1, sort_keys=True)
    f.write("\n")
print(f"{len(index['apps'])} apps: " + ", ".join(a["name"] for a in index["apps"]))
