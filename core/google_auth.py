"""Google sign-in for Evilyn (OAuth 'desktop app' flow with PKCE, no extra libraries).
Your Google password is never seen or stored. Evilyn gets a limited token that stays on this PC in secrets/."""
import base64
import hashlib
import http.server
import json
import os
import secrets
import time
import urllib.parse
import webbrowser

import requests

from .llm import ROOT

DIR = ROOT / "secrets"
CLIENT = DIR / "google_client.json"      # downloaded from Google Cloud Console (OAuth client type: Desktop app)
TOKEN = DIR / "google_token.json"        # created by `python google_login.py`
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
G = "https://www.googleapis.com/auth/"
SERVICES = {        # what each service needs; Evilyn only offers a tool when its scopes were granted at sign-in
    "youtube": [G + "youtube.readonly"],
    "calendar": [G + "calendar.events"],
    "gmail": [G + "gmail.readonly", G + "gmail.compose"],      # read mail + create drafts / send (sending always needs your click)
    "drive": [G + "drive.readonly"],
    "tasks": [G + "tasks"],
}
SCOPES = SERVICES["youtube"]


class GoogleError(Exception):
    pass


def _client():
    if not CLIENT.exists():
        raise GoogleError(f"Missing {CLIENT}. Create a Desktop-app OAuth client in Google Cloud Console and save its JSON there.")
    d = json.loads(CLIENT.read_text(encoding="utf-8"))
    d = d.get("installed") or d.get("web") or d
    try:
        return d["client_id"], d["client_secret"], d.get("token_uri", "https://oauth2.googleapis.com/token")
    except KeyError:
        raise GoogleError("google_client.json is not a valid OAuth client file")


def _save(tok):
    DIR.mkdir(exist_ok=True)
    TOKEN.write_text(json.dumps(tok), encoding="utf-8")
    try:
        os.chmod(TOKEN, 0o600)
    except OSError:
        pass


def signed_in():
    return CLIENT.exists() and TOKEN.exists()


def granted_scopes():
    try:
        return set(json.loads(TOKEN.read_text(encoding="utf-8")).get("scope", "").split())
    except (OSError, ValueError):
        return set()


def has_service(name):
    return name in SERVICES and set(SERVICES[name]) <= granted_scopes()


def services():
    return [n for n in SERVICES if has_service(n)]


def login(scopes=None):
    cid, secret, token_uri = _client()
    scopes = sorted(set(scopes or SCOPES) | granted_scopes())      # never drop what was already allowed
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state, box = secrets.token_urlsafe(16), {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            if "code" in q or "error" in q:
                box.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h3>Evilyn is connected. You can close this tab.</h3>" if "code" in q
                             else b"<h3>Evilyn is waiting for you to finish signing in...</h3>")

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    srv.timeout = 1
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": " ".join(scopes), "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        "include_granted_scopes": "true"})
    print("Opening your browser to sign in. If nothing opens, paste this link into it:\n\n" + url + "\n")
    webbrowser.open(url)
    deadline = time.time() + 240
    while not box and time.time() < deadline:
        srv.handle_request()
    srv.server_close()
    if "error" in box:
        raise GoogleError("Google sign-in was refused: " + box["error"])
    if "code" not in box or box.get("state") != state:
        raise GoogleError("Sign-in timed out or came back invalid. Run it again.")
    r = requests.post(token_uri, data={"code": box["code"], "client_id": cid, "client_secret": secret, "redirect_uri": redirect,
                                       "grant_type": "authorization_code", "code_verifier": verifier}, timeout=30)
    if r.status_code != 200:
        raise GoogleError(f"Token exchange failed (HTTP {r.status_code}): {r.text[:200]}")
    tok = r.json()
    if "refresh_token" not in tok:
        raise GoogleError("Google did not return a refresh token. Remove Evilyn at myaccount.google.com/permissions and sign in again.")
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    _save(tok)
    return tok.get("scope", "")


def access_token():
    if not TOKEN.exists():
        raise GoogleError("Not signed in to Google. Run: python google_login.py")
    tok = json.loads(TOKEN.read_text(encoding="utf-8"))
    if tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    cid, secret, token_uri = _client()
    r = requests.post(token_uri, data={"client_id": cid, "client_secret": secret, "refresh_token": tok.get("refresh_token", ""),
                                       "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        raise GoogleError("Google sign-in expired or was revoked. Run: python google_login.py again")
    new = r.json()
    tok.update(access_token=new["access_token"], expires_at=time.time() + new.get("expires_in", 3600) - 60)
    _save(tok)
    return tok["access_token"]


def api_request(method, url, params=None, json_body=None, raw=False):
    for attempt in (0, 1):
        r = requests.request(method, url, params=params, json=json_body, headers={"Authorization": "Bearer " + access_token()}, timeout=30)
        if r.status_code == 401 and attempt == 0:      # token rejected: force a refresh and retry once
            tok = json.loads(TOKEN.read_text(encoding="utf-8"))
            tok["expires_at"] = 0
            _save(tok)
            continue
        break
    if r.status_code not in (200, 201, 204):
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = r.text
        hint = " (is that API enabled in your Google Cloud project, was this permission granted at sign-in, or is the quota used up?)" if r.status_code == 403 else ""
        raise GoogleError(f"Google API HTTP {r.status_code}: {msg[:200]}{hint}")
    if raw:
        return r.text
    return r.json() if r.content else {}


def api_get(url, params=None):
    return api_request("GET", url, params)
