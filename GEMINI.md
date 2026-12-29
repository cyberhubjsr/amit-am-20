# WiseBuyerPicks — YouTube Top 5 Amazon Product Review Context

This workspace runs a reusable, config-driven pipeline for the **@WiseBuyerPicks** YouTube channel (`https://www.youtube.com/@WiseBuyerPicks`), targeting **USA buyers (`English - United States`)**.

## 1. Non-Negotiable Content & Visual Rules
1. **Runtime:** Every main review video MUST be **5 to 8 minutes** (`300s` to `480s`, `~900–1,150` spoken words) at `1920x1080`, `30fps`, H.264 + AAC 192kbps.
2. **Voiceover Only (Zero BGM):** Use male Edge-TTS (`en-US-ChristopherNeural`) normalized to `-14 LUFS`. Include **ZERO background music** anywhere and **mute all raw product video clips**.
3. **Zero Female Appearances:** Strictly exclude any image, video frame, or thumbnail element showing a woman or girl. Only clean product shots, infographics, or neutral/male hands-only clips.
4. **Zero Corner Logos / Watermarks / Amazon Logos:** Never overlay channel logos, corner badges, **Amazon logos, Amazon smile arrows, Prime badges, or "Amazon's Choice" / Amazon "Best Seller" badges** anywhere in videos, Shorts, or thumbnails; discard any scraped/downloaded media containing them or any watermarks.
5. **Zero Baked-In End-Screen Boxes:** Keep the outro clean and full-frame so native YouTube Studio End Screens (`Subscribe` + `Best for viewer`) can be added at the final ~19s.
6. **Smooth Motion:** Always use OpenCV sub-pixel `cv2.warpAffine` zoom in `scripts/render_video.py` and `scripts/make_shorts.py` (never raw FFmpeg `zoompan`, which causes jitter).

## 2. Channel Preferences & Style Cache
- **Style Config:** [STYLE_LIBRARY.json](./STYLE_LIBRARY.json) (`active_style_id`: `"style_1"` default). Never re-scrape YouTube reference URLs when `STYLE_LIBRARY.json` already exists.
- **Render Modes (`--mode`):** Option 1 `classic` (default, unchanged) vs Option 2 `hook_first` (high-retention A/B mode: `0:00` muted video cuts + burned hook captions + `1.0s` stinger after hook + `1.2s` bumpers + `rate="+8%"` + subtle whoosh SFX; script guide: [script_hook_first_guide.md](./templates/script_hook_first_guide.md)).
- **Product Config:** [products.json](./products.json) (countdown order `#5` down to `#1`, with canonical `https://www.amazon.com/dp/<ASIN>` URLs).
- **Thumbnail Styles (`scripts/make_thumbnail.py`):**
  - **Pre-Generated Locally & Pushed in Git (Dec 26, 2026+):** Do NOT run `make_thumbnail.py` inside GitHub Actions (`render_round.yml`). Always generate and visually audit `queue/<round>/<channel>/output/thumbnail.jpg` locally first and push it to git; `render_round.yml` copies it directly into `output/thumbnail.jpg`.
  - **Niche Backdrop Rotation:** Always rotate channel-specific 16:9 backdrops from [thumbnail_rotation.json](./templates/thumbnails/thumbnail_rotation.json) so consecutive videos never look identical (`wisebuyer`, `desktech`, `homelab`, `gearlab`).
  - `--style tabletop` (`thumb_clean_tabletop`): Red `TOP 5` box + Black `[Category]` box header, vibrant green studio gradient, warm wood shelf at bottom, 5 crisp cutouts standing side-by-side.
  - `--style outlier` (`thumb_outlier_action`): Tilted `TOP 5 BEST` + yellow outlined category banner over blurred contextual outdoor/environment backdrop + wood shelf + 5 cutouts.
- **Shorts Traffic Funnel (PAUSED — Long-Video-Only Mode as of Dec 26, 2026):** Do NOT generate or upload Shorts in workflows (`render_round.yml`, `upload_from_artifact.yml`, `upload_from_drive.yml`) unless the user explicitly re-enables Shorts. `scripts/make_shorts.py` stays in the repo for optional future use.

