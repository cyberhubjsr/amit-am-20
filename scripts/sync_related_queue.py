import argparse
import datetime
import json
import re
import urllib.request
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

DEFAULT_QUEUE_PATH = Path("studio_linker_extension/queue.json")

CHANNEL_INFO = {
    "wisebuyer": {"handle": "@WiseBuyerPicks", "token": "youtube_token.json"},
    "desktech": {"handle": "@desktechusa", "token": "youtube_token_desktech.json"},
    "homelab": {"handle": "@homelabusa", "token": "youtube_token_homelab.json"},
    "gearlab": {"handle": "@gearlabusa", "token": "youtube_token_gearlab.json"},
}

# Verified Long Video fallback titles when API token cannot read private titles
KNOWN_WISEBUYER_LONGS = {
    "91WImZaWfzw": "Don't Buy Pruning Shears Before Watching This! (Top 5 on Amazon 2026)",
    "V5PS5psWEN0": "I Tested 5 Raised Garden Bed Kits—Here’s Which One Wins",
    "jnW4zNy8bSo": "Best 5 Garden Hoses on Amazon (2026) — Zero Kinks!",
    "1nn4BeTRQrI": "Best 5 Compost Bins for Backyard (2026) — Fast Soil!",
    "8dr_nAeJaNQ": "Best 5 Cordless Leaf Blowers on Amazon (2026) | 650 CFM Power & Runtime Tested",
    "LI_pjScquhQ": "Best 5 Garden Tool Sets on Amazon (2026) | Stainless Steel & Heavy Duty Kits",
    "jTiH-wHTwxM": "We Tested 5 Popular Garden Carts: The Results Might Surprise You",
    "CSEEKV7nlOg": "I Tested 5 Garden Kneelers on Amazon—Here’s the Truth!",
    "mnz5cAC9EZM": "Best 5 Cordless Stick Vacuums on Amazon | Dyson V15 vs Shark Stratos vs Tineco",
    "IMRMkMye8rI": "Best 5 Carpet & Upholstery Spot Cleaners on Amazon | BISSELL Little Green vs Shark StainStriker",
    "5U1hQ86xZRI": "Best 5 Air Purifiers on Amazon | Coway Mighty vs Winix 5500-2 vs Levoit Core 300",
    "luOpwei1obQ": "Best 5 Humidifiers on Amazon | Canopy Bedside 2.0 vs DREO HM311 vs Honeywell HCM350",
}

