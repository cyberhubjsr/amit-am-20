"""Download the latest rendered batch output/ from Google Drive for YouTube upload.

Reads from:
  WiseBuyerOutputs/<round>/<channel>_<timestamp>_BDT/output/
"""
from __future__ import annotations

import argparse
import io
import os
import sys
from pathlib import Path

from googleapiclient.http import MediaIoBaseDownload

from upload_drive import get_drive_service


def _drive_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _find_folder(svc, name: str, parent_id: str | None = None) -> dict | None:
    q = f"name = '{_drive_quote(name)}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    res = svc.files().list(q=q, fields="files(id, name, createdTime, modifiedTime)", orderBy="modifiedTime desc", pageSize=10).execute()
    files = res.get("files", [])
    return files[0] if files else None


def _find_latest_channel_folder(svc, round_id: str, channel: str, exact_folder: str | None = None) -> dict:
    q = f"'{round_id}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if exact_folder:
        q += f" and name = '{_drive_quote(exact_folder)}'"
    else:
        q += f" and name contains '{_drive_quote(channel + '_')}'"
    res = svc.files().list(
        q=q,
        fields="files(id, name, createdTime, modifiedTime)",
        orderBy="createdTime desc",
        pageSize=50,
    ).execute()
    files = [f for f in res.get("files", []) if f["name"].startswith(f"{channel}_") or (exact_folder and f["name"] == exact_folder)]
    if not files:
        raise FileNotFoundError(f"No Drive folder found for channel='{channel}' under round folder id={round_id}")
    return files[0]


def _download_file(svc, file_id: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = svc.files().get_media(fileId=file_id)
    with io.FileIO(str(dest), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req, chunksize=8 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def _download_tree(svc, folder_id: str, dest_dir: Path) -> int:
    count = 0
    page_token = None
    while True:
        res = svc.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="nextPageToken, files(id, name, mimeType)",
            pageSize=100,
            pageToken=page_token,
        ).execute()
        for item in res.get("files", []):
            name = item["name"]
            if item["mimeType"] == "application/vnd.google-apps.folder":
                count += _download_tree(svc, item["id"], dest_dir / name)
            else:
                _download_file(svc, item["id"], dest_dir / name)
                count += 1
        page_token = res.get("nextPageToken")
        if not page_token:
            break
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--round", dest="round_name", required=True, help="e.g. round11_ready")
    parser.add_argument("--channel", required=True, help="wisebuyer | desktech | homelab | gearlab")
    parser.add_argument("--folder", default="", help="Optional exact Drive subfolder name")
    parser.add_argument("--token", type=Path, default=Path("drive_token.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("output"))
    args = parser.parse_args()

    if not args.token.exists() and os.environ.get("DRIVE_TOKEN_JSON"):
        args.token.write_text(os.environ["DRIVE_TOKEN_JSON"], encoding="utf-8")

    svc = get_drive_service(args.token)
    root = _find_folder(svc, "WiseBuyerOutputs")
    if not root:
        raise FileNotFoundError("Drive root folder 'WiseBuyerOutputs' not found.")
    round_folder = _find_folder(svc, args.round_name, root["id"])
    if not round_folder:
        raise FileNotFoundError(f"Drive round folder 'WiseBuyerOutputs/{args.round_name}' not found.")

    batch_folder = _find_latest_channel_folder(svc, round_folder["id"], args.channel, args.folder.strip() or None)
    print(f">>> Using Drive batch: WiseBuyerOutputs/{args.round_name}/{batch_folder['name']}", flush=True)

    output_node = _find_folder(svc, "output", batch_folder["id"])
    if not output_node:
        raise FileNotFoundError(f"Missing output/ folder inside Drive batch {batch_folder['name']}")

    downloaded = _download_tree(svc, output_node["id"], args.out_dir)
    print(f">>> Downloaded {downloaded} files into {args.out_dir}/", flush=True)

    # Pull products.json from source/ if present so Drive SEO/links match exact render
    source_node = _find_folder(svc, "source", batch_folder["id"])
    if source_node:
        res = svc.files().list(
            q=f"'{source_node['id']}' in parents and name = 'products.json' and trashed = false",
            fields="files(id, name)",
            pageSize=5,
        ).execute()
        files = res.get("files", [])
        if files:
            _download_file(svc, files[0]["id"], Path("products.json"))
            print(">>> Downloaded source/products.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
