const ASIN_FOLDER_MAP = {
  // Round 14 — WiseBuyerPicks: Indoor Air Quality Monitors
  "B08W8KS8D3": "wisebuyer_airmonitor_product_5",
  "B07DHXQXGK": "wisebuyer_airmonitor_product_4",
  "B085C45TX9": "wisebuyer_airmonitor_product_3",
  "B07YY7BH2W": "wisebuyer_airmonitor_product_2",
  "B097YW5Q72": "wisebuyer_airmonitor_product_1",
  // Round 14 — DeskTech USA: Desktop GaN Charging Stations
  "B0CFTVT8V5": "desktech_product_5",
  "B0G25JW8LT": "desktech_product_4",
  "B0BXBQL713": "desktech_product_3",
  "B091Z6JNX4": "desktech_product_2",
  "B0CT2NQ7WG": "desktech_product_1",
  // Round 14 — HomeLab USA: Smart Door Locks
  "B081FYNZ7B": "homelab_product_5",
  "B0D1QF2Y8P": "homelab_product_4",
  "B0CW3BVMQB": "homelab_product_3",
  "B0B9HVJZQV": "homelab_product_2",
  "B09RS6C1SJ": "homelab_product_1",
  // Round 14 — GearLab USA: 3/8" Cordless Ratchet Wrenches
  "B07X37XMX3": "gearlab_product_5",
  "B07NBR63QY": "gearlab_product_4",
  "B07XPZK13F": "gearlab_product_3",
  "B09ZK4Z7FJ": "gearlab_product_2",
  "B07779CDGX": "gearlab_product_1"
};

// Round 14 missing/updated items only: 5 new WiseBuyer Air Monitors + 4 GearLab (#1 HD rescrape + #2/#3/#4 fixed ASINs)
const MISSING_ONLY_ASINS = [
  "B08W8KS8D3", "B07DHXQXGK", "B085C45TX9", "B07YY7BH2W", "B097YW5Q72",
  "B07NBR63QY", "B07XPZK13F", "B09ZK4Z7FJ", "B07779CDGX"
];

let extractedData = null;