## 3. USA YouTube SEO & Upload Standards
- **Titles:** Provide both **Short High-CTR Titles (`<60` chars)** and **Full SEO Titles**, keeping desire, relief, and anticipation without over-claiming.
- **Descriptions:** Keep **2 versions** in `output/youtube_seo_and_description.md` (Version 1 full detailed **`4,000–4,600` chars**, strictly `<4,850` so YouTube's 5,000-char limit is never exceeded — structured with `🏆 #1 Pick` line 1, full `#5→#1` spec/pro/con/BUY-IF/SKIP-IF summaries, Buying Guide, Buyer FAQ, `00:00` chapters, affiliate links, and **1** clean Associates disclosure; plus Version 2 hook-first mobile-optimized).
- **Tags:** Prioritize crisp **2–3 word high-search-volume keywords** (matching the first 200 chars of the description) and stay under **410 raw chars** (`~460/500` in YouTube Studio).
- **Upload Settings:** Audience: `No, it's not made for kids`, Age restriction: `No`, Category: `Howto & Style` (or matching US niche), Video Language: `English (United States)`, Location: `United States` (never Bangladesh), Show likes: `ON`, Instant Premiere: `OFF`.
- **Posting Schedule (USA EST -> Bangladesh BST):**
  - Long Video Weekend Golden Slot: `8:00–10:00 AM EST` (`7:00–9:00 PM BST` winter / `6:00–8:00 PM BST` summer).
  - Long Video Weekday Slot: `3:00–5:00 PM EST` (`2:00–4:00 AM BST`).
  - Shorts Daily Slots (3/day): `11:00 AM, 3:30 PM, 7:30 PM EST` (`10:00 PM, 2:30 AM, 6:30 AM BST`).

## 4. Token-Efficiency & OAuth Renewal Rules
- **Token Renewal:** Always renew expired YouTube/Drive OAuth tokens one channel at a time via `python scripts/renew_token.py --channel <wisebuyer|desktech|homelab|gearlab|drive>` (and verify with `--check`), per [AGENT_PLAYBOOK.md](./AGENT_PLAYBOOK.md). Never overwrite a token without verifying the returned channel handle matches.
- Never print raw HTML, full DOM trees, full transcripts, or verbose FFmpeg logs into chat. Redirect render logs to `./logs/`.
- Do not rewrite modular scripts on future batches unless a new feature or bugfix is needed—update `products.json`, run the scripts, and audit `assets/audit_grid_1.jpg` thoroughly **once on the first pass** (discarding any bad images/clips upfront), then use **one compact `assets/video_audit.jpg` contact sheet** per rendered video as the final check (skip heavy dense 1s re-audits unless a raw clip is flagged).
- When gathering Amazon images/videos, prefer the user's Chrome Extension (`./chrome_extension/`) -> `Downloads/amazon_media/product_*.json` -> `python scripts/import_downloads.py` when Amazon blocks direct HTTP scraping.
- **Colab Fast Upload (Zip + Local Unzip):** Google Drive API has no native server-side unzip. When uploading a project bundle to Google Drive for Colab, compress it into a single `.zip`, upload that single file to `MyDrive/`, and unzip inside Colab directly onto local fast SSD (`!unzip -q /content/drive/MyDrive/WiseBuyerStudio.zip -d /content/`) for much faster upload and render I/O.

## 5. Multi-Channel Niche Map (Always Check Before Product Selection)
For all product selection across our 4 channels, always follow [CHANNEL_NICHES.md](./CHANNEL_NICHES.md) and avoid repeating already-archived topics (`archive/`):
- **`@WiseBuyerPicks` (`wisebuyer`):** Garden, Lawn & Outdoor Living + Everyday Home Cleaning & Climate/Air Comfort Appliances (`Howto & Style`, `en-US-ChristopherNeural`)
- **`@desktechusa` (`desktech`):** PC Peripherals, Ergonomic Office Setup, Creator Audio/Video Gear & Workspace Tech (`Science & Tech`, `en-US-AndrewNeural`)
- **`@homelabusa` (`homelab`):** Smart Home & Kitchen Appliances (`Howto & Style`, `en-US-BrianNeural`)
- **`@gearlabusa` (`gearlab`):** Cordless Power Tools, Garage Equipment & Automotive / Workshop Gear (`Howto & Style`, `en-US-EricNeural`)

## 6. Growth, Title & Funnel Learnings (Always Apply on New Batches)
- **Strict 1 Long Video / Day / Channel:** Never publish 2+ long videos on the same channel on the same day (Dec 17 & Dec 20 multi-uploads split early test impressions and left `0–2` view videos).
- **Prefer Short `<60`-Char Hook/Comparison Titles:** Our Dec 2026 audit showed curiosity/comparison titles (e.g. `Dreo vs Vornado: Which Space Heater Is Actually Worth It?`, `5 Portable Monitors Ranked: Don't Buy Until You See This`, `Is Your Mouse Causing Wrist Pain?`) consistently beat long `Best 5 ... on Amazon | Brand vs Brand` titles.
- **Shorts → Long Funnel Priority:** Shorts pull `60–700+` views while new Longs average `4–17` views. Always link every Short's **Related video** to its matching Long video once the Long video goes public (check `related_links.json` queue).
- **Focus on Data-Backed Winning Sub-Niches:** Prioritize topics matching our top performers:
  - `@gearlabusa`: Automotive/mechanic & garage tools (`Torque Wrenches`, `Wet/Dry Shop Vacuums`, `OBD2 Scanners`).
  - `@desktechusa`: Monitor/workspace upgrades & ergonomics (`Portable Monitors`, `Docking Stations`, `Ergonomic Mice`).
  - `@homelabusa`: Sub-$100 smart kitchen gadgets & high-utility appliances (`Slow Cookers`, `Meat Thermometers`).
  - `@WiseBuyerPicks`: Problem-solving cleaning & seasonal comfort (`Carpet Spot Cleaners`, `Space Heaters`).
- **Don't Over-Optimize Tags:** Tags are secondary to Topic, Thumbnail+Title (CTR), and first-30s retention (`hook_first`). Use `scripts/research_keywords.py` (YouTube Autocomplete) for real search queries rather than guessing "high-volume" tags.
- **Weekly Pinterest Traffic Funnel Reminder:** Remind the user once a week to run `python scripts/export_pinterest_csv.py` and bulk-upload the 4 deduplicated CSVs (`output/pinterest/pinterest_*.csv`) to the **`Top 5 Amazon Picks`** board on each Pinterest Business account (`WiseBuyerPicks`, `DeskTech USA`, `HomeLab USA`, `GearLab USA`).

## 7. Anti-AI Human Script & Visual Rules (Apply on Round 13+ Scripts)
1. **Zero AI Clichés:** Never write *"undisputed powerhouse"*, *"game-changer"*, *"boasts"*, *"delve into"*, *"look no further"*, *"in this video we'll explore"*, *"stands out with dependable performance"*, or repeated template closers (*"Overall, X is a practical choice"*).
2. **Natural Conversational Voice:** Use contractions (`it's`, `don't`, `won't`, `you'll`), short/varied sentences (avg `<= 16` words), direct verdicts, and honest critical-review drawbacks (*"Here's the catch — push too hard and it stalls."*).
3. **Price & Value Comparisons:** Call out real trade-offs directly between picks (*"Don't spend $258 on Zojirushi if you cook rice once a month — grab the $34 Aroma."*).
4. **Hands-On Visuals & Motion Variety:** Prioritize muted real-action `vid_*.mp4` clips (neutral/male hands only) + curated `image_order` (`Hero -> Action -> Specs -> Kit`) so videos never look like a robotic slideshow.
5. **Pre-Publish Safety & Sales:** Always verify `0` women/girls, `0` Amazon logos/badges, exact `1280x720` high-CTR thumbnail, `20/20` `link.amazon/...` short URLs, and include the auto-generated **Pinned Comment** (`output/pinned_comment.txt`).
