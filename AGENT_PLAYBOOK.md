# WiseBuyerPicks 4-Channel Autonomous Video Pipeline — Agent & Model Playbook

This workspace runs a unified, **low-token, studio-branded Top 5 Amazon Product Review pipeline** across **4 YouTube Channels**:

| Channel Key | Channel Name & Handle | OAuth Token File | YouTube Category | Brand Theme Accent | Intro Stinger Cache |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `wisebuyer` | **WiseBuyerPicks** (`@WiseBuyerPicks`) | `youtube_token.json` | `26` (Howto & Style) | Emerald `#16C45E` + Gold `#FACC15` | `templates/wisebuyer_intro_stinger_v2.mp4` |
| `desktech` | **Desk Tech USA** (`@desktechusa`) | `youtube_token_desktech.json` | `28` (Science & Tech) | Cyan `#00E5FF` + Cobalt `#2563EB` | `templates/desktech_intro_stinger_v2.mp4` |
| `homelab` | **HomeLab USA** (`@homelabusa`) | `youtube_token_homelab.json` | `26` (Howto & Style) | Mint `#10CD8E` + Teal `#14B8A6` | `templates/homelab_intro_stinger_v2.mp4` |
| `gearlab` | **GearLab USA** (`@gearlabusa`) | `youtube_token_gearlab.json` | `26` (Howto & Style) | Blazing Orange `#FF7E0C` + Amber | `templates/gearlab_intro_stinger_v2.mp4` |