function extractAmazonMediaFromPage() {
  const asinMatch =
    window.location.href.match(/\/dp\/([A-Z0-9]{10})/i) ||
    window.location.href.match(/\/gp\/product\/([A-Z0-9]{10})/i);
  const asin = asinMatch ? asinMatch[1].toUpperCase() : "UNKNOWN";

  const imagesSet = new Set();
  const videosSet = new Set();
  const m3u8Set = new Set();

  const html = document.documentElement.innerHTML;

  const hiResRegex = /"hiRes"\s*:\s*"(https?:[^"]+)"/g;
  let m;
  while ((m = hiResRegex.exec(html)) !== null) {
    const clean = m[1].replace(/\\u002F/g, "/").replace(/\\\//g, "/");
    if (!clean.endsWith(".gif") && !clean.includes("transparent-pixel")) {
      imagesSet.add(clean);
    }
  }

  if (imagesSet.size < 3) {
    const largeRegex = /"large"\s*:\s*"(https?:[^"]+)"/g;
    while ((m = largeRegex.exec(html)) !== null) {
      const clean = m[1].replace(/\\u002F/g, "/").replace(/\\\//g, "/");
      if (!clean.endsWith(".gif") && !clean.includes("transparent-pixel")) {
        imagesSet.add(clean);
      }
    }
  }

  document.querySelectorAll("#altImages img, #imageBlock img").forEach((img) => {
    const src = img.getAttribute("src") || "";
    if (
      src.includes("media-amazon.com/images/I/") &&
      !src.includes("play-button") &&
      !src.includes("360") &&
      !src.includes("transparent-pixel") &&
      !src.endsWith(".gif")
    ) {
      const upgraded = src.replace(/\._[^.]+\.(jpg|jpeg|png|webp)$/i, ".$1");
      imagesSet.add(upgraded);
    }
  });

  const mp4Regex = /(https?:[^"'\s<>\\]{1,400}\.mp4[^"'\s<>\\]{0,200})/gi;
  while ((m = mp4Regex.exec(html)) !== null) {
    const clean = m[1].replace(/\\u002F/g, "/").replace(/\\\//g, "/");
    if (!clean.includes("sprite") && !clean.includes("spinner")) {
      videosSet.add(clean);
    }
  }

  const m3u8Regex = /(https?:[^"'\s<>\\]{1,400}\.m3u8[^"'\s<>\\]{0,200})/gi;
  while ((m = m3u8Regex.exec(html)) !== null) {
    const clean = m[1].replace(/\\u002F/g, "/").replace(/\\\//g, "/");
    m3u8Set.add(clean);
  }

  document.querySelectorAll("video, video source").forEach((el) => {
    const src = el.getAttribute("src") || "";
    if (src.startsWith("http")) {
      if (src.includes(".m3u8")) m3u8Set.add(src);
      else if (src.includes(".mp4")) videosSet.add(src);
    }
  });

  try {
    performance.getEntriesByType("resource").forEach((entry) => {
      const u = entry.name || "";
      if (u.includes(".mp4")) videosSet.add(u);
      else if (u.includes(".m3u8")) m3u8Set.add(u);
    });
  } catch (_) {}

  const cleanText = (s) => (s || "").replace(/\s+/g, " ").trim();

  let price = "";
  for (const sel of [
    "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
    "#corePrice_feature_div .a-price .a-offscreen",
    ".apexPriceToPay .a-offscreen",
    "#priceblock_dealprice",
    "#priceblock_ourprice",
  ]) {
    const el = document.querySelector(sel);
    const txt = cleanText(el?.textContent);
    if (txt && /\$\d/.test(txt)) {
      price = txt;
      break;
    }
  }

  let rating = "";
  const ratingNode =
    document.querySelector("#acrPopover") ||
    document.querySelector('span[data-hook="rating-out-of-text"]') ||
    document.querySelector("#averageCustomerReviews .a-icon-alt");
  const ratingRaw = cleanText(ratingNode?.getAttribute("title") || ratingNode?.textContent);
  const rMatch = ratingRaw.match(/(\d(?:\.\d)?)\s*out of\s*5/i);
  if (rMatch) rating = rMatch[1];

  const countNode =
    document.querySelector("#acrCustomerReviewText") ||
    document.querySelector('[data-hook="total-review-count"]');
  const ratingCount = cleanText(countNode?.textContent).replace(/global\s+/i, "");

  const summaryNode =
    document.querySelector("#product-summary p") ||
    document.querySelector('[data-testid="product-summary"]') ||
    document.querySelector('[data-hook="cr-insights-widget-summary"]');
  const reviewsSummary = cleanText(summaryNode?.textContent).slice(0, 500);

  const reviewAspects = [];
  document.querySelectorAll('[data-hook="cr-insights-aspect-card"], a[data-csa-c-slot-id^="cr-insights"]').forEach((el) => {
    const t = cleanText(el.textContent).slice(0, 60);
    if (t && !reviewAspects.includes(t) && reviewAspects.length < 10) reviewAspects.push(t);
  });

  const seenBodies = new Set();
  const topReviews = [];
  const topPositive = [];
  const topCritical = [];

  document.querySelectorAll('[data-hook="review"], li[data-hook="review"], div[id^="customer_review-"], #cm-cr-dp-review-list .review').forEach((el) => {
    if (topReviews.length >= 10) return;
    const starEl =
      el.querySelector('[data-hook="review-star-rating"] .a-icon-alt') ||
      el.querySelector('[data-hook="cmps-review-star-rating"] .a-icon-alt');
    const sm = cleanText(starEl?.textContent).match(/(\d(?:\.\d)?)\s*out of\s*5/i);
    const revRating = sm ? parseFloat(sm[1]) : null;

    const revTitle = cleanText(el.querySelector('[data-hook="review-title"]')?.textContent)
      .replace(/^\d(?:\.\d)?\s*out of\s*5\s*stars\s*/i, "")
      .trim();
    const body = cleanText(el.querySelector('[data-hook="review-body"]')?.textContent)
      .replace(/Read more$/i, "")
      .trim()
      .slice(0, 380);
    if (!body || body.length < 15 || seenBodies.has(body)) return;
    seenBodies.add(body);

    const revObj = {
      rating: revRating,
      title: revTitle.slice(0, 140),
      body,
      date: cleanText(el.querySelector('[data-hook="review-date"]')?.textContent),
      helpful: cleanText(el.querySelector('[data-hook="helpful-vote-statement"]')?.textContent),
      verified: Boolean(el.querySelector('[data-hook="avp-badge"]')),
    };
    topReviews.push(revObj);
    if (revRating !== null && revRating >= 4 && topPositive.length < 3) topPositive.push(revObj);
    else if (revRating !== null && revRating <= 3 && topCritical.length < 3) topCritical.push(revObj);
  });

  const hrefLow = window.location.href.toLowerCase();
  const bodyLow = (document.body?.innerText || "").toLowerCase();
  const isGate =
    hrefLow.includes("/errors/validatecaptcha") ||
    bodyLow.includes("enter the characters you see below") ||
    bodyLow.includes("sorry, we just need to make sure you're not a robot") ||
    bodyLow.includes("click the button below to continue shopping");

  const canonicalUrl = asin && asin !== "UNKNOWN" ? `https://www.amazon.com/dp/${asin}` : window.location.href;
  return {
    asin,
    captcha_gate: isGate,
    url: canonicalUrl,
    title: document.title || "",
    price,
    rating,
    rating_count: ratingCount,
    reviews_summary: reviewsSummary,
    review_aspects: reviewAspects,
    top_positive_reviews: topPositive,
    top_critical_reviews: topCritical,
    top_reviews: topReviews,
    images: Array.from(imagesSet),
    videos: Array.from(videosSet),
    m3u8: Array.from(m3u8Set),
  };
}

async function scanActiveTab() {
  const statusEl = document.getElementById("status");
  const btn = document.getElementById("downloadBtn");

  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.url || !tab.url.includes("amazon.")) {
      statusEl.textContent = "Please open an Amazon product page first.";
      document.getElementById("imgCount").textContent = "0";
      document.getElementById("vidCount").textContent = "0";
      document.getElementById("revCount").textContent = "0";
      document.getElementById("metaInfo").textContent = "-";
      return;
    }

    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractAmazonMediaFromPage,
    });

    extractedData = results?.[0]?.result;
    if (!extractedData) {
      statusEl.textContent = "Could not inspect page.";
      return;
    }

    document.getElementById("asin").textContent = extractedData.asin;
    document.getElementById("imgCount").textContent = extractedData.images.length;
    const vidTotal = extractedData.videos.length + extractedData.m3u8.length;
    document.getElementById("vidCount").textContent =
      extractedData.videos.length > 0
        ? `${extractedData.videos.length} MP4`
        : extractedData.m3u8.length > 0
        ? `${extractedData.m3u8.length} HLS (.m3u8)`
        : "0 (click video tab on page if hidden)";
    const revCount = (extractedData.top_reviews || []).length;
    document.getElementById("revCount").textContent =
      `${revCount} (${(extractedData.top_positive_reviews || []).length}+ / ${(extractedData.top_critical_reviews || []).length}-)`;
    document.getElementById("metaInfo").textContent =
      `${extractedData.rating || "-"}★ ${extractedData.rating_count ? "(" + extractedData.rating_count + ")" : ""} • ${extractedData.price || "No price"}`;

    const folderSelect = document.getElementById("folderSelect");
    const mapped = ASIN_FOLDER_MAP[extractedData.asin];
    if (mapped) {
      if (!Array.from(folderSelect.options).some((o) => o.value === mapped)) {
        folderSelect.add(new Option(mapped, mapped));
      }
      folderSelect.value = mapped;
    }

    if (extractedData.images.length > 0 || vidTotal > 0) {
      btn.disabled = false;
      statusEl.textContent = "Ready! Instant 1-file export (Python downloads full media).";
    } else {
      statusEl.textContent = "No product media found on this page.";
    }
  } catch (err) {
    statusEl.textContent = "Error: " + err.message;
  }
}

document.getElementById("downloadBtn").addEventListener("click", () => {
  if (!extractedData) return;
  const btn = document.getElementById("downloadBtn");
  const statusEl = document.getElementById("status");
  btn.disabled = true;

  const selected = document.getElementById("folderSelect").value;
  const folderName = selected === "custom_asin" ? extractedData.asin || "product" : selected;
  const roundRaw = (document.getElementById("roundName")?.value || "").trim().replace(/[^a-zA-Z0-9_-]/g, "");
  const relPath = roundRaw ? `amazon_media/${roundRaw}/${folderName}.json` : `amazon_media/${folderName}.json`;

  const payload = JSON.stringify({ round: roundRaw || null, folder: folderName, ...extractedData }, null, 2);
  const blobUrl = URL.createObjectURL(new Blob([payload], { type: "application/json" }));

  chrome.downloads.download(
    {
      url: blobUrl,
      filename: relPath,
      saveAs: false,
      conflictAction: "overwrite",
    },
    () => setTimeout(() => URL.revokeObjectURL(blobUrl), 3000)
  );

  const total = extractedData.images.length + extractedData.videos.length + extractedData.m3u8.length;
  const revTotal = (extractedData.top_reviews || []).length;
  statusEl.textContent = `Saved ${relPath} (${total} media URLs, ${revTotal} reviews) -> Downloads/`;
  btn.disabled = false;
});

async function isAlreadyDownloaded(folderName, roundRaw = "") {
  const regex = roundRaw
    ? `amazon_media[/\\\\]${roundRaw}[/\\\\]${folderName}\\.json$`
    : `amazon_media[/\\\\]${folderName}\\.json$`;
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), 1500);
    try {
      chrome.downloads.search(
        { filenameRegex: regex, exists: true, state: "complete" },
        (items) => {
          clearTimeout(timer);
          if (chrome.runtime.lastError) return resolve(false);
          resolve(Array.isArray(items) && items.length > 0);
        }
      );
    } catch (_) {
      clearTimeout(timer);
      resolve(false);
    }
  });
}

