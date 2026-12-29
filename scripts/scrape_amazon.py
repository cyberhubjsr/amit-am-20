import json
import os
import re
import time
import urllib.parse
from pathlib import Path

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def search_amazon_product(query: str) -> str | None:
    """Search Amazon for a product name and return the first non-sponsored ASIN canonical URL."""
    url = f"https://www.amazon.com/s?k={urllib.parse.quote_plus(query)}"
    try:
        r = SESSION.get(url, timeout=20)
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "html.parser")
        for div in soup.select('div[data-component-type="s-search-result"]'):
            asin = div.get("data-asin", "").strip()
            if not asin:
                continue
            # Skip sponsored if possible
            if div.select_one("span.puis-label-popover-default"):
                continue
            return f"https://www.amazon.com/dp/{asin}"
        # Fallback: any ASIN in search results
        for div in soup.select("div[data-asin]"):
            asin = div.get("data-asin", "").strip()
            if len(asin) == 10 and asin.isalnum():
                return f"https://www.amazon.com/dp/{asin}"
    except Exception as e:
        print(f"Search error for {query}: {e}")
    return None


def extract_media_from_product_page(url: str) -> tuple[list[str], list[str]]:
    """Extract hiRes image URLs and any mp4 video URLs from an Amazon product page."""
    images: list[str] = []
    videos: list[str] = []
    try:
        r = SESSION.get(url, timeout=20)
        if r.status_code != 200:
            return images, videos
        html = r.text

        # Extract hiRes images from colorImages / imageBlockATF
        hi_res = re.findall(r'"hiRes"\s*:\s*"(https://[^"]+)"', html)
        large = re.findall(r'"large"\s*:\s*"(https://[^"]+)"', html)
        for img_url in hi_res + large:
            if img_url not in images and not img_url.endswith(".gif"):
                images.append(img_url)

        # Extract mp4 video URLs if present
        mp4s = re.findall(r'(https://[^"\'\\]+\.mp4[^"\'\\]*)', html)
        for v in mp4s:
            v_clean = v.replace("\\u002F", "/").replace("\\/", "/")
            if v_clean not in videos:
                videos.append(v_clean)
    except Exception as e:
        print(f"Page extract error for {url}: {e}")
    return images[:10], videos[:2]


def download_file(url: str, dest: Path) -> bool:
    try:
        r = SESSION.get(url, timeout=25, stream=True)
        if r.status_code == 200:
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    f.write(chunk)
            return dest.stat().st_size > 10_000
    except Exception:
        pass
    return False


def main():
    products_path = Path("products.json")
    data = json.loads(products_path.read_text(encoding="utf-8"))

    for prod in data["products"]:
        pid = prod["id"]
        name = prod["name"]
        out_dir = Path("assets") / pid
        out_dir.mkdir(parents=True, exist_ok=True)

        url = prod.get("amazon_url", "").strip()
        if not url:
            url = search_amazon_product(name) or ""
            prod["amazon_url"] = url
            time.sleep(1.5)

        if not url:
            print(f"[{pid}] Could not find Amazon URL for: {name}")
            continue

        images, videos = extract_media_from_product_page(url)
        saved_imgs = 0
        for idx, img_url in enumerate(images, 1):
            ext = ".jpg"
            dest = out_dir / f"img_{idx:02d}{ext}"
            if download_file(img_url, dest):
                saved_imgs += 1

        saved_vids = 0
        for idx, vid_url in enumerate(videos, 1):
            dest = out_dir / f"vid_{idx:02d}.mp4"
            if download_file(vid_url, dest):
                saved_vids += 1

        print(f"[{pid}] {name} -> URL={url} | imgs={saved_imgs} | vids={saved_vids}")
        time.sleep(1.5)

    products_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("SCRAPE_COMPLETE")


if __name__ == "__main__":
    main()