*(Google Drive backup OAuth uses `drive_token.json` and backs up to `WiseBuyerPicks_Backups/<channel>_<niche>/`. See [CHANNEL_NICHES.md](./CHANNEL_NICHES.md) for each channel's niche boundaries and already-covered topics before product selection.)*

---

## Non-Negotiable Content & Quality Rules
1. **Runtime:** Every main review video MUST be **5 to 8 minutes** (`300s`–`480s`, target **`860–1,120` spoken words**) at `1920x1080`, `30fps`, `H.264 + AAC 192kbps`.
2. **Voiceover Only (Zero BGM):** `en-US-ChristopherNeural` via Edge-TTS normalized to `-14 LUFS`. Mute all raw Amazon product clips (`-an`).
3. **Zero Female Appearances:** Inspect BOTH `assets/audit_grid_1.jpg` AND the dense `assets/video_audit.jpg` contact sheet (`0.5s`–`10.0s` every 1s, plus representative frames throughout) before release. The GitHub Actions gate conservatively quarantines source files with detected people and blocks a rendered video when people are detected; it does not infer gender. Human review is required because detectors can miss people or flag clean frames.
4. **Zero Corner Logos / Watermarks / Amazon Logos:** Keep rendered frames clean (channel subscribe watermarks are handled natively by YouTube API `watermarks/set`). Strictly discard any scraped image or video clip containing **Amazon logos, smile arrows, Prime badges, or Amazon's Choice / Best Seller badges**.
5. **Zero Baked-In End-Screen Boxes:** Keep the `outro` full-frame (`make_outro_card` renders a 5-product leaderboard without blocking YouTube Studio's final ~19s End Screen area).
6. **Zero Product/Affiliate Links in Descriptions (current user rule):** Keep clean model lists, chapters (`00:00`), and tags without product affiliate URLs unless requested (`scripts/upload_youtube.py` automatically appends the Amazon Affiliate Disclosure to all uploads).
7. **Smooth Motion:** `render_video.py` and `make_shorts.py` use OpenCV sub-pixel `cv2.warpAffine` zoom (never FFmpeg `zoompan`).
8. **Keep Source Image Backgrounds:** Do not use AI or heuristic background removal in videos or thumbnails. Fit the original product photo into the stage and preserve its complete background.

## GitHub Actions AI Quality Gate

The `render_round.yml` workflow uses local open-source tools on the runner; it does not call GitHub Models or a paid vision API.

- Before rendering, `scripts/quality_gate.py pre` scans product images and video frames with YOLO and local Tesseract OCR. Detected people or blocked Amazon/Prime/Best Seller text are moved into `assets/_quality_quarantine/` so they are not rendered. If a product has no remaining still image, the workflow stops.
- After rendering, `scripts/quality_gate.py post` checks the long video and Shorts for detectable people or blocked OCR text, then validates H.264, 30 fps, expected resolution, duration, audio stream, thumbnail dimensions, subtitle cues, and the expected three Shorts.
- A post-render flag or technical failure stops the job before Drive delivery and YouTube upload. The workflow still uploads the report and contact sheet as artifacts for review.
- The person detector flags any person and does not infer gender. OCR can miss logos and can misread text; it cannot certify that every frame is clean. Review `assets/pre_quality_review.jpg`, `assets/video_audit.jpg`, and `logs/quality_gate_*.json` before release when a batch needs visual sign-off.

---

## Human Review Before Delivery

- The render job uploads a GitHub Artifact first. Drive delivery runs in the `production-review` environment after the artifact has been reviewed; configure required reviewers for that environment in repository Settings.
- Every successful approved render backs up the round/channel source product data and media, generated output and metadata, TTS audio referenced by the timeline, and available quality reports/contact sheets to `WiseBuyerOutputs/<round>/<channel>_YYYYMMDD_HHMMSS_BDT/{source,output,audio,review}`. A `review/backup_manifest.json` records file paths, byte sizes, SHA-256 hashes, and upload outcomes. Missing or invalid Drive credentials or any failed file upload fail delivery.
- OAuth tokens, client secrets, environment files, temporary render references, and caches are excluded from Drive backups.
- YouTube upload, when enabled, uses the same review-gated delivery job.

## What Each Script Does (Low-Token Architecture)

### 1. Chrome Extension (`chrome_extension/`)
- Update `ASIN_FOLDER_MAP` in `chrome_extension/popup.js` with the 5 countdown ASINs (`product_5` down to `product_1`).
- User clicks **`Save All 5 Products (1-Click)`** (0 AI tokens!) to download `product_1.json` .. `product_5.json` into `~/Downloads/amazon_media/`.
- Note: For multi-batch overnight queues, copy each batch's 5 JSONs into `queue/<batch_name>/`.

### 2. Import, Grid & Video Frame Audit
```powershell
python scripts/import_downloads.py
python scripts/make_grid.py
```
Then generate `assets/video_audit.jpg` (4 frames per `.mp4`), view BOTH grids via `read_file`, and delete any female-appearance or watermarked files.

### 3. `products.json` + `output/script.json` + `output/youtube_seo_and_description.md` + `scripts/make_shorts.py`
In `products.json`, always set:
- `"channel"`: `"wisebuyer" | "desktech" | "homelab" | "gearlab"`
- Per product: `"id"`, `"rank"`, `"name"`, `"short_name"`, `"badge"`, `"key_specs"`, `"buy_if"`, `"skip_if"`, `"asin"`, `"url"`, `"rating"`, `"specs"`, `"pros"`, `"con"`.

### 4. One-Command Batch Production & Upload (`scripts/run_batch.py`)
Run everything in a single command (redirect logs to `logs/` to avoid polluting context):
```powershell
# Option 1 (default): Classic Studio Review
python scripts/run_batch.py --channel homelab --title "AIR PURIFIERS" --upload > logs/run_batch_homelab.log 2>&1

# Option 2 (A/B test): High-Retention Hook-First (see templates/script_hook_first_guide.md)
python scripts/run_batch.py --channel homelab --title "AIR PURIFIERS" --mode hook_first --upload > logs/run_batch_homelab_hf.log 2>&1
```
Inside `run_batch.py`, it executes in sequence:
1. `scripts/generate_tts.py` — Checks word count (`840–1080` target), synthesizes Edge-TTS, normalizes `-14 LUFS`, builds `output/timeline.json` and wrapped `output/subtitles_us.srt` (`<= 44` chars/line).
2. `scripts/render_video.py --channel <ch>` — Uses cached `templates/<ch>_intro_stinger_v2.mp4` (`2.2s`), frosted-glass intro title card, `2.0s` Pro Product Reveal transitions (darkened blurred product preview + channel-specific 3D ring/gear/HUD + slide-in spec card), channel lower-thirds, top rating pill, `BUY IF` (emerald) / `SKIP IF` (coral) verdict card, and 5-card Final Leaderboard outro.
3. `scripts/make_thumbnail.py --style outlier --title "<SHORT TITLE>"` — Saves `1280x720` `output/thumbnail.jpg`.
4. `scripts/make_shorts.py` — Renders 3 vertical `1080x1920` Shorts into `output/shorts/`.
5. `scripts/backup_to_drive.py --channel <ch>` — Uploads all `output/*` and `output/shorts/*.mp4` to Google Drive with `num_retries=4`.
6. `scripts/upload_youtube.py --channel <ch> --shorts --auto-schedule` — Schedules main video for optimal USA EST slot (`8:30 AM EST` Sat/Sun or staggered `3:30–4:30 PM EST` weekdays), sets thumbnail + US subtitles, and schedules Shorts 3/day at peak USA slots (`11:00 AM, 3:30 PM, 7:30 PM EST` / `10:00 PM, 2:30 AM, 6:30 AM BST`) strictly after the main video goes live, linking the main video URL in descriptions.

### 5. Archiving Between Batches
```powershell
$arch="archive/<NN_slug>"; New-Item -ItemType Directory -Force -Path $arch/output,$arch/assets | Out-Null
Move-Item -Force output/* $arch/output/; Move-Item -Force assets/product_* $arch/assets/
Remove-Item -Force -ErrorAction SilentlyContinue audio/*, assets/audit_grid*.jpg, assets/video_audit.jpg, tmp_refs/render_v4/*, "$env:USERPROFILE\Downloads\amazon_media\*.json"
```

### 6. Standard OAuth Token Renewal Process (Mandatory — Always Use `scripts/renew_token.py`)
Whenever any channel or Drive token expires (`invalid_grant`), **always** follow this exact workflow:
```powershell
python scripts/renew_token.py --check                   # 1. Check all 5 tokens silently first
python scripts/renew_token.py --channel <ch>            # 2. Renew ONE expired channel at a time (wisebuyer|desktech|homelab|gearlab|drive)
```
- Uses `prompt="select_account consent"` + `access_type="offline"` so the Brand Account picker always shows.
- Uses a **10-minute localhost WSGI listener** that ignores Chrome favicon / TCP preconnect requests until the real `?code=` callback arrives (Desktop `installed` OAuth apps require brief `http://localhost` redirect — safe, local only).
- Verifies the authorized YouTube channel handle/title matches `--channel` **before** overwriting the token file (refuses to overwrite on mismatch).
- Always finish with `python scripts/renew_token.py --check` to confirm all 5 tokens are `OK`.
