"""Refresh description model order and chapter timestamps from the rendered timeline."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def chapter_stamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _format_model_line(product: dict) -> str:
    name = product.get("short_name") or product.get("name") or f"Product #{product['rank']}"
    badge = (product.get("badge") or "").strip()
    rating = str(product.get("rating") or "").strip()
    price = str(product.get("price") or "").strip()
    parts = []
    if badge:
        parts.append(badge)
    if rating and f"{rating}\u2605" not in badge:
        parts.append(f"{rating}\u2605")
    if price:
        parts.append(price)
    details = " \u2022 ".join(parts)
    link = (product.get("short_url") or product.get("url") or "").strip()
    line = f"#{product['rank']} {name}" + (f" ({details})" if details else "")
    if link:
        line += f": {link}"
    return line


def update_seo(timeline_path: Path, products_path: Path, seo_path: Path) -> None:
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    products = json.loads(products_path.read_text(encoding="utf-8"))
    sections = timeline.get("sections") or []
    if not sections or sections[0].get("start_sec") != 0:
        raise ValueError("Rendered timeline has no chapter beginning at 00:00.")

    models = ["Featured Models (#5 to #1):"]
    for product in sorted(products.get("products", []), key=lambda item: int(item["rank"]), reverse=True):
        models.append(_format_model_line(product))

    chapters = []
    for section in sections:
        kind = section.get("type")
        if kind == "intro":
            title = "Intro"
        elif kind == "outro":
            title = "Final Verdict"
        else:
            title = section.get("title") or section.get("id", "Product review")
        chapters.append(f"{chapter_stamp(section.get('start_sec', 0))} {title}")

    lines = seo_path.read_text(encoding="utf-8").splitlines()
    model_start = next((i for i, line in enumerate(lines) if line.strip().startswith("Featured Models")), None)
    chapter_start = next((i for i, line in enumerate(lines) if re.match(r"^\d{2}:\d{2}(?::\d{2})?\s", line)), None)
    disclosure = next((i for i, line in enumerate(lines) if line.startswith("Affiliate Disclosure:")), None)
    if model_start is None or chapter_start is None or disclosure is None or not (model_start < chapter_start < disclosure):
        raise ValueError(f"Could not locate model list and chapters in {seo_path}.")

    replacement = models + [""] + chapters + [""]
    updated = lines[:model_start] + replacement + lines[disclosure:]

    # Also refresh chapter block in Version 2 (Mobile Hook-First) if present
    v2_header = next((i for i, line in enumerate(updated) if "Version 2" in line), None)
    if v2_header is not None:
        v2_ch_start = next((i for i in range(v2_header, len(updated)) if re.match(r"^\d{2}:\d{2}(?::\d{2})?\s", updated[i])), None)
        v2_disc = next((i for i in range(v2_ch_start or v2_header, len(updated)) if updated[i].startswith("Affiliate Disclosure:")), None)
        if v2_ch_start is not None and v2_disc is not None and v2_ch_start < v2_disc:
            updated = updated[:v2_ch_start] + chapters + [""] + updated[v2_disc:]

    seo_path.write_text("\n".join(updated).rstrip() + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeline", type=Path, default=Path("output/timeline.json"))
    parser.add_argument("--products", type=Path, default=Path("products.json"))
    parser.add_argument("--seo", type=Path, default=Path("output/youtube_seo_and_description.md"))
    args = parser.parse_args()
    update_seo(args.timeline, args.products, args.seo)
    print(f"SEO_CHAPTERS_UPDATED: {args.seo}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