# Verified WiseBuyerPicks scheduled/earlier Shorts seed (used if @WiseBuyerPicks OAuth token needs refresh)
WISEBUYER_SEED_SHORTS = [
    ("WW01_A8oCm0", "This One Tool Changes Everything in the Orchard #gardening #tools #shorts", "2026-12-07", "91WImZaWfzw"),
    ("iFtTU6ImppA", "Don't Build Your Garden Until You See This #GardenPlanning #DIYGarden #VegoGarden", "2026-12-08", "V5PS5psWEN0"),
    ("_wHqS-vBnHI", "Why Your Back Will Thank You for This Bed #backpain #gardeninghacks #shorts", "2026-12-09", "V5PS5psWEN0"),
    ("QgSvrdwfQ-4", "Is This The Easiest Way To Fix Bad Soil? #gardenhacks #backyard #shorts", "2026-12-10", "V5PS5psWEN0"),
    ("Ib6-UDogNoI", "Why Homeowners Swear By This Kink-Free Hose (#1?) #Shorts", "2026-12-09", "jnW4zNy8bSo"),
    ("k8jeY6hd1Lk", "Indestructible Stainless Steel Garden Hose? #Shorts", "2026-12-10", "jnW4zNy8bSo"),
    ("TZmhKEE0aZU", "Stop Fighting Kinking & Leaking Garden Hoses! #Shorts", "2026-12-11", "jnW4zNy8bSo"),
    ("QqpXGc-s3J8", "Why Gardeners Swear By This 20-Year Compost Tumbler (#1?) #Shorts", "2026-12-10", "1nn4BeTRQrI"),
    ("d1Eh2rDx8UU", "Fast 4-Week Composting With This 43-Gallon Tumbler! #Shorts", "2026-12-11", "1nn4BeTRQrI"),
    ("y39GM8f9ctc", "Stop Rodents From Ruining Your Compost Pile! #Shorts", "2026-12-12", "1nn4BeTRQrI"),
    ("AN-MDWejrE8", "Turn 246 Gallons of Autumn Leaves Into Black Gold! #Shorts", "2026-12-13", "1nn4BeTRQrI"),
    ("S5te2GGagik", "Stop Buying the Wrong Cordless Leaf Blower! #Shorts", "2026-12-10", "8dr_nAeJaNQ"),
    ("4PI6ApxluIo", "EGO Power+ 650 CFM Leaf Blower — #1 Cordless Beast! #Shorts", "2026-12-11", "8dr_nAeJaNQ"),
    ("U9waUAl_fxs", "Already Own DEWALT 20V? Watch This Leaf Blower! #Shorts", "2026-12-12", "8dr_nAeJaNQ"),
    ("I4VCM6jA3OU", "Stop Wrecking Your Knees While Gardening! #Shorts", "2026-12-11", "CSEEKV7nlOg"),
    ("--onB3zxbPY", "Ohuhu 2-in-1 Garden Kneeler & Bench Review! #Shorts", "2026-12-12", "CSEEKV7nlOg"),
    ("A5Zn90etVuA", "Best Garden Kneeling Pad Under ! #Shorts", "2026-12-13", "CSEEKV7nlOg"),
    ("BdrG3MTTrZU", "Top 5 Garden Tool Sets on Amazon (2026) — Part 1 #Shorts", "2026-12-12", "LI_pjScquhQ"),
    ("IeZUiaS78iQ", "Top 5 Garden Tool Sets on Amazon (2026) — Part 2 #Shorts", "2026-12-13", "LI_pjScquhQ"),
    ("5LFtlzbGq0s", "Top 5 Garden Tool Sets on Amazon (2026) — Part 3 #Shorts", "2026-12-13", "LI_pjScquhQ"),
    ("pqFU0mjjeEs", "Top 5 garden cart wheelbarrow on Amazon (2026) — Part 1 #Shorts", "2026-12-14", "jTiH-wHTwxM"),
    ("K4l8lu_mEh0", "Top 5 garden cart wheelbarrow on Amazon (2026) — Part 2 #Shorts", "2026-12-15", "jTiH-wHTwxM"),
    ("SmJjmeY01HM", "Top 5 garden cart wheelbarrow on Amazon (2026) — Part 3 #Shorts", "2026-12-16", "jTiH-wHTwxM"),
    ("eh_3SO7n0iI", "Top 5 cordless stick vacuum on Amazon (2026) — Part 1 #Shorts", "2026-12-17", "mnz5cAC9EZM"),
    ("_oN2HrClzWc", "Top 5 cordless stick vacuum on Amazon (2026) — Part 2 #Shorts", "2026-12-18", "mnz5cAC9EZM"),
    ("55fa0qAdxUY", "Top 5 cordless stick vacuum on Amazon (2026) — Part 3 #Shorts", "2026-12-19", "mnz5cAC9EZM"),
    ("XFQ6Q54KcXA", "Stop Falling for Fake Air Purifier Sq-Ft Claims! (Coway Mighty) #Shorts", "2026-12-20", "5U1hQ86xZRI"),
    ("BxWAizOeWM4", "Top 5 carpet spot cleaner on Amazon (2026) — Part 1 #Shorts", "2026-12-21", "IMRMkMye8rI"),
    ("CGdp_IFD3ZY", "Top 5 carpet spot cleaner on Amazon (2026) — Part 2 #Shorts", "2026-12-22", "IMRMkMye8rI"),
    ("xdtNbiy4ygY", "Top 5 carpet spot cleaner on Amazon (2026) — Part 3 #Shorts", "2026-12-23", "IMRMkMye8rI"),
    ("5K95pxkQUao", "Why Thin Carbon Sheets Fail (Winix 5500-2 Review) #Shorts", "2026-12-24", "5U1hQ86xZRI"),
    ("Rvmar-EMxyA", "Best Quiet Bedroom Air Purifier Under $100! (Levoit Core 300-P) #Shorts", "2026-12-25", "5U1hQ86xZRI"),
    ("9JLkquZrNmI", "Why Normal Humidifiers Grow Pink Mold Fast! (Canopy 2.0) #Shorts", "2026-12-26", "luOpwei1obQ"),
    ("GkQsl89myKE", "Why This 4L Humidifier Never Wets Nightstands! (DREO HM311) #Shorts", "2026-12-27", "luOpwei1obQ"),
    ("_lzuomHx4uA", "Pediatrician Favorite Zero-Dust Humidifier! (Honeywell HCM350) #Shorts", "2026-12-28", "luOpwei1obQ"),
]