async function runBatchDownload(entries, btn, forceOverwrite = false) {
  const statusEl = document.getElementById("status");
  const roundRaw = (document.getElementById("roundName")?.value || "").trim().replace(/[^a-zA-Z0-9_-]/g, "");
  btn.disabled = true;
  let saved = 0;
  let skipped = 0;
  const failed = [];
  let workerTab = null;

  try {
    for (let i = 0; i < entries.length; i++) {
      const [asin, folderName] = entries[i];
      if (!forceOverwrite && (await isAlreadyDownloaded(folderName, roundRaw))) {
        skipped++;
        statusEl.textContent = `[${i + 1}/${entries.length}] Skipped (already exists): ${roundRaw ? roundRaw + "/" : ""}${folderName}.json`;
        continue;
      }
      statusEl.textContent = `[${i + 1}/${entries.length}] Loading ${folderName} (${asin})...`;
      const targetUrl = `https://www.amazon.com/dp/${asin}`;
      if (!workerTab) {
        workerTab = await chrome.tabs.create({ url: targetUrl, active: false });
      } else {
        await chrome.tabs.update(workerTab.id, { url: targetUrl });
      }

      await new Promise((resolve) => {
        const listener = (tabId, info) => {
          if (tabId === workerTab.id && info.status === "complete") {
            chrome.tabs.onUpdated.removeListener(listener);
            setTimeout(resolve, 1400);
          }
        };
        chrome.tabs.onUpdated.addListener(listener);
        setTimeout(() => { chrome.tabs.onUpdated.removeListener(listener); resolve(); }, 15000);
      });

      try {
        const [{ result }] = await chrome.scripting.executeScript({
          target: { tabId: workerTab.id },
          func: extractAmazonMediaFromPage,
        });
        if (result && result.captcha_gate) {
          statusEl.textContent = `STOPPED: Amazon robot/CAPTCHA check on ${asin}. Complete it directly in Chrome, then retry.`;
          failed.push(`${asin} (CAPTCHA)`);
          workerTab = null; // Leave tab open so user can complete the check directly
          break;
        }
        if (result && (result.images.length > 0 || result.videos.length > 0 || result.m3u8.length > 0)) {
          const relPath = roundRaw ? `amazon_media/${roundRaw}/${folderName}.json` : `amazon_media/${folderName}.json`;
          const payload = JSON.stringify({ round: roundRaw || null, folder: folderName, ...result }, null, 2);
          const blobUrl = URL.createObjectURL(new Blob([payload], { type: "application/json" }));
          await new Promise((resDl) => {
            chrome.downloads.download(
              {
                url: blobUrl,
                filename: relPath,
                saveAs: false,
                conflictAction: "overwrite",
              },
              () => setTimeout(() => { URL.revokeObjectURL(blobUrl); resDl(); }, 400)
            );
          });
          saved++;
          statusEl.textContent = `[${i + 1}/${entries.length}] Saved ${relPath}`;
        } else {
          failed.push(asin);
          statusEl.textContent = `[${i + 1}/${entries.length}] No media / Not Found: ${asin}`;
        }
      } catch (e) {
        console.error(asin, e);
        failed.push(asin);
        statusEl.textContent = `[${i + 1}/${entries.length}] Error on ${asin}: ${e.message}`;
      }
    }
  } finally {
    if (workerTab) {
      await chrome.tabs.remove(workerTab.id).catch(() => {});
    }
  }

  statusEl.textContent =
    `Done! Saved ${saved}/${entries.length}, Skipped ${skipped} -> Downloads/amazon_media/` +
    (failed.length ? ` | Missing: ${failed.join(", ")}` : "");
  btn.disabled = false;
}

document.getElementById("saveAllBtn").addEventListener("click", () => {
  runBatchDownload(Object.entries(ASIN_FOLDER_MAP), document.getElementById("saveAllBtn"));
});

const missingBtn = document.getElementById("saveMissingBtn");
if (missingBtn) {
  const missingEntries = MISSING_ONLY_ASINS
    .filter((asin) => ASIN_FOLDER_MAP[asin])
    .map((asin) => [asin, ASIN_FOLDER_MAP[asin]]);
  if (missingEntries.length === 0) {
    missingBtn.style.display = "none";
  } else {
    missingBtn.textContent = `Save Updated / Missing ${missingEntries.length} (1-Click)`;
    missingBtn.addEventListener("click", () => runBatchDownload(missingEntries, missingBtn, true));
  }
}

document.addEventListener("DOMContentLoaded", scanActiveTab);
