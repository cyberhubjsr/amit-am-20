# Agent Workflow Documentation: Amazon Top 5 Review Video Pipeline

## 1. Overview
This workspace implements a modular, config-driven, token-efficient pipeline to produce:
- A 5-to-8-minute (300s–480s) 1920x1080 30fps YouTube product review video (`./output/final_review_video.mp4`)
- A 1280x720 high-CTR YouTube thumbnail (`./output/thumbnail.jpg`)
- A complete YouTube SEO & timestamped description (`./output/youtube_seo_and_description.md`)

## 2. Style Library (`STYLE_LIBRARY.json`)
Three distinct review styles are cached in `STYLE_LIBRARY.json`:
- **`style_1` (Authoritative Tech & Tool Breakdown)**: ~155 WPM, 8.5s image hold, amber/slate lower-thirds, structured 6-point product breakdown.
- **`style_2` (Fast-Paced Buyer's Guide)**: ~165 WPM, 7.0s image hold, emerald/navy lower-thirds, punchy category-first framing.
- **`style_3` (Hands-On Workshop Deep Dive)**: ~145 WPM, 9.5s image hold, orange/stone lower-thirds, durability-focused pacing.

All styles enforce:
- **Zero background music** (male Edge-TTS voiceover only, raw Amazon clips muted)
- **Zero female appearances** in video or thumbnail
- **Zero corner logos/watermarks**
- **Zero baked-in end-screen boxes**

## 4. Signature Thumbnail Styles (Added from Channel Reference)
Future runs of `scripts/make_thumbnail.py` follow two proven channel templates saved in `STYLE_LIBRARY.json`:
1. **`thumb_clean_tabletop` (Clean Studio Lineup):**
   - Top banner: Red `[TOP 5]` box on the left + solid Black `[Product Category]` box on the right (`Montserrat-Black`, bold white text).
   - Backdrop: Vibrant green studio gradient + realistic light wooden tabletop across the bottom ~28%.
   - Foreground: All 5 product cutouts lined up cleanly side-by-side across the wooden table with natural grounding contact shadows.
2. **`thumb_outlier_action` (High-CTR Outdoor/Contextual Lineup):**
   - Top banner: Tilted, overlapping action text (`TOP 5 BEST` + bold category name with thick black outline and bright yellow/white contrast).
   - Backdrop: Contextual blurred outdoor/environment background (e.g., lush green garden for tools, campsite for lanterns, outdoor home for cameras) + tabletop/surface base.
   - Foreground: All 5 product cutouts large and crisp, arranged edge-to-edge across the lower 65%.

## 3. How to Run Future Batches
On future runs, **do not rewrite the scripts**:
1. Update `./products.json` with the new niche, 5 products (rank #5 to #1), and `active_style_id` (`style_1`, `style_2`, or `style_3`).
2. Run the pipeline scripts in order:
   - `python scripts/scrape_amazon.py`
   - `python scripts/make_grid.py` (inspect `./assets/audit_grid_1.jpg` once and delete any flagged files)
   - Write `./output/script.json` (900–1,150 words)
   - `python scripts/generate_tts.py`
   - `python scripts/render_video.py`
   - `python scripts/make_thumbnail.py`
   - Generate `./output/youtube_seo_and_description.md` from `./output/timeline.json`
