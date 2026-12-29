"""Standardized, preconnect-safe OAuth token renewal for all 4 YouTube channels + Google Drive.

Usage:
  python scripts/renew_token.py --channel wisebuyer   # Renew 1 channel (interactive browser OAuth)
  python scripts/renew_token.py --channel homelab
  python scripts/renew_token.py --channel gearlab
  python scripts/renew_token.py --channel desktech
  python scripts/renew_token.py --channel drive       # Renew Google Drive backup token
  python scripts/renew_token.py --check               # Silent health check for all 5 tokens (no browser)

Process guarantees:
  - Always renews ONE channel at a time so Brand Accounts are never mixed up.
  - Uses prompt="select_account consent" + access_type="offline" so the account/channel picker shows.
  - Keeps a 10-minute localhost WSGI listener alive, ignoring favicon / TCP preconnect requests until
    the real `?code=` callback arrives.
  - Verifies the authorized channel handle/title matches the target BEFORE overwriting the token file.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time
import webbrowser
import wsgiref.simple_server

import google_auth_oauthlib.flow as gflow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

YT_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.file"]

TARGETS = {
    "wisebuyer": {"file": "youtube_token.json", "handle": "@wisebuyerpicks", "match": ("wisebuyer", "wise buyer")},
    "desktech":  {"file": "youtube_token_desktech.json", "handle": "@desktechusa", "match": ("desktech", "desk tech")},
    "homelab":   {"file": "youtube_token_homelab.json", "handle": "@homelabusa", "match": ("homelab", "home lab")},
    "gearlab":   {"file": "youtube_token_gearlab.json", "handle": "@gearlabusa", "match": ("gearlab", "gear lab")},
    "drive":     {"file": "drive_token.json", "handle": "Google Drive", "match": ()},
}


def check_all_tokens() -> int:
    bad = 0
    for key, cfg in TARGETS.items():
        p = pathlib.Path(cfg["file"])
        if not p.exists():
            print(f"[{key:9s}] MISSING {cfg['file']}", flush=True)
            bad += 1
            continue
        scopes = DRIVE_SCOPES if key == "drive" else YT_SCOPES
        try:
            creds = Credentials.from_authorized_user_file(str(p), scopes)
            if not creds.valid and creds.refresh_token:
                creds.refresh(Request())
                p.write_text(creds.to_json(), encoding="utf-8")
            if key == "drive":
                about = build("drive", "v3", credentials=creds).about().get(fields="user(emailAddress)").execute()
                print(f"[{key:9s}] OK ({about['user'].get('emailAddress', '?')})", flush=True)
            else:
                sn = build("youtube", "v3", credentials=creds).channels().list(part="snippet", mine=True).execute()["items"][0]["snippet"]
                print(f"[{key:9s}] OK ({sn.get('customUrl', '?')} / {sn.get('title', '?')})", flush=True)
        except Exception as exc:
            print(f"[{key:9s}] EXPIRED/INVALID ({cfg['file']}): {exc}", flush=True)
            bad += 1
    return 1 if bad else 0


def renew_channel(channel: str, timeout_sec: int = 600, no_browser: bool = False) -> int:
    cfg = TARGETS[channel]
    scopes = DRIVE_SCOPES if channel == "drive" else YT_SCOPES
    secrets_path = pathlib.Path("client_secrets.json")
    if not secrets_path.exists():
        print("ERROR: Missing client_secrets.json in workspace root!", flush=True)
        return 1

    flow = gflow.InstalledAppFlow.from_client_secrets_file(str(secrets_path), scopes)
    wsgi_app = gflow._RedirectWSGIApp(
        f"The authentication flow for {cfg['handle']} has completed. You may close this window."
    )
    wsgiref.simple_server.WSGIServer.allow_reuse_address = True
    local_server = wsgiref.simple_server.make_server(
        "localhost", 0, wsgi_app, handler_class=gflow._WSGIRequestHandler
    )
    port = local_server.server_port
    flow.redirect_uri = f"http://localhost:{port}/"
    auth_url, _ = flow.authorization_url(access_type="offline", prompt="select_account consent")

    print(f"TARGET={channel} ({cfg['handle']})", flush=True)
    print(f"PORT={port}", flush=True)
    print(f"OAUTH_URL={auth_url}", flush=True)
    if not no_browser:
        try:
            webbrowser.open(auth_url, new=1, autoraise=True)
        except Exception:
            pass

    local_server.timeout = 5
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        local_server.handle_request()
        uri = wsgi_app.last_request_uri
        if uri and ("code=" in uri or "error=" in uri):
            break
    local_server.server_close()

    uri = wsgi_app.last_request_uri or ""
    if "error=" in uri:
        print(f"ERROR: Authorization returned error: {uri}", flush=True)
        return 1
    if "code=" not in uri:
        print(f"ERROR: Timed out after {timeout_sec}s waiting for OAuth callback.", flush=True)
        return 1

    flow.fetch_token(authorization_response=uri.replace("http://", "https://"))
    creds = flow.credentials

    if channel == "drive":
        about = build("drive", "v3", credentials=creds).about().get(fields="user(emailAddress)").execute()
        print(f"AUTHORIZED DRIVE: {about['user'].get('emailAddress', '?')}", flush=True)
    else:
        ch_info = build("youtube", "v3", credentials=creds).channels().list(part="snippet", mine=True).execute()["items"][0]
        sn = ch_info["snippet"]
        title = sn.get("title") or ""
        handle = sn.get("customUrl") or ""
        print(f"AUTHORIZED CHANNEL: title={title} | handle={handle}", flush=True)
        hay = f"{title} {handle}".lower()
        if not any(m in hay for m in cfg["match"]):
            print(f"ERROR: Wrong channel selected! Expected {cfg['handle']}. Token NOT overwritten.", flush=True)
            return 2

    out_path = pathlib.Path(cfg["file"])
    out_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"SAVED {out_path}!", flush=True)
    return 0


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description="Preconnect-safe OAuth token renewal for WiseBuyer 4 channels + Drive.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--channel", choices=list(TARGETS.keys()), help="Single channel or drive to renew")
    group.add_argument("--check", action="store_true", help="Check all 5 tokens without opening a browser")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds to wait for callback (default: 600)")
    parser.add_argument("--no-browser", action="store_true", help="Print URL only without launching browser")
    args = parser.parse_args()

    if args.check:
        return check_all_tokens()
    return renew_channel(args.channel, timeout_sec=args.timeout, no_browser=args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
