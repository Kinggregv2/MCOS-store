# SPDX-License-Identifier: GPL-3.0-or-later
"""MCOS Store: signing in to GitHub and reporting bugs.

Sign-in uses GitHub's own "device flow", the way GitHub asks desktop apps to sign in:
the store shows a short code, GitHub's sign-in page opens in the web browser, and the
player types the code there. The store never sees the password. Creating an account
also happens on GitHub's own page, in the browser.

The sign-in belongs to the "MCOS Store" GitHub App of the MCOperatingSystem
organization (CLIENT_ID below). It may only read and write issues, so a signed-in
player can report bugs and nothing else; it also lifts GitHub's 60-an-hour limit.
"""

import json
import os
import platform
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Client ID of the organization's "MCOS Store" GitHub App (device flow enabled, user
# tokens that don't expire, permission Issues: read and write). Empty: no sign-in.
CLIENT_ID = ""
_CONFIG = "/etc/mcos-store/github-client-id"

API = "https://api.github.com"
DEVICE_CODE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
SIGNUP_URL = "https://github.com/signup"
STORE_REPO = "Kinggregv2/MCOS-store"
USER_AGENT = "MCOS-Store"
KEYRING_SERVICE = "MCOS Store"
TOKEN_FILE = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")),
                          "mcos-store", "github.json")


class GitHubError(Exception):
    """Shown to the player as it is."""


def client_id():
    try:
        with open(_CONFIG) as f:
            return f.read().strip() or CLIENT_ID
    except OSError:
        return os.environ.get("MCOS_STORE_CLIENT_ID", CLIENT_ID)


def can_sign_in():
    return bool(client_id())


# ---------------------------------------------------------------------------- the saved sign-in

def _keyring():
    try:
        import keyring  # KDE Wallet (or any Secret Service) when python3-keyring is there
        keyring.get_keyring()
        return keyring
    except Exception:
        return None


def load_token():
    kr = _keyring()
    if kr:
        try:
            token = kr.get_password(KEYRING_SERVICE, "github")
            if token:
                return token
        except Exception:
            pass
    try:
        with open(TOKEN_FILE) as f:
            return json.load(f).get("token")
    except (OSError, ValueError):
        return None


def save_token(token):
    kr = _keyring()
    if kr:
        try:
            kr.set_password(KEYRING_SERVICE, "github", token)
            return
        except Exception:
            pass
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    fd = os.open(TOKEN_FILE + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"token": token}, f)
    os.replace(TOKEN_FILE + ".tmp", TOKEN_FILE)


def forget_token():
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(KEYRING_SERVICE, "github")
        except Exception:
            pass
    try:
        os.remove(TOKEN_FILE)
    except OSError:
        pass


# ---------------------------------------------------------------------------- HTTP

def _post_form(url, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as err:
        try:
            return json.load(err)
        except ValueError:
            raise GitHubError(f"GitHub answered with an error ({err.code}).") from err
    except (urllib.error.URLError, OSError) as err:
        raise GitHubError("Can't reach GitHub. Check the internet connection.") from err


def api(path, token, body=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT,
               "Authorization": "Bearer " + token, "X-GitHub-Api-Version": "2022-11-28"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as err:
        if err.code == 401:
            forget_token()
            raise GitHubError("You were signed out of GitHub. Sign in again.") from err
        if err.code == 410:
            raise GitHubError("This app's project doesn't take bug reports on GitHub.") from err
        if err.code in (403, 404):
            raise GitHubError("This app's project doesn't accept bug reports from the MCOS Store yet.") from err
        raise GitHubError(f"GitHub answered with an error ({err.code}).") from err
    except (urllib.error.URLError, OSError) as err:
        raise GitHubError("Can't reach GitHub. Check the internet connection.") from err


# ---------------------------------------------------------------------------- sign-in

def start_sign_in():
    """Asks GitHub for a code: {"user_code", "verification_uri", "device_code", "interval", "expires_in"}."""
    answer = _post_form(DEVICE_CODE_URL, {"client_id": client_id(), "scope": "public_repo"})
    if "device_code" not in answer:
        raise GitHubError(answer.get("error_description") or "GitHub didn't give a sign-in code.")
    return answer


def wait_for_sign_in(code, cancelled=lambda: False):
    """Waits while the player types the code on GitHub; returns the token, or None if cancelled."""
    interval = int(code.get("interval", 5))
    deadline = time.time() + int(code.get("expires_in", 900))
    while time.time() < deadline:
        for _ in range(interval * 10):
            if cancelled():
                return None
            time.sleep(0.1)
        answer = _post_form(TOKEN_URL, {
            "client_id": client_id(), "device_code": code["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if answer.get("access_token"):
            save_token(answer["access_token"])
            return answer["access_token"]
        error = answer.get("error")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval = int(answer.get("interval", interval + 5))
            continue
        if error == "access_denied":
            raise GitHubError("Sign-in was cancelled on GitHub.")
        if error == "expired_token":
            break
        raise GitHubError(answer.get("error_description") or f"Sign-in didn't work ({error}).")
    raise GitHubError("The code ran out of time. Try signing in again.")


def who(token):
    return api("/user", token)["login"]


# ---------------------------------------------------------------------------- bug reports

def system_info(app_name=None, app_version=None):
    lines = []
    if app_name:
        lines.append(f"- App: {app_name} {app_version or '(not installed)'}")
    try:
        with open("/etc/os-release") as f:
            info = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        lines.append("- System: " + info.get("PRETTY_NAME", "").strip('"'))
    except OSError:
        pass
    if sys.platform.startswith("linux"):
        lines.append(f"- Linux: {platform.release()} ({platform.machine()})")
    else:
        lines.append(f"- System: {platform.platform()} ({platform.machine()})")
    return "\n".join(lines)


def report_bug(token, repo, title, what_happened, expected="", app_name=None, app_version=None):
    """Opens an issue on repo ("owner/name"); returns its web address."""
    body = "**What happened**\n\n" + what_happened.strip() + "\n"
    if expected.strip():
        body += "\n**What should have happened**\n\n" + expected.strip() + "\n"
    body += "\n**Computer**\n\n" + system_info(app_name, app_version) + "\n\n_Sent from the MCOS Store._\n"
    issue = api(f"/repos/{repo}/issues", token, {"title": title.strip(), "body": body})
    return issue["html_url"]