def _parse_duration_secs(dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def _match_long_for_short(short_title: str, short_desc: str, longs: list[dict]) -> dict | None:
    """Match a Short to its parent Long video by URL in description first, else keyword rules."""
    m = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", short_desc or "")
    if m:
        target = m.group(1)
        for lg in longs:
            if lg["id"] == target:
                return lg

    t = (short_title + " " + (short_desc or "")).lower()
    keyword_groups = [
        (["keyboard"], ["keyboard"]),
        (["chair", "sihoo"], ["chair"]),
        (["usb microphone", "shure", "hyperx", "blue yeti"], ["microphone"]),
        (["noise cancelling", "headphones", "sony", "bose"], ["headphone"]),
        (["webcam", "obsbot", "insta360", "mx brio"], ["webcam"]),
        (["portable monitor", "arzopa", "innocn", "zenscreen", "mnn"], ["portable monitor"]),
        (["espresso", "delonghi", "breville barista"], ["espresso"]),
        (["hepa", "air purifier", "coway", "winix", "levoit core"], ["air purifier"]),
        (["air fryer", "cosori", "dualzone"], ["air fryer"]),
        (["meat", "thermometer", "meater", "chef iq", "tempspike"], ["thermometer"]),
        (["robot vacuum", "roborock", "dreame", "eufy"], ["robot vacuum"]),
        (["blender", "vitamix", "bn701", "fresh & furious"], ["blender"]),
        (["cordless drill", "makita"], ["cordless drill"]),
        (["jump starter", "noco", "gooloo"], ["jump starter"]),
        (["tire inflator", "fanttik", "airmoto"], ["tire inflator"]),
        (["dash cam", "viofo", "vantrue", "redtiger"], ["dash cam"]),
        (["power station", "jackery", "anker solix", "ecoflow"], ["power station"]),
        (["obd2", "innova 5610", "bluedriver", "foxwell"], ["obd2"]),
        (["pruning", "orchard", "felco", "shears"], ["pruning shears"]),
        (["raised garden", "vego", "keter", "bad soil", "elevated garden"], ["raised garden bed"]),
        (["hose", "kink-free", "stainless steel garden hose"], ["garden hose"]),
        (["compost", "tumbler", "rodents", "autumn leaves"], ["compost bin"]),
        (["leaf blower", "ego power+", "650 cfm"], ["leaf blower"]),
        (["kneel", "ohuhu 2-in-1"], ["garden kneeler"]),
        (["garden tool", "heavy duty kits"], ["garden tool"]),
        (["garden cart", "wheelbarrow"], ["garden cart"]),
        (["stick vacuum", "dyson v15", "shark stratos", "tineco"], ["stick vacuum"]),
        (["spot cleaner", "bissell", "stainstriker"], ["spot cleaner"]),
        (["humidifier", "canopy", "dreo hm311", "honeywell hcm350"], ["humidifier"]),
    ]
    for s_kws, l_kws in keyword_groups:
        if any(k in t for k in s_kws):
            for lg in longs:
                lt = lg["title"].lower()
                if any(lk in lt for lk in l_kws):
                    return lg
    return None


def upsert_related_links(entries: list[dict], queue_path: Path = DEFAULT_QUEUE_PATH) -> Path:
    """Merge new Short->Long or Video entries into the Studio Linker queue JSON keyed by video_id/short_id."""
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if queue_path.exists():
        try:
            raw = json.loads(queue_path.read_text(encoding="utf-8"))
            existing = raw.get("items", []) if isinstance(raw, dict) else raw
        except Exception:
            existing = []

    merged: dict[str, dict] = {}
    for item in existing:
        key = item.get("video_id") or item.get("short_id")
        if key:
            merged[key] = item
    for entry in entries:
        key = entry.get("video_id") or entry.get("short_id")
        if key:
            merged[key] = entry

    items = sorted(
        merged.values(),
        key=lambda x: (
            x.get("channel", ""),
            x.get("date_iso") or x.get("publish_date_bst", ""),
            x.get("video_id") or x.get("short_id", ""),
        ),
    )
    payload = {
        "updated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": len(items),
        "items": items,
    }
    queue_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return queue_path


def _fetch_channel_items(channel: str, token_file: str) -> list[dict]:
    tf = Path(token_file)
    if not tf.exists():
        return []
    creds = Credentials.from_authorized_user_file(str(tf))
    yt = build("youtube", "v3", credentials=creds)
    up = yt.channels().list(mine=True, part="contentDetails").execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]

    vids, pt = [], None
    while True:
        res = yt.playlistItems().list(playlistId=up, part="contentDetails", maxResults=50, pageToken=pt).execute()
        vids.extend(x["contentDetails"]["videoId"] for x in res.get("items", []))
        pt = res.get("nextPageToken")
        if not pt:
            break

    meta = []
    for i in range(0, len(vids), 50):
        meta.extend(yt.videos().list(id=",".join(vids[i : i + 50]), part="snippet,status,contentDetails").execute().get("items", []))

    longs, shorts = [], []
    for v in meta:
        vid, st, sn = v["id"], v["status"], v["snippet"]
        pub = st.get("publishAt") or sn.get("publishedAt") or ""
        bst_date, bst_full = "", ""
        if pub:
            bst_dt = datetime.datetime.fromisoformat(pub.replace("Z", "+00:00")) + datetime.timedelta(hours=6)
            bst_date = bst_dt.strftime("%Y-%m-%d")
            bst_full = bst_dt.strftime("%Y-%m-%d %I:%M %p")
        secs = _parse_duration_secs(v["contentDetails"].get("duration", ""))
        item = {
            "id": vid,
            "title": sn.get("title", ""),
            "description": sn.get("description", ""),
            "bst_date": bst_date,
            "bst_full": bst_full,
            "privacy": st.get("privacyStatus", ""),
        }
        # Note: newly uploaded OBD2 Scanner long video iYy7s_RYiH8 can report 0s while YT finishes HD check
        if secs >= 90 or (secs == 0 and "#shorts" not in item["title"].lower()):
            longs.append(item)
        else:
            shorts.append(item)

    entries = []
    handle = CHANNEL_INFO[channel]["handle"]
    for sh in shorts:
        lg = _match_long_for_short(sh["title"], sh["description"], longs)
        if not lg:
            continue
        entries.append(
            {
                "short_id": sh["id"],
                "short_title": sh["title"],
                "channel": channel,
                "handle": handle,
                "publish_date_bst": sh["bst_date"],
                "long_id": lg["id"],
                "long_title": lg["title"],
                "long_privacy": lg["privacy"],
                "long_publish_bst": lg["bst_full"],
            }
        )
    return entries


