import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

CHANNEL_TOKENS = {
    "wisebuyer": "youtube_token.json",
    "desktech": "youtube_token_desktech.json",
    "homelab": "youtube_token_homelab.json",
    "gearlab": "youtube_token_gearlab.json",
}

CHANNEL_CATEGORIES = {
    "wisebuyer": "26",  # Howto & Style
    "desktech": "28",   # Science & Technology
    "homelab": "26",    # Howto & Style
    "gearlab": "26",    # Howto & Style
}

CHANNEL_HANDLES = {
    "wisebuyer": "@WiseBuyerPicks",
    "desktech": "@desktechusa",
    "homelab": "@homelabusa",
    "gearlab": "@gearlabusa",
}

CHANNEL_NAMES = {
    "wisebuyer": "WiseBuyerPicks",
    "desktech": "Desk Tech USA",
    "homelab": "HomeLab USA",
    "gearlab": "GearLab USA",
}


def resolve_affiliate_tag(channel: str) -> str:
    cfg_path = Path("affiliate_config.json")
    if not cfg_path.exists():
        return ""
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    if not cfg.get("enabled", True):
        return ""
    ch_tag = (cfg.get("channel_tags", {}).get(channel) or "").strip()
    return ch_tag or (cfg.get("default_tag") or "").strip()


def should_include_affiliate_in_shorts() -> bool:
    cfg_path = Path("affiliate_config.json")
    if not cfg_path.exists():
        return False
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        return bool(cfg.get("enabled", True)) and bool(cfg.get("include_in_shorts", False))
    except Exception:
        return False


def _is_affiliate_url(url: str) -> bool:
    low = (url or "").strip().lower()
    return low.startswith(("https://", "http://")) and (
        "link.amazon/" in low
        or "amzn.to/" in low
        or "amazon." in low
    )


