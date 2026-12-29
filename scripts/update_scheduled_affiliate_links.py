"""Safely add/upgrade real Amazon Associates short links (https://link.amazon/...)
and Amazon Associates disclosure on ALL SCHEDULED (non-public, publishAt set)
videos (Longs + Shorts) across all 4 channels.

Usage:
  python scripts/update_scheduled_affiliate_links.py           # Dry-run preview (read-only)
  python scripts/update_scheduled_affiliate_links.py --apply   # Apply updates via YouTube Data API v3
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from upload_youtube import (
    CHANNEL_TOKENS,
    ensure_affiliate_disclosure,
    get_youtube_service,
)

# Verified Long video_id -> archive batch folder (from CHANNEL_NICHES.md + TODO.md)
KNOWN_LONG_TO_BATCH = {
    "jTiH-wHTwxM": "14_wisebuyer_garden_carts",
    "mnz5cAC9EZM": "15_wisebuyer_stick_vacuums",
    "Qu21eS4aUPM": "16_desktech_usb_mics",
    "8K6ZTMh_bII": "17_homelab_airfryers",
    "Tl-34bnyjzU": "18_gearlab_tire_inflators",
    "IMRMkMye8rI": "19_wisebuyer_spot_cleaners",
    "2S8lkE9CKFk": "20_desktech_anc_headphones",
    "S8lFFA5Gajg": "21_homelab_meat_thermometers",
    "XU14kV2dHoc": "22_gearlab_dashcams",
    "5U1hQ86xZRI": "23_wisebuyer_air_purifiers",
    "kdwvRrUCSbc": "24_desktech_4k_webcams",
    "jQxfDynspqw": "25_homelab_robot_vacuums",
    "t2QoYJO8bs8": "26_gearlab_power_stations",
    "n8VKCW8D7Ec": "27_desktech_portable_monitors",
    "doRB1o5Ce3Q": "28_homelab_blenders",
    "iYy7s_RYiH8": "29_gearlab_obd2_scanners",
    "luOpwei1obQ": "30_wisebuyer_humidifiers",
    "E7oiGZKZNC0": "31_desktech_wireless_mice",
    "KfzuhvkbmTU": "32_homelab_airfryer_ovens",
    "g1X_z7siGS4": "33_gearlab_battery_chargers",
    "i_4OaVR4z-0": "34_wisebuyer_space_heaters",
    "vLWgCFzUUvs": "35_desktech_docking_stations",
    "slKruL7z4N0": "36_homelab_ro_filters",
    "LYDd7VfNNC4": "37_wisebuyer_dehumidifiers",
    "4tAj7xmLTtY": "38_gearlab_impact_wrenches",
    "F7362bHvU9A": "39_wisebuyer_steam_mops",
    "fyqS-OsQ4EI": "40_desktech_standing_desks",
    "9XtkaRb1lzU": "41_homelab_nugget_ice_makers",
    "ngjuFy8TLVg": "42_gearlab_shop_vacuums",
}

KEYWORD_TO_BATCH = [
    ("wisebuyer", "garden cart", "14_wisebuyer_garden_carts"),
    ("wisebuyer", "cordless stick vacuum", "15_wisebuyer_stick_vacuums"),
    ("wisebuyer", "carpet spot cleaner", "19_wisebuyer_spot_cleaners"),
    ("wisebuyer", "air purifier", "23_wisebuyer_air_purifiers"),
    ("wisebuyer", "humidifier", "30_wisebuyer_humidifiers"),
    ("wisebuyer", "space heater", "34_wisebuyer_space_heaters"),
    ("wisebuyer", "dehumidifier", "37_wisebuyer_dehumidifiers"),
    ("wisebuyer", "steam mop", "39_wisebuyer_steam_mops"),
    ("desktech", "usb microphone", "16_desktech_usb_mics"),
    ("desktech", "noise cancelling headphones", "20_desktech_anc_headphones"),
    ("desktech", "webcam", "24_desktech_4k_webcams"),
    ("desktech", "portable monitor", "27_desktech_portable_monitors"),
    ("desktech", "mouse", "31_desktech_wireless_mice"),
    ("desktech", "mice", "31_desktech_wireless_mice"),
    ("desktech", "dock", "35_desktech_docking_stations"),
    ("desktech", "standing desk", "40_desktech_standing_desks"),
    ("homelab", "air fryer", "17_homelab_airfryers"),
    ("homelab", "meat thermometer", "21_homelab_meat_thermometers"),
    ("homelab", "robot vacuum", "25_homelab_robot_vacuums"),
    ("homelab", "blender", "28_homelab_blenders"),
    ("homelab", "reverse osmosis", "36_homelab_ro_filters"),
    ("homelab", "ro system", "36_homelab_ro_filters"),
    ("homelab", "ro filter", "36_homelab_ro_filters"),
    ("homelab", "ice maker", "41_homelab_nugget_ice_makers"),
    ("gearlab", "tire inflator", "18_gearlab_tire_inflators"),
    ("gearlab", "dash cam", "22_gearlab_dashcams"),
    ("gearlab", "power station", "26_gearlab_power_stations"),
    ("gearlab", "obd2", "29_gearlab_obd2_scanners"),
    ("gearlab", "battery charger", "33_gearlab_battery_chargers"),
    ("gearlab", "impact wrench", "38_gearlab_impact_wrenches"),
    ("gearlab", "shop vac", "42_gearlab_shop_vacuums"),
]

# Distinctive lowercase tokens ignored when matching a Short to 1 specific product
STOP_TOKENS = {
    "the", "and", "for", "with", "pro", "max", "plus", "mini", "gen", "ultra",
    "best", "top", "smart", "cordless", "portable", "wireless", "electric",
    "digital", "automatic", "compact", "heavy", "duty", "home", "room",
    "large", "small", "air", "purifier", "humidifier", "dehumidifier", "space",
    "heater", "steam", "mop", "vacuum", "robot", "stick", "spot", "cleaner",
    "carpet", "upholstery", "power", "station", "portable", "monitor", "webcam",
    "dock", "docking", "standing", "desk", "mouse", "mice", "blender", "oven",
    "fryer", "toaster", "water", "filter", "countertop", "reverse", "osmosis",
    "system", "ice", "maker", "nugget", "impact", "wrench", "battery", "charger",
    "scanner", "obd2", "shop", "vac", "wet", "dry", "gallon", "inch", "pint",
    "liter", "lbs", "watts", "wh", "ft", "sq", "usb", "thunderbolt", "oled",
    "series", "edition", "black", "white", "grey", "gray", "blue", "red",
    "kit", "tool", "only", "bare", "new", "2026", "amazon", "review",
}

TAG_URL_RE = re.compile(
    r"https?://(?:www\.)?amazon\.com/(?:dp|gp/product)/([A-Z0-9]{10})(?:\?[^\s\)\]\}>]*)?",
    flags=re.I,
)
YT_LINK_RE = re.compile(r"(?:youtu\.be/|youtube\.com/watch\?v=)([A-Za-z0-9_-]{11})")


def load_affiliate_index():
    data = json.loads(Path("amazon_affiliate_links_all.json").read_text(encoding="utf-8"))
    items = data["items"] if isinstance(data, dict) else data
    asin_to_short: dict[str, str] = {}
    by_vid: dict[tuple[str, str], list[dict]] = {}
    by_batch: dict[tuple[str, str], list[dict]] = {}
    for it in items:
        asin = (it.get("asin") or "").strip().upper()
        su = (it.get("short_url") or "").strip()
        if asin and su.startswith(("https://link.amazon/", "https://amzn.to/")):
            asin_to_short.setdefault(asin, su)
        ch = it["channel"]
        vid_id = (it.get("video_id") or "").strip()
        if vid_id:
            by_vid.setdefault((ch, vid_id), []).append(it)
        batch = (it.get("batch") or "").strip()
        if batch:
            by_batch.setdefault((ch, batch), []).append(it)

    # Also cross-index WiseBuyer videos (which have video_id but no batch field) via KNOWN_LONG_TO_BATCH
    for long_id, bname in KNOWN_LONG_TO_BATCH.items():
        for (ch, vid), plist in list(by_vid.items()):
            if vid == long_id and (ch, bname) not in by_batch:
                by_batch[(ch, bname)] = plist

    # Build short_id -> batch from archive/*/output/related_links.json
    rl_short_to_batch: dict[str, str] = {}
    for rl in Path("archive").glob("*/output/related_links.json"):
        bname = rl.parent.parent.name
        try:
            for row in json.loads(rl.read_text(encoding="utf-8")):
                if row.get("short_id"):
                    rl_short_to_batch[row["short_id"]] = bname
                if row.get("long_id"):
                    KNOWN_LONG_TO_BATCH.setdefault(row["long_id"], bname)
        except Exception:
            pass

    return asin_to_short, by_vid, by_batch, rl_short_to_batch


def short_label(name: str) -> str:
    n = re.sub(r"\s+", " ", (name or "").strip())
    return n if len(n) <= 58 else n[:55].rstrip() + "..."


def match_single_product_for_short(title: str, desc: str, prods: list[dict]) -> dict | None:
    """Return the unique matching product if the Short clearly spotlights 1 model."""
    t_low = (title or "").lower()
    if re.search(r"part\s*[123]\b", t_low):
        return None
    hay = f"{t_low}\n{(desc or '').lower()}"
    best_score = 0
    best_items: list[dict] = []
    for p in prods:
        p_name = (p.get("name") or "").lower()
        # Extract meaningful alphanumeric tokens (brand + model numbers)
        raw_toks = re.findall(r"[a-z0-9][a-z0-9-]{1,}", p_name)
        toks = [t for t in raw_toks if t not in STOP_TOKENS and len(t) >= 2]
        score = 0
        # Prefer title hits strongly; give extra weight to alphanumeric model numbers (e.g. s8201, hm311, c1000, nt301)
        for t in set(toks):
            is_model = bool(re.search(r"\d", t)) and len(t) >= 3
            if re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", t_low):
                score += 6 if is_model else 3
            elif re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", hay):
                score += 3 if is_model else 1
        # Check exact brand substring in title (first token)
        if raw_toks and raw_toks[0] not in STOP_TOKENS and raw_toks[0] in t_low:
            score += 2
        if score > best_score:
            best_score = score
            best_items = [p]
        elif score == best_score and score > 0:
            best_items.append(p)
    if best_score >= 4 and len(best_items) == 1:
        return best_items[0]
    # Also check title-only if description mentioned multiple models
    if len(best_items) > 1:
        t_scores = []
        for p in best_items:
            raw_toks = [t for t in re.findall(r"[a-z0-9][a-z0-9-]{1,}", (p.get("name") or "").lower()) if t not in STOP_TOKENS]
            ts = sum((6 if re.search(r"\d", t) else 3) for t in set(raw_toks) if re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", t_low))
            t_scores.append((ts, p))
        t_scores.sort(key=lambda x: x[0], reverse=True)
        if len(t_scores) >= 2 and t_scores[0][0] >= 5 and t_scores[0][0] > t_scores[1][0]:
            return t_scores[0][1]
    return None


def resolve_products(channel: str, vid_id: str, title: str, desc: str, by_vid, by_batch, rl_short_to_batch):
    if (channel, vid_id) in by_vid:
        return f"vid:{vid_id}", sorted(by_vid[(channel, vid_id)], key=lambda x: x.get("rank", 99), reverse=True)
    bname = KNOWN_LONG_TO_BATCH.get(vid_id) or rl_short_to_batch.get(vid_id)
    if bname and (channel, bname) in by_batch:
        return f"batch:{bname}", sorted(by_batch[(channel, bname)], key=lambda x: x.get("rank", 99), reverse=True)
    # Check parent youtu.be/<id> inside description (very reliable for Shorts!)
    for pid in YT_LINK_RE.findall(desc or ""):
        if (channel, pid) in by_vid:
            return f"parent_vid:{pid}", sorted(by_vid[(channel, pid)], key=lambda x: x.get("rank", 99), reverse=True)
        pb = KNOWN_LONG_TO_BATCH.get(pid)
        if pb and (channel, pb) in by_batch:
            return f"parent_batch:{pb}", sorted(by_batch[(channel, pb)], key=lambda x: x.get("rank", 99), reverse=True)
    # Keyword fallback for older Shorts missing parent link in known map
    low = (title or "").lower()
    for fch, kw, target in KEYWORD_TO_BATCH:
        if channel == fch and kw in low and (channel, target) in by_batch:
            return f"kw:{target}", sorted(by_batch[(channel, target)], key=lambda x: x.get("rank", 99), reverse=True)
    return "UNMAPPED", []


def insert_block_nicely(desc: str, block: str, is_short: bool) -> str:
    d = (desc or "").rstrip()
    if not d:
        return block
    if not is_short:
        # Insert right before Chapters / 00:00 (or malformed @:00!)
        m_ch = re.search(r"(?m)^(?:Chapters:\s*\n)?(?:00:00|@:00)\b", d)
        if m_ch:
            before = d[:m_ch.start()].rstrip()
            after = d[m_ch.start():]
            return f"{before}\n\n{block}\n\n{after}"
    # Insert before Amazon Disclosure if present
    m_disc = re.search(r"(?m)^(?:⚖️\s*)?Affiliate Disclosure:", d)
    if m_disc:
        before = d[:m_disc.start()].rstrip()
        after = d[m_disc.start():]
        return f"{before}\n\n{block}\n\n{after}"
    # Else insert before trailing pure-hashtag line
    lines = d.split("\n")
    last = lines[-1].strip()
    toks = last.split()
    if toks and all(t.startswith("#") and len(t) > 1 for t in toks):
        body = "\n".join(lines[:-1]).rstrip()
        return f"{body}\n\n{block}\n\n{last}" if body else f"{block}\n\n{last}"
    return f"{d}\n\n{block}"


def transform_description(
    channel: str,
    title: str,
    desc: str,
    is_short: bool,
    prods: list[dict],
    asin_to_short: dict[str, str],
) -> tuple[str, str]:
    """Return (new_desc, action_summary)."""
    cur = desc or ""
    actions = []

    # 1. If existing full amazon.com/dp/ASIN?tag=... URLs are present (Round 5), upgrade in-place to short_url!
    replaced = 0

    def _repl(m: re.Match) -> str:
        nonlocal replaced
        asin = m.group(1).upper()
        su = asin_to_short.get(asin)
        if su:
            replaced += 1
            return su
        return m.group(0)

    if TAG_URL_RE.search(cur):
        cur = TAG_URL_RE.sub(_repl, cur)
        if replaced:
            actions.append(f"upgraded_{replaced}_urls")

    # 2. If still no link.amazon/ or amzn.to/ link present, insert affiliate link block
    low = cur.lower()
    if "link.amazon/" not in low and "amzn.to/" not in low and prods:
        if is_short:
            single = match_single_product_for_short(title, cur, prods)
            if single and single.get("short_url"):
                block = f"🛒 Check Current Price on Amazon (Affiliate Link):\n{short_label(single['name'])}: {single['short_url']}"
                cur = insert_block_nicely(cur, block, is_short=True)
                actions.append(f"inserted_1_short({single['asin']})")
            else:
                lines = [
                    f"#{p['rank']} {short_label(p['name'])}: {p['short_url']}"
                    for p in prods
                    if p.get("short_url")
                ]
                if lines:
                    block = "🛒 Check Current Prices on Amazon (Affiliate Links):\n" + "\n".join(lines)
                    cur = insert_block_nicely(cur, block, is_short=True)
                    actions.append(f"inserted_{len(lines)}_all")
        else:
            lines = [
                f"#{p['rank']} {short_label(p['name'])}: {p['short_url']}"
                for p in prods
                if p.get("short_url")
            ]
            if lines:
                block = "🛒 Check Current Prices on Amazon (Affiliate Links):\n" + "\n".join(lines)
                cur = insert_block_nicely(cur, block, is_short=False)
                actions.append(f"inserted_{len(lines)}_long")

    # 3. Always ensure Amazon Associates disclosure is present
    before_disc = cur
    cur = ensure_affiliate_disclosure(cur, channel)
    if cur != before_disc:
        actions.append("added_disclosure")

    if not actions:
        actions.append("no_change")
    return cur, ",".join(actions)


def _parse_dur_secs(dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", dur or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Push updates via YouTube Data API v3")
    parser.add_argument("--channel", default="all", choices=["all", *CHANNEL_TOKENS.keys()])
    args = parser.parse_args()

    asin_to_short, by_vid, by_batch, rl_short_to_batch = load_affiliate_index()
    channels = list(CHANNEL_TOKENS.keys()) if args.channel == "all" else [args.channel]

    plan = []
    services = {}
    for ch in channels:
        yt = get_youtube_service(ch)
        services[ch] = yt
        ch_res = yt.channels().list(part="contentDetails", mine=True).execute()
        up_id = ch_res["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        vid_ids, pt = [], None
        while True:
            pl = yt.playlistItems().list(part="contentDetails", playlistId=up_id, maxResults=50, pageToken=pt).execute()
            vid_ids.extend(pi["contentDetails"]["videoId"] for pi in pl.get("items", []))
            pt = pl.get("nextPageToken")
            if not pt:
                break
        for i in range(0, len(vid_ids), 50):
            det = yt.videos().list(part="snippet,status,contentDetails", id=",".join(vid_ids[i : i + 50])).execute()
            for v in det.get("items", []):
                st = v.get("status", {})
                sn = v.get("snippet", {})
                priv = st.get("privacyStatus")
                pub_at = st.get("publishAt") or ""
                # Strictly SCHEDULED only (never touch public or non-scheduled private drafts)
                if priv == "public" or not pub_at:
                    continue
                dur_s = _parse_dur_secs(v.get("contentDetails", {}).get("duration", ""))
                title = sn.get("title", "")
                old_desc = sn.get("description", "")
                is_short = "#shorts" in title.lower() or (0 < dur_s < 90)
                src, prods = resolve_products(ch, v["id"], title, old_desc, by_vid, by_batch, rl_short_to_batch)
                new_desc, action = transform_description(ch, title, old_desc, is_short, prods, asin_to_short)
                plan.append({
                    "channel": ch,
                    "id": v["id"],
                    "is_short": is_short,
                    "publishAt": pub_at,
                    "title": title,
                    "source": src,
                    "action": action,
                    "changed": new_desc != old_desc,
                    "old_len": len(old_desc),
                    "new_len": len(new_desc),
                    "over_limit": len(new_desc) > 4950,
                    "snippet": sn,
                    "old_desc": old_desc,
                    "new_desc": new_desc,
                })

    unmapped = [p for p in plan if p["source"] == "UNMAPPED"]
    oversize = [p for p in plan if p["over_limit"]]
    to_change = [p for p in plan if p["changed"] and not p["over_limit"]]
    print(f"Scheduled found: {len(plan)} (LONG={sum(not p['is_short'] for p in plan)}, SHORT={sum(p['is_short'] for p in plan)})")
    print(f"To update: {len(to_change)} | Unmapped: {len(unmapped)} | Over 4950 chars: {len(oversize)}")
    print(f"Est. write quota: {len(to_change) * 50} units")

    # Save readable dry-run audit log
    log_lines = []
    for p in sorted(plan, key=lambda x: (x["channel"], x["publishAt"], x["is_short"])):
        k = "SHORT" if p["is_short"] else "LONG "
        log_lines.append(
            f"[{p['channel']:9s}] [{k}] {p['id']} | {p['publishAt']} | src={p['source']:30s} | act={p['action']:34s} | {p['old_len']:4d}->{p['new_len']:4d} | {p['title'][:58]}"
        )
    Path("logs/aff_update_dryrun.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    # Print summary + sample previews
    for u in unmapped:
        print("  UNMAPPED:", u["channel"], u["id"], u["title"])
    for o in oversize:
        print("  OVERSIZE:", o["channel"], o["id"], o["new_len"], o["title"])
    print("\n--- SAMPLE TRANSFORMED DESCRIPTIONS ---")
    seen_types = set()
    for p in plan:
        t = ("short" if p["is_short"] else "long") + ":" + p["action"].split(",")[0].split("(")[0]
        if t in seen_types:
            continue
        seen_types.add(t)
        print(f"\n[{t}] {p['channel']} {p['id']} ({p['source']} | {p['action']})\n{p['new_desc'][:1000]}")

    if not args.apply:
        print("\nDRY-RUN complete. Review logs/aff_update_dryrun.txt then re-run with --apply.")
        return

    if unmapped:
        print("ABORTING: unmapped scheduled videos detected!", flush=True)
        return

    updated = skipped = failed = 0
    report = []
    for p in plan:
        if not p["changed"]:
            skipped += 1
            report.append({"id": p["id"], "channel": p["channel"], "status": "skipped", "action": p["action"]})
            continue
        if p["over_limit"]:
            failed += 1
            report.append({"id": p["id"], "channel": p["channel"], "status": "over_limit", "len": p["new_len"]})
            continue
        sn = dict(p["snippet"])
        sn["description"] = p["new_desc"]
        try:
            services[p["channel"]].videos().update(part="snippet", body={"id": p["id"], "snippet": sn}).execute()
            updated += 1
            print(f"  OK [{p['channel']:9s}] {p['id']} ({p['action']}) {p['old_len']}->{p['new_len']}", flush=True)
            report.append({"id": p["id"], "channel": p["channel"], "status": "updated", "action": p["action"], "len": p["new_len"]})
        except Exception as e:
            failed += 1
            print(f"  ERR [{p['channel']:9s}] {p['id']} -> {e}", flush=True)
            report.append({"id": p["id"], "channel": p["channel"], "status": "error", "error": str(e)})

    Path("logs/aff_update_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDONE: updated={updated}, skipped={skipped}, failed={failed}", flush=True)


if __name__ == "__main__":
    main()
