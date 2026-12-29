---
name: produce-top5-video
description: >-
  End-to-end production runbook for creating a 5-to-8-minute Top 5 Amazon product review video,
  5-product tabletop/outlier thumbnail, 3 vertical YouTube Shorts, and USA-targeted SEO package
  for @WiseBuyerPicks. Use whenever the user gives a new niche or 5 Amazon products to produce a video batch.
---

# Produce Top 5 Amazon Review Video Batch

## Step 1: Configure Products & Canonical URLs
1. Verify all 5 products are active and in stock on `amazon.com` (`https://www.amazon.com/dp/<ASIN>`). Replace any unavailable item with an active best-seller in the same tier.
2. Update [products.json](../../products.json) in countdown order (`rank: 5` down to `rank: 1`, `product_5` to `product_1`) with `short_name`, `badge`, `key_specs`, and `amazon_url`.
3. Update `ASIN_FOLDER_MAP` in [popup.js](../../chrome_extension/popup.js) so the Chrome Extension auto-maps each new ASIN to `product_5`..`product_1`.

## Step 2: Gather & Audit Product Media
1. Run `python scripts/scrape_amazon.py`. If Amazon bot-checks any product (`imgs=0`), ask the user to open those Amazon URLs in Chrome and click **Save Media Links** in the Chrome Extension, then run `python scripts/import_downloads.py`.
2. Run `python scripts/make_grid.py` to build `./assets/audit_grid_1.jpg`. Inspect it once via `read_file`, plus build/inspect `./assets/video_audit.jpg` across multiple timestamps for any `.mp4` files.
3. Delete every image or video containing a woman/girl, corner watermark, low-res graphic, or wrong product. Keep 5–8 clean visuals per product.

## Step 3: Script & Normalized Voiceover
1. Write `./output/script.json` totaling **900–1,150 words**:
   - `01_intro` (~55 words / ~21s): Use user's hook + intro promise.
   - `02_product_5` to `06_product_1` (~160–200 words / ~60–75s each): Performance, materials/build, capacity/dimensions, ergonomics/setup, real-world use, 1 honest drawback, `"Overall, [Product] is a practical choice for [Ideal Buyer]"`.
   - `07_outro` (~55 words / ~19s): Wrap-up + description link CTA.
2. Run `python scripts/generate_tts.py`. Confirm `output/timeline.json` total duration is between `300s` and `480s`.
3. Shorten `.srt` cues to single-line `<= 46` chars so captions never collide with lower-thirds.

## Step 4: Render Long Video, Thumbnail & Shorts
1. Run `python scripts/render_video.py` (uses `cv2.warpAffine` jitter-free zoom, blurred pillarboxes, muted clips, black/white/red rank bumpers, blue-accent lower-thirds, zero BGM/logos/end-screen boxes).
2. Verify `./output/final_review_video.mp4` via `ffprobe` (`1920x1080`, `30fps`, `300s–480s`) and inspect a multi-timestamp sample grid.
3. Update cutout overrides in [make_thumbnail.py](../../scripts/make_thumbnail.py) for the 5 new products and run `python scripts/make_thumbnail.py --style tabletop --title "<Category>"` (or `--style outlier`). Inspect `./output/thumbnail.jpg`.
4. Update `SHORTS_DEFS` in [make_shorts.py](../../scripts/make_shorts.py) for the 3 best hooks (`#1 winner`, `#2 standout`, `#5/intro pain-point`) and run `python scripts/make_shorts.py`. Verify durations (`30–45s`, `1080x1920`).

## Step 5: Generate USA SEO & Upload Package
1. Generate `./output/subtitles_us.srt` (merged shifted cues from `timeline.json`).
2. Save `./output/youtube_seo_and_description.md` with Short (`<60` chars) & Full Titles, Version 1 & Version 2 Descriptions with exact `00:00` chapters, Pinned Comment, `<410` raw char short high-volume Tags, Playlist suggestions, and USA Upload Settings.
3. Save `./output/shorts/shorts_seo.md` with first-200-char keyword-loaded descriptions and Related Video linking checklist.
