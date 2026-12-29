"""Download rendered batch assets from a Google Drive folder URL/ID for YouTube upload.

Supports two Drive folder layouts automatically:
1. Single-channel folder (contains `output/` or `final_review_video.mp4` / `products.json`).
2. Round parent folder (contains channel subfolders such as `wisebuyer`, `desktech`,
   `homelab`, `gearlab`, or `<channel>_<timestamp>_BDT`, picking the latest per channel).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from pathlib import Path

from googleapiclient.http import MediaIoBaseDownload

from upload_drive import get_drive_service

VALID_CHANNELS = ("wisebuyer", "desktech", "homelab", "gearlab")
_FOLDER_URL_RE = re.compile(
    r"(?:/folders/|[?&]id=)([A-Za-z0-9_-]{10,})|^([A-Za-z0-9_-]{10,})$"
)
_OUTPUT_FILES = {
    "final_review_video.mp4",
    "thumbnail.jpg",
    "subtitles_us.srt",
    "youtube_seo_and_description.md",
    "script.json",
    "shorts_meta.json",
    "related_links.json",
}


def extract_drive_folder_id(url_or_id: str) -> str:
    """Extract a Google Drive folder ID from a Drive URL or raw ID string."""
    raw = (url_or_id or "").strip()
    m = _FOLDER_URL_RE.search(raw)
    if not m:
        raise ValueError(
            "Invalid Google Drive folder link/ID. Paste a URL like "
            "https://drive.google.com/drive/folders/<FOLDER_ID> or the raw folder ID."
        )
    return m.group(1) or m.group(2)


def _list_children(svc, folder_id: str) -> list[dict]:
    items: list[dict] = []
    page_token = None
    while True:
        res = (
            svc.files()
            .list(
                q=f"'{folder_id}' in parents and trashed = false",
                fields="nextPageToken, files(id, name, mimeType, createdTime, modifiedTime, shortcutDetails)",
                orderBy="createdTime desc",
                pageSize=100,
                pageToken=page_token,
                supportsAllDrives=True,
                includeItemsFromAllDrives=True,
            )
            .execute()
        )
        items.extend(res.get("files", []))
        page_token = res.get("nextPageToken")
        if not page_token:
            break
    return items


def _resolve_node(svc, node: dict) -> dict:
    if node.get("mimeType") == "application/vnd.google-apps.shortcut":
        target_id = (node.get("shortcutDetails") or {}).get("targetId")
        if target_id:
            return (
                svc.files()
                .get(
                    fileId=target_id,
                    fields="id, name, mimeType, createdTime, modifiedTime",
                    supportsAllDrives=True,
                )
                .execute()
            )
    return node


def _get_folder_meta(svc, folder_id: str) -> dict:
    meta = (
        svc.files()
        .get(
            fileId=folder_id,
            fields="id, name, mimeType, parents, shortcutDetails",
            supportsAllDrives=True,
        )
        .execute()
    )
    meta = _resolve_node(svc, meta)
    if meta.get("mimeType") != "application/vnd.google-apps.folder":
        raise ValueError(
            f"Drive ID {folder_id} ('{meta.get('name')}') is not a folder (mimeType={meta.get('mimeType')})."
        )
    return meta


def _download_bytes(svc, file_id: str) -> bytes:
    buf = io.BytesIO()
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    downloader = MediaIoBaseDownload(buf, req, chunksize=8 * 1024 * 1024)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def _download_file(svc, file_id: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    with io.FileIO(str(dest), "wb") as fh:
        downloader = MediaIoBaseDownload(fh, req, chunksize=8 * 1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def _download_tree(svc, folder_id: str, dest_dir: Path) -> int:
    count = 0
    for raw in _list_children(svc, folder_id):
        item = _resolve_node(svc, raw)
        name = item["name"]
        if item["mimeType"] == "application/vnd.google-apps.folder":
            count += _download_tree(svc, item["id"], dest_dir / name)
        else:
            _download_file(svc, item["id"], dest_dir / name)
            count += 1
    return count


def _infer_channel_from_name(name: str) -> str | None:
    low = (name or "").strip().lower()
    for ch in VALID_CHANNELS:
        if low == ch or low.startswith(f"{ch}_") or low.startswith(f"{ch}-"):
            return ch
    for ch in VALID_CHANNELS:
        if ch in low:
            return ch
    return None


def _detect_channel_from_metadata(svc, meta: dict, children: list[dict]) -> str | None:
    prod_file = next((c for c in children if c["name"] == "products.json"), None)
    if not prod_file:
        source_dir = next(
            (c for c in children if c["name"] == "source" and c["mimeType"] == "application/vnd.google-apps.folder"),
            None,
        )
        if source_dir:
            prod_file = next((c for c in _list_children(svc, source_dir["id"]) if c["name"] == "products.json"), None)
    if prod_file:
        try:
            data = json.loads(_download_bytes(svc, prod_file["id"]).decode("utf-8"))
            ch = (data.get("channel") or "").strip().lower()
            if ch in VALID_CHANNELS:
                return ch
        except Exception:
            pass

    # Fallback: check script.json or youtube_seo_and_description.md (in folder or output/)
    scan_nodes = list(children)
    out_dir = next((c for c in children if c["name"] == "output" and c["mimeType"] == "application/vnd.google-apps.folder"), None)
    if out_dir:
        scan_nodes.extend(_list_children(svc, out_dir["id"]))
    seo_file = next((c for c in scan_nodes if c["name"] == "youtube_seo_and_description.md"), None)
    if seo_file:
        try:
            txt = _download_bytes(svc, seo_file["id"]).decode("utf-8", errors="ignore").lower()
            for ch, marker in (
                ("wisebuyer", "wisebuyerpicks"),
                ("desktech", "desktechusa"),
                ("homelab", "homelabusa"),
                ("gearlab", "gearlabusa"),
            ):
                if marker in txt:
                    return ch
        except Exception:
            pass

    # Fallback: if user pasted link directly to inner output/ folder, inspect parent folder name
    if meta.get("name", "").lower() == "output" and meta.get("parents"):
        try:
            parent_meta = _get_folder_meta(svc, meta["parents"][0])
            ch = _infer_channel_from_name(parent_meta.get("name", ""))
            if ch:
                return ch
        except Exception:
            pass
    return None


def _is_single_batch_folder(children: list[dict]) -> bool:
    names = {c["name"] for c in children}
    return "output" in names or "final_review_video.mp4" in names or "products.json" in names


def _parse_requested_channels(channel_arg: str) -> list[str]:
    raw = (channel_arg or "auto").strip().lower()
    if raw in ("", "auto", "all"):
        return list(VALID_CHANNELS)
    if raw.startswith("["):
        parsed = [str(c).strip().lower() for c in json.loads(raw)]
    else:
        parsed = [c.strip().lower() for c in raw.replace(" ", ",").split(",") if c.strip()]
    valid = [c for c in parsed if c in VALID_CHANNELS]
    if not valid:
        raise ValueError(f"No valid channel in '{channel_arg}'. Use auto, all, or wisebuyer/desktech/homelab/gearlab.")
    return valid


def resolve_targets(svc, folder_id: str, channel_arg: str) -> dict[str, str]:
    """Return {channel: drive_folder_id} for the provided Drive folder link."""
    meta = _get_folder_meta(svc, folder_id)
    children = [_resolve_node(svc, c) for c in _list_children(svc, meta["id"])]
    req_raw = (channel_arg or "auto").strip().lower()

    if _is_single_batch_folder(children):
        detected = _detect_channel_from_metadata(svc, meta, children) or _infer_channel_from_name(meta["name"])
        if req_raw not in ("", "auto", "all"):
            req = _parse_requested_channels(req_raw)
            if len(req) != 1:
                raise ValueError(
                    f"Drive folder '{meta['name']}' is a single-channel folder, but multiple channels were requested: {req}."
                )
            ch = req[0]
            if detected and detected != ch:
                raise ValueError(
                    f"Channel mismatch: Drive folder '{meta['name']}' belongs to '{detected}', not '{ch}'."
                )
            return {ch: meta["id"]}
        if not detected:
            raise ValueError(
                f"Could not auto-detect channel for single Drive folder '{meta['name']}'. "
                "Include products.json or select the exact channel in the workflow input."
            )
        return {detected: meta["id"]}

    # Parent round folder containing channel subfolders
    wanted = _parse_requested_channels(req_raw)
    subfolders = [c for c in children if c["mimeType"] == "application/vnd.google-apps.folder"]
    resolved: dict[str, str] = {}
    for ch in wanted:
        # _list_children returns newest createdTime first; prefer exact `<ch>` or `<ch>_*`
        exact = [f for f in subfolders if f["name"].lower() == ch]
        prefixed = [f for f in subfolders if f["name"].lower().startswith(f"{ch}_") or f["name"].lower().startswith(f"{ch}-")]
        match = (exact or prefixed)
        if match:
            resolved[ch] = match[0]["id"]

    if not resolved:
        avail = [f["name"] for f in subfolders[:20]]
        raise FileNotFoundError(
            f"No matching channel subfolders found inside '{meta['name']}' for {wanted}. Found subfolders: {avail}"
        )
    if req_raw not in ("", "auto", "all"):
        missing = [ch for ch in wanted if ch not in resolved]
        if missing:
            raise FileNotFoundError(f"Requested channel(s) {missing} not found inside Drive folder '{meta['name']}'.")
    return resolved


def download_channel_folder(svc, folder_id: str, out_dir: Path) -> int:
    """Download rendered output/ + products.json from a resolved channel Drive folder."""
    meta = _get_folder_meta(svc, folder_id)
    children = [_resolve_node(svc, c) for c in _list_children(svc, meta["id"])]
    print(f">>> Fetching Drive folder: {meta['name']} ({meta['id']})", flush=True)

    count = 0
    output_node = next(
        (c for c in children if c["name"] == "output" and c["mimeType"] == "application/vnd.google-apps.folder"),
        None,
    )
    if output_node:
        count += _download_tree(svc, output_node["id"], out_dir)
    else:
        for item in children:
            name = item["name"]
            if item["mimeType"] == "application/vnd.google-apps.folder" and name == "shorts":
                count += _download_tree(svc, item["id"], out_dir / "shorts")
            elif item["mimeType"] != "application/vnd.google-apps.folder" and name in _OUTPUT_FILES:
                _download_file(svc, item["id"], out_dir / name)
                count += 1

    # Grab products.json from source/ or folder root so affiliate links/niche match render
    prod_file = next((c for c in children if c["name"] == "products.json"), None)
    if not prod_file:
        source_node = next(
            (c for c in children if c["name"] == "source" and c["mimeType"] == "application/vnd.google-apps.folder"),
            None,
        )
        if source_node:
            prod_file = next((c for c in _list_children(svc, source_node["id"]) if c["name"] == "products.json"), None)
    if prod_file:
        _download_file(svc, prod_file["id"], Path("products.json"))
        print(">>> Downloaded products.json", flush=True)

    print(f">>> Downloaded {count} output file(s) into {out_dir}/", flush=True)
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drive-url", default="", help="Google Drive folder URL or folder ID (or set DRIVE_FOLDER_URL)")
    parser.add_argument("--channel", default="auto", help="auto | all | single | comma-separated")
    parser.add_argument("--inspect-only", action="store_true", help="Resolve {channel: folder_id} JSON without downloading")
    parser.add_argument("--github-output", default="", help="Optional GITHUB_OUTPUT path for resolve step")
    parser.add_argument("--token", type=Path, default=Path("drive_token.json"))
    parser.add_argument("--out-dir", type=Path, default=Path("output"))
    args = parser.parse_args()

    raw_url = args.drive_url or os.environ.get("DRIVE_FOLDER_URL", "")
    folder_id = extract_drive_folder_id(raw_url)

    if not args.token.exists() and os.environ.get("DRIVE_TOKEN_JSON"):
        args.token.write_text(os.environ["DRIVE_TOKEN_JSON"], encoding="utf-8")

    svc = get_drive_service(args.token)

    if args.inspect_only:
        targets = resolve_targets(svc, folder_id, args.channel)
        channels = list(targets.keys())
        print("Resolved Drive targets:", targets, flush=True)
        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as fh:
                fh.write(f"channels={json.dumps(channels)}\n")
                fh.write(f"folder_map={json.dumps(targets)}\n")
        return 0

    req_channels = _parse_requested_channels(args.channel)
    if len(req_channels) != 1:
        raise ValueError("Download mode requires a single --channel (use --inspect-only to fan out).")
    ch = req_channels[0]
    targets = resolve_targets(svc, folder_id, ch)
    download_channel_folder(svc, targets[ch], args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
