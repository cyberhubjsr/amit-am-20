"""Back up one complete rendered channel batch to Google Drive.

Drive layout:
  WiseBuyerOutputs/<round>/<channel>_<timestamp>_BDT/
    source/  product config, original product media, and input metadata
    output/  generated long video, Shorts, thumbnail, captions, and metadata
    audio/   TTS MP3 and SRT intermediates
    review/  quality reports, contact sheets, and backup_manifest.json

OAuth credentials and temporary/cache files are deliberately never included.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive.file", "https://www.googleapis.com/auth/drive"]
CHANNELS = {"wisebuyer", "desktech", "homelab", "gearlab"}
SOURCE_METADATA = {
    "script.json",
    "shorts_meta.json",
    "youtube_seo_and_description.md",
    "related_links.json",
}
FORBIDDEN_NAMES = {"client_secrets.json", ".env"}
FORBIDDEN_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}


def get_drive_service(token_path: Path):
    if not token_path.exists():
        raise FileNotFoundError(f"Missing Drive token: {token_path}")
    creds = Credentials.from_authorized_user_file(str(token_path))
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")
    if not creds.valid:
        raise RuntimeError("Drive token invalid or expired.")
    return build("drive", "v3", credentials=creds)


def _drive_quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def ensure_folder(svc, name: str, parent_id: str | None = None) -> str:
    q = f"name = '{_drive_quote(name)}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    res = svc.files().list(q=q, fields="files(id, name)", pageSize=20).execute()
    files = res.get("files", [])
    if files:
        return files[0]["id"]
    meta: dict = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    created = svc.files().create(body=meta, fields="id").execute()
    return created["id"]


def ensure_folder_path(svc, root_id: str, parts: tuple[str, ...], cache: dict[tuple[str, ...], str]) -> str:
    parent = root_id
    current: tuple[str, ...] = ()
    for name in parts:
        current += (name,)
        if current not in cache:
            cache[current] = ensure_folder(svc, name, parent)
        parent = cache[current]
    return parent


def upload_or_update(svc, local_path: Path, parent_id: str) -> dict:
    name = _drive_quote(local_path.name)
    q = f"name = '{name}' and '{parent_id}' in parents and trashed = false"
    res = svc.files().list(q=q, fields="files(id)", pageSize=20).execute()
    existing = res.get("files", [])
    mime = mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
    media = MediaFileUpload(str(local_path), mimetype=mime, chunksize=8 * 1024 * 1024, resumable=True)
    if existing:
        response = svc.files().update(
            fileId=existing[0]["id"], media_body=media, fields="id,size,md5Checksum"
        ).execute(num_retries=4)
    else:
        response = svc.files().create(
            body={"name": local_path.name, "parents": [parent_id]},
            media_body=media,
            fields="id,size,md5Checksum",
        ).execute(num_retries=4)
    return response


def verify_remote_file(svc, response: dict, size: int, md5: str) -> str:
    file_id = response.get("id")
    if not file_id:
        raise RuntimeError("Drive did not return a file ID")
    remote = response
    if remote.get("size") is None or not remote.get("md5Checksum"):
        remote = svc.files().get(fileId=file_id, fields="id,size,md5Checksum").execute()
    if remote.get("size") is None or int(remote["size"]) != size:
        raise RuntimeError(f"size mismatch: local={size}, Drive={remote.get('size')}")
    if not remote.get("md5Checksum") or remote["md5Checksum"].lower() != md5.lower():
        raise RuntimeError("MD5 checksum missing or mismatched after Drive upload")
    return file_id


def is_forbidden(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in FORBIDDEN_NAMES
        or name.startswith(".env")
        or "token" in name
        or "credential" in name
        or "secret" in name
        or path.suffix.lower() in FORBIDDEN_SUFFIXES
    )


def add_tree(entries: list[tuple[str, Path, Path]], section: str, root: Path,
             predicate=lambda _p: True) -> None:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink() and predicate(path) and not is_forbidden(path):
            entries.append((section, path, path.relative_to(root)))


def collect_batch_files(round_name: str, channel: str) -> list[tuple[str, Path, Path]]:
    entries: list[tuple[str, Path, Path]] = []
    source_root = Path("queue") / round_name / channel
    product_config = source_root / "products.json"
    if not source_root.is_dir() or not product_config.is_file():
        raise FileNotFoundError(f"Missing channel batch source: {source_root}")
    entries.append(("source", product_config, Path("queued_products.json")))
    effective_config = Path("products.json")
    if not effective_config.is_file():
        raise FileNotFoundError("Missing effective render configuration: products.json")
    entries.append(("source", effective_config, Path("products.json")))
    # These are the exact render-time assets (including any optional refreshes).
    add_tree(
        entries,
        "source/assets",
        Path("assets"),
        lambda p: p.name not in {"video_audit.jpg", "pre_quality_review.jpg", "audit_mapping.json"}
        and not (p.name.startswith("audit_grid") and p.suffix.lower() in {".jpg", ".jpeg", ".png"}),
    )
    source_output = source_root / "output"
    for name in sorted(SOURCE_METADATA):
        p = source_output / name
        if p.is_file() and not is_forbidden(p):
            entries.append(("source/input_metadata", p, Path(name)))

    output_root = Path("output")
    required = ("final_review_video.mp4", "thumbnail.jpg", "subtitles_us.srt", "timeline.json")
    missing = [str(output_root / name) for name in required if not (output_root / name).is_file()]
    if missing:
        raise FileNotFoundError("Missing required render output(s): " + ", ".join(missing))
    shorts = sorted((output_root / "shorts").glob("*.mp4")) if (output_root / "shorts").is_dir() else []
    if shorts:
        print(f"Found {len(shorts)} Shorts in {output_root / 'shorts'}; including in Drive backup.", flush=True)
    else:
        print("Long-Video-Only mode: 0 Shorts present; backing up long video, thumbnail, subtitles, metadata, and audio.", flush=True)
    add_tree(entries, "output", output_root)

    audio_root = Path("audio")
    timeline = json.loads((output_root / "timeline.json").read_text(encoding="utf-8"))
    current_audio: set[Path] = set()
    for section in timeline.get("sections", []):
        for field in ("audio_file", "srt_file"):
            raw = section.get(field)
            if not raw:
                continue
            path = Path(raw)
            if path.is_absolute() or ".." in path.parts or path.parts[:1] != ("audio",):
                raise ValueError(f"Unsafe path in output/timeline.json: {raw}")
            if not path.is_file():
                raise FileNotFoundError(f"Timeline references missing TTS file: {path}")
            current_audio.add(path)
    if not current_audio:
        raise FileNotFoundError("output/timeline.json contains no TTS audio/subtitle references")
    for path in sorted(current_audio):
        entries.append(("audio", path, path.relative_to(audio_root)))
    assets_root = Path("assets")
    for name in ("video_audit.jpg", "pre_quality_review.jpg", "audit_mapping.json"):
        p = assets_root / name
        if p.is_file():
            entries.append(("review", p, Path(p.name)))
    audit_grids = (
        sorted(assets_root.glob("audit_grid*.jpg"))
        + sorted(assets_root.glob("audit_grid*.jpeg"))
        + sorted(assets_root.glob("audit_grid*.png"))
    )
    for p in audit_grids:
        if p.is_file():
            entries.append(("review", p, Path(p.name)))
    reports = Path("logs")
    add_tree(entries, "review/reports", reports, lambda p: p.name.startswith("quality_gate_") and p.suffix.lower() == ".json")
    return entries


def file_hashes(path: Path) -> tuple[int, str, str]:
    sha256, md5 = hashlib.sha256(), hashlib.md5()
    size = 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            size += len(chunk)
            sha256.update(chunk)
            md5.update(chunk)
    return size, sha256.hexdigest(), md5.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--round", required=True, help="Round folder name, e.g. round10_ready")
    ap.add_argument("--channel", required=True, choices=sorted(CHANNELS))
    ap.add_argument("--token", default="drive_token_colab.json", help="Path to Drive OAuth token JSON")
    ap.add_argument("--timestamp", help="Stable folder timestamp in YYYYMMDD_HHMMSS_BDT form")
    args = ap.parse_args()
    if Path(args.round).name != args.round or args.round in {".", ".."}:
        print("DRIVE_UPLOAD_FAILED: round must be a single folder name.", flush=True)
        return 2
    timestamp = args.timestamp or datetime.now(ZoneInfo("Asia/Dhaka")).strftime("%Y%m%d_%H%M%S_BDT")
    if not re.fullmatch(r"\d{8}_\d{6}_BDT", timestamp):
        print("DRIVE_UPLOAD_FAILED: timestamp must use YYYYMMDD_HHMMSS_BDT format.", flush=True)
        return 2

    try:
        entries = collect_batch_files(args.round, args.channel)
    except Exception as exc:
        print(f"DRIVE_UPLOAD_FAILED: Cannot prepare complete batch backup ({exc})", flush=True)
        return 1

    token_path = Path(args.token)
    if not token_path.exists() and os.environ.get("DRIVE_TOKEN_JSON", "").strip():
        token_path.write_text(os.environ["DRIVE_TOKEN_JSON"], encoding="utf-8")
    if not token_path.exists():
        print("DRIVE_UPLOAD_FAILED: Drive token is required for every successful render run.", flush=True)
        return 1
    try:
        svc = get_drive_service(token_path)
    except Exception as exc:
        print(f"DRIVE_UPLOAD_FAILED: Could not authenticate Drive ({exc})", flush=True)
        return 1

    root_id = ensure_folder(svc, "WiseBuyerOutputs")
    round_id = ensure_folder(svc, args.round, root_id)
    folder_name = f"{args.channel}_{timestamp}"
    batch_id = ensure_folder(svc, folder_name, round_id)
    folder_cache: dict[tuple[str, ...], str] = {}
    manifest: dict = {
        "round": args.round,
        "channel": args.channel,
        "folder": f"WiseBuyerOutputs/{args.round}/{folder_name}",
        "created_at_bdt": timestamp,
        "files": [],
    }
    file_failures = 0
    for section, local_path, relative in entries:
        dest_parts = tuple(section.split("/")) + tuple(relative.parts[:-1])
        remote_path = "/".join((*dest_parts, relative.name))
        item = {"path": remote_path}
        try:
            parent_id = ensure_folder_path(svc, batch_id, dest_parts, folder_cache)
            size, sha256, md5 = file_hashes(local_path)
            item["size_bytes"] = size
            item["sha256"] = sha256
            response = upload_or_update(svc, local_path, parent_id)
            item["drive_file_id"] = verify_remote_file(svc, response, size, md5)
            item["status"] = "uploaded_and_verified"
            print(f"DRIVE_OK: {remote_path} ({size} bytes)", flush=True)
        except Exception as exc:
            item["status"] = "failed"
            item["error"] = str(exc)
            file_failures += 1
            print(f"DRIVE_FILE_FAILED: {remote_path}: {exc}", flush=True)
        manifest["files"].append(item)

    manifest_path = Path("logs/drive_backup_manifest.json")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest["summary"] = {
        "total": len(entries),
        "failed": file_failures,
        "uploaded": len(entries) - file_failures,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    review_id = ensure_folder_path(svc, batch_id, ("review",), folder_cache)
    manifest_failed = False
    try:
        size, _, md5 = file_hashes(manifest_path)
        response = upload_or_update(svc, manifest_path, review_id)
        verify_remote_file(svc, response, size, md5)
        print(f"DRIVE_MANIFEST: {manifest_path} -> {manifest['folder']}/review/{manifest_path.name}", flush=True)
    except Exception as exc:
        manifest_failed = True
        print(f"DRIVE_MANIFEST_FAILED: {exc}", flush=True)
    print(f"DRIVE_FOLDER: {manifest['folder']} | uploaded={len(entries) - file_failures}/{len(entries)}", flush=True)
    return 1 if file_failures or manifest_failed else 0


if __name__ == "__main__":
    sys.exit(main())
