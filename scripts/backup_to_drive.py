import argparse
import json
import re
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def get_drive_service():
    secrets_path = Path("client_secrets.json")
    if not secrets_path.exists():
        raise FileNotFoundError("Missing client_secrets.json in project root!")

    token_path = Path("drive_token.json")
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                creds = None
        if not creds or not creds.valid:
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
            creds = flow.run_local_server(port=0, timeout_seconds=300)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("drive", "v3", credentials=creds)


def get_or_create_folder(service, name: str, parent_id: str | None = None) -> str:
    q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    res = service.files().list(q=q, spaces="drive", fields="files(id, name)").execute()
    files = res.get("files", [])
    if files:
        return files[0]["id"]

    meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    folder = service.files().create(body=meta, fields="id").execute()
    return folder["id"]


def upload_file(service, local_path: Path, folder_id: str):
    import time
    q = f"name='{local_path.name}' and '{folder_id}' in parents and trashed=false"
    existing = service.files().list(q=q, spaces="drive", fields="files(id, webViewLink)").execute().get("files", [])
    if existing:
        print(f"  Already backed up: {local_path.name} -> {existing[0].get('webViewLink', existing[0]['id'])}", flush=True)
        return
    meta = {"name": local_path.name, "parents": [folder_id]}
    for attempt in range(3):
        try:
            media = MediaFileUpload(str(local_path), resumable=True)
            f = service.files().create(body=meta, media_body=media, fields="id, webViewLink").execute(num_retries=4)
            print(f"  Backed up: {local_path.name} -> {f.get('webViewLink', f['id'])}", flush=True)
            return
        except OSError as e:
            if attempt == 2:
                raise
            print(f"  Retrying Drive upload ({local_path.name}) after {e}...", flush=True)
            time.sleep(2 * (attempt + 1))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", default=None)
    args = parser.parse_args()

    products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8"))
    ch = args.channel or products_cfg.get("channel", "wisebuyer")
    niche = re.sub(r"[^A-Za-z0-9_-]+", "_", products_cfg.get("niche", "Batch")).strip("_")
    folder_name = f"{ch}_{niche}" if ch != "wisebuyer" else niche

    service = get_drive_service()
    root_id = get_or_create_folder(service, "WiseBuyerPicks_Backups")
    batch_id = get_or_create_folder(service, folder_name, root_id)

    out_dir = Path("output")
    for f in sorted(out_dir.iterdir()):
        if f.is_file():
            upload_file(service, f, batch_id)

    shorts_dir = out_dir / "shorts"
    if shorts_dir.exists():
        for sf in sorted(shorts_dir.glob("*.mp4")):
            upload_file(service, sf, batch_id)

    print(f"DRIVE_BACKUP_COMPLETE: WiseBuyerPicks_Backups/{folder_name}/", flush=True)


if __name__ == "__main__":
    main()
