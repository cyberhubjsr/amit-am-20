import argparse
import json
import subprocess
import sys
from pathlib import Path

CHANNEL_TOKENS = {
    "wisebuyer": "youtube_token.json",
    "desktech": "youtube_token_desktech.json",
    "homelab": "youtube_token_homelab.json",
    "gearlab": "youtube_token_gearlab.json",
}


def run_step(cmd: list[str], dry_run: bool = False, allow_fail: bool = False) -> int:
    print(f"\n>>> {' '.join(cmd)}", flush=True)
    if dry_run:
        return 0
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0 and not allow_fail:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}")
    return res.returncode


def main():
    parser = argparse.ArgumentParser(description="1-Command Low-Token Multi-Channel Top 5 Batch Runner")
    parser.add_argument("--channel", choices=list(CHANNEL_TOKENS.keys()), default="wisebuyer")
    parser.add_argument("--title", required=True, help="Short thumbnail title, e.g. 'AIR PURIFIERS'")
    parser.add_argument("--style", choices=["viral", "outlier", "tabletop"], default="viral")
    parser.add_argument("--mode", choices=["classic", "hook_first"], default="classic", help="classic=Option 1 default; hook_first=Option 2 high-retention")
    parser.add_argument("--upload", action="store_true", help="Upload & auto-schedule main video + Shorts to YouTube")
    parser.add_argument("--publish-at", default=None, help="Explicit ISO-8601 UTC publishAt for long video")
    parser.add_argument("--dry-run", action="store_true", help="Verify paths, token & script word count without rendering")
    args = parser.parse_args()

    tok = Path(CHANNEL_TOKENS[args.channel])
    print(f"Channel: {args.channel} | Mode: {args.mode} | Token: {tok} (exists={tok.exists()})", flush=True)

    script_path = Path("output/script.json")
    if script_path.exists():
        data = json.loads(script_path.read_text(encoding="utf-8"))
        words = sum(len(s.get("text", "").split()) for s in data.get("sections", []))
        print(f"Script words: {words} (target: 850-1050 for 5-6 min)", flush=True)
    else:
        print("Script: output/script.json not found yet", flush=True)

    products_path = Path("products.json")
    if products_path.exists():
        pdata = json.loads(products_path.read_text(encoding="utf-8"))
        missing_cards = [
            p.get("id", "?")
            for p in pdata.get("products", [])
            if not (p.get("pros") and (p.get("con") or "").strip() and (p.get("buy_if") or "").strip() and (p.get("skip_if") or "").strip())
        ]
        rev_files = sum(1 for p in pdata.get("products", []) if (Path("assets") / p.get("id", "_") / "reviews.json").exists())
        print(f"Reviews JSON found: {rev_files}/{len(pdata.get('products', []))} products", flush=True)
        if missing_cards:
            print(f"CARD_DATA_WARNING: Missing pros/con/buy_if/skip_if on {missing_cards} (hook_first will block generic fallback cards!)", flush=True)

    run_step([sys.executable, "scripts/generate_tts.py", "--mode", args.mode], args.dry_run)
    run_step([sys.executable, "scripts/render_video.py", "--channel", args.channel, "--mode", args.mode], args.dry_run)
    run_step([sys.executable, "scripts/make_thumbnail.py", "--style", args.style, "--title", args.title], args.dry_run)
    run_step([sys.executable, "scripts/make_shorts.py"], args.dry_run)
    run_step([sys.executable, "scripts/backup_to_drive.py", "--channel", args.channel], args.dry_run)

    if args.upload:
        up_cmd = [sys.executable, "scripts/upload_youtube.py", "--channel", args.channel, "--shorts"]
        if args.publish_at:
            up_cmd.extend(["--publish-at", args.publish_at])
        else:
            up_cmd.append("--auto-schedule")
        rc = run_step(up_cmd, args.dry_run, allow_fail=True)
        if rc != 0:
            print(f"WARNING: YouTube upload exited with code {rc} (e.g. daily channel quota); Drive backup & local files are safe!", flush=True)

    print("\nBATCH_PIPELINE_COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
