"""Purely offline Amazon SiteStripe short-link validator.

CRITICAL RULE: Never sends HTTP requests, pings, or clicks to any
https://link.amazon/... or amzn.to URL. All validation is local string/JSON logic.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_AFFILIATE_FILE = ROOT_DIR / "amazon_affiliate_links_all.json"
DEFAULT_QUEUE_FILE = ROOT_DIR / "sitestripe_linker_extension" / "queue.json"
PRODUCTS_FILE = ROOT_DIR / "products.json"

_SHORT_URL_RE = re.compile(r"^https://(?:link\.amazon|amzn\.to)/[A-Za-z0-9_-]+$")


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def validate_round_links(
    asins: Optional[List[str]] = None,
    affiliate_file: Path = DEFAULT_AFFILIATE_FILE,
) -> Dict[str, Any]:
    """Validate affiliate short links purely offline with 0 HTTP requests.

    If `asins` is omitted, validates all items in `amazon_affiliate_links_all.json`.
    """
    data = _load_json(affiliate_file)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {
            "ok": False,
            "error": f"Affiliate file missing or invalid: {affiliate_file}",
            "total": 0,
            "missing": list(asins or []),
            "empty": [],
            "bad_format": [],
            "duplicates": [],
            "offline_only": True,
        }

    items = data["items"]
    by_asin: Dict[str, Dict[str, Any]] = {}
    seen_short: Dict[str, str] = {}
    duplicates: List[Dict[str, str]] = []
    empty: List[str] = []
    bad_format: List[Dict[str, str]] = []

    for it in items:
        asin = str(it.get("asin", "")).strip()
        short_url = str(it.get("short_url", "") or "").strip()
        if not asin:
            continue
        by_asin[asin] = it
        if not short_url:
            empty.append(asin)
            continue
        if not _SHORT_URL_RE.match(short_url):
            bad_format.append({"asin": asin, "short_url": short_url})
            continue
        if short_url in seen_short and seen_short[short_url] != asin:
            duplicates.append({
                "asin": asin,
                "duplicate_of": seen_short[short_url],
                "short_url": short_url,
            })
        else:
            seen_short[short_url] = asin

    missing: List[str] = []
    target_asins = [a.strip() for a in (asins or []) if a and a.strip()]
    if target_asins:
        target_set: Set[str] = set(target_asins)
        for a in target_asins:
            it = by_asin.get(a)
            if not it or not str(it.get("short_url", "") or "").strip():
                missing.append(a)
        empty = [a for a in empty if a in target_set]
        bad_format = [x for x in bad_format if x["asin"] in target_set]
        duplicates = [x for x in duplicates if x["asin"] in target_set or x["duplicate_of"] in target_set]

    ok = (len(missing) == 0 and len(empty) == 0 and len(bad_format) == 0 and len(duplicates) == 0)
    return {
        "ok": ok,
        "total": len(target_asins) if target_asins else len(by_asin),
        "missing": missing,
        "empty": empty,
        "bad_format": bad_format,
        "duplicates": duplicates,
        "offline_only": True,
    }


def extract_asins_from_products_json(products_path: Path = PRODUCTS_FILE) -> List[str]:
    data = _load_json(products_path)
    if not data:
        return []
    products = data.get("products", data) if isinstance(data, dict) else data
    asins: List[str] = []
    if isinstance(products, list):
        for p in products:
            if isinstance(p, dict) and p.get("asin"):
                asins.append(str(p["asin"]).strip())
    return asins


def sync_short_urls_to_queue(
    affiliate_file: Path = DEFAULT_AFFILIATE_FILE,
    queue_file: Path = DEFAULT_QUEUE_FILE,
) -> int:
    """Copy verified short_url values into sitestripe_linker_extension/queue.json."""
    aff = _load_json(affiliate_file)
    queue = _load_json(queue_file)
    if not aff or not queue:
        return 0
    smap = {
        str(it["asin"]).strip(): str(it["short_url"]).strip()
        for it in aff.get("items", [])
        if it.get("asin") and it.get("short_url")
    }
    synced = 0
    for it in queue.get("items", []):
        a = str(it.get("asin", "")).strip()
        if a in smap and not str(it.get("short_url", "") or "").strip():
            it["short_url"] = smap[a]
            synced += 1
    if synced > 0:
        tmp = queue_file.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(queue, f, indent=2, ensure_ascii=False)
        tmp.replace(queue_file)
    return synced
