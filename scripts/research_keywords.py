import argparse
import json
import statistics
import subprocess
import urllib.parse
from pathlib import Path

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def youtube_autocomplete(query: str) -> list[str]:
    url = (
        "https://suggestqueries.google.com/complete/search"
        f"?client=firefox&ds=yt&gl=US&hl=en&q={urllib.parse.quote_plus(query)}"
    )
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list) and len(data) > 1:
                return [s for s in data[1] if isinstance(s, str)]
    except Exception:
        pass
    return []


def amazon_autocomplete(query: str) -> list[str]:
    url = (
        "https://completion.amazon.com/api/2017/suggestions"
        f"?mid=ATVPDKIKX0DER&alias=aps&prefix={urllib.parse.quote_plus(query)}"
    )
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            data = r.json()
            return [s["value"] for s in data.get("suggestions", []) if "value" in s]
    except Exception:
        pass
    return []


def ytdlp_competition(keyword: str, limit: int = 8) -> dict:
    try:
        out = subprocess.check_output(
            ["yt-dlp", f"ytsearch{limit}:{keyword}", "--dump-json", "--skip-download", "--no-warnings"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=25,
        )
        views = []
        titles = []
        for line in out.strip().splitlines():
            try:
                d = json.loads(line)
                v = d.get("view_count")
                if isinstance(v, (int, float)):
                    views.append(int(v))
                if d.get("title"):
                    titles.append(d["title"][:70])
            except Exception:
                pass
        med_views = int(statistics.median(views)) if views else 0
        return {"keyword": keyword, "samples": len(views), "median_views": med_views, "top_titles": titles[:3]}
    except Exception:
        return {"keyword": keyword, "samples": 0, "median_views": 0, "top_titles": []}


def build_short_tags(niche: str, yt_kw: list[str], amz_kw: list[str], max_chars: int = 408) -> str:
    candidates = []
    base = niche.strip().lower()
    candidates.extend([base, f"{base}s" if not base.endswith("s") else base[:-1], f"best {base}", f"best {base}s"])
    for k in yt_kw + amz_kw:
        k_clean = k.strip().lower()
        if len(k_clean.split()) <= 4 and k_clean not in candidates:
            candidates.append(k_clean)
    candidates.append("wisebuyerpicks")

    selected, total_len = [], 0
    for c in candidates:
        add_len = len(c) + (1 if selected else 0)
        if total_len + add_len <= max_chars:
            selected.append(c)
            total_len += add_len
    return ",".join(selected)


def main():
    parser = argparse.ArgumentParser(description="Free USA YouTube & Amazon Keyword Research")
    parser.add_argument("--niche", required=True, help="Seed niche, e.g. 'garden hose'")
    parser.add_argument("--out", default="output/keyword_research.md")
    args = parser.parse_args()

    niche = args.niche.strip()
    seeds = [f"best {niche}", f"top 5 {niche}", f"{niche} amazon", f"{niche} review", f"{niche} 2026"]

    yt_all = []
    for s in seeds:
        for item in youtube_autocomplete(s):
            if item not in yt_all:
                yt_all.append(item)

    amz_all = []
    for s in [niche, f"best {niche}"]:
        for item in amazon_autocomplete(s):
            if item not in amz_all:
                amz_all.append(item)

    comp = [ytdlp_competition(k) for k in [f"best {niche}", f"top 5 {niche} amazon", f"{niche} review"]]
    tags_str = build_short_tags(niche, yt_all, amz_all, max_chars=408)

    lines = [
        f"# USA Keyword Research: {niche.title()}",
        "",
        "## 1. YouTube US Autocomplete Keywords (`gl=US`)",
        *[f"- {k}" for k in yt_all[:15]],
        "",
        "## 2. Amazon US Search Suggestions (`ATVPDKIKX0DER`)",
        *[f"- {k}" for k in amz_all[:12]],
        "",
        "## 3. YouTube Competition Snapshot (`yt-dlp`)",
    ]
    for c in comp:
        lines.append(f"- **{c['keyword']}** — Median Views (Top {c['samples']}): `{c['median_views']:,}`")
        for t in c["top_titles"]:
            lines.append(f"  - *{t}*")

    lines.extend([
        "",
        f"## 4. Ready-to-Paste Short High-Volume Tags ({len(tags_str)} chars, <410 raw limit)",
        "```text",
        tags_str,
        "```",
    ])

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"RESEARCH_SAVED: {out_path} (yt={len(yt_all)}, amz={len(amz_all)}, tags_len={len(tags_str)})")


if __name__ == "__main__":
    main()
