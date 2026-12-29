"""Fetch Amazon product metadata & images via RapidAPI (Real-Time Amazon Data).

Never hardcode API keys. Set RAPIDAPI_KEY in your environment (or GitHub Actions Secret):
  PowerShell:  $env:RAPIDAPI_KEY="YOUR_KEY"
  Bash/Linux:  export RAPIDAPI_KEY="YOUR_KEY"

Usage:
  python scripts/fetch_rapidapi.py --query "cordless torque wrench" --limit 5
  python scripts/fetch_rapidapi.py --asins B001,B002,B003,B004,B005 --download-images
  python scripts/fetch_rapidapi.py --query "space heater" --limit 5 --out output/rapidapi_products.json
"""
import argparse
import json
import os
import sys
from pathlib import Path

import requests

DEFAULT_HOST = "real-time-amazon-data.p.rapidapi.com"


def rapid_get(host: str, api_key: str, endpoint: str, params: dict) -> dict:
    url = f"https://{host}{endpoint}"
    headers = {
        "x-rapidapi-key": api_key,
        "x-rapidapi-host": host,
    }
    resp = requests.get(url, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def normalize_search_item(it: dict) -> dict:
    asin = it.get("asin") or ""
    return {
        "asin": asin,
        "title": it.get("product_title") or "",
        "price": it.get("product_price") or "",
        "rating": it.get("product_star_rating") or "",
        "rating_count": it.get("product_num_ratings") or 0,
        "url": it.get("product_url") or (f"https://www.amazon.com/dp/{asin}" if asin else ""),
        "image_urls": [u for u in [it.get("product_photo")] if u],
    }


def normalize_detail_item(d: dict) -> dict:
    asin = d.get("asin") or ""
    photos = []
    if d.get("product_photo"):
        photos.append(d["product_photo"])
    for p in d.get("product_photos") or []:
        if p and p not in photos:
            photos.append(p)
    return {
        "asin": asin,
        "title": d.get("product_title") or "",
        "price": d.get("product_price") or "",
        "rating": d.get("product_star_rating") or "",
        "rating_count": d.get("product_num_ratings") or 0,
        "url": d.get("product_url") or (f"https://www.amazon.com/dp/{asin}" if asin else ""),
        "about": d.get("about_product") or [],
        "image_urls": photos[:8],
    }


def download_images(products: list[dict], assets_dir: Path):
    for idx, prod in enumerate(products, 1):
        pdir = assets_dir / f"product_{idx}"
        pdir.mkdir(parents=True, exist_ok=True)
        for j, img_url in enumerate(prod.get("image_urls") or [], 1):
            out = pdir / f"img_{j:02d}.jpg"
            try:
                r = requests.get(img_url, timeout=20)
                if r.ok and len(r.content) > 2000:
                    out.write_bytes(r.content)
            except Exception as e:
                print(f"  WARN: failed to download {img_url} -> {e}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", help="Search query (uses 1 RapidAPI request)")
    parser.add_argument("--asins", help="Comma-separated ASINs (uses 1 request per ASIN)")
    parser.add_argument("--limit", type=int, default=5, help="Max products from search (default: 5)")
    parser.add_argument("--country", default="US", help="Amazon marketplace country code (default: US)")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"RapidAPI host (default: {DEFAULT_HOST})")
    parser.add_argument("--out", default="output/rapidapi_products.json", help="Output JSON path")
    parser.add_argument("--download-images", action="store_true", help="Download images to assets/product_1..N/")
    args = parser.parse_args()

    api_key = os.environ.get("RAPIDAPI_KEY", "").strip()
    if not api_key:
        print("ERROR: Set RAPIDAPI_KEY environment variable first.", file=sys.stderr)
        sys.exit(1)

    if not args.query and not args.asins:
        print("ERROR: Provide either --query or --asins.", file=sys.stderr)
        sys.exit(1)

    products = []
    if args.query:
        print(f"Searching RapidAPI ({args.country}): {args.query!r}", flush=True)
        data = rapid_get(args.host, api_key, "/search", {"query": args.query, "country": args.country, "page": "1"})
        raw_items = (data.get("data") or {}).get("products") or []
        products = [normalize_search_item(x) for x in raw_items[: args.limit]]
    else:
        asin_list = [a.strip() for a in args.asins.split(",") if a.strip()]
        for asin in asin_list:
            print(f"Fetching ASIN: {asin}", flush=True)
            data = rapid_get(args.host, api_key, "/product-details", {"asin": asin, "country": args.country})
            products.append(normalize_detail_item(data.get("data") or {"asin": asin}))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(products, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(products)} product(s) -> {out_path}", flush=True)

    if args.download_images:
        download_images(products, Path("assets"))
        print("Downloaded product images into assets/product_1..N/", flush=True)


if __name__ == "__main__":
    main()
