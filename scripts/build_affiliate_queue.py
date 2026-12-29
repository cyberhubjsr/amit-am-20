"""Build sitestripe_linker_extension/queue.json from wisebuyer_product_links.md and archive/*/products.json."""
import datetime
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MD_PATH = ROOT / "logs" / "wisebuyer_product_links.md"
ARCHIVE_DIR = ROOT / "archive"
OUT_PATH = ROOT / "sitestripe_linker_extension" / "queue.json"

HANDLES = {
    "wisebuyer": "@WiseBuyerPicks",
    "desktech": "@desktechusa",
    "homelab": "@homelabusa",
    "gearlab": "@gearlabusa",
}


def parse_wisebuyer_md(path: Path) -> tuple[list[dict], dict[str, dict]]:
    """Return (items, existing_by_asin) from logs/wisebuyer_product_links.md."""
    if not path.exists():
        return [], {}

    items: list[dict] = []
    existing_short: dict[str, dict] = {}
    cur_video_num = 0
    cur_video_title = ""
    cur_video_id = ""
    last_item = None

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue

        m_hdr = re.match(r"^##\s+(\d+)\.\s+(.+)$", line)
        if m_hdr:
            cur_video_num = int(m_hdr.group(1))
            cur_video_title = m_hdr.group(2).strip()
            cur_video_id = ""
            last_item = None
            continue

        m_yt = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", line)
        if m_yt and cur_video_title:
            cur_video_id = m_yt.group(1)
            continue

        m_prod = re.match(
            r"^-\s+\*\*#(\d+)\*\*\s+(.+?)\s+[—-]\s+(https://www\.amazon\.com/dp/([A-Z0-9]{10}))",
            line,
        )
        if m_prod and cur_video_title:
            rank = int(m_prod.group(1))
            name = m_prod.group(2).strip()
            url = m_prod.group(3).strip()
            asin = m_prod.group(4).strip()
            item = {
                "key": f"wisebuyer:{cur_video_id or f'v{cur_video_num:02d}'}:{asin}",
                "channel": "wisebuyer",
                "handle": HANDLES["wisebuyer"],
                "video_num": cur_video_num,
                "video_id": cur_video_id,
                "video_title": cur_video_title,
                "rank": rank,
                "name": name,
                "asin": asin,
                "url": url,
                "short_url": "",
                "source": "wisebuyer_product_links.md",
            }
            items.append(item)
            last_item = item
            continue

        m_short = re.match(r"^(https://(?:link\.amazon|amzn\.to)/[A-Za-z0-9_-]+)$", line)
        if m_short and last_item:
            last_item["short_url"] = m_short.group(1)
            existing_short[last_item["asin"]] = {
                "short_url": last_item["short_url"],
                "video_id": cur_video_id,
            }

    return items, existing_short


def infer_channel(folder_name: str, data: dict) -> str:
    ch = (data.get("channel") or "").strip().lower()
    if ch in HANDLES:
        return ch
    fn = folder_name.lower()
    for key in HANDLES:
        if key in fn:
            return key
    return "wisebuyer"


def main():
    md_items, existing_short = parse_wisebuyer_md(MD_PATH)

    # Track seen (channel, asin) so we don't duplicate videos already listed in wisebuyer_product_links.md
    seen_ch_asin: set[tuple[str, str]] = {(it["channel"], it["asin"]) for it in md_items}
    items = list(md_items)

    # Count next video_num per channel
    next_num: dict[str, int] = {"wisebuyer": 14, "desktech": 0, "homelab": 0, "gearlab": 0}

    for pj in sorted(ARCHIVE_DIR.glob("*/products.json")):
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"SKIP {pj}: {exc}")
            continue
        batch = pj.parent.name
        ch = infer_channel(batch, data)
        products = data.get("products") or []
        if not products:
            continue

        # Check if ALL products in this batch are already in wisebuyer_product_links.md
        asins = [
            (p.get("asin") or "").strip().upper()
            for p in products
            if (p.get("asin") or "").strip()
        ]
        if ch == "wisebuyer" and asins and all((ch, a) in seen_ch_asin for a in asins):
            continue

        next_num[ch] = next_num.get(ch, 0) + 1
        v_num = next_num[ch]
        v_title = (data.get("video_title") or data.get("niche") or batch).strip()

        for p in sorted(products, key=lambda x: -int(x.get("rank", 0))):
            asin = (p.get("asin") or "").strip().upper()
            if not asin:
                url_raw = p.get("url") or p.get("amazon_url") or ""
                m = re.search(r"/dp/([A-Z0-9]{10})", url_raw)
                asin = m.group(1) if m else ""
            if not asin:
                continue
            rank = int(p.get("rank", 0))
            name = (p.get("name") or p.get("short_name") or asin).strip()
            url = f"https://www.amazon.com/dp/{asin}"
            items.append(
                {
                    "key": f"{ch}:{batch}:{asin}",
                    "channel": ch,
                    "handle": HANDLES[ch],
                    "video_num": v_num,
                    "video_id": "",
                    "batch": batch,
                    "video_title": v_title,
                    "rank": rank,
                    "name": name,
                    "asin": asin,
                    "url": url,
                    "short_url": existing_short.get(asin, {}).get("short_url", "") if ch == "wisebuyer" else "",
                    "source": f"archive/{batch}/products.json",
                }
            )
            seen_ch_asin.add((ch, asin))

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": len(items),
        "items": items,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    by_ch: dict[str, int] = {}
    pre_filled = 0
    for it in items:
        by_ch[it["channel"]] = by_ch.get(it["channel"], 0) + 1
        if it.get("short_url"):
            pre_filled += 1
    print(f"Wrote {OUT_PATH}: total={len(items)}, pre_filled_short_urls={pre_filled}, by_channel={by_ch}")


if __name__ == "__main__":
    main()