def bootstrap_all_channels(queue_path: Path = DEFAULT_QUEUE_PATH) -> Path:
    all_entries: list[dict] = []
    for sid, stitle, bdate, lid in WISEBUYER_SEED_SHORTS:
        all_entries.append(
            {
                "short_id": sid,
                "short_title": stitle,
                "channel": "wisebuyer",
                "handle": "@WiseBuyerPicks",
                "publish_date_bst": bdate,
                "long_id": lid,
                "long_title": KNOWN_WISEBUYER_LONGS[lid],
            }
        )

    for ch, cfg in CHANNEL_INFO.items():
        try:
            fetched = _fetch_channel_items(ch, cfg["token"])
            if fetched:
                all_entries.extend(fetched)
                print(f"Synced {len(fetched)} entries from {cfg['handle']}")
        except Exception as exc:
            print(f"Skipped live API sync for {cfg['handle']} ({exc.__class__.__name__}) — using seed/existing.")

    out = upsert_related_links(all_entries, queue_path)
    data = json.loads(out.read_text(encoding="utf-8"))
    print(f"Queue saved: {out} (total={data['total']})")
    return out


def prune_public_already_linked(queue_path: Path = DEFAULT_QUEUE_PATH) -> Path:
    """Remove any public Short from queue.json that already displays a live Related video overlay on YouTube."""
    if not queue_path.exists():
        return queue_path
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    items = data.get("items", []) if isinstance(data, dict) else data

    priv_map: dict[str, str] = {}
    for ch, cfg in CHANNEL_INFO.items():
        ids = [x["short_id"] for x in items if x.get("channel") == ch]
        if not ids:
            continue
        try:
            tf = Path(cfg["token"])
            if not tf.exists():
                continue
            yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_file(str(tf)))
            for i in range(0, len(ids), 50):
                for v in yt.videos().list(id=",".join(ids[i : i + 50]), part="status").execute().get("items", []):
                    priv_map[v["id"]] = v["status"].get("privacyStatus", "")
        except Exception as exc:
            print(f"Skipping privacy lookup for {cfg['handle']} ({exc.__class__.__name__})")

    kept, removed = [], []
    for it in items:
        sid = it.get("short_id", "")
        if priv_map.get(sid) == "public":
            try:
                req = urllib.request.Request(
                    f"https://www.youtube.com/shorts/{sid}",
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                html = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", "ignore")
                has_rel = bool(
                    re.search(r'"watchEndpoint":\{"videoId":"[A-Za-z0-9_-]{11}"\}.{0,450}"BUTTON_VIEW_MODEL_STYLE_OVERLAY"', html)
                    or re.search(r'"/watch\?v=[A-Za-z0-9_-]{11}".{0,450}"BUTTON_VIEW_MODEL_STYLE_OVERLAY"', html)
                )
                if has_rel:
                    removed.append(sid)
                    continue
            except Exception:
                pass
        kept.append(it)

    payload = {
        "updated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": len(kept),
        "items": kept,
    }
    queue_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Pruned {len(removed)} already-linked public Shorts; remaining={len(kept)}")
    return queue_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build or sync YouTube Studio Related Video queue JSON.")
    parser.add_argument("--bootstrap", action="store_true", help="Sync all 4 channels into studio_linker_extension/queue.json")
    parser.add_argument("--prune-linked", action="store_true", help="Remove verified public Shorts that already have Related video")
    parser.add_argument("--out", default=str(DEFAULT_QUEUE_PATH))
    args = parser.parse_args()
    if args.bootstrap:
        bootstrap_all_channels(Path(args.out))
    if args.prune_linked:
        prune_public_already_linked(Path(args.out))