def load_central_affiliate_links() -> dict[str, str]:
    """Load ASIN -> short_url map from amazon_affiliate_links_all.json (preferred) and affiliate_links.json.
    Guardrail: raises ValueError if the same short_url is mapped to two different ASINs.
    """
    mapping: dict[str, str] = {}
    url_owner: dict[str, str] = {}
    all_path = Path("amazon_affiliate_links_all.json")
    if all_path.exists():
        try:
            data = json.loads(all_path.read_text(encoding="utf-8"))
            items = data.get("items", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            for it in items:
                asin = (it.get("asin") or "").strip().upper()
                su = (it.get("short_url") or "").strip()
                fu = (it.get("full_url") or "").strip()
                if not asin or not _is_affiliate_url(su):
                    continue
                if su in url_owner and url_owner[su] != asin:
                    raise ValueError(
                        f"AFFILIATE_MISMATCH_GUARDRAIL: short_url {su} is mapped to both {url_owner[su]} and {asin}!"
                    )
                if fu:
                    m_fu = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", fu, flags=re.I)
                    if m_fu and m_fu.group(1).upper() != asin:
                        print(
                            f"  AFFILIATE_VARIANT_NOTE: {asin} full_url resolved to variant ASIN {m_fu.group(1).upper()} ({su})",
                            flush=True,
                        )
                url_owner[su] = asin
                mapping.setdefault(asin, su)
        except ValueError:
            raise
        except Exception:
            pass
    links_path = Path("affiliate_links.json")
    if links_path.exists():
        try:
            lmap = json.loads(links_path.read_text(encoding="utf-8"))
            if isinstance(lmap, dict):
                for k, v in lmap.items():
                    if (k or "").startswith("_"):
                        continue
                    asin = (k or "").strip().upper()
                    val = (v or "").strip()
                    if asin and _is_affiliate_url(val):
                        mapping.setdefault(asin, val)
        except Exception:
            pass
    return mapping


def resolve_product_affiliate_url(prod: dict, channel: str, central_map: dict[str, str] | None = None) -> str:
    explicit = (prod.get("affiliate_url") or "").strip()
    if _is_affiliate_url(explicit):
        return explicit
    asin = (prod.get("asin") or "").strip().upper()
    if not asin or asin == "UNKNOWN":
        return ""
    # 1. Check centralized amazon_affiliate_links_all.json / affiliate_links.json (link.amazon / amzn.to short links)
    lmap = central_map if central_map is not None else load_central_affiliate_links()
    mapped = (lmap.get(asin) or "").strip()
    if _is_affiliate_url(mapped):
        return mapped
    # 2. Check assets/<id>/reviews.json if Chrome Extension captured SiteStripe short or tagged URL
    pid = prod.get("id")
    if pid:
        rpath = Path("assets") / pid / "reviews.json"
        if rpath.exists():
            try:
                rv = json.loads(rpath.read_text(encoding="utf-8"))
                rv_url = (rv.get("affiliate_url") or "").strip()
                if _is_affiliate_url(rv_url):
                    return rv_url
            except Exception:
                pass
    # 3. Fallback to official full ?tag= URL only if affiliate_config.json has a real Store ID
    tag = resolve_affiliate_tag(channel)
    if tag:
        return f"https://www.amazon.com/dp/{asin}?tag={tag}"
    return ""


def ensure_affiliate_links_section(description: str, products: list[dict], channel: str) -> str:
    """Insert real Amazon Associates links (preferring link.amazon / amzn.to short links) when configured.
    Never invents placeholder tags and skips if links are already present in description.
    """
    desc = (description or "").rstrip()
    if not products:
        return desc
    low = desc.lower()
    if "link.amazon/" in low or "amzn.to/" in low or ("amazon.com/dp/" in low and "tag=" in low):
        return desc

    central_map = load_central_affiliate_links()
    ordered = sorted(products, key=lambda x: x.get("rank", 99), reverse=True)
    lines = []
    for p in ordered:
        aff = resolve_product_affiliate_url(p, channel, central_map=central_map)
        if not aff:
            continue
        label = p.get("short_name") or p.get("name") or p.get("id", "Product")
        lines.append(f"#{p.get('rank', '')} {label}: {aff}".strip())

    if not lines:
        return desc

    # Put #1 Best Pick above the fold on mobile (first 2 lines before "...more")
    top_pick = ""
    p1 = sorted(products, key=lambda x: x.get("rank", 99))[0]
    p1_aff = resolve_product_affiliate_url(p1, channel, central_map=central_map)
    if p1_aff:
        p1_label = p1.get("short_name") or p1.get("name") or "Top Pick"
        top_pick = f"🏆 #1 Pick ({p1_label}): {p1_aff}\n\n"

    block = "🛒 Check Current Prices on Amazon (Affiliate Links):\n" + "\n".join(lines)
    m_ch = re.search(r"(?m)^00:00\b", desc)
    if m_ch:
        before = desc[:m_ch.start()].rstrip()
        after = desc[m_ch.start():]
        return f"{top_pick}{before}\n\n{block}\n\n{after}"
    return f"{top_pick}{desc}\n\n{block}"


def ensure_affiliate_disclosure(description: str, channel: str) -> str:
    """Append the Amazon Associates disclosure if absent,
    placing it just before a trailing pure-hashtag line when present.
    """
    desc = (description or "").rstrip()
    low = desc.lower()
    if "as an amazon associate" in low and "associates program" in low:
        return desc

    # Replace any shorter existing Affiliate Disclosure line instead of duplicating it
    desc = re.sub(
        r"(?im)^[^\n]*(?:affiliate\s+disclosure\s*:|as an amazon associate,)[^\n]*\n?",
        "",
        desc,
    ).strip()
    desc = re.sub(r"\n{3,}", "\n\n", desc)

    brand = CHANNEL_NAMES.get(channel, "WiseBuyerPicks")
    disclosure = (
        "⚖️ Affiliate Disclosure:\n"
        f"{brand} is a participant in the Amazon Services LLC Associates Program, "
        "an affiliate advertising program designed to provide a means for sites to earn "
        "advertising fees by advertising and linking to Amazon.com. As an Amazon Associate, "
        "we earn from qualifying purchases at no additional cost to you."
    )
    if not desc:
        return disclosure

    lines = desc.split("\n")
    last_line = lines[-1].strip()
    tokens = last_line.split()
    if tokens and all(t.startswith("#") and len(t) > 1 for t in tokens):
        body = "\n".join(lines[:-1]).rstrip()
        return f"{body}\n\n{disclosure}\n\n{last_line}" if body else f"{disclosure}\n\n{last_line}"
    return f"{desc}\n\n{disclosure}"


def get_youtube_service(channel: str = "wisebuyer"):
    secrets_path = Path("client_secrets.json")
    if not secrets_path.exists():
        raise FileNotFoundError("Missing client_secrets.json in project root!")

    token_path = Path(CHANNEL_TOKENS[channel])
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

    return build("youtube", "v3", credentials=creds)


def normalize_and_cap_tags(raw_tags: list[str], max_yt_chars: int = 498) -> list[str]:
    """Deduplicate, strip leading '#', and cap to YouTube Studio's weighted 500-char limit."""
    out: list[str] = []
    seen: set[str] = set()
    used = 0
    for t in raw_tags:
        clean = re.sub(r"\s+", " ", t.strip().lstrip("#")).strip(" ,;")
        if not clean or len(clean) > 80:
            continue
        key = clean.lower()
        if key in seen:
            continue
        # YouTube counts quotes around multi-word tags plus commas between tags
        cost = len(clean) + (2 if " " in clean else 0) + (1 if out else 0)
        if used + cost > max_yt_chars:
            continue
        out.append(clean)
        seen.add(key)
        used += cost
    return out


def yt_weighted_tag_len(tags: list[str]) -> int:
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


def parse_seo_markdown(md_path: Path) -> tuple[str, str, list[str]]:
    txt = md_path.read_text(encoding="utf-8")
    products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8")) if Path("products.json").exists() else {}
    fallback_title = products_cfg.get("video_title", "Top 5 Best Products on Amazon (2026)")

    # 1) Parse Title: prefer concise <60-char video_title or Short High-CTR Title #1 per Dec 2026 CTR rule
    title = fallback_title
    m_short = re.search(r"##\s+Short High-CTR Titles[^\n]*\n+1\.\s*(?:\*\*)?([^*\n]+)", txt)
    m_full = re.search(r"##\s+Full SEO Title[^\n]*\n+([^\n#]+)", txt)
    m_num = re.search(r"1\.\s+\*\*(.+?)\*\*", txt)
    m_bul = re.search(r"##\s+High-CTR Titles[^\n]*\n+-\s+([^\n]+)", txt)
    if products_cfg.get("video_title") and len(str(products_cfg["video_title"]).strip()) <= 70:
        title = str(products_cfg["video_title"]).strip()
    elif m_short and m_short.group(1).strip():
        title = m_short.group(1).strip()
    elif m_full and m_full.group(1).strip():
        title = m_full.group(1).strip()
    elif m_num:
        title = m_num.group(1).strip()
    elif m_bul:
        title = m_bul.group(1).strip()

    # 2) Parse Description: check ```text block first, else ## Description — Version 1 section
    blocks = re.findall(r"```text\s*(.*?)\s*```", txt, flags=re.S)
    description = ""
    if blocks:
        description = blocks[0].strip()
    else:
        m_desc = re.search(r"##\s+Description\s*[—-]\s*Version 1[^\n]*\n+(.*?)(?:\n---|\n##\s+)", txt, flags=re.S)
        if m_desc:
            description = m_desc.group(1).strip()

    # 3) Parse Tags: supports ```text block, ## YouTube Tags, ## Tags, ## Tags (<410 chars), ## SEO Tags
    raw_tags: list[str] = []
    for b in blocks:
        if "," in b and "\n" not in b.strip():
            raw_tags = [t.strip() for t in b.strip().split(",") if t.strip()]
            break
    if not raw_tags:
        m_tags = re.search(
            r"##\s+(?:YouTube\s+|SEO\s+)?Tags[^\n]*\n+(.*?)(?=\n##\s+|\n---|\Z)",
            txt,
            flags=re.S | re.I,
        )
        if m_tags:
            body = m_tags.group(1).strip()
            body = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", body).strip()
            if "," in body:
                raw_tags = [t.strip() for t in re.split(r"[,\n]+", body) if t.strip()]
            else:
                raw_tags = [re.sub(r"^[-*•]\s*", "", ln).strip() for ln in body.splitlines() if ln.strip()]

    tags = normalize_and_cap_tags(raw_tags)
    return title[:100], description, tags


EST_TZ = datetime.timezone(datetime.timedelta(hours=-5))
SHORTS_PEAK_SLOTS_EST = [
    (13, 30),  # 1:30 PM EST (18:30 UTC / 12:30 AM BST) — ~1h after Long
    (17, 0),   # 5:00 PM EST (22:00 UTC / 4:00 AM BST)  — US after-work
    (20, 30),  # 8:30 PM EST (01:30 UTC+1 / 7:30 AM BST) — US prime evening
]


def _parse_dur_secs(dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def compute_next_shorts_slots(youtube, base_dt: datetime.datetime, count: int) -> list[str]:
    """Pick next `count` available USA peak Shorts slots (max 3/day at 11:00 AM, 3:30 PM, 7:30 PM EST),
    strictly after `base_dt` so the parent long video is always live before its Shorts publish.
    """
    if count <= 0:
        return []

    day_counts: dict[datetime.date, int] = {}
    occupied_utc: set[str] = set()
    try:
        ch = youtube.channels().list(part="contentDetails", mine=True).execute()
        up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        vids, pt = [], None
        while True:
            res = youtube.playlistItems().list(
                part="contentDetails", playlistId=up, maxResults=50, pageToken=pt
            ).execute()
            vids.extend(x["contentDetails"]["videoId"] for x in res.get("items", []))
            pt = res.get("nextPageToken")
            if not pt:
                break
        for i in range(0, len(vids), 50):
            det = youtube.videos().list(
                part="snippet,status,contentDetails", id=",".join(vids[i : i + 50])
            ).execute()
            for v in det.get("items", []):
                sn, st = v["snippet"], v["status"]
                secs = _parse_dur_secs(v["contentDetails"].get("duration", ""))
                is_short = (0 < secs < 90) or "#shorts" in sn.get("title", "").lower()
                if not is_short:
                    continue
                pub_str = st.get("publishAt") or (sn.get("publishedAt") if st.get("privacyStatus") == "public" else "")
                if not pub_str:
                    continue
                pub_utc = datetime.datetime.fromisoformat(pub_str.replace("Z", "+00:00")).astimezone(
                    datetime.timezone.utc
                )
                occupied_utc.add(pub_utc.strftime("%Y-%m-%dT%H:%M:%SZ"))
                est_d = pub_utc.astimezone(EST_TZ).date()
                day_counts[est_d] = day_counts.get(est_d, 0) + 1
    except Exception as exc:
        print(f"  WARNING: Could not read existing Shorts slots ({exc}); using base_dt directly.", flush=True)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    min_utc = max(base_dt + datetime.timedelta(minutes=1), now_utc + datetime.timedelta(minutes=20))
    start_est_date = min_utc.astimezone(EST_TZ).date()

    chosen: list[str] = []
    for day_add in range(0, 60):
        d = start_est_date + datetime.timedelta(days=day_add)
        used = day_counts.get(d, 0)
        if used >= 3:
            continue
        for h_est, m_est in SHORTS_PEAK_SLOTS_EST:
            if used >= 3 or len(chosen) >= count:
                break
            slot_utc = datetime.datetime(
                d.year, d.month, d.day, h_est, m_est, 0, tzinfo=EST_TZ
            ).astimezone(datetime.timezone.utc)
            slot_str = slot_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            if slot_utc < min_utc or slot_str in occupied_utc:
                continue
            chosen.append(slot_str)
            occupied_utc.add(slot_str)
            used += 1
        if len(chosen) >= count:
            break
    return chosen


def compute_next_usa_long_slot(channel: str, youtube=None) -> str:
    """Schedule for next optimal USA Golden Slot with a STRICT 1-long-video-per-EST-day limit.
    - Saturday/Sunday: 8:30 AM EST (13:30 UTC)
    - Weekday: 3:30 PM EST (20:30 UTC), staggered by channel so multiple channels never collide.
    """
    occupied_dates: set[datetime.date] = set()
    if youtube is not None:
        try:
            ch_res = youtube.channels().list(part="contentDetails", mine=True).execute()
            uploads_pl = ch_res["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
            vids: list[str] = []
            pt = None
            while len(vids) < 200:
                res = youtube.playlistItems().list(
                    part="contentDetails", playlistId=uploads_pl, maxResults=50, pageToken=pt
                ).execute()
                vids.extend(x["contentDetails"]["videoId"] for x in res.get("items", []))
                pt = res.get("nextPageToken")
                if not pt:
                    break
            for i in range(0, len(vids), 50):
                det = youtube.videos().list(
                    part="snippet,status,contentDetails", id=",".join(vids[i : i + 50])
                ).execute()
                for v in det.get("items", []):
                    sn, st = v["snippet"], v["status"]
                    secs = _parse_dur_secs(v["contentDetails"].get("duration", ""))
                    is_short = (0 < secs < 90) or "#shorts" in sn.get("title", "").lower()
                    if is_short:
                        continue
                    pub_str = st.get("publishAt") or (sn.get("publishedAt") if st.get("privacyStatus") == "public" else "")
                    if not pub_str:
                        continue
                    pub_utc = datetime.datetime.fromisoformat(pub_str.replace("Z", "+00:00")).astimezone(
                        datetime.timezone.utc
                    )
                    occupied_dates.add(pub_utc.astimezone(EST_TZ).date())
        except Exception as exc:
            print(f"  WARNING: Could not read existing long video dates ({exc}).", flush=True)

    offsets_min = {"wisebuyer": 0, "desktech": 3, "homelab": 6, "gearlab": 9}
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cand_date = now_utc.date()

    for day_add in range(0, 90):
        d = cand_date + datetime.timedelta(days=day_add)
        # Consistent 11:10 PM BST = 17:10 UTC = 12:10 PM EST (+ channel offset -> 11:10-11:19 PM BST)
        slot = datetime.datetime(d.year, d.month, d.day, 17, 10, 0, tzinfo=datetime.timezone.utc)
        slot += datetime.timedelta(minutes=offsets_min.get(channel, 0))
        if slot <= now_utc + datetime.timedelta(hours=2):
            continue
        est_d = slot.astimezone(EST_TZ).date()
        if est_d in occupied_dates:
            continue
        print(f"  LONG_SLOT_GUARD: Picked open EST date {est_d} -> {slot.strftime('%Y-%m-%dT%H:%M:%SZ')} (1/day enforced)", flush=True)
        return slot.strftime("%Y-%m-%dT%H:%M:%SZ")

    fallback = now_utc + datetime.timedelta(days=1)
    return fallback.replace(hour=17, minute=10, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def sanitize_youtube_description(description: str, max_chars: int = 4980) -> str:
    """Strip characters forbidden by YouTube Data API v3 (`<`, `>`, null bytes) and keep <= 5000 chars."""
    s = (description or "").replace("\x00", "")
    s = re.sub(r"<=\s*(\$?\d)", r"up to \1", s)
    s = re.sub(r">=\s*(\$?\d)", r"at least \1", s)
    s = re.sub(r"<\s*(\$?\d)", r"under \1", s)
    s = re.sub(r">\s*(\$?\d)", r"over \1", s)
    s = s.replace("<", "").replace(">", "")
    if len(s) > max_chars:
        s = s[:max_chars].rstrip()
    return s


def upload_video(
    youtube,
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    category_id: str = "26",
    thumbnail_path: Path | None = None,
    srt_path: Path | None = None,
    publish_at: str | None = None,
    privacy: str = "private",
) -> str:
    status_body = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at:
        status_body["publishAt"] = publish_at

    safe_title = title.replace("<", "").replace(">", "")[:100]
    safe_desc = sanitize_youtube_description(description)

    body = {
        "snippet": {
            "title": safe_title,
            "description": safe_desc,
            "tags": tags,
            "categoryId": category_id,
            "defaultLanguage": "en-US",
            "defaultAudioLanguage": "en-US",
        },
        "status": status_body,
    }

    print(
        f"Uploading {video_path.name} (publishAt={publish_at or privacy}, "
        f"tags={len(tags)}, yt_weighted={yt_weighted_tag_len(tags)}/500)...",
        flush=True,
    )
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"  Progress: {int(status.progress() * 100)}%", flush=True)

    vid_id = resp["id"]
    print(f"Uploaded! Video ID: {vid_id} -> https://youtu.be/{vid_id}", flush=True)

    if thumbnail_path and thumbnail_path.exists():
        try:
            youtube.thumbnails().set(
                videoId=vid_id,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            print(f"  Thumbnail uploaded: {thumbnail_path.name}", flush=True)
        except HttpError as e:
            print(f"  WARNING: Custom thumbnail skipped ({e.resp.status} — verify phone in YouTube Studio): {thumbnail_path}", flush=True)

    if srt_path and srt_path.exists():
        try:
            youtube.captions().insert(
                part="snippet",
                body={
                    "snippet": {
                        "videoId": vid_id,
                        "language": "en-US",
                        "name": "English (United States)",
                        "isDraft": False,
                    }
                },
                media_body=MediaFileUpload(str(srt_path), mimetype="application/octet-stream"),
            ).execute()
            print(f"  Subtitles uploaded: {srt_path.name}", flush=True)
        except HttpError as e:
            print(f"  WARNING: Captions upload skipped ({e.resp.status})", flush=True)

    return vid_id


def main():
    parser = argparse.ArgumentParser(description="Multi-Channel YouTube Uploader & USA Scheduler")
    parser.add_argument("--channel", choices=list(CHANNEL_TOKENS.keys()), default="wisebuyer")
    parser.add_argument("--mode", choices=["long", "short"], default="long")
    parser.add_argument("--file", help="Path to MP4 (for short mode)")
    parser.add_argument("--title", help="Override video title")
    parser.add_argument("--publish-at", help="ISO-8601 UTC schedule time, e.g. 2026-12-11T20:30:00Z")
    parser.add_argument("--auto-schedule", action="store_true", help="Auto-pick optimal USA EST Golden Slot")
    parser.add_argument("--shorts", action="store_true", help="Also upload & schedule output/shorts/*.mp4 (3/day: 11:00 AM, 3:30 PM, 7:30 PM EST)")
    parser.add_argument("--shorts-dates", default=None, help="Optional comma-separated ISO-8601 UTC publishAt timestamps for each Short")
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    args = parser.parse_args()

    youtube = get_youtube_service(args.channel)
    cat_id = CHANNEL_CATEGORIES[args.channel]
    handle = CHANNEL_HANDLES[args.channel]

    if args.mode == "long":
        title, desc, tags = parse_seo_markdown(Path("output/youtube_seo_and_description.md"))
        if not tags:
            raise ValueError(
                "TAG_GUARDRAIL: Parsed 0 tags from output/youtube_seo_and_description.md! "
                "Refusing to upload an untagged video. Add comma-separated tags under '## Tags (<410 chars)'."
            )
        if len(tags) < 8:
            print(f"WARNING: Only {len(tags)} tags parsed ({yt_weighted_tag_len(tags)}/500 weighted chars).", flush=True)
        desc = re.sub(r"(?m)^@:00\b", "00:00", desc)
        prods_data = json.loads(Path("products.json").read_text(encoding="utf-8")).get("products", []) if Path("products.json").exists() else []
        desc = ensure_affiliate_links_section(desc, prods_data, args.channel)
        desc = ensure_affiliate_disclosure(desc, args.channel)
        if args.title:
            title = args.title
        pub_at = args.publish_at or (compute_next_usa_long_slot(args.channel, youtube=youtube) if args.auto_schedule else None)

        long_id = upload_video(
            youtube,
            video_path=Path("output/final_review_video.mp4"),
            title=title,
            description=desc,
            tags=tags,
            category_id=cat_id,
            thumbnail_path=Path("output/thumbnail.jpg"),
            srt_path=Path("output/subtitles_us.srt"),
            publish_at=pub_at,
            privacy=args.privacy,
        )

        report_rows = [
            {
                "type": "Long Video",
                "id": long_id,
                "title": title,
                "publish_at_utc": pub_at or "",
                "privacy": "private (scheduled)" if pub_at else args.privacy,
            }
        ]

        if args.shorts:
            shorts_files = sorted(Path("output/shorts").glob("*.mp4"))
            products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8")) if Path("products.json").exists() else {}
            niche = products_cfg.get("niche", "Amazon Picks")
            short_meta_path = Path("output/shorts_meta.json")
            short_meta = json.loads(short_meta_path.read_text(encoding="utf-8")) if short_meta_path.exists() else {}

            if pub_at:
                base_dt = datetime.datetime.strptime(pub_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
            else:
                base_dt = datetime.datetime.now(datetime.timezone.utc)

            explicit_dates = [x.strip() for x in args.shorts_dates.split(",") if x.strip()] if args.shorts_dates else []
            needed_auto = max(0, len(shorts_files) - len(explicit_dates))
            auto_slots = compute_next_shorts_slots(youtube, base_dt, needed_auto) if needed_auto else []
            auto_idx = 0
            new_related_entries = []
            for idx, sf in enumerate(shorts_files, 1):
                if idx - 1 < len(explicit_dates):
                    s_pub = explicit_dates[idx - 1]
                else:
                    s_pub = auto_slots[auto_idx]
                    auto_idx += 1
                m = short_meta.get(sf.stem, {})
                s_title = m.get("title") or f"Top 5 {niche} on Amazon (2026) — Part {idx} #Shorts"
                s_desc = (
                    m.get("description")
                    or f"Watch our full Top 5 {niche} review on {handle}: https://youtu.be/{long_id} #Shorts"
                )
                if f"https://youtu.be/{long_id}" not in s_desc:
                    s_desc = f"{s_desc}\n\nFull Top 5 Review: https://youtu.be/{long_id}"
                if should_include_affiliate_in_shorts():
                    feat_pid = m.get("product_id")
                    feat_prod = next((p for p in products_cfg.get("products", []) if p.get("id") == feat_pid), None)
                    if feat_prod:
                        aff_link = resolve_product_affiliate_url(feat_prod, args.channel)
                        if aff_link and aff_link not in s_desc:
                            s_desc = f"{s_desc}\n\nCheck Current Price on Amazon: {aff_link}"
                    s_desc = ensure_affiliate_disclosure(s_desc, args.channel)
                s_tags = normalize_and_cap_tags((tags[:10] if tags else [niche.lower()]) + ["shorts", "amazon finds"], max_yt_chars=485)

                try:
                    short_id = upload_video(
                        youtube,
                        video_path=sf,
                        title=s_title[:100],
                        description=s_desc,
                        tags=s_tags,
                        category_id=cat_id,
                        publish_at=s_pub,
                        privacy="private",
                    )
                    bst_date = (
                        datetime.datetime.strptime(s_pub, "%Y-%m-%dT%H:%M:%SZ") + datetime.timedelta(hours=6)
                    ).strftime("%Y-%m-%d")
                    long_priv = "private" if pub_at else args.privacy
                    long_bst = (
                        (datetime.datetime.strptime(pub_at, "%Y-%m-%dT%H:%M:%SZ") + datetime.timedelta(hours=6)).strftime("%Y-%m-%d %I:%M %p")
                        if pub_at
                        else ""
                    )
                    new_related_entries.append(
                        {
                            "short_id": short_id,
                            "short_title": s_title[:100],
                            "channel": args.channel,
                            "handle": handle,
                            "publish_date_bst": bst_date,
                            "long_id": long_id,
                            "long_title": title,
                            "long_privacy": long_priv,
                            "long_publish_bst": long_bst,
                        }
                    )
                    report_rows.append(
                        {
                            "type": f"Short #{idx}",
                            "id": short_id,
                            "title": s_title[:100],
                            "publish_at_utc": s_pub or "",
                            "privacy": "private (scheduled)" if s_pub else "private",
                        }
                    )
                except HttpError as e:
                    if _is_youtube_quota_error(e):
                        _print_quota_exhausted_notice(args.channel, e, stage=f"short ({sf.name})")
                    else:
                        print(f"  WARNING: Short {sf.name} upload stopped ({e.resp.status}): {e}", flush=True)
                    break

            if new_related_entries:
                Path("output/related_links.json").write_text(
                    json.dumps(new_related_entries, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                try:
                    try:
                        from scripts.sync_related_queue import upsert_related_links
                    except ImportError:
                        from sync_related_queue import upsert_related_links
                    qpath = upsert_related_links(new_related_entries)
                    print(f"Updated Studio Linker queue: {qpath} (+{len(new_related_entries)} Shorts)", flush=True)
                except Exception as exc:
                    print(f"  WARNING: Could not update Studio Linker queue ({exc})", flush=True)

        pinned_txt = _build_pinned_comment(args.channel)
        pinned_posted = False
        if pinned_txt:
            Path("output").mkdir(exist_ok=True)
            Path("output/pinned_comment.txt").write_text(pinned_txt, encoding="utf-8")
            if not pub_at and args.privacy == "public":
                pinned_posted = _try_post_pinned_comment(youtube, long_id, pinned_txt)

        _write_upload_summary(args.channel, handle, report_rows, pinned_txt=pinned_txt, pinned_posted=pinned_posted)
    else:
        if not args.file:
            raise ValueError("--file is required for --mode short")
        vpath = Path(args.file)
        s_desc = f"Watch our full Top 5 review on {handle}! #Shorts"
        if should_include_affiliate_in_shorts():
            s_desc = ensure_affiliate_disclosure(s_desc, args.channel)
        upload_video(
            youtube,
            video_path=vpath,
            title=args.title or f"{vpath.stem} #Shorts",
            description=s_desc,
            tags=["shorts", args.channel],
            category_id=cat_id,
            publish_at=args.publish_at,
            privacy=args.privacy,
        )


def _fmt_schedule_times(pub_utc_str: str) -> tuple[str, str, str]:
    if not pub_utc_str:
        return ("Immediate", "Immediate", "Immediate")
    dt_utc = datetime.datetime.strptime(pub_utc_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    dt_est = dt_utc.astimezone(EST_TZ)
    dt_bst = dt_utc.astimezone(datetime.timezone(datetime.timedelta(hours=6)))
    return (
        dt_utc.strftime("%Y-%m-%d %H:%M UTC"),
        dt_est.strftime("%Y-%m-%d %I:%M %p EST"),
        dt_bst.strftime("%Y-%m-%d %I:%M %p BST"),
    )


def _build_pinned_comment(channel: str) -> str:
    p_path = Path("products.json")
    if not p_path.exists():
        return ""
    try:
        cfg = json.loads(p_path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    prods = sorted(cfg.get("products", []), key=lambda x: int(x.get("rank", 99)))
    if not prods:
        return ""
    p1 = prods[0]
    p5 = prods[-1]
    l1 = resolve_product_affiliate_url(p1, channel) or p1.get("short_url") or p1.get("url") or ""
    l5 = resolve_product_affiliate_url(p5, channel) or p5.get("short_url") or p5.get("url") or ""
    lines = ["🔥 Quick Links from Today's Ranking:"]
    if l1:
        lines.append(f"🏆 #1 Best Overall — {p1.get('short_name') or p1.get('name')} ({p1.get('price', '')}): {l1}".replace(" ()", ""))
    if l5 and l5 != l1:
        lines.append(f"💰 Best Budget Pick — {p5.get('short_name') or p5.get('name')} ({p5.get('price', '')}): {l5}".replace(" ()", ""))
    lines.extend([
        "",
        "Which one would you pick for your setup? Drop #1–#5 in the comments! 👇",
        "(As an Amazon Associate, we earn from qualifying purchases at no extra cost to you.)",
    ])
    return "\n".join(lines)


def _try_post_pinned_comment(youtube, video_id: str, text: str) -> bool:
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {"snippet": {"textOriginal": text}},
                }
            },
        ).execute()
        print(f"  Posted top comment on https://youtu.be/{video_id} (pin it in YouTube Studio).", flush=True)
        return True
    except Exception as exc:
        print(f"  NOTE: Could not auto-post comment ({exc}); saved to output/pinned_comment.txt.", flush=True)
        return False


def _write_upload_summary(channel: str, handle: str, rows: list[dict], pinned_txt: str = "", pinned_posted: bool = False) -> None:
    md_lines = [
        f"### YouTube Upload Schedule Report — {handle} (`{channel}`)",
        "",
        "| Type | Video Link | Title | Bangladesh (BST) | USA (EST) | UTC |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in rows:
        t_utc, t_est, t_bst = _fmt_schedule_times(r.get("publish_at_utc", ""))
        vid = r["id"]
        safe_title = str(r["title"]).replace("|", "\\|")
        md_lines.append(f"| **{r['type']}** | [{vid}](https://youtu.be/{vid}) | {safe_title} | **{t_bst}** | {t_est} | `{t_utc}` |")
    if pinned_txt:
        status = "Auto-posted (pin in Studio once live)" if pinned_posted else "Copy & pin once video goes Public"
        md_lines.extend([
            "",
            f"#### Ready-to-Pin Comment ({status})",
            "```text",
            pinned_txt,
            "```",
        ])
    md_lines.append("")
    report_md = "\n".join(md_lines)
    Path("output").mkdir(exist_ok=True)
    Path("output/upload_report.md").write_text(report_md, encoding="utf-8")
    print("\n" + report_md, flush=True)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report_md + "\n")


def _is_youtube_quota_error(err: Exception) -> bool:
    if not isinstance(err, HttpError):
        return False
    status = getattr(getattr(err, "resp", None), "status", None)
    txt = str(err).lower()
    if any(k in txt for k in ("quotaexceeded", "uploadlimitexceeded", "dailylimitexceeded", "rate limit", "quota")):
        return True
    return status in (403, 429) and ("limit" in txt or "quota" in txt)


def _print_quota_exhausted_notice(channel: str, err: Exception, stage: str = "upload") -> None:
    handle = CHANNEL_HANDLES.get(channel, channel)
    msg = (
        f"YOUTUBE API LIMIT NAI / QUOTA EXCEEDED ({handle}, stage={stage})! "
        "YouTube API-এর আজকের লিমিট শেষ হয়ে গেছে (কোনো লিমিট নেই)। "
        "ভিডিও ও থাম্বনেইল Artifact-এ সেভ আছে — আগামীকাল কোটা রিসেট হলে upload_from_artifact দিয়ে আপলোড করুন।"
    )
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=YouTube API Limit Exhausted ({handle})::{msg}", flush=True)
    print(f"\n[FALLBACK] {msg}\nDetail: {err}\n", file=sys.stderr, flush=True)


if __name__ == "__main__":
    try:
        main()
    except HttpError as exc:
        if _is_youtube_quota_error(exc):
            ch_arg = "wisebuyer"
            if "--channel" in sys.argv:
                idx = sys.argv.index("--channel")
                if idx + 1 < len(sys.argv):
                    ch_arg = sys.argv[idx + 1]
            _print_quota_exhausted_notice(ch_arg, exc, stage="long/schedule")
            sys.exit(2)
        raise
