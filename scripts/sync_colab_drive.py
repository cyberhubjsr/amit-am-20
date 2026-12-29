"""Sync WiseBuyerStudio_Auto/ to a dedicated Colab Gmail Google Drive account.

Uses drive_token_colab.json so the main drive_token.json is NEVER touched.

Usage:
  python scripts/sync_colab_drive.py --auth     # Sign in with your separate Colab Gmail
  python scripts/sync_colab_drive.py --upload   # Upload/update WiseBuyerStudio_Auto/
"""
from __future__ import annotations

import argparse
import mimetypes
import sys
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
TOKEN_PATH = Path("drive_token_colab.json")
SECRETS_PATH = Path("client_secrets.json")
LOCAL_ROOT = Path("WiseBuyerStudio")
DRIVE_ROOT_NAME = "WiseBuyerStudio_Auto"


def auth_colab_gmail(no_browser: bool = False) -> int:
    if not SECRETS_PATH.exists():
        print(f"ERROR: Missing {SECRETS_PATH}", flush=True)
        return 1
    flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS_PATH), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=not no_browser, timeout_seconds=600)
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    svc = build("drive", "v3", credentials=creds)
    email = svc.about().get(fields="user(emailAddress)").execute()["user"].get("emailAddress", "?")
    print(f"SAVED {TOKEN_PATH} -> Google Drive: {email}", flush=True)
    return 0


def get_service():
    if not TOKEN_PATH.exists():
        raise FileNotFoundError(f"Missing {TOKEN_PATH}. Run: python scripts/sync_colab_drive.py --auth")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        except RefreshError as exc:
            raise RuntimeError(f"Token expired: {exc}. Re-run --auth") from exc
    return build("drive", "v3", credentials=creds)


def get_or_create_folder(svc, name: str, parent_id: str | None = None) -> str:
    q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    files = svc.files().list(q=q, spaces="drive", fields="files(id, name)").execute().get("files", [])
    if files:
        return files[0]["id"]
    meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    return svc.files().create(body=meta, fields="id").execute()["id"]


def upload_or_update_file(svc, local_path: Path, parent_id: str) -> str:
    q = f"name='{local_path.name}' and '{parent_id}' in parents and trashed=false"
    files = svc.files().list(q=q, spaces="drive", fields="files(id, name, size)").execute().get("files", [])
    mime = mimetypes.guess_type(str(local_path))[0] or "application/octet-stream"
    media = MediaFileUpload(str(local_path), mimetype=mime, resumable=True)
    if files:
        fid = files[0]["id"]
        svc.files().update(fileId=fid, media_body=media).execute()
        return "updated"
    meta = {"name": local_path.name, "parents": [parent_id]}
    svc.files().create(body=meta, media_body=media, fields="id").execute()
    return "uploaded"


def sync_folder() -> int:
    if not LOCAL_ROOT.exists():
        print(f"ERROR: Missing local folder {LOCAL_ROOT}", flush=True)
        return 1
    svc = get_service()
    email = svc.about().get(fields="user(emailAddress)").execute()["user"].get("emailAddress", "?")
    print(f"SYNCING {LOCAL_ROOT} -> Drive ({email}): {DRIVE_ROOT_NAME}/", flush=True)
    root_id = get_or_create_folder(svc, DRIVE_ROOT_NAME)
    folder_cache = {LOCAL_ROOT.resolve(): root_id}

    count = 0
    for p in sorted(LOCAL_ROOT.rglob("*")):
        if p.is_dir():
            if p.name == "__pycache__":
                continue
            parent_id = folder_cache.get(p.parent.resolve(), root_id)
            folder_cache[p.resolve()] = get_or_create_folder(svc, p.name, parent_id)
        elif p.is_file():
            if "__pycache__" in p.parts or p.suffix in (".pyc", ".tmp"):
                continue
            parent_id = folder_cache.get(p.parent.resolve(), root_id)
            action = upload_or_update_file(svc, p, parent_id)
            count += 1
            print(f"  [{count}] {action}: {p.relative_to(LOCAL_ROOT)}", flush=True)
    print(f"SYNC COMPLETE: {count} files synced to {DRIVE_ROOT_NAME}/", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--auth", action="store_true", help="Authenticate separate Colab Gmail")
    g.add_argument("--upload", action="store_true", help="Upload/update WiseBuyerStudio_Auto/")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if args.auth:
        return auth_colab_gmail(no_browser=args.no_browser)
    return sync_folder()


if __name__ == "__main__":
    raise SystemExit(main())
