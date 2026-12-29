"""Backfill high-converting YouTube tags onto archived Round 2-4 videos (23-38)
that were uploaded with empty tags due to the old '## YouTube Tags' regex bug.

Usage:
  python scripts/backfill_youtube_tags.py           # Dry-run preview (0 quota)
  python scripts/backfill_youtube_tags.py --apply   # Update Long videos (+ --shorts for linked Shorts)
"""
import argparse
import json
from pathlib import Path

from upload_youtube import (
    CHANNEL_TOKENS,
    get_youtube_service,
    normalize_and_cap_tags,
    parse_seo_markdown,
    yt_weighted_tag_len,
)

# Verified mapping from CHANNEL_NICHES.md / archive folders (23-38)
ARCHIVED_LONGS = [
    ("wisebuyer", "5U1hQ86xZRI", "archive/23_wisebuyer_air_purifiers"),
    ("desktech",  "kdwvRrUCSbc", "archive/24_desktech_4k_webcams"),
    ("homelab",   "jQxfDynspqw", "archive/25_homelab_robot_vacuums"),
    ("gearlab",   "t2QoYJO8bs8", "archive/26_gearlab_power_stations"),
    ("desktech",  "n8VKCW8D7Ec", "archive/27_desktech_portable_monitors"),
    ("homelab",   "doRB1o5Ce3Q", "archive/28_homelab_blenders"),
    ("gearlab",   "iYy7s_RYiH8", "archive/29_gearlab_obd2_scanners"),
    ("wisebuyer", "luOpwei1obQ", "archive/30_wisebuyer_humidifiers"),
    ("desktech",  "E7oiGZKZNC0", "archive/31_desktech_wireless_mice"),
    ("homelab",   "KfzuhvkbmTU", "archive/32_homelab_airfryer_ovens"),
    ("gearlab",   "g1X_z7siGS4", "archive/33_gearlab_battery_chargers"),
    ("wisebuyer", "i_4OaVR4z-0", "archive/34_wisebuyer_space_heaters"),
    ("desktech",  "vLWgCFzUUvs", "archive/35_desktech_docking_stations"),
    ("homelab",   "slKruL7z4N0", "archive/36_homelab_ro_filters"),
    ("wisebuyer", "LYDd7VfNNC4", "archive/37_wisebuyer_dehumidifiers"),
    ("gearlab",   "4tAj7xmLTtY", "archive/38_gearlab_impact_wrenches"),
]


def build_jobs(include_shorts: bool) -> list[tuple[str, str, str, list[str]]]:
    jobs = []
    for ch, vid_id, arch_dir in ARCHIVED_LONGS:
        seo_path = Path(arch_dir) / "output" / "youtube_seo_and_description.md"
        if not seo_path.exists():
            continue
        _, _, tags = parse_seo_markdown(seo_path)
        if not tags:
            continue
        jobs.append((ch, vid_id, f"LONG {Path(arch_dir).name}", tags))
        if include_shorts:
            rl_path = Path(arch_dir) / "output" / "related_links.json"
            if rl_path.exists():
                short_tags = normalize_and_cap_tags(tags[:10] + ["shorts", "amazon finds"], max_yt_chars=485)
                for row in json.loads(rl_path.read_text(encoding="utf-8")):
                    sid = row.get("short_id")
                    if sid:
                        jobs.append((ch, sid, f"SHORT {Path(arch_dir).name}", short_tags))
    return jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Push updated tags via YouTube Data API v3")
    parser.add_argument("--shorts", action="store_true", help="Also backfill linked Shorts in related_links.json")
    parser.add_argument("--force", action="store_true", help="Overwrite even if video already has >= 8 tags")
    parser.add_argument("--include-public", action="store_true", help="Also update already-public videos (default: scheduled/private only)")
    args = parser.parse_args()

    jobs = build_jobs(args.shorts)
    print(f"Prepared {len(jobs)} tag backfill jobs (apply={args.apply}, shorts={args.shorts}, include_public={args.include_public})", flush=True)
    if not args.apply:
        for ch, vid_id, label, tags in jobs:
            print(f"  [{ch:9s}] {vid_id} | {label:38s} | {len(tags):2d} tags | {yt_weighted_tag_len(tags):3d}/500 | {tags[:3]}", flush=True)
        return

    services = {}
    updated = skipped = failed = 0
    for ch, vid_id, label, tags in jobs:
        if ch not in services:
            services[ch] = get_youtube_service(ch)
        yt = services[ch]
        try:
            items = yt.videos().list(part="snippet,status", id=vid_id).execute().get("items", [])
            if not items:
                print(f"  MISS: {vid_id} ({label})", flush=True)
                failed += 1
                continue
            sn = items[0]["snippet"]
            st = items[0].get("status", {})
            if st.get("privacyStatus") == "public" and not args.include_public:
                print(f"  SKIP_PUBLIC: {vid_id} ({label}) already published", flush=True)
                skipped += 1
                continue
            cur_tags = sn.get("tags") or []
            if len(cur_tags) >= 8 and not args.force:
                print(f"  SKIP: {vid_id} ({label}) already has {len(cur_tags)} tags", flush=True)
                skipped += 1
                continue
            sn["tags"] = tags
            yt.videos().update(part="snippet", body={"id": vid_id, "snippet": sn}).execute()
            print(f"  OK: {vid_id} ({label}) {len(cur_tags)} -> {len(tags)} tags ({yt_weighted_tag_len(tags)}/500)", flush=True)
            updated += 1
        except Exception as e:
            print(f"  ERR: {vid_id} ({label}) -> {e}", flush=True)
            failed += 1

    print(f"DONE: updated={updated}, skipped={skipped}, failed={failed}", flush=True)


if __name__ == "__main__":
    main()
