import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def download_binary(url: str, dest: Path) -> bool:
    try:
        r = requests.get(url, headers=HEADERS, timeout=30, stream=True)
        if r.status_code == 200:
            with open(dest, "wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    f.write(chunk)
            return dest.stat().st_size > 10_000
    except Exception:
        pass
    return False


def download_m3u8(url: str, dest: Path) -> bool:
    subprocess.run(
        ["ffmpeg", "-y", "-i", url, "-c", "copy", "-bsf:a", "aac_adtstoasc", str(dest)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dest.exists() and dest.stat().st_size > 20_000


def import_json_manifest(jpath: Path) -> None:
    data = json.loads(jpath.read_text(encoding="utf-8"))
    pname = data.get("folder") or jpath.stem
    dest_dir = Path("assets") / pname
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Clear old mismatched files in this folder first if importing fresh
    for old in dest_dir.iterdir():
        if old.is_file():
            old.unlink()

    img_ok = 0
    for idx, u in enumerate(data.get("images", [])[:12], 1):
        ext = ".jpg"
        for cand in (".png", ".webp", ".jpeg"):
            if cand in u.lower():
                ext = cand
                break
        if download_binary(u, dest_dir / f"img_{idx:02d}{ext}"):
            img_ok += 1

    vid_ok = 0
    for idx, u in enumerate(data.get("videos", [])[:3], 1):
        if download_binary(u, dest_dir / f"vid_{idx:02d}.mp4"):
            vid_ok += 1

    if vid_ok == 0:
        for idx, u in enumerate(data.get("m3u8", [])[:2], 1):
            if download_m3u8(u, dest_dir / f"vid_hls_{idx:02d}.mp4"):
                vid_ok += 1

    # Persist real Amazon buyer review metadata & affiliate URL alongside product media
    asin = (data.get("asin") or "").strip().upper()
    canonical_url = f"https://www.amazon.com/dp/{asin}" if asin and asin != "UNKNOWN" else data.get("url", "")
    aff_url = (data.get("affiliate_url") or "").strip()
    assoc_tag = (data.get("associate_tag") or "").strip()
    if not aff_url and asin and asin != "UNKNOWN" and Path("affiliate_config.json").exists():
        try:
            cfg = json.loads(Path("affiliate_config.json").read_text(encoding="utf-8"))
            if cfg.get("enabled"):
                fallback_tag = (cfg.get("default_tag") or "").strip()
                if fallback_tag:
                    aff_url = f"{canonical_url}?tag={fallback_tag}"
                    assoc_tag = fallback_tag
        except Exception:
            pass

    rev_payload = {
        "asin": asin,
        "url": canonical_url,
        "short_link": (data.get("short_link") or "").strip(),
        "affiliate_url": aff_url,
        "associate_tag": assoc_tag,
        "title": data.get("title", ""),
        "price": data.get("price", ""),
        "rating": data.get("rating", ""),
        "rating_count": data.get("rating_count", ""),
        "reviews_summary": data.get("reviews_summary", ""),
        "review_aspects": data.get("review_aspects", []),
        "top_positive_reviews": data.get("top_positive_reviews", []),
        "top_critical_reviews": data.get("top_critical_reviews", []),
        "top_reviews": data.get("top_reviews", []),
    }
    rev_count = len(rev_payload["top_reviews"])
    has_meta = any([rev_payload["price"], rev_payload["rating"], rev_payload["rating_count"], rev_payload["reviews_summary"], rev_payload["affiliate_url"], rev_count])
    if has_meta:
        (dest_dir / "reviews.json").write_text(json.dumps(rev_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    meta_note = f", {rev_count} reviews" if rev_count else ""
    if rev_payload["rating"]:
        meta_note += f" (rating={rev_payload['rating']})"
    if rev_payload["price"]:
        meta_note += f" ({rev_payload['price']})"
    print(f"[{pname}.json] downloaded {img_ok} images, {vid_ok} videos{meta_note} -> {dest_dir}")


def main():
    dl_root = Path(os.path.expanduser("~")) / "Downloads" / "amazon_media"
    if not dl_root.exists():
        print(f"Not found: {dl_root}")
        return

    # 1. JSON URL manifests (instant export from extension)
    for jpath in sorted(dl_root.glob("*.json")):
        import_json_manifest(jpath)

    # 2. Legacy ZIP exports (if any)
    for zpath in sorted(dl_root.glob("*.zip")):
        pname = zpath.stem
        dest_dir = Path("assets") / pname
        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath, "r") as zf:
            zf.extractall(dest_dir)
        print(f"[{pname}.zip] extracted -> {dest_dir}")

    # 3. Legacy folders (if any)
    for pdir in sorted(dl_root.iterdir()):
        if not pdir.is_dir():
            continue
        dest_dir = Path("assets") / pdir.name
        dest_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(pdir.iterdir()):
            if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".mp4"):
                shutil.copy2(f, dest_dir / f.name)


if __name__ == "__main__":
    main()
