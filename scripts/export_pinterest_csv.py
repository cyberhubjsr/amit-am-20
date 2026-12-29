"""Export ready-to-upload Pinterest Business Bulk Create CSVs for all 4 channels.

Uses YouTube Data API v3 to pull every Long video's title, description, YouTube
URL, and high-res thumbnail URL (no local image hosting required!).

Pinterest Bulk Create CSV columns:
  Title, Media URL, Pinterest board, Thumbnail, Description, Link, Publish date, Keywords

Usage:
  python scripts/export_pinterest_csv.py
  python scripts/export_pinterest_csv.py --board "Top 5 Amazon Picks" --per-day 2
"""
import argparse
import csv
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

CHANNELS = [
    ("wisebuyer", "youtube_token.json"),
    ("desktech", "youtube_token_desktech.json"),
    ("homelab", "youtube_token_homelab.json"),
    ("gearlab", "youtube_token_gearlab.json"),
]

HEADERS = [
    "Title",
    "Media URL",
    "Pinterest board",
    "Thumbnail",
    "Description",
    "Link",
    "Publish date",
    "Keywords",
]


def clean_ascii(raw: str) -> str:
    txt = (raw or "").translate(str.maketrans({
        "\u2014": "-", "\u2013": "-", "\u2012": "-",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
        "\u2026": "...", "\u00a0": " ",
    }))
    txt = txt.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", txt).strip()


def clean_desc(raw: str, max_len: int = 450) -> str:
    txt = re.sub(r"https?://\S+", "", raw or "")
    txt = clean_ascii(txt)
    if len(txt) > max_len:
        txt = txt[: max_len - 3].rstrip() + "..."
    return txt


def best_thumb(sn: dict, vid: str) -> str:
    thumbs = sn.get("thumbnails") or {}
    for k in ("maxres", "standard", "high", "medium", "default"):
        if k in thumbs and thumbs[k].get("url"):
            return thumbs[k]["url"]
    return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"


def _extract_vid_from_link(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def load_exported_ids(out_dir: Path, ledger_path: Path) -> set[str]:
    import json
    ids: set[str] = set()
    if ledger_path.exists():
        try:
            ids.update(json.loads(ledger_path.read_text(encoding="utf-8")))
        except Exception:
            pass
    # Seed from existing base CSVs so previously uploaded Pins are never duplicated
    for f in out_dir.glob("pinterest_*.csv"):
        if "_new" in f.name:
            continue
        try:
            with f.open(encoding="utf-8-sig") as fh:
                for row in csv.DictReader(fh):
                    vid = _extract_vid_from_link(row.get("Link", ""))
                    if vid:
                        ids.add(vid)
        except Exception:
            pass
    return ids


def main():
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument("--board", default="Top 5 Amazon Picks", help="Target Pinterest board name")
    parser.add_argument("--per-day", type=int, default=2, help="Pins scheduled per day (default: 2)")
    parser.add_argument("--out-dir", default="output/pinterest", help="Output directory for CSVs")
    parser.add_argument("--start-days", type=int, default=2, help="Days from now to start scheduling (default: 2)")
    parser.add_argument("--only-new", action="store_true", help="Export only public Long videos not already in exported_video_ids.json / existing CSVs")
    parser.add_argument("--update-ledger", action="store_true", help="Record newly exported video IDs into exported_video_ids.json")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = out_dir / "exported_video_ids.json"
    known_ids = load_exported_ids(out_dir, ledger_path) if args.only_new else set()
    newly_exported: set[str] = set()
    base_dt = datetime.now(timezone.utc) + timedelta(days=max(1, args.start_days))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")

    for key, tok in CHANNELS:
        tok_path = Path(tok)
        if not tok_path.exists():
            print(f"SKIP @{key}: missing {tok}")
            continue
        creds = Credentials.from_authorized_user_file(str(tok_path))
        yt = build("youtube", "v3", credentials=creds)
        ch = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]
        uid = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        pls = yt.playlistItems().list(part="contentDetails", playlistId=uid, maxResults=50).execute()
        vids = [i["contentDetails"]["videoId"] for i in pls["items"]]
        vd = yt.videos().list(part="snippet,contentDetails,status", id=",".join(vids)).execute()["items"]

        rows = []
        seen_titles: set[str] = set()
        skipped_private = 0
        idx = 0
        for v in vd:
            if "M" not in v["contentDetails"].get("duration", ""):
                continue
            if v.get("status", {}).get("privacyStatus") != "public":
                skipped_private += 1
                continue
            vid = v["id"]
            if args.only_new and vid in known_ids:
                continue
            sn = v["snippet"]
            title = clean_ascii(sn.get("title") or "")[:100].strip()
            tkey = title.lower()
            if not title or tkey in seen_titles:
                continue
            seen_titles.add(tkey)
            media_url = best_thumb(sn, vid)
            desc = clean_desc(sn.get("description") or title)
            link = f"https://www.youtube.com/watch?v={vid}"
            tags = [clean_ascii(t) for t in (sn.get("tags") or []) if clean_ascii(t)]
            keywords = ", ".join(tags[:10])

            day_offset = idx // max(1, args.per_day)
            slot_hour = 15 if (idx % max(1, args.per_day)) == 0 else 21
            pub_dt = (base_dt + timedelta(days=day_offset)).replace(hour=slot_hour, minute=0, second=0, microsecond=0)
            pub_str = pub_dt.strftime("%Y-%m-%dT%H:%M:%S")

            rows.append([title, media_url, args.board, "", desc, link, pub_str, keywords])
            newly_exported.add(vid)
            idx += 1

        if args.only_new and not rows:
            print(f"OK | @{key:9} |  0 new public pins (skipped_private={skipped_private})")
            continue
        out_csv = out_dir / (f"pinterest_{key}_new_{stamp}.csv" if args.only_new else f"pinterest_{key}.csv")
        with out_csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(HEADERS)
            w.writerows(rows)
        print(f"OK | @{key:9} | {len(rows):2d} pins (skipped_private={skipped_private}) -> {out_csv}")

    if args.only_new and args.update_ledger and newly_exported:
        all_ids = sorted(known_ids | newly_exported)
        ledger_path.write_text(json.dumps(all_ids, indent=2) + "\n", encoding="utf-8")
        print(f"LEDGER UPDATED: {ledger_path} (total={len(all_ids)}, +{len(newly_exported)} new)")


if __name__ == "__main__":
    main()
