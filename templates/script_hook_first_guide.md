# Option 2 (`hook_first`) — High-Retention Script Blueprint

Use this guide whenever running Option 2 (`--mode hook_first` or `"render_mode": "hook_first"` in `products.json`). Keep Option 1 (`classic`) unchanged as the default baseline for A/B comparison.

---

## 1. Core Timing & Style Targets
- **Total Runtime:** `5:00–6:45` (`300s–405s`, `~820–1,020` spoken words with Edge-TTS `rate="+8%"`)
- **Intro Length:** **`8–12s` (`24–36` words)**
  - Visuals at `0:00`: Immediate muted product action video clips (NO dead logo card at `0:00`) + burned-in hook captions + top banner sliding in at `t=0.35s`.
  - Brand bump: Trimmed `1.0s` channel stinger plays **after** the hook with a subtle `0.28s` soft whoosh SFX (zero BGM).
- **Rank Bumper:** `1.2s` fast reveal per product (`#5` → `#1`) + subtle whoosh SFX.
- **B-Roll Pace:** Up to **3 muted video clips** per product + `0.25s` crossfades (visual change roughly every `4–6s`).

---

## 2. Script Writing Rules (Pass `generate_tts.py --mode hook_first` Audit)
1. **Open Loop Intro (NO `"In this [Channel] guide..."`):**
   - Lead immediately with a **specific tension/outcome** involving 2 picks from the lineup (e.g., 3x capacity, hidden dealbreaker, huge price gap, or unique capability).
   - Tell viewers why sticking past `#4` matters.
2. **Short Spoken Sentences:**
   - Target **`10–16` words** per sentence (keep every sentence **≤ `24` words**).
   - Use contractions (`it's`, `you'll`, `don't`, `won't`) so narration sounds human, not like a spec brochure.
3. **Banned AI Filler Words (Never Use):**
   - `cleanly`, `effortlessly`, `seamlessly`, `jaw-dropping`, `gold standard`, `undisputed king`, `runaway bestseller`, `unmatched`, `flawlessly`, `silky`
4. **Price Context + Direct Comparison + Real Dealbreaker:**
   - State the rough price tier or price gap (e.g., *"around half the price of #1"*).
   - Compare each pick directly to an earlier rank (`#4` vs `#5`, `#2` vs `#1`).
   - State **1 blunt, specific drawback** (*dealbreaker*), never vague filler compromises.
5. **Break the Monotony:**
   - Rotate openers instead of repeating `"Starting at / Claiming spot / Landing at / Taking our crown / Overall"`.
   - Use natural cues: *"First up..."*, *"Step up from there..."*, *"Here's where things get interesting..."*, *"Skip this one if..."*.

---

## 3. Intro Example (Before vs After)
- **Before (`classic`, `43` words / `~17s`):**
  > *"Here is why cheap twenty-pint bedroom dehumidifiers run constantly and burn out in damp basements: they fill tiny buckets every few hours and ice up on cold concrete walls. In this WiseBuyer Picks guide, we rank the best five fifty-pint dehumidifiers on Amazon."*
- **After (`hook_first`, `29` words / `~10s`):**
  > *"One of these 50-pint dehumidifiers holds three times more water—without a bigger footprint. Another is the only pick that pumps uphill with no floor drain. Here are the 5 worth buying."*

---

## 4. Real Customer Reviews Workflow (Required for `hook_first`)
1. Reload the updated Chrome Extension (`chrome_extension/`) once in `chrome://extensions`.
2. Export products (`Save Media Links` / `Save All 5 Products`). It now saves `price`, `rating`, `rating_count`, `reviews_summary`, `top_positive_reviews`, and `top_critical_reviews` inside each JSON.
3. Run `python scripts/import_downloads.py` — review data is stored at `assets/product_*/reviews.json`.
4. Populate `pros`, `con`, `buy_if`, `skip_if` (plus optional `review_quote`, `rating_count`, `price`) in `products.json`, and weave 1–2 real verified buyer praise/complaint points into each product's narration. *(Note: `render_video.py --mode hook_first` blocks rendering if `pros`/`con`/`buy_if`/`skip_if` are missing, preventing generic fallback cards.)*

## 5. Run Command
```powershell
python scripts/run_batch.py --channel wisebuyer --title "YOUR TITLE" --mode hook_first --upload > logs/run_batch_hook_first.log 2>&1
```
*(Or omit `--mode` to stay on Option 1 `classic`.)*

## 6. Viewer-Friendly Retention Rules (Keep Viewers Watching to `#1`)
1. **Visual Change Every 4–6s (Pattern Interrupt):** Alternate muted action clip → close-up → spec/price/verdict card. Never leave a static zoom running long.
2. **Open-Loop Teasing (`#5` → `#1`):** End each rank with a 1-line tease for what's coming next (e.g., *"Solid pick—but wait until you see why #2 beats #1 on noise."*).
3. **1 Honest "Catch" per Product:** Always include one real flaw plus a clear *"Skip this if..."* line so viewers trust the ranking and stay for `#1`.
4. **Quick Verdict Card (`2–3s`):** Close each product with a clean **Best For · Price · Pros / Catch** card for mobile skimmers.
5. **Final 30s Fast Verdict Roundup:** End with a crisp 1-line **Best Overall / Best Budget / Best Value** summary so viewers stick around to make a final decision.
