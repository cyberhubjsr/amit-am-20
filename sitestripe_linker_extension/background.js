const DEFAULT_TRACKING_MAP = {
  wisebuyer: "wisebuyerpick-20",
  desktech: "desktechusa-20",
  homelab: "homelabusa-20",
  gearlab: "gearlabusa-20",
};

const STORAGE_KEYS = {
  saved: "savedAffiliateLinks",
  failed: "failedAffiliateAsins",
  customQueue: "customAffiliateQueue",
  runner: "affiliateRunnerState",
};

let stopRequested = false;
let activeBatch = false;

function withTimeout(promise, ms, label = "Operation") {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${label} timed out after ${Math.round(ms / 1000)}s`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

chrome.runtime.onStartup.addListener(() => {
  if (!activeBatch) {
    updateRunnerState({ running: false, lastMessage: "Ready." });
  }
});

chrome.runtime.onInstalled.addListener(() => {
  if (!activeBatch) {
    updateRunnerState({ running: false, lastMessage: "Ready (extension reloaded)." });
  }
});

async function getStorage(keys) {
  return chrome.storage.local.get(keys);
}

async function setStorage(obj) {
  return chrome.storage.local.set(obj);
}

async function updateRunnerState(patch) {
  const st = await getStorage([STORAGE_KEYS.runner]);
  const prev = st[STORAGE_KEYS.runner] || {
    running: false,
    doneInBatch: 0,
    totalInBatch: 0,
    lastMessage: "Ready",
    lastDebug: "",
  };
  const next = { ...prev, ...patch, updatedAt: Date.now() };
  await setStorage({ [STORAGE_KEYS.runner]: next });
  return next;
}

async function loadMergedQueue() {
  const res = await fetch(chrome.runtime.getURL("queue.json"), { cache: "no-store" });
  const data = await res.json();
  const baseItems = Array.isArray(data) ? data : data.items || [];
  const st = await getStorage([STORAGE_KEYS.customQueue]);
  const customItems = Array.isArray(st[STORAGE_KEYS.customQueue]) ? st[STORAGE_KEYS.customQueue] : [];

  const map = new Map();
  for (const it of baseItems) {
    const k = it && (it.key || (it.asin ? `${it.channel || "wisebuyer"}:${it.video_id || it.batch || "v"}:${it.asin}` : ""));
    if (k) map.set(k, { ...it, key: k });
  }
  for (const it of customItems) {
    const k = it && (it.key || `${it.channel || "wisebuyer"}:${it.video_id || it.batch || "v"}:${it.asin}`);
    if (k) map.set(k, { ...it, key: k });
  }
  return Array.from(map.values());
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function extractAsinFromUrl(url) {
  const m = String(url || "").match(/\/(?:dp|gp\/product)\/([A-Z0-9]{10})/i);
  return m ? m[1].toUpperCase() : "";
}

function waitForTabComplete(tabId, timeoutMs = 12000) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(onUpdated);
      resolve(); // Proceed even if slow ad/tracker keeps tab loading
    }, timeoutMs);

    function onUpdated(id, info) {
      if (id === tabId && info.status === "complete") {
        clearTimeout(timer);
        chrome.tabs.onUpdated.removeListener(onUpdated);
        resolve();
      }
    }
    chrome.tabs.onUpdated.addListener(onUpdated);
  });
}

/**
 * Injected in world: "MAIN" inside an authenticated https://www.amazon.com/dp/<ASIN> tab.
 * Supports Amazon's 2026 "Influencers & Associates SiteStripe" (T1 Enhanced Flow modal with
 * "Get Link" -> "Share affiliate link" -> "Copy affiliate link") AND legacy textarea SiteStripe.
 * Never attempts to solve or bypass CAPTCHAs or anti-bot gates — pauses immediately if detected.
 */
async function pageGrabSiteStripe(options) {
  const { inspectOnly = false, trackingId = "" } = options || {};
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
  const SHORT_RE = /https:\/\/(?:link\.amazon|amzn\.to)\/[A-Za-z0-9_-]{4,}/i;
  const FULL_RE = /https:\/\/www\.amazon\.com\/[^\s"'<>]*[?&]tag=[A-Za-z0-9_.-]+[^\s"'<>]*/i;

  function isVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const cs = getComputedStyle(el);
    return cs.display !== "none" && cs.visibility !== "hidden" && parseFloat(cs.opacity || "1") > 0.05;
  }

  function detectGate() {
    const href = window.location.href.toLowerCase();
    const txt = norm(document.body?.innerText || "");
    if (
      href.includes("/errors/validatecaptcha") ||
      txt.includes("enter the characters you see below") ||
      txt.includes("sorry, we just need to make sure you're not a robot") ||
      txt.includes("click the button below to continue shopping")
    ) {
      return {
        reason: "captcha",
        error: "Amazon CAPTCHA / robot check detected — complete it directly in Chrome, then click Run again.",
      };
    }
    if (href.includes("/ap/signin")) {
      return {
        reason: "signin",
        error: "Amazon sign-in required — sign into your Associates account in Chrome first.",
      };
    }
    return null;
  }

  const gateEarly = detectGate();
  if (gateEarly) return { ok: false, fatal: true, ...gateEarly };

  function findGetLinkButton() {
    return (
      document.querySelector("#amzn-ss-get-link-button") ||
      Array.from(document.querySelectorAll("button, a, [role='button']")).find((el) => {
        if (!isVisible(el)) return false;
        const t = norm(el.textContent);
        const r = el.getBoundingClientRect();
        if (r.top > 180) return false;
        return t === "get link" || t === "text";
      }) ||
      document.querySelector("#amzn-ss-text-link a, #amzn-ss-text-link button, #amzn-ss-text-link")
    );
  }

  function findSiteStripeRoot() {
    return (
      document.querySelector("#amzn-ss-container, #amzn-ss-wrap, [id^='amzn-ss-bar']") ||
      Array.from(document.querySelectorAll("header, nav, div")).find((el) => {
        if (!isVisible(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.top > 40 || r.height < 28 || r.height > 120 || r.width < 400) return false;
        return norm(el.textContent).includes("sitestripe");
      }) ||
      null
    );
  }

  // Wait up to 12s for SiteStripe toolbar / "Get Link" button
  let ssRoot = null;
  let getLinkBtn = null;
  for (let i = 0; i < 24; i++) {
    const gate = detectGate();
    if (gate) return { ok: false, fatal: true, ...gate };
    getLinkBtn = findGetLinkButton();
    ssRoot = findSiteStripeRoot();
    if (getLinkBtn || (ssRoot && isVisible(ssRoot))) break;
    await wait(500);
  }

  if (!getLinkBtn && !ssRoot && !inspectOnly) {
    return {
      ok: false,
      fatal: true,
      reason: "no_sitestripe",
      error: "SiteStripe toolbar not visible. Verify SiteStripe is enabled & you are signed into Amazon Associates.",
    };
  }

  if (inspectOnly) {
    const ssNodes = Array.from(document.querySelectorAll("[id*='amzn-ss'], button[aria-haspopup='dialog']"))
      .filter((el) => isVisible(el))
      .slice(0, 30)
      .map((el) => ({
        tag: el.tagName.toLowerCase(),
        id: el.id || "",
        text: norm(el.textContent).slice(0, 50),
        val: (el.value || "").slice(0, 80),
        aria: el.getAttribute("aria-label") || "",
      }));
    const dialogs = Array.from(document.querySelectorAll("[role='dialog'], .a-popover-modal"))
      .filter(isVisible)
      .map((d) => ({
        id: d.id || "",
        text: norm(d.innerText).slice(0, 180),
        buttons: Array.from(d.querySelectorAll("button")).map((b) => `${b.id}:${norm(b.textContent).slice(0, 35)}`),
      }));
    return {
      ok: true,
      inspect: true,
      url: window.location.href,
      hasSiteStripe: !!ssRoot,
      hasGetLinkBtn: !!getLinkBtn,
      ssNodes,
      dialogs,
    };
  }

  function findShareDialog() {
    return (
      Array.from(document.querySelectorAll("[role='dialog'], .a-popover-modal, .a-popover-wrapper")).find(
        (d) =>
          isVisible(d) &&
          (norm(d.textContent).includes("share affiliate link") ||
            !!d.querySelector("#amzn-ss-copy-affiliate-link-btn-announce, [data-action='amzn-ss-copy-affiliate-link'], #amzn-ss-short-link-radio-button"))
      ) || null
    );
  }

  function scanLegacyShortLink() {
    const el = document.querySelector("#amzn-ss-text-shortlink-textarea");
    if (el) {
      const m = (el.value || el.textContent || "").match(SHORT_RE);
      if (m) return m[0];
    }
    return "";
  }

  // Open "Get Link" dialog if not already open
  const trace = [];
  let dialog = findShareDialog();
  if (!dialog && getLinkBtn) {
    window.scrollTo({ top: 0, behavior: "instant" });
    await wait(200);
    trace.push("open=" + (getLinkBtn.id || norm(getLinkBtn.textContent)));
    getLinkBtn.click();
    for (let i = 0; i < 16; i++) {
      await wait(350);
      const leg = scanLegacyShortLink();
      if (leg) {
        return { ok: true, short_url: leg, source: "legacy_textarea", trace: trace.join(" | ") };
      }
      dialog = findShareDialog();
      if (dialog) break;
    }
  }

  if (!dialog) {
    return {
      ok: false,
      error: "Clicked 'Get Link', but 'Share affiliate link' dialog did not open. Click 'Inspect SiteStripe' and share Debug Log.",
      trace: trace.join(" | "),
    };
  }
  trace.push("dialog=open");

  // HARD-LOCK requested Tracking ID in Amazon's dropdown (#amzn-ss-tracking-id-dropdown-text)
  const trackingSelect =
    dialog.querySelector("#amzn-ss-tracking-id-dropdown-text, select[aria-label='Tracking ID']") ||
    document.querySelector("#amzn-ss-tracking-id-dropdown-text");
  let activeTrackingId = trackingSelect?.value || "";
  if (trackingId) {
    if (!trackingSelect) {
      return {
        ok: false,
        fatal: true,
        reason: "no_tracking_dropdown",
        error: `Tracking ID dropdown not found! Aborted to avoid minting link with wrong tag (wanted: ${trackingId}).`,
        trace: trace.join(" | "),
      };
    }
    const opt = Array.from(trackingSelect.options).find(
      (o) => norm(o.value) === norm(trackingId) || norm(o.textContent) === norm(trackingId)
    );
    if (!opt) {
      const avail = Array.from(trackingSelect.options).map((o) => o.value || o.textContent.trim()).join(", ");
      return {
        ok: false,
        fatal: true,
        reason: "tracking_id_missing",
        error: `Tracking ID '${trackingId}' not in dropdown! Available: [${avail}]`,
        trace: trace.join(" | "),
      };
    }
    if (trackingSelect.value !== opt.value) {
      // Update native <select> AND sync Amazon AUI custom dropdown label if present
      trackingSelect.value = opt.value;
      trackingSelect.dispatchEvent(new Event("input", { bubbles: true }));
      trackingSelect.dispatchEvent(new Event("change", { bubbles: true }));
      const wrap = trackingSelect.closest(".a-dropdown-container, span");
      const prompt = wrap?.querySelector(".a-dropdown-prompt");
      if (prompt) prompt.textContent = opt.textContent.trim();
      await wait(450);
    }
    activeTrackingId = trackingSelect.value || "";
    if (norm(activeTrackingId) !== norm(trackingId)) {
      return {
        ok: false,
        fatal: true,
        reason: "tracking_id_mismatch",
        error: `Tracking ID lock failed! Wanted '${trackingId}', dropdown still shows '${activeTrackingId}'.`,
        trace: trace.join(" | "),
      };
    }
    trace.push("tracking_locked=" + activeTrackingId);
  }
  const storeSelect =
    dialog.querySelector("#amzn-ss-store-id-dropdown-text, select[aria-label='Store ID']") ||
    document.querySelector("#amzn-ss-store-id-dropdown-text");
  const activeStoreId = storeSelect?.value || "";

  // Ensure "Short Link" radio is selected
  const shortRadio =
    dialog.querySelector("#amzn-ss-short-link-radio-button input[type='radio'], input[type='radio'][aria-label='Copy the short link']") ||
    dialog.querySelector("#amzn-ss-short-link-radio-button");
  if (shortRadio) {
    const radioInput = shortRadio.tagName === "INPUT" ? shortRadio : shortRadio.querySelector("input[type='radio']");
    if (radioInput && !radioInput.checked) {
      radioInput.click();
      trace.push("selected_short_radio");
      await wait(250);
    } else if (!radioInput && shortRadio.getAttribute("aria-checked") !== "true") {
      shortRadio.click();
      trace.push("clicked_short_radio_wrap");
      await wait(250);
    }
  }

  // Locate "Copy affiliate link" button (2026 T1 Enhanced Flow)
  const copyBtn =
    dialog.querySelector("#amzn-ss-copy-affiliate-link-btn-announce") ||
    dialog.querySelector("[data-action='amzn-ss-copy-affiliate-link'] button, [data-action='amzn-ss-copy-affiliate-link']") ||
    Array.from(dialog.querySelectorAll("button, [role='button']")).find((b) => norm(b.textContent).includes("copy affiliate link"));

  if (!copyBtn) {
    const leg = scanLegacyShortLink();
    if (leg) return { ok: true, short_url: leg, tracking_id: activeTrackingId, store_id: activeStoreId, trace: trace.join(" | ") };
    return {
      ok: false,
      error: "Dialog opened, but 'Copy affiliate link' button not found. Click 'Inspect SiteStripe' and share Debug Log.",
      trace: trace.join(" | "),
    };
  }
  trace.push("copy_btn=" + (copyBtn.id || "found"));

  // Temporarily hook clipboard + fetch in MAIN world to capture the exact minted short link
  // (also works even if Chrome window is unfocused where navigator.clipboard rejects!)
  let capturedShort = "";
  let capturedFull = "";
  const recordText = (raw, via) => {
    const s = String(raw || "");
    const ms = s.match(SHORT_RE);
    if (ms && !capturedShort) {
      capturedShort = ms[0];
      trace.push("cap=" + via);
    }
    const mf = s.match(FULL_RE);
    if (mf && !capturedFull) capturedFull = mf[0];
  };

  const origWriteText = navigator.clipboard?.writeText ? navigator.clipboard.writeText.bind(navigator.clipboard) : null;
  const origWrite = navigator.clipboard?.write ? navigator.clipboard.write.bind(navigator.clipboard) : null;
  const origExecCommand = document.execCommand ? document.execCommand.bind(document) : null;
  const origFetch = window.fetch ? window.fetch.bind(window) : null;
  const origXhrOpen = XMLHttpRequest.prototype.open;
  const origXhrSend = XMLHttpRequest.prototype.send;

  const onCopyEvent = (e) => {
    try {
      const txt = e.clipboardData?.getData("text/plain") || window.getSelection?.()?.toString() || "";
      recordText(txt, "copy_event");
    } catch (_) {}
  };

  try {
    document.addEventListener("copy", onCopyEvent, true);

    if (navigator.clipboard && origWriteText) {
      navigator.clipboard.writeText = async (text) => {
        recordText(text, "writeText");
        try {
          return await origWriteText(text);
        } catch (_) {
          // Swallow unfocused-tab NotAllowedError since we already captured the exact link
          return undefined;
        }
      };
    }

    if (navigator.clipboard && origWrite) {
      navigator.clipboard.write = async (items) => {
        try {
          for (const it of items || []) {
            if (it.types?.includes("text/plain")) {
              const blob = await it.getType("text/plain");
              recordText(await blob.text(), "clipboard_write");
            }
          }
        } catch (_) {}
        try {
          return await origWrite(items);
        } catch (_) {
          return undefined;
        }
      };
    }

    if (origExecCommand) {
      document.execCommand = function (cmd, showUI, val) {
        if (String(cmd).toLowerCase() === "copy") {
          try {
            const ae = document.activeElement;
            if (ae && (ae.tagName === "TEXTAREA" || ae.tagName === "INPUT")) {
              recordText(ae.value, "exec_input");
            }
            recordText(window.getSelection?.()?.toString() || "", "exec_sel");
          } catch (_) {}
        }
        return origExecCommand(cmd, showUI, val);
      };
    }

    if (origFetch) {
      window.fetch = async (...args) => {
        const res = await origFetch(...args);
        try {
          const reqUrl = String(args[0]?.url || args[0] || "").toLowerCase();
          if (reqUrl.includes("/creators/links") || reqUrl.includes("sitestripe") || reqUrl.includes("short") || reqUrl.includes("link")) {
            res.clone().text().then((bodyTxt) => recordText(bodyTxt, "fetch")).catch(() => {});
          }
        } catch (_) {}
        return res;
      };
    }

    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      this.__ssUrl = String(url || "").toLowerCase();
      return origXhrOpen.call(this, method, url, ...rest);
    };
    XMLHttpRequest.prototype.send = function (...args) {
      if (this.__ssUrl && (this.__ssUrl.includes("/creators/links") || this.__ssUrl.includes("sitestripe") || this.__ssUrl.includes("short"))) {
        this.addEventListener("load", () => {
          try {
            recordText(this.responseText, "xhr");
          } catch (_) {}
        });
      }
      return origXhrSend.apply(this, args);
    };

    // Trigger Amazon's official "Copy affiliate link" button
    copyBtn.click();

    for (let i = 0; i < 40; i++) {
      await wait(250);
      if (capturedShort) break;
      const toast = document.querySelector("#amzn-ss-copy-toast");
      if (toast) recordText(toast.textContent || "", "toast");
      const leg = scanLegacyShortLink();
      if (leg) recordText(leg, "legacy_after_click");
    }
  } finally {
    document.removeEventListener("copy", onCopyEvent, true);
    if (navigator.clipboard && origWriteText) navigator.clipboard.writeText = origWriteText;
    if (navigator.clipboard && origWrite) navigator.clipboard.write = origWrite;
    if (origExecCommand) document.execCommand = origExecCommand;
    if (origFetch) window.fetch = origFetch;
    XMLHttpRequest.prototype.open = origXhrOpen;
    XMLHttpRequest.prototype.send = origXhrSend;
  }

  // Close dialog neatly
  const closeBtn =
    dialog.querySelector("button[aria-label='Close'], .a-button-close") ||
    Array.from(dialog.querySelectorAll("button")).find((b) => norm(b.getAttribute("aria-label")) === "close");
  if (closeBtn && isVisible(closeBtn)) closeBtn.click();
  else document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

  if (capturedShort) {
    return {
      ok: true,
      short_url: capturedShort,
      full_url: capturedFull,
      store_id: activeStoreId,
      tracking_id: activeTrackingId,
      trace: trace.join(" | "),
    };
  }

  if (capturedFull) {
    return {
      ok: false,
      full_url: capturedFull,
      store_id: activeStoreId,
      tracking_id: activeTrackingId,
      error: "Captured full link, but no short link (link.amazon/amzn.to). Verify 'Short Link' radio is selected.",
      trace: trace.join(" | "),
    };
  }

  return {
    ok: false,
    store_id: activeStoreId,
    tracking_id: activeTrackingId,
    error: "Clicked 'Copy affiliate link', but did not capture link.amazon/amzn.to. Check if it copied to your clipboard and paste manually, or share Debug Log.",
    trace: trace.join(" | "),
  };
}

async function saveLinkForAsin(asin, shortUrl, fullUrl = "", source = "sitestripe", meta = {}) {
  const st = await getStorage([STORAGE_KEYS.saved, STORAGE_KEYS.failed]);
  const saved = st[STORAGE_KEYS.saved] || {};
  const failed = st[STORAGE_KEYS.failed] || {};
  const channel = meta.channel || "";
  const key = channel ? `${channel}:${asin}` : asin;
  const rec = {
    short_url: shortUrl,
    full_url: fullUrl,
    tracking_id: meta.tracking_id || "",
    store_id: meta.store_id || "",
    channel,
    source,
    ts: new Date().toISOString(),
  };
  saved[key] = rec;
  delete failed[key];
  delete failed[asin];
  await setStorage({ [STORAGE_KEYS.saved]: saved, [STORAGE_KEYS.failed]: failed });
}

async function waitForSiteStripeReady(tabId, expectedAsin, timeoutMs = 12000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (stopRequested) return false;
    try {
      const tab = await chrome.tabs.get(tabId);
      const curAsin = extractAsinFromUrl(tab?.url || "");
      if (curAsin === expectedAsin) {
        const probe = await withTimeout(
          chrome.scripting.executeScript({
            target: { tabId },
            world: "MAIN",
            func: () => {
              const btn = document.querySelector("#amzn-ss-get-link-button, #amzn-ss-text-link a, [id^='amzn-ss-get-link']");
              return !!btn;
            },
          }),
          4000,
          "SiteStripe probe"
        );
        if (probe?.[0]?.result) {
          await sleep(180);
          return true;
        }
      }
      if (tab?.status === "complete" && curAsin === expectedAsin) {
        await sleep(300);
        return true;
      }
    } catch (_e) {
      // Tab still navigating or briefly busy — retry shortly
    }
    await sleep(250);
  }
  return false;
}

async function runBatch({ channel, videoKey, limit = 0, delayMs = 2000, trackingId = "", trackingMap = {} }) {
  if (activeBatch) {
    await updateRunnerState({ lastMessage: "Batch already running — click Pause first to reset." });
    return;
  }
  activeBatch = true;
  stopRequested = false;
  try {
  const mergedMap = { ...DEFAULT_TRACKING_MAP, ...(trackingMap || {}) };
  const allItems = await loadMergedQueue();
  const st = await getStorage([STORAGE_KEYS.saved, STORAGE_KEYS.failed]);
  const saved = st[STORAGE_KEYS.saved] || {};
  const failed = st[STORAGE_KEYS.failed] || {};

  const scoped = allItems.filter((it) => {
    if (channel !== "all" && it.channel !== channel) return false;
    const vk = `${it.channel}:${it.video_id || it.batch || "v" + it.video_num}`;
    if (videoKey !== "all" && vk !== videoKey) return false;
    return true;
  });

  // Deduplicate by channel:ASIN so each channel ALWAYS gets its own tracking ID
  const seenPending = new Set();
  const pending = [];
  for (const it of scoped) {
    const chKey = `${it.channel}:${it.asin}`;
    const targetTag = (trackingId && channel !== "all" ? trackingId : "") || mergedMap[it.channel] || trackingId || "";
    const recMatches = (rec) => {
      if (!rec || !rec.short_url) return false;
      if (!targetTag) return true;
      return !!(rec.tracking_id && rec.tracking_id.toLowerCase() === targetTag.toLowerCase());
    };
    const hasMatchingUrl =
      recMatches(saved[chKey]) ||
      recMatches(saved[it.asin]) ||
      !!it.short_url;
    if (!hasMatchingUrl && !seenPending.has(chKey)) {
      seenPending.add(chKey);
      pending.push({ ...it, _targetTag: targetTag, _chKey: chKey });
    }
  }

  if (!pending.length) {
    await updateRunnerState({
      running: false,
      doneInBatch: 0,
      totalInBatch: 0,
      lastMessage: "No pending ASINs left for this filter!",
    });
    return;
  }

  const batchItems = limit > 0 ? pending.slice(0, limit) : pending;
  const activeTabs = await chrome.tabs.query({ active: true, currentWindow: true });
  let targetTab = activeTabs[0]?.url?.includes("amazon.com") ? activeTabs[0] : null;
  if (!targetTab) {
    const amzTabs = await chrome.tabs.query({ url: "https://www.amazon.com/*", currentWindow: true });
    targetTab = amzTabs[0] || null;
  }
  if (!targetTab || !targetTab.id) {
    targetTab = await chrome.tabs.create({ url: batchItems[0].url });
    const createdInfo = await chrome.tabs.get(targetTab.id);
    if (createdInfo.status !== "complete") {
      await waitForTabComplete(targetTab.id);
    }
    await sleep(1800);
  }

  await updateRunnerState({
    running: true,
    doneInBatch: 0,
    totalInBatch: batchItems.length,
    lastMessage: `Starting ${batchItems.length} product(s)...`,
  });

  let doneCount = 0;
  for (let idx = 0; idx < batchItems.length; idx++) {
    if (stopRequested) {
      await updateRunnerState({ running: false, lastMessage: "Paused by user." });
      return;
    }

    const item = batchItems[idx];
    await updateRunnerState({
      running: true,
      doneInBatch: doneCount,
      totalInBatch: batchItems.length,
      lastMessage: `[${idx + 1}/${batchItems.length}] Opening ${item.asin} (${(item.name || item.short_name || item.asin || "").slice(0, 32)})...`,
    });

    try {
      const tabNow = await chrome.tabs.get(targetTab.id);
      const alreadyThere = extractAsinFromUrl(tabNow?.url || "") === item.asin;
      if (!alreadyThere) {
        await chrome.tabs.update(targetTab.id, { url: item.url, active: true });
        await waitForSiteStripeReady(targetTab.id, item.asin, 12000);
      } else {
        await sleep(250);
      }
      if (stopRequested) {
        await updateRunnerState({ running: false, lastMessage: "Paused by user." });
        return;
      }

      const execRes = await withTimeout(
        chrome.scripting.executeScript({
          target: { tabId: targetTab.id },
          world: "MAIN",
          func: pageGrabSiteStripe,
          args: [{ inspectOnly: false, trackingId: item._targetTag || trackingId }],
        }),
        30000,
        `Grab ${item.asin}`
      );
      const res = execRes?.[0]?.result || { ok: false, error: "Empty script result." };

      if (res.ok && res.short_url) {
        const usedTag = res.tracking_id || "";
        if (item._targetTag && usedTag.toLowerCase() !== item._targetTag.toLowerCase()) {
          failed[item._chKey] = `Tag mismatch! Wanted ${item._targetTag}, got ${usedTag || "EMPTY"}`;
          await setStorage({ [STORAGE_KEYS.failed]: failed });
          await updateRunnerState({
            running: false,
            lastMessage: failed[item._chKey],
            lastDebug: JSON.stringify({ asin: item.asin, channel: item.channel, wanted: item._targetTag, ...res }, null, 2),
          });
          return;
        }
        await saveLinkForAsin(item.asin, res.short_url, res.full_url || "", "sitestripe", {
          channel: item.channel,
          tracking_id: usedTag,
          store_id: res.store_id || "",
        });
        doneCount++;
        await updateRunnerState({
          doneInBatch: doneCount,
          lastMessage: `Saved ${item.asin} [${usedTag}]: ${res.short_url} (${doneCount}/${batchItems.length})`,
          lastDebug: JSON.stringify({ asin: item.asin, channel: item.channel, wanted: item._targetTag, ...res }, null, 2),
        });
      } else {
        failed[item._chKey || item.asin] = res.error || "Failed to capture SiteStripe link";
        await setStorage({ [STORAGE_KEYS.failed]: failed });
        await updateRunnerState({
          lastMessage: `Failed ${item.asin}: ${res.error}`,
          lastDebug: JSON.stringify({ asin: item.asin, channel: item.channel, wanted: item._targetTag, ...res }, null, 2),
        });
        if (res.fatal) {
          await updateRunnerState({ running: false, lastMessage: res.error });
          return;
        }
      }
    } catch (err) {
      failed[item._chKey || item.asin] = err.message;
      await setStorage({ [STORAGE_KEYS.failed]: failed });
      await updateRunnerState({
        lastMessage: `Error ${item.asin}: ${err.message}`,
        lastDebug: JSON.stringify({ asin: item.asin, error: err.message }, null, 2),
      });
    }

    if (idx < batchItems.length - 1 && !stopRequested) {
      const jitter = Math.floor(Math.random() * 500);
      await sleep(Math.max(800, delayMs) + jitter);
    }
  }

  await updateRunnerState({
    running: false,
    doneInBatch: doneCount,
    totalInBatch: batchItems.length,
    lastMessage: `Done! Saved ${doneCount}/${batchItems.length} SiteStripe short link(s).`,
  });
  } catch (fatalErr) {
    await updateRunnerState({
      running: false,
      lastMessage: `Stopped due to error: ${fatalErr?.message || String(fatalErr)}`,
      lastDebug: JSON.stringify({ fatal: fatalErr?.message || String(fatalErr) }, null, 2),
    }).catch(() => {});
  } finally {
    activeBatch = false;
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    try {
      if (msg.type === "GET_STATE") {
      const items = await loadMergedQueue();
      const st = await getStorage([STORAGE_KEYS.saved, STORAGE_KEYS.failed, STORAGE_KEYS.runner]);
      let runner = st[STORAGE_KEYS.runner] || { running: false, lastMessage: "Ready" };
      // Heal stale MV3 state so UI never stays frozen on "Running (0/20)"
      if (runner.running && !activeBatch) {
        runner = { ...runner, running: false, lastMessage: "Ready (cleared stuck run state)." };
        await setStorage({ [STORAGE_KEYS.runner]: runner });
      }
      sendResponse({
        ok: true,
        items,
        saved: st[STORAGE_KEYS.saved] || {},
        failed: st[STORAGE_KEYS.failed] || {},
        runner,
      });
    } else if (msg.type === "START_BATCH") {
      runBatch({
        channel: msg.channel || "wisebuyer",
        videoKey: msg.videoKey || "all",
        limit: Number(msg.limit || 0),
        delayMs: Number(msg.delayMs || 2000),
        trackingId: msg.trackingId || "",
        trackingMap: msg.trackingMap || {},
      });
      sendResponse({ ok: true });
    } else if (msg.type === "PAUSE_BATCH") {
      stopRequested = true;
      if (!activeBatch) {
        await updateRunnerState({ running: false, lastMessage: "Ready (cleared stuck state)." });
      } else {
        await updateRunnerState({ running: false, lastMessage: "Paused — stopping current step..." });
      }
      sendResponse({ ok: true });
    } else if (msg.type === "OPEN_PRODUCT_URL") {
      const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (active?.id && active.url?.includes("amazon.com")) {
        await chrome.tabs.update(active.id, { url: msg.url });
      } else {
        await chrome.tabs.create({ url: msg.url });
      }
      await updateRunnerState({ lastMessage: `Opened ${msg.asin} — ${(msg.name || "").slice(0, 40)}` });
      sendResponse({ ok: true });
    } else if (msg.type === "GRAB_CURRENT_TAB") {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const asin = extractAsinFromUrl(tab?.url || "");
      if (!tab?.id || !asin) {
        const msgTxt = "Open an Amazon product page (/dp/<ASIN>) first.";
        await updateRunnerState({ lastMessage: msgTxt });
        sendResponse({ ok: false, error: msgTxt });
        return;
      }
      const gMap = { ...DEFAULT_TRACKING_MAP, ...(msg.trackingMap || {}) };
      let ch = msg.channel && msg.channel !== "all" ? msg.channel : "";
      if (!ch) {
        const allItems = await loadMergedQueue();
        const match = allItems.find((it) => it.asin === asin && !it.short_url) || allItems.find((it) => it.asin === asin);
        if (match?.channel) ch = match.channel;
      }
      const wantTag = msg.trackingId || (ch ? gMap[ch] : "");
      const execRes = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        world: "MAIN",
        func: pageGrabSiteStripe,
        args: [{ inspectOnly: false, trackingId: wantTag }],
      });
      const res = execRes?.[0]?.result || { ok: false, error: "Empty result." };
      if (res.ok && res.short_url) {
        await saveLinkForAsin(asin, res.short_url, res.full_url || "", "sitestripe", {
          channel: ch,
          tracking_id: res.tracking_id || "",
          store_id: res.store_id || "",
        });
        await updateRunnerState({
          lastMessage: `Saved ${asin} [${res.tracking_id || "default"}]: ${res.short_url}`,
          lastDebug: JSON.stringify({ asin, channel: ch, wanted: wantTag, ...res }, null, 2),
        });
      } else {
        await updateRunnerState({
          lastMessage: res.error || "Could not capture SiteStripe link.",
          lastDebug: JSON.stringify({ asin, ...res }, null, 2),
        });
      }
      sendResponse(res);
    } else if (msg.type === "SAVE_MANUAL_LINK") {
      const link = String(msg.link || "").trim();
      const shortMatch = link.match(/https:\/\/(?:link\.amazon|amzn\.to)\/[A-Za-z0-9_-]{4,}/i);
      if (!shortMatch) {
        const err = "Paste a valid https://link.amazon/... or https://amzn.to/... link.";
        await updateRunnerState({ lastMessage: err });
        sendResponse({ ok: false, error: err });
        return;
      }
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const asin = extractAsinFromUrl(tab?.url || "") || msg.fallbackAsin || "";
      if (!asin) {
        const err = "Could not determine ASIN (open an Amazon /dp/<ASIN> tab or select a video with pending items).";
        await updateRunnerState({ lastMessage: err });
        sendResponse({ ok: false, error: err });
        return;
      }
      let ch = msg.channel && msg.channel !== "all" ? msg.channel : "";
      let tag = msg.trackingId || "";
      if (!ch || !tag) {
        const allItems = await loadMergedQueue();
        const match = allItems.find((it) => it.asin === asin && !it.short_url) || allItems.find((it) => it.asin === asin);
        if (!ch && match?.channel) ch = match.channel;
        if (!tag && ch) tag = DEFAULT_TRACKING_MAP[ch] || "";
      }
      await saveLinkForAsin(asin, shortMatch[0], "", "manual", { channel: ch, tracking_id: tag });
      await updateRunnerState({ lastMessage: `Manually saved ${asin}${tag ? ` [${tag}]` : ""}: ${shortMatch[0]}` });
      sendResponse({ ok: true, asin, short_url: shortMatch[0] });
    } else if (msg.type === "INSPECT_TAB") {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!tab?.id || !tab.url?.includes("amazon.com")) {
        const err = { ok: false, error: "Open an Amazon product page first." };
        await updateRunnerState({ lastMessage: err.error, lastDebug: JSON.stringify(err, null, 2) });
        sendResponse(err);
        return;
      }
      const execRes = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        world: "MAIN",
        func: pageGrabSiteStripe,
        args: [{ inspectOnly: true }],
      });
      const out = execRes?.[0]?.result || { ok: false, error: "Inspect failed." };
      await updateRunnerState({
        lastMessage: out.ok ? "Inspect OK — copy Debug Log if tuning is needed." : out.error,
        lastDebug: JSON.stringify(out, null, 2),
      });
      sendResponse(out);
    } else if (msg.type === "RESET_FILTERED") {
      const st = await getStorage([STORAGE_KEYS.saved, STORAGE_KEYS.failed]);
      const saved = st[STORAGE_KEYS.saved] || {};
      const failed = st[STORAGE_KEYS.failed] || {};
      for (const asin of msg.asins || []) {
        delete saved[asin];
        delete failed[asin];
      }
      await setStorage({ [STORAGE_KEYS.saved]: saved, [STORAGE_KEYS.failed]: failed });
      await updateRunnerState({ lastMessage: `Cleared saved/failed state for ${(msg.asins || []).length} product(s).` });
      sendResponse({ ok: true });
    } else if (msg.type === "IMPORT_JSON") {
      await setStorage({ [STORAGE_KEYS.customQueue]: msg.items || [] });
      await updateRunnerState({ lastMessage: `Imported ${(msg.items || []).length} custom product(s).` });
      sendResponse({ ok: true });
    }
    } catch (err) {
      const errMsg = err?.message || String(err);
      await updateRunnerState({
        lastMessage: `Error: ${errMsg}`,
        lastDebug: JSON.stringify({ type: msg?.type, error: errMsg }, null, 2),
      }).catch(() => {});
      try {
        sendResponse({ ok: false, error: errMsg });
      } catch (_) {}
    }
  })();
  return true;
});
