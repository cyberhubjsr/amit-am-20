const STORAGE_KEYS = {
  completed: "completedIds",
  doneLocation: "doneLocationIds",
  doneRelated: "doneRelatedIds",
  failed: "failedIds",
  customQueue: "customQueueItems",
  scannedByChannel: "scannedChannelsMap",
  runner: "runnerState",
};

const KNOWN_CHANNELS = {
  UCApxxlgxDrRPmP1kY5hpYpw: { channel: "wisebuyer", handle: "@WiseBuyerPicks" },
  UCd0rbteRsYFKAb3OtW9P1jw: { channel: "desktech", handle: "@desktechusa" },
  UCb_1W11CH6aqLZN1ebPJxOw: { channel: "homelab", handle: "@homelabusa" },
  UCYm5gdV0dApQJdDQdtzJh2Q: { channel: "gearlab", handle: "@gearlabusa" },
};

const CHANNEL_HANDLES = {
  wisebuyer: "@WiseBuyerPicks",
  desktech: "@desktechusa",
  homelab: "@homelabusa",
  gearlab: "@gearlabusa",
};

let stopRequested = false;
let activeOperation = "";
let keepAliveTimer = null;

function startKeepAlive() {
  if (keepAliveTimer) return;
  try {
    chrome.runtime.getPlatformInfo(() => {});
  } catch (_) {}
  keepAliveTimer = setInterval(() => {
    try {
      chrome.runtime.getPlatformInfo(() => {});
    } catch (_) {}
  }, 20000);
}

function stopKeepAlive() {
  if (keepAliveTimer) {
    clearInterval(keepAliveTimer);
    keepAliveTimer = null;
  }
}

async function reconcileStaleRunner() {
  if (activeOperation) return;
  try {
    const st = await getStorage([STORAGE_KEYS.runner]);
    if (activeOperation) return;
    const r = st[STORAGE_KEYS.runner];
    if (r && r.running) {
      await updateRunnerState({
        running: false,
        currentShortId: "",
        lastMessage: "Previous run was interrupted (Chrome/extension restarted). Click Start to resume.",
      });
    }
  } catch (_) {}
}

async function getStorage(keys) {
  return chrome.storage.local.get(keys);
}

async function setStorage(obj) {
  return chrome.storage.local.set(obj);
}

function normalizeQueueItem(it) {
  if (!it) return null;
  const video_id = it.video_id || it.short_id || "";
  if (!video_id) return null;
  const kind = it.kind || (it.short_id ? "short" : "long");
  return {
    ...it,
    video_id,
    short_id: kind === "short" ? video_id : it.short_id || "",
    kind,
    title: it.title || it.short_title || "",
    short_title: it.short_title || it.title || "",
    date_iso: (it.date_iso || it.publish_date_bst || "").slice(0, 10),
    visibility: (it.visibility || it.short_privacy || "").toLowerCase(),
    location_done: !!it.location_done,
    related_done: kind === "long" ? true : !!it.related_done,
  };
}

async function loadStateData() {
  const res = await fetch(chrome.runtime.getURL("queue.json"), { cache: "no-store" });
  const data = await res.json();
  const baseRaw = Array.isArray(data) ? data : data.items || [];
  const baseItems = baseRaw.map(normalizeQueueItem).filter(Boolean);

  const st = await getStorage([
    STORAGE_KEYS.completed,
    STORAGE_KEYS.doneLocation,
    STORAGE_KEYS.doneRelated,
    STORAGE_KEYS.failed,
    STORAGE_KEYS.customQueue,
    STORAGE_KEYS.scannedByChannel,
    STORAGE_KEYS.runner,
  ]);

  const legacyCompleted = st[STORAGE_KEYS.completed] || {};
  const doneLocation = { ...(st[STORAGE_KEYS.doneLocation] || {}) };
  const doneRelated = { ...(st[STORAGE_KEYS.doneRelated] || {}) };
  for (const [id, info] of Object.entries(legacyCompleted)) {
    if (!info) continue;
    if ((info.location === "set_us" || info.location === "already_us") && !doneLocation[id]) {
      doneLocation[id] = { ts: info.ts || "", status: info.location };
    }
    if ((info.note === "saved" || info.note === "already_linked") && !doneRelated[id]) {
      doneRelated[id] = { ts: info.ts || "", long_id: info.long_id || "", status: info.note };
    }
  }

  const scannedByChannel = st[STORAGE_KEYS.scannedByChannel] || {};
  const customItems = (Array.isArray(st[STORAGE_KEYS.customQueue]) ? st[STORAGE_KEYS.customQueue] : [])
    .map(normalizeQueueItem)
    .filter(Boolean);

  // Build quick lookup from base queue.json for enrichment
  const baseById = new Map();
  for (const it of baseItems) baseById.set(it.video_id, it);

  // Merge: for channels that have live scanned data, prefer scanned data; otherwise use queue.json
  const map = new Map();
  for (const it of baseItems) {
    if (!scannedByChannel[it.channel]) {
      map.set(it.video_id, it);
    }
  }
  const longsByChannel = {};
  for (const it of baseItems) {
    if (it.long_id && it.long_title) {
      longsByChannel[it.channel] = longsByChannel[it.channel] || {};
      longsByChannel[it.channel][it.long_id] = {
        id: it.long_id,
        title: it.long_title,
        privacy: it.long_privacy || "",
      };
    } else if (it.kind === "long") {
      longsByChannel[it.channel] = longsByChannel[it.channel] || {};
      longsByChannel[it.channel][it.video_id] = {
        id: it.video_id,
        title: it.title,
        privacy: it.visibility || "",
      };
    }
  }

  for (const [ch, pack] of Object.entries(scannedByChannel)) {
    if (!pack) continue;
    for (const lg of pack.longsCatalog || []) {
      longsByChannel[ch] = longsByChannel[ch] || {};
      longsByChannel[ch][lg.id] = { id: lg.id, title: lg.title, privacy: lg.visibility || "" };
    }
    for (const raw of pack.items || []) {
      const it = normalizeQueueItem(raw);
      if (!it) continue;
      const base = baseById.get(it.video_id);
      if (base && !it.long_id && base.long_id) {
        it.long_id = base.long_id;
        it.long_title = base.long_title;
        it.long_privacy = it.long_privacy || base.long_privacy;
      }
      map.set(it.video_id, it);
    }
  }

  for (const it of customItems) {
    map.set(it.video_id, it);
  }

  const items = Array.from(map.values()).sort((a, b) =>
    (a.channel || "").localeCompare(b.channel || "") ||
    (b.date_iso || "").localeCompare(a.date_iso || "") ||
    (a.video_id || "").localeCompare(b.video_id || "")
  );

  return {
    items,
    doneLocation,
    doneRelated,
    failed: st[STORAGE_KEYS.failed] || {},
    scannedByChannel,
    longsByChannel,
    runner: st[STORAGE_KEYS.runner] || { running: false, lastMessage: "Ready" },
  };
}

function getItemFlags(item, opts, doneLocation, doneRelated) {
  const { actionMode = "smart", onlyPublicLongs = true } = opts || {};
  const vid = item.video_id;
  const kind = item.kind || "short";
  const hasLoc = !!(doneLocation[vid] || item.location_done);
  const hasRel = kind === "long" ? true : !!(doneRelated[vid] || item.related_done);
  const longPriv = (item.long_privacy || "").toLowerCase();
  const longReady = !longPriv || longPriv === "public";

  if (actionMode === "location_only") {
    return { inScope: true, needsLoc: !hasLoc, needsRel: false, done: hasLoc };
  }
  if (actionMode === "related_only") {
    if (kind !== "short") return { inScope: false, needsLoc: false, needsRel: false, done: true };
    if (onlyPublicLongs && !longReady) return { inScope: false, needsLoc: false, needsRel: false, done: true };
    return { inScope: true, needsLoc: false, needsRel: !hasRel, done: hasRel };
  }
  if (actionMode === "related_plus_location") {
    if (kind !== "short") return { inScope: false, needsLoc: false, needsRel: false, done: true };
    if (onlyPublicLongs && !longReady) return { inScope: false, needsLoc: false, needsRel: false, done: true };
    return { inScope: true, needsLoc: !hasLoc, needsRel: !hasRel, done: hasLoc && hasRel };
  }
  // smart: Location US on everything + Related video on Shorts whose parent Long is ready
  if (kind === "long") {
    return { inScope: true, needsLoc: !hasLoc, needsRel: false, done: hasLoc };
  }
  const canTryRel = !onlyPublicLongs || longReady;
  const needsLoc = !hasLoc;
  const needsRel = !hasRel && canTryRel;
  if (hasLoc && !hasRel && !canTryRel) {
    // Location is already done and parent Long is still scheduled/private
    return { inScope: false, needsLoc: false, needsRel: false, done: true };
  }
  return { inScope: true, needsLoc, needsRel, done: !needsLoc && !needsRel };
}

function matchesScope(item, opts) {
  const {
    channel = "all",
    fromDate = "",
    toDate = "",
    includeLongs = true,
    includeShorts = true,
  } = opts || {};
  if (channel !== "all" && item.channel !== channel) return false;
  if (item.kind === "long" && !includeLongs) return false;
  if (item.kind !== "long" && !includeShorts) return false;
  if (fromDate && item.date_iso && item.date_iso < fromDate) return false;
  if (toDate && item.date_iso && item.date_iso > toDate) return false;
  return true;
}

async function updateRunnerState(patch) {
  const st = await getStorage([STORAGE_KEYS.runner]);
  const prev = st[STORAGE_KEYS.runner] || {
    running: false,
    channel: "wisebuyer",
    currentShortId: "",
    doneInBatch: 0,
    totalInBatch: 0,
    lastMessage: "Ready",
  };
  const next = { ...prev, ...patch, updatedAt: Date.now() };
  await setStorage({ [STORAGE_KEYS.runner]: next });
  return next;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function waitForTabComplete(tabId, timeoutMs = 45000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const cleanup = () => {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      chrome.tabs.onRemoved.removeListener(onRemoved);
    };
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error("Timed out waiting for YouTube Studio page load."));
    }, timeoutMs);

    function onUpdated(id, info) {
      if (settled || id !== tabId || info.status !== "complete") return;
      settled = true;
      cleanup();
      resolve();
    }
    function onRemoved(id) {
      if (settled || id !== tabId) return;
      settled = true;
      cleanup();
      reject(new Error("YouTube Studio tab was closed."));
    }
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.onRemoved.addListener(onRemoved);
  });
}

async function activateTabInItsWindow(tabId) {
  try {
    const t = await chrome.tabs.get(tabId);
    if (t && !t.active) {
      await chrome.tabs.update(tabId, { active: true });
    }
  } catch (_) {}
}

async function getOrOpenStudioTab(createIfMissing = false) {
  const activeTabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  let targetTab = activeTabs[0]?.url?.includes("studio.youtube.com") ? activeTabs[0] : null;
  if (!targetTab) {
    const studioTabs = await chrome.tabs.query({ url: "https://studio.youtube.com/*" });
    targetTab = studioTabs.find((t) => t.active) || studioTabs[0] || null;
  }
  if (!targetTab && createIfMissing) {
    targetTab = await chrome.tabs.create({ url: "https://studio.youtube.com" });
  }
  return targetTab;
}

/**
 * Detect active YouTube Studio Channel ID (UC...) and name from the currently open Studio tab.
 */
function pageDetectStudioChannel() {
  function walkDeep(root = document, out = [], visited = new Set()) {
    if (!root) return out;
    if (root.tagName === "SLOT" && root.assignedElements) {
      for (const assigned of root.assignedElements({ flatten: true })) {
        if (!visited.has(assigned)) {
          visited.add(assigned);
          out.push(assigned);
          walkDeep(assigned, out, visited);
        }
      }
      return out;
    }
    const all = root.querySelectorAll ? root.querySelectorAll("*") : [];
    for (const el of all) {
      if (!visited.has(el)) {
        visited.add(el);
        out.push(el);
        if (el.shadowRoot) walkDeep(el.shadowRoot, out, visited);
        if (el.tagName === "SLOT") walkDeep(el, out, visited);
      }
    }
    return out;
  }

  const href = window.location.href || "";
  if (href.includes("accounts.google.com") || href.includes("ServiceLogin")) {
    return { ok: false, error: "Sign in to YouTube Studio in Chrome first." };
  }

  let channelId = "";
  const urlM = href.match(/studio\.youtube\.com\/channel\/(UC[A-Za-z0-9_-]{22})/);
  if (urlM) channelId = urlM[1];

  if (!channelId) {
    const all = walkDeep();
    for (const el of all) {
      if (el.tagName === "A") {
        const h = el.getAttribute("href") || "";
        const m = h.match(/\/channel\/(UC[A-Za-z0-9_-]{22})/);
        if (m) {
          channelId = m[1];
          break;
        }
      }
    }
  }

  if (!channelId) {
    const html = document.documentElement?.innerHTML || "";
    const m = html.match(/"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{22})"/) || html.match(/\/channel\/(UC[A-Za-z0-9_-]{22})/);
    if (m) channelId = m[1];
  }

  if (!channelId) {
    return { ok: false, error: "Could not detect open YouTube Studio channel ID. Open a Studio channel page first." };
  }

  let channelName = "";
  const all = walkDeep();
  const nameEl = all.find((el) => el.id === "channel-name" || el.classList?.contains("channel-name"));
  if (nameEl) channelName = (nameEl.textContent || "").replace(/\s+/g, " ").trim();

  return { ok: true, channelId, channelName };
}

/**
 * Scan rows from an open YouTube Studio Content list tab (/videos/upload or /videos/short),
 * paginating newest-first until rows fall strictly older than `fromDate` (or no Next page).
 */
async function pageScanStudioList(options) {
  const { kind = "short", fromDate = "", toDate = "", scanLookupLimit = false, maxPages = 15 } = options || {};
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) =>
    (s || "")
      .replace(/[’‘]/g, "'")
      .replace(/[“”]/g, '"')
      .replace(/[—–]/g, "-")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  function walkDeep(root = document, out = [], visited = new Set()) {
    if (!root) return out;
    if (root.tagName === "SLOT" && root.assignedElements) {
      for (const assigned of root.assignedElements({ flatten: true })) {
        if (!visited.has(assigned)) {
          visited.add(assigned);
          out.push(assigned);
          walkDeep(assigned, out, visited);
        }
      }
      return out;
    }
    const all = root.querySelectorAll ? root.querySelectorAll("*") : [];
    for (const el of all) {
      if (!visited.has(el)) {
        visited.add(el);
        out.push(el);
        if (el.shadowRoot) walkDeep(el.shadowRoot, out, visited);
        if (el.tagName === "SLOT") walkDeep(el, out, visited);
      }
    }
    return out;
  }

  function isVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const cs = getComputedStyle(el);
    return cs.display !== "none" && cs.visibility !== "hidden";
  }

  function getDeepText(node, skipIds = null) {
    if (!node) return "";
    if (node.nodeType === 3) return node.textContent || "";
    if (node.nodeType === 1) {
      const tag = node.tagName;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "TEMPLATE" || tag === "NOSCRIPT" || tag === "SVG") return "";
      if (node.hasAttribute?.("hidden")) return "";
      if (skipIds && node.id && skipIds.has(node.id)) return "";
      const cs = getComputedStyle(node);
      if (cs.display === "none" || cs.visibility === "hidden") return "";
    }
    let txt = "";
    if (node.shadowRoot) {
      for (const ch of node.shadowRoot.childNodes) txt += " " + getDeepText(ch, skipIds);
    }
    for (const ch of node.childNodes || []) {
      txt += " " + getDeepText(ch, skipIds);
    }
    return txt;
  }

  const MONTHS = {
    jan: "01", feb: "02", mar: "03", apr: "04", may: "05", jun: "06",
    jul: "07", aug: "08", sep: "09", oct: "10", nov: "11", dec: "12",
  };

  function toIsoDate(year, monthNum, dayNum) {
    const y = String(year);
    const m = String(monthNum).padStart(2, "0");
    const d = String(dayNum).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function parseDateIso(rawText) {
    const txt = (rawText || "").replace(/\s+/g, " ");
    let m = txt.match(/\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2}),?\s+(\d{4})\b/i);
    if (m) {
      return toIsoDate(m[3], MONTHS[m[1].slice(0, 3).toLowerCase()], m[2]);
    }
    m = txt.match(/\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*,?\s+(\d{4})\b/i);
    if (m) {
      return toIsoDate(m[3], MONTHS[m[2].slice(0, 3).toLowerCase()], m[1]);
    }
    m = txt.match(/\b(\d{4})-(\d{2})-(\d{2})\b/);
    if (m) return `${m[1]}-${m[2]}-${m[3]}`;
    m = txt.match(/\b(\d{1,2})\/(\d{1,2})\/(\d{4})\b/);
    if (m) {
      const a = Number(m[1]);
      const b = Number(m[2]);
      if (a <= 12) return toIsoDate(m[3], a, b);
      return toIsoDate(m[3], b, a);
    }
    const low = txt.toLowerCase();
    const now = new Date();
    if (/\btoday\b/.test(low)) {
      return toIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate());
    }
    if (/\byesterday\b/.test(low)) {
      const y = new Date(now.getTime() - 86400000);
      return toIsoDate(y.getFullYear(), y.getMonth() + 1, y.getDate());
    }
    return "";
  }

  function parseVisibility(row, metaText) {
    const rowLabels = walkDeep(row)
      .map((el) => `${el.getAttribute?.("aria-label") || ""} ${el.getAttribute?.("tooltip") || ""}`)
      .join(" ");
    const low = norm(metaText + " " + rowLabels);
    if (/\bscheduled\b/.test(low)) return "scheduled";
    if (/\bpublic\b/.test(low)) return "public";
    if (/\bunlisted\b/.test(low)) return "unlisted";
    if (/\bprivate\b/.test(low)) return "private";
    if (/\bdraft\b/.test(low)) return "draft";
    return "";
  }

  function extractPageRows() {
    const allEls = walkDeep();
    let rowEls = allEls.filter((el) => el.tagName === "YTCP-VIDEO-ROW" && isVisible(el));
    if (!rowEls.length) {
      // Fallback: find unique ancestors of video edit links
      const seen = new Set();
      rowEls = [];
      for (const el of allEls) {
        if (el.tagName === "A" && isVisible(el)) {
          const href = el.getAttribute("href") || "";
          if (/\/video\/[A-Za-z0-9_-]{11}\/edit/.test(href)) {
            const row = el.closest("ytcp-video-row, tr, [role='row']") || el.parentElement?.parentElement;
            if (row && !seen.has(row)) {
              seen.add(row);
              rowEls.push(row);
            }
          }
        }
      }
    }

    const parsed = [];
    const seenIds = new Set();
    const SKIP_TITLE_IDS = new Set(["video-title", "description-label"]);

    for (const row of rowEls) {
      const rowWalk = walkDeep(row);
      const links = rowWalk.filter((el) => el.tagName === "A" && /\/video\/([A-Za-z0-9_-]{11})\b/.test(el.getAttribute("href") || ""));
      let vid = "";
      for (const a of links) {
        const m = (a.getAttribute("href") || "").match(/\/video\/([A-Za-z0-9_-]{11})\b/);
        if (m) {
          vid = m[1];
          break;
        }
      }
      if (!vid || seenIds.has(vid)) continue;
      seenIds.add(vid);

      const titleEl = rowWalk.find((el) => (el.id === "video-title" || el.classList?.contains("video-title")) && isVisible(el));
      let title = titleEl ? getDeepText(titleEl).replace(/\s+/g, " ").trim() : "";
      if (!title) {
        for (const a of links) {
          const t = getDeepText(a).replace(/\s+/g, " ").trim();
          if (t && !/^\d{1,2}:\d{2}(:\d{2})?$/.test(t) && t.length > title.length) title = t;
        }
      }
      if (!title && titleEl) title = (titleEl.getAttribute("aria-label") || "").trim();

      // Exclude #video-title when parsing visibility/date so words inside title never collide
      const metaText = getDeepText(row, SKIP_TITLE_IDS);
      const visibility = parseVisibility(row, metaText);
      const date_iso = parseDateIso(metaText);
      parsed.push({
        video_id: vid,
        kind,
        title: title || vid,
        visibility,
        date_iso,
      });
    }
    return parsed;
  }

  // Wait up to 16s for Studio Content table rows or empty state
  let ready = false;
  for (let i = 0; i < 32; i++) {
    const bodyLow = norm(document.body?.innerText || "");
    if (bodyLow.includes("oops, something went wrong") || bodyLow.includes("don't have permission")) {
      return { ok: false, error: "Permission error on Studio Content page." };
    }
    const rowsNow = extractPageRows();
    if (rowsNow.length > 0) {
      ready = true;
      break;
    }
    if (
      i >= 6 &&
      (bodyLow.includes("no content available") ||
        bodyLow.includes("no videos") ||
        bodyLow.includes("upload videos") ||
        bodyLow.includes("no matching videos"))
    ) {
      ready = true;
      break;
    }
    await wait(500);
  }
  if (!ready) {
    return { ok: false, error: `Studio ${kind} list timed out loading.` };
  }

  await wait(1100);

  const collected = [];
  const seenTotal = new Set();
  const pageLimit = scanLookupLimit ? Math.min(maxPages, 2) : maxPages;

  for (let page = 1; page <= pageLimit; page++) {
    const pageRows = extractPageRows();
    for (const r of pageRows) {
      if (!seenTotal.has(r.video_id)) {
        seenTotal.add(r.video_id);
        collected.push(r);
      }
    }

    if (scanLookupLimit && page >= 2) break;

    // Stop paginating once bottom dated rows fall strictly older than fromDate
    if (fromDate && !scanLookupLimit) {
      const dated = pageRows.map((r) => r.date_iso).filter(Boolean);
      if (dated.length >= 2 && dated.slice(-2).every((d) => d < fromDate)) {
        break;
      }
    }

    // Find enabled Next Page button in table footer
    const nextBtn = walkDeep().find((el) => {
      if (!isVisible(el)) return false;
      const id = el.id || "";
      const al = norm(el.getAttribute("aria-label"));
      const isNext = id === "navigate-after" || al === "next page" || al.includes("next page");
      if (!isNext) return false;
      const disabled =
        el.hasAttribute("disabled") ||
        el.getAttribute("aria-disabled") === "true" ||
        el.shadowRoot?.querySelector("button")?.hasAttribute("disabled") ||
        el.shadowRoot?.querySelector("button")?.getAttribute("aria-disabled") === "true";
      return !disabled;
    });

    if (!nextBtn || !pageRows.length) break;

    const firstIdBefore = pageRows[0].video_id;
    nextBtn.scrollIntoView({ behavior: "instant", block: "center" });
    (nextBtn.shadowRoot?.querySelector("button") || nextBtn).click();

    let changed = false;
    for (let t = 0; t < 20; t++) {
      await wait(500);
      const nextRows = extractPageRows();
      if (nextRows.length && nextRows[0].video_id !== firstIdBefore) {
        changed = true;
        break;
      }
    }
    if (!changed) break;
    await wait(900);
  }

  return { ok: true, kind, rows: collected };
}

function matchShortToLongCatalog(shortTitle, shortDateIso, longsCatalog) {
  if (!longsCatalog || !longsCatalog.length) return null;
  const STOP = new Set([
    "best", "top", "amazon", "shorts", "short", "video", "review", "reviews", "with", "your",
    "this", "that", "from", "into", "under", "over", "before", "after", "buying", "buy",
    "watch", "check", "most", "why", "how", "dont", "don", "part", "2024", "2025", "2026",
    "2027", "you", "for", "the", "and", "are", "still", "actually", "really", "never", "every",
    "only", "one", "just", "here", "truth", "tested", "ranked", "what", "which", "when", "than",
    "picks", "pick", "cheap", "worth", "money", "need", "gets", "make", "makes",
  ]);

  const stem = (w) => {
    if (w.length > 4 && w.endsWith("ies")) return w.slice(0, -3) + "y";
    if (w.length > 4 && w.endsWith("es")) return w.slice(0, -2);
    if (w.length > 3 && w.endsWith("s")) return w.slice(0, -1);
    return w;
  };
  const tokenize = (txt) =>
    (txt || "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim()
      .split(/\s+/)
      .filter((w) => w.length >= 3 && !STOP.has(w))
      .map(stem);

  const sTokens = new Set(tokenize(shortTitle));
  if (!sTokens.size) return null;

  let best = null;
  let bestScore = 0;

  for (const lg of longsCatalog) {
    const parts = (lg.title || "").split("|");
    const mainTokens = new Set(tokenize(parts[0] || lg.title));
    const brandTokens = new Set(tokenize(parts.slice(1).join(" ")));

    let score = 0;
    for (const tk of sTokens) {
      if (mainTokens.has(tk)) score += 3;
      else if (brandTokens.has(tk)) score += 4;
    }
    if (score <= 0) continue;

    // Slight tie-breaker if Long was published/scheduled near or before Short
    if (shortDateIso && lg.date_iso) {
      const diffDays = (Date.parse(shortDateIso) - Date.parse(lg.date_iso)) / 86400000;
      if (diffDays >= -2 && diffDays <= 15) score += 1.5;
    }
    if (score > bestScore) {
      bestScore = score;
      best = lg;
    }
  }
  return bestScore >= 3 ? best : null;
}

async function scanOpenStudioChannel(opts) {
  if (activeOperation) {
    const err = `Already running (${activeOperation}). Wait or Pause first.`;
    await updateRunnerState({ lastMessage: err });
    return { ok: false, error: err };
  }
  activeOperation = "scan";
  startKeepAlive();
  try {
    return await scanOpenStudioChannelInner(opts);
  } finally {
    stopKeepAlive();
    activeOperation = "";
  }
}

async function scanOpenStudioChannelInner({ fromDate = "", toDate = "", includeLongs = true, includeShorts = true }) {
  const targetTab = await getOrOpenStudioTab(false);
  if (!targetTab || !targetTab.id) {
    const msg = "Open a signed-in YouTube Studio tab first (studio.youtube.com).";
    await updateRunnerState({ running: false, lastMessage: msg });
    return { ok: false, error: msg };
  }

  await updateRunnerState({ running: true, lastMessage: "Detecting open YouTube Studio channel..." });
  await activateTabInItsWindow(targetTab.id);

  const detRes = await chrome.scripting.executeScript({
    target: { tabId: targetTab.id },
    func: pageDetectStudioChannel,
  });
  const det = detRes?.[0]?.result;
  if (!det?.ok) {
    const err = det?.error || "Could not detect open Studio channel.";
    await updateRunnerState({ running: false, lastMessage: err });
    return { ok: false, error: err };
  }

  const channelId = det.channelId;
  const known = KNOWN_CHANNELS[channelId];
  const channelKey = known?.channel || channelId;
  const handle = known?.handle || det.channelName || channelId;

  // 1. Always scan recent Longs (/videos/upload) for matching + optionally queuing Longs
  const uploadUrl = `https://studio.youtube.com/channel/${channelId}/videos/upload`;
  await updateRunnerState({ running: true, lastMessage: `Scanning ${handle} Long videos...` });
  await activateTabInItsWindow(targetTab.id);
  const waitUp = waitForTabComplete(targetTab.id);
  await chrome.tabs.update(targetTab.id, { url: uploadUrl });
  await waitUp;
  await sleep(1400);
  await activateTabInItsWindow(targetTab.id);

  const longScanRes = await chrome.scripting.executeScript({
    target: { tabId: targetTab.id },
    func: pageScanStudioList,
    args: [{ kind: "long", fromDate, toDate, scanLookupLimit: !includeLongs, maxPages: 12 }],
  });
  const longScan = longScanRes?.[0]?.result;
  if (!longScan?.ok) {
    const err = longScan?.error || "Failed scanning Studio Videos list.";
    await updateRunnerState({ running: false, lastMessage: err });
    return { ok: false, error: err };
  }
  const longsCatalog = longScan.rows || [];

  // 2. Scan Shorts (/videos/short) if requested
  let shortsRows = [];
  if (includeShorts) {
    const shortUrl = `https://studio.youtube.com/channel/${channelId}/videos/short`;
    await updateRunnerState({ running: true, lastMessage: `Scanning ${handle} Shorts...` });
    await activateTabInItsWindow(targetTab.id);
    const waitSh = waitForTabComplete(targetTab.id);
    await chrome.tabs.update(targetTab.id, { url: shortUrl });
    await waitSh;
    await sleep(1400);
    await activateTabInItsWindow(targetTab.id);

    const shortScanRes = await chrome.scripting.executeScript({
      target: { tabId: targetTab.id },
      func: pageScanStudioList,
      args: [{ kind: "short", fromDate, toDate, scanLookupLimit: false, maxPages: 15 }],
    });
    const shortScan = shortScanRes?.[0]?.result;
    if (!shortScan?.ok) {
      const err = shortScan?.error || "Failed scanning Studio Shorts list.";
      await updateRunnerState({ running: false, lastMessage: err });
      return { ok: false, error: err };
    }
    shortsRows = shortScan.rows || [];
  }

  const inRange = (r) => (!fromDate || !r.date_iso || r.date_iso >= fromDate) && (!toDate || !r.date_iso || r.date_iso <= toDate);

  const scannedItems = [];
  if (includeLongs) {
    for (const lg of longsCatalog.filter(inRange)) {
      scannedItems.push({
        video_id: lg.video_id,
        kind: "long",
        title: lg.title,
        visibility: lg.visibility,
        date_iso: lg.date_iso,
        channel: channelKey,
        handle,
        location_done: false,
        related_done: true,
      });
    }
  }
  if (includeShorts) {
    for (const sh of shortsRows.filter(inRange)) {
      const matchedLong = matchShortToLongCatalog(sh.title, sh.date_iso, longsCatalog);
      scannedItems.push({
        video_id: sh.video_id,
        short_id: sh.video_id,
        kind: "short",
        title: sh.title,
        short_title: sh.title,
        visibility: sh.visibility,
        short_privacy: sh.visibility,
        date_iso: sh.date_iso,
        publish_date_bst: sh.date_iso,
        channel: channelKey,
        handle,
        long_id: matchedLong?.video_id || "",
        long_title: matchedLong?.title || "",
        long_privacy: matchedLong?.visibility || "",
        location_done: false,
        related_done: false,
      });
    }
  }

  const st = await getStorage([STORAGE_KEYS.scannedByChannel]);
  const scannedByChannel = st[STORAGE_KEYS.scannedByChannel] || {};
  scannedByChannel[channelKey] = {
    scannedAt: new Date().toISOString(),
    channelId,
    handle,
    fromDate,
    toDate,
    longsCatalog: longsCatalog.map((l) => ({ id: l.video_id, title: l.title, visibility: l.visibility, date_iso: l.date_iso })),
    items: scannedItems,
  };
  await setStorage({
    [STORAGE_KEYS.scannedByChannel]: scannedByChannel,
    selectedChannel: channelKey,
  });

  const nLongs = scannedItems.filter((x) => x.kind === "long").length;
  const nShorts = scannedItems.filter((x) => x.kind === "short").length;
  const msg = `Scanned ${handle}: ${nLongs} Longs + ${nShorts} Shorts (${fromDate || "All"}..${toDate || "Latest"}).`;
  await updateRunnerState({
    running: false,
    channel: channelKey,
    lastMessage: msg,
    lastDebug: JSON.stringify({ channelId, channelKey, handle, fromDate, toDate, longs: nLongs, shorts: nShorts }, null, 2),
  });
  return { ok: true, channelKey, handle, longs: nLongs, shorts: nShorts };
}

/**
 * Injected page worker executing inside https://studio.youtube.com/video/<video_id>/edit.
 * Handles BOTH Long videos (Video location = United States) and Shorts (Related video + Video location),
 * auto-detects parent Long ID from Short's description when needed, and skips Save if already set.
 */
async function pageProcessStudioVideo(item, options) {
  const {
    dryRun = false,
    inspectOnly = false,
    wantRelated = true,
    wantLocation = true,
    channelLongs = {},
  } = options || {};

  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) =>
    (s || "")
      .replace(/[’‘]/g, "'")
      .replace(/[“”]/g, '"')
      .replace(/[—–]/g, "-")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  function walkDeep(root = document, out = [], visited = new Set()) {
    if (!root) return out;
    if (root.tagName === "SLOT" && root.assignedElements) {
      for (const assigned of root.assignedElements({ flatten: true })) {
        if (!visited.has(assigned)) {
          visited.add(assigned);
          out.push(assigned);
          walkDeep(assigned, out, visited);
        }
      }
      return out;
    }
    if (root.shadowRoot) walkDeep(root.shadowRoot, out, visited);
    const all = root.querySelectorAll ? root.querySelectorAll("*") : [];
    for (const el of all) {
      if (!visited.has(el)) {
        visited.add(el);
        out.push(el);
        if (el.shadowRoot) walkDeep(el.shadowRoot, out, visited);
        if (el.tagName === "SLOT") walkDeep(el, out, visited);
      }
    }
    return out;
  }

  function getDeepText(node) {
    if (!node) return "";
    if (node.nodeType === 3) return node.textContent || "";
    if (node.nodeType === 1) {
      const tag = node.tagName;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "TEMPLATE" || tag === "NOSCRIPT" || tag === "SVG") return "";
      if (node.hasAttribute?.("hidden")) return "";
      const cs = getComputedStyle(node);
      if (cs.display === "none" || cs.visibility === "hidden") return "";
    }
    let txt = "";
    if (node.shadowRoot) {
      for (const ch of node.shadowRoot.childNodes) txt += " " + getDeepText(ch);
    }
    for (const ch of node.childNodes || []) {
      txt += " " + getDeepText(ch);
    }
    return txt;
  }

  function isVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const cs = getComputedStyle(el);
    return cs.display !== "none" && cs.visibility !== "hidden" && parseFloat(cs.opacity || "1") > 0.05;
  }

  function isShownDeep(el) {
    if (!el || !el.isConnected || !el.getBoundingClientRect) return false;
    let cur = el;
    for (let d = 0; d < 40 && cur; d++) {
      if (cur.nodeType === 1) {
        if (cur.hasAttribute?.("hidden")) return false;
        if (cur.getAttribute?.("aria-hidden") === "true") return false;
        const cs = getComputedStyle(cur);
        if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
        if (parseFloat(cs.opacity || "1") <= 0.01) return false;
      }
      if (cur.parentElement) cur = cur.parentElement;
      else {
        const rn = cur.getRootNode && cur.getRootNode();
        cur = rn && rn.host ? rn.host : null;
      }
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function findDeep(predicate, root = document) {
    return walkDeep(root).filter(predicate);
  }

  function clickDeepTarget(el) {
    if (!el) return;
    el.scrollIntoView({ behavior: "instant", block: "center" });
    const inner = el.shadowRoot?.querySelector("button, [role='button'], #trigger, #button, .trigger, a");
    const target = inner && isVisible(inner) ? inner : el;
    target.click();
  }

  function getParentHost(el) {
    if (!el) return null;
    if (el.parentElement) return el.parentElement;
    const rn = el.getRootNode && el.getRootNode();
    return rn && rn.host ? rn.host : null;
  }

  function isTooltipOrHelp(el) {
    const al = norm(el.getAttribute?.("aria-label"));
    const id = norm(el.id);
    const txt = norm(getDeepText(el));
    const r = el.getBoundingClientRect ? el.getBoundingClientRect() : { width: 99, height: 99 };
    return (
      al.includes("help") ||
      al.includes("info") ||
      al.includes("learn more") ||
      al.includes("tooltip") ||
      id.includes("help") ||
      id.includes("tooltip") ||
      (r.width <= 34 && r.height <= 34 && !txt)
    );
  }

  // Wait up to 18s for Studio metadata editor to hydrate
  let editorReady = false;
  for (let i = 0; i < 36; i++) {
    const href = window.location.href;
    if (href.includes("accounts.google.com") || href.includes("ServiceLogin")) {
      return { ok: false, fatal: true, error: "Sign-in required in Chrome first." };
    }
    const hasRelatedLabel =
      findDeep((el) => isVisible(el) && el.childElementCount === 0 && norm(el.textContent) === "related video").length > 0;
    const hasEditor = !!document.querySelector("ytcp-video-metadata-editor");
    if (hasRelatedLabel || hasEditor) {
      editorReady = true;
      break;
    }
    if (i >= 4) {
      const visibleText = norm(document.body?.innerText || "");
      if (
        visibleText.includes("oops, something went wrong") ||
        visibleText.includes("you don't have permission") ||
        visibleText.includes("video could not be found")
      ) {
        return {
          ok: false,
          fatal: true,
          error: "Wrong YouTube channel or permission error on " + (item.video_id || item.short_id) + " (" + (item.handle || "") + ").",
        };
      }
    }
    await wait(500);
  }

  if (!editorReady) {
    return { ok: false, error: "YouTube Studio editor did not finish loading in time." };
  }

  await wait(900);
  const trace = [];

  if (inspectOnly) {
    const allVis = findDeep((el) => isVisible(el));
    const labels = allVis
      .filter((el) => {
        const dt = norm(el.childElementCount === 0 ? el.textContent : "");
        const al = norm(el.getAttribute("aria-label"));
        return dt.includes("related video") || al.includes("related video") || norm(el.tagName).includes("related");
      })
      .map((el) => `${el.tagName.toLowerCase()}#${el.id || ""}[aria=${el.getAttribute("aria-label") || ""}] txt="${norm(getDeepText(el)).slice(0, 45)}"`);
    const locationNodes = allVis
      .filter((el) => {
        const al = norm(el.getAttribute("aria-label"));
        return (
          al.includes("video location") &&
          (el.tagName === "INPUT" || el.tagName === "BUTTON" || el.getAttribute("role") === "textbox" || el.getAttribute("role") === "button")
        );
      })
      .map((el) => `${el.tagName.toLowerCase()}#${el.id || ""}[aria=${el.getAttribute("aria-label") || ""}] val="${el.value || ""}"`);
    const saveBtns = allVis
      .filter((el) => (el.tagName === "YTCP-BUTTON" || el.tagName === "BUTTON") && norm(getDeepText(el)) === "save")
      .map((el) => `${el.tagName.toLowerCase()}#${el.id || ""} aria-disabled=${el.getAttribute("aria-disabled")}`);
    return {
      ok: true,
      inspect: true,
      url: window.location.href,
      relatedNodes: labels.slice(0, 8),
      locationNodes: locationNodes.slice(0, 6),
      saveNodes: saveBtns.slice(0, 4),
    };
  }

  // Extract parent Long ID from Short description on /edit if not already provided (or override with exact link!)
  let resolvedLongId = item.long_id || "";
  let resolvedLongTitle = item.long_title || "";
  let resolvedLongPrivacy = (item.long_privacy || "").toLowerCase();

  if (wantRelated) {
    const descBox =
      findDeep((el) => {
        if (!isVisible(el)) return false;
        if (el.id === "textbox" && el.getAttribute("contenteditable") === "true") {
          const al = norm(el.getAttribute("aria-label"));
          if (al.includes("tell viewers") || al.includes("description")) return true;
          let p = getParentHost(el);
          for (let d = 0; d < 4 && p; d++) {
            if (p.tagName === "YTCP-VIDEO-DESCRIPTION" || p.id === "description-textarea") return true;
            p = getParentHost(p);
          }
        }
        return false;
      })[0] || null;
    if (descBox) {
      const descTxt = descBox.innerText || getDeepText(descBox) || "";
      const mDesc = descTxt.match(/(?:youtu\.be\/|youtube\.com\/watch\?v=)([A-Za-z0-9_-]{11})/i);
      if (mDesc && mDesc[1] !== item.video_id) {
        if (mDesc[1] !== resolvedLongId) {
          resolvedLongId = mDesc[1];
          resolvedLongTitle = "";
          resolvedLongPrivacy = "";
        }
        trace.push("desc_long=" + resolvedLongId);
      }
    }
    if (resolvedLongId && channelLongs[resolvedLongId]) {
      resolvedLongTitle = resolvedLongTitle || channelLongs[resolvedLongId].title || "";
      resolvedLongPrivacy = resolvedLongPrivacy || (channelLongs[resolvedLongId].privacy || "").toLowerCase();
    }
  }

  async function closePickerDialog(d) {
    if (!d) return;
    const closeBtns = walkDeep(d).filter(
      (el) => isVisible(el) && (norm(el.getAttribute("aria-label")) === "close" || norm(getDeepText(el)) === "cancel")
    );
    if (closeBtns.length) clickDeepTarget(closeBtns[0]);
    await wait(350);
    if (isVisible(d)) {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await wait(350);
    }
  }

  // Step A: Related video (only when wantRelated is true)
  let relatedStatus = wantRelated ? "failed" : "skipped";
  let relatedError = "";
  let matchedRow = null;
  let matchedText = "";
  let seenInputs = [];
  let seenSample = [];

  if (wantRelated) {
    const allEls = walkDeep();
    const labelEls = allEls.filter(
      (el) =>
        isVisible(el) &&
        ((el.childElementCount === 0 && norm(el.textContent).startsWith("related video")) ||
          norm(el.getAttribute("aria-label")).includes("related video"))
    );

    let sectionContainer = null;
    if (!labelEls.length) {
      relatedStatus = "not_applicable";
      trace.push("related=no_label");
    } else {
      trace.push("label=" + labelEls[0].tagName + "#" + (labelEls[0].id || ""));
      sectionContainer = getParentHost(labelEls[0]);
      for (let depth = 0; depth < 8 && sectionContainer; depth++) {
        const triggersInBox = walkDeep(sectionContainer).filter((el) => {
          if (!isVisible(el) || isTooltipOrHelp(el)) return false;
          const tag = el.tagName;
          const role = el.getAttribute("role");
          const r = el.getBoundingClientRect();
          return (
            tag === "YTCP-TEXT-DROPDOWN-TRIGGER" ||
            tag === "YTCP-DROPDOWN-TRIGGER" ||
            ((role === "button" || tag === "BUTTON" || tag === "YTCP-BUTTON") && r.width >= 55 && r.height >= 24)
          );
        });
        if (triggersInBox.length) break;
        sectionContainer = getParentHost(sectionContainer);
      }
      if (!sectionContainer) {
        relatedError = "Could not locate Related video container. trace=" + trace.join(" | ");
        trace.push("related=no_container");
      }
    }

    if (sectionContainer) {
      trace.push("box=" + sectionContainer.tagName + "#" + (sectionContainer.id || ""));
      const sectionText = norm(getDeepText(sectionContainer));
      const cleanTitleNeedle = norm((resolvedLongTitle || "").split("|")[0]).slice(0, 32);

      // Detect whether a Related video is ALREADY selected on this Short
      const candidates = walkDeep(sectionContainer).filter((el) => {
        if (!isVisible(el) || isTooltipOrHelp(el)) return false;
        const tag = el.tagName;
        const role = el.getAttribute("role");
        const txt = norm(getDeepText(el));
        const al = norm(el.getAttribute("aria-label"));
        const r = el.getBoundingClientRect();
        if (al.includes("clear") || al.includes("remove") || al.includes("delete")) return false;
        return (
          tag === "YTCP-TEXT-DROPDOWN-TRIGGER" ||
          tag === "YTCP-DROPDOWN-TRIGGER" ||
          ((role === "button" || tag === "BUTTON" || tag === "YTCP-BUTTON") && r.width >= 55 && !txt.includes("help"))
        );
      });
      const trigger =
        candidates.find((el) => el.tagName.includes("DROPDOWN-TRIGGER")) ||
        candidates.find((el) => norm(getDeepText(el)).includes("none")) ||
        candidates[candidates.length - 1] ||
        null;
      const trigTxt = norm(trigger ? getDeepText(trigger) : "");
      const hasThumbOrClear = walkDeep(sectionContainer).some(
        (el) =>
          isVisible(el) &&
          ((el.tagName === "IMG" && (el.getAttribute("src") || "").includes("ytimg")) ||
            norm(el.getAttribute("aria-label")).includes("remove") ||
            norm(el.getAttribute("aria-label")).includes("clear"))
      );
      const isPlaceholderTrig =
        !trigTxt ||
        /^(none|select|select a video|select video|choose|choose a video|add|add video|add a video|related video(\s*none)?)$/i.test(trigTxt) ||
        trigTxt === "none";
      const hasNonEmptySelection =
        (cleanTitleNeedle && sectionText.includes(cleanTitleNeedle)) ||
        hasThumbOrClear ||
        (!isPlaceholderTrig && trigTxt.length >= 12);

      trace.push("trigTxt=" + trigTxt.slice(0, 30));

      if (hasNonEmptySelection) {
        relatedStatus = "already_linked";
        trace.push("related=already_linked");
      } else if (!resolvedLongId && !resolvedLongTitle) {
        relatedError = "Could not identify parent Long video from Short description or channel Longs.";
        trace.push("related=no_parent_match");
      } else if (resolvedLongPrivacy && resolvedLongPrivacy !== "public") {
        relatedStatus = "wait_public_long";
        trace.push("related=wait_public_long");
      } else if (!trigger) {
        relatedError = "No Related video dropdown trigger found inside " + sectionContainer.tagName;
        trace.push("related=no_trigger");
      } else {
        trace.push("trigger=" + trigger.tagName + "#" + (trigger.id || ""));
        trigger.scrollIntoView({ behavior: "instant", block: "center" });
        await wait(250);
        trigger.click();
        await wait(450);

        function findOpenDialogs() {
          return findDeep(
            (el) =>
              isVisible(el) &&
              (el.tagName === "TP-YT-PAPER-DIALOG" ||
                el.tagName === "YTCP-DIALOG" ||
                el.tagName === "YTCP-VIDEO-PICKER-DIALOG" ||
                el.tagName === "YTCP-SHORTS-RELATED-VIDEO-PICKER-DIALOG" ||
                el.getAttribute("role") === "dialog")
          );
        }

        if (!findOpenDialogs().length && trigger.shadowRoot) {
          const innerTrig = trigger.shadowRoot.querySelector("#trigger, button, [role='button'], .dropdown-trigger, tp-yt-iron-icon");
          if (innerTrig) innerTrig.click();
        }

        let dialogEl = null;
        for (let i = 0; i < 16; i++) {
          await wait(500);
          const dialogs = findOpenDialogs();
          if (dialogs.length) {
            const scored = dialogs
              .map((d) => {
                const dw = walkDeep(d).filter(isVisible);
                const count = dw.filter(
                  (c) =>
                    c.tagName === "INPUT" ||
                    c.tagName === "YTCP-ENTITY-CARD" ||
                    c.tagName === "YTCP-VIDEO-PICKER-VIDEO-ROW" ||
                    c.tagName === "YTCP-VIDEO-LIST-CELL" ||
                    c.tagName === "IMG" ||
                    c.getAttribute("role") === "option"
                ).length;
                return { d, count };
              })
              .filter((x) => x.count > 0);
            if (scored.length) {
              scored.sort((a, b) => b.count - a.count);
              dialogEl = scored[0].d;
              break;
            }
          }
        }

        if (!dialogEl) {
          relatedError = "Related video dialog did not open. trace=" + trace.join(" | ");
          trace.push("related=no_dialog");
        } else {
          trace.push("dialog=" + dialogEl.tagName);

          const titlePrefix = (resolvedLongTitle || "").split("|")[0].split("—")[0].trim();
          const titleWords = titlePrefix.split(/\s+/).slice(0, 6).join(" ");
          const coreSearch = titlePrefix
            .replace(/^(best|top)\s+\d+\s+/i, "")
            .replace(/^(i|we)\s+tested\s+\d+\s+(popular\s+)?/i, "")
            .replace(/^don't\s+buy\s+/i, "")
            .replace(/\s+on\s+amazon.*$/i, "")
            .replace(/\s+before\s+watching.*$/i, "")
            .replace(/\s+for\s+backyard.*$/i, "")
            .replace(/\s*\(2026\).*$/i, "")
            .replace(/[—–|()[\]!?.,:'’"]+/g, " ")
            .replace(/\s+/g, " ")
            .trim()
            .split(/\s+/)
            .slice(0, 4)
            .join(" ")
            .trim();
          const shortQuery = coreSearch.split(/\s+/).slice(0, 2).join(" ").trim();

          function findMatchInDialog() {
            const allDialogEls = walkDeep(dialogEl);
            const taggedRows = allDialogEls.filter((el) => {
              if (!isVisible(el)) return false;
              const tag = el.tagName;
              const role = el.getAttribute("role");
              return (
                tag === "YTCP-VIDEO-PICKER-VIDEO-ROW" ||
                tag === "YTCP-ENTITY-CARD" ||
                tag === "YTCP-VIDEO-LIST-CELL" ||
                tag === "TR" ||
                role === "option" ||
                role === "listitem" ||
                (el.classList && (el.classList.contains("video-row") || el.classList.contains("card") || el.classList.contains("video-card")))
              );
            });
            const taggedSet = new Set(taggedRows);
            const fallbackRows = allDialogEls.filter((el) => {
              if (!isVisible(el) || taggedSet.has(el)) return false;
              const r = el.getBoundingClientRect();
              if (r.height < 44 || r.height > 240 || r.width < 180) return false;
              const hasImg = walkDeep(el).some((c) => c.tagName === "IMG" && isVisible(c));
              const txt = norm(getDeepText(el));
              return hasImg && txt.length >= 10 && !txt.includes("search your channel");
            });

            // Always prioritize tagged picker rows first, then fallback rows by height
            taggedRows.sort((a, b) => a.getBoundingClientRect().height - b.getBoundingClientRect().height);
            fallbackRows.sort((a, b) => a.getBoundingClientRect().height - b.getBoundingClientRect().height);
            const rowPool = [...taggedRows, ...fallbackRows];

            const targetNorm = norm(titlePrefix);
            const wordNeedle = norm(titleWords);
            const coreNeedle = norm(coreSearch);

            for (const row of rowPool) {
              const rTxt = norm(getDeepText(row));
              const rowDeep = walkDeep(row);
              const hasId =
                resolvedLongId &&
                ((row.getAttribute("video-id") || "") === resolvedLongId ||
                  rowDeep.some((c) => {
                    const src = c.getAttribute?.("src") || "";
                    const href = c.getAttribute?.("href") || "";
                    const vid = c.getAttribute?.("video-id") || c.getAttribute?.("data-video-id") || "";
                    return src.includes(resolvedLongId) || href.includes(resolvedLongId) || vid === resolvedLongId;
                  }));
              const isShortRow = rTxt.includes("#shorts");
              if (hasId) {
                return { row, text: getDeepText(row) || resolvedLongId };
              }
              if (
                !isShortRow &&
                ((targetNorm && rTxt.includes(targetNorm)) ||
                  (wordNeedle.length >= 12 && rTxt.includes(wordNeedle)) ||
                  (coreNeedle.length >= 6 && rTxt.includes(coreNeedle)))
              ) {
                return { row, text: getDeepText(row) || titlePrefix };
              }
            }
            return null;
          }

          await wait(700);
          let matched = findMatchInDialog();

          if (!matched) {
            const scrollables = walkDeep(dialogEl)
              .filter((el) => isVisible(el) && el.clientHeight >= 120 && el.scrollHeight > el.clientHeight + 25)
              .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight));

            for (const scroller of scrollables.slice(0, 4)) {
              const before = scroller.scrollTop;
              scroller.scrollTop = before + 50;
              if (scroller.scrollTop === before && before + 50 < scroller.scrollHeight) continue;
              scroller.scrollTop = before;
              trace.push("scroll=" + scroller.tagName + "#" + (scroller.id || ""));
              for (let step = 0; step < 20; step++) {
                const prev = scroller.scrollTop;
                scroller.scrollTop += Math.max(360, Math.floor(scroller.clientHeight * 0.85));
                await wait(850);
                matched = findMatchInDialog();
                if (matched) break;
                if (scroller.scrollTop === prev || scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 10) break;
              }
              if (matched) break;
            }
          }

          if (!matched && (coreSearch || titlePrefix || shortQuery)) {
            const getInput = () =>
              walkDeep(dialogEl).find(
                (el) =>
                  isVisible(el) &&
                  ((el.tagName === "INPUT" && (el.type === "text" || el.type === "search" || !el.type)) ||
                    el.getAttribute("role") === "searchbox")
              );
            let searchInput = getInput();
            if (!searchInput) {
              const searchToggle = walkDeep(dialogEl).find(
                (el) => isVisible(el) && norm(el.getAttribute("aria-label")).includes("search") && el.tagName !== "INPUT"
              );
              if (searchToggle) {
                clickDeepTarget(searchToggle);
                await wait(700);
                searchInput = getInput();
              }
            }
            if (searchInput) {
              trace.push("search=" + (searchInput.id || searchInput.tagName));
              const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
              async function typeSearch(query) {
                searchInput.focus();
                searchInput.select?.();
                try {
                  document.execCommand("selectAll", false, null);
                  document.execCommand("insertText", false, query);
                } catch (_) {}
                if (searchInput.value !== query) {
                  if (nativeSetter) nativeSetter.call(searchInput, query);
                  else searchInput.value = query;
                }
                const host = getParentHost(searchInput);
                if (host && "bindValue" in host) host.bindValue = query;
                const host2 = getParentHost(host);
                if (host2 && "value" in host2) host2.value = query;
                searchInput.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: query, inputType: "insertText" }));
                searchInput.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
                searchInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true, composed: true }));
                searchInput.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", bubbles: true, composed: true }));
                await wait(2200);
              }
              for (const q of [coreSearch, shortQuery, titlePrefix].filter((q, idx, arr) => q && q.length >= 4 && arr.indexOf(q) === idx)) {
                await typeSearch(q);
                matched = findMatchInDialog();
                if (matched) break;
              }
            }
          }

          matchedRow = matched?.row || null;
          matchedText = matched?.text || "";

          if (!matchedRow) {
            seenInputs = walkDeep(dialogEl).filter((x) => isVisible(x) && x.tagName === "INPUT").map((x) => `${x.id}[ph=${x.placeholder}]`);
            seenSample = walkDeep(dialogEl)
              .filter((x) => isVisible(x) && x.getBoundingClientRect().height >= 34 && x.getBoundingClientRect().width >= 150 && walkDeep(x).some((c) => c.tagName === "IMG"))
              .slice(0, 4)
              .map((x) => `${x.tagName.toLowerCase()}("${norm(getDeepText(x)).slice(0, 40)}")`);
            await closePickerDialog(dialogEl);
            relatedError = `Parent video not found in Studio picker (${coreSearch || resolvedLongId}). Is parent Long Public yet?`;
            trace.push("related=not_found");
          } else {
            trace.push("row=" + matchedRow.tagName);
            if (dryRun) {
              await closePickerDialog(dialogEl);
              relatedStatus = "matched_dry";
            } else {
              const pickerScopes = [];
              const pushScope = (el) => {
                if (el && !pickerScopes.includes(el)) pickerScopes.push(el);
              };
              let pickerRoot = dialogEl;
              let curHost = dialogEl;
              for (let d = 0; d < 12 && curHost; d++) {
                const nxt = getParentHost(curHost);
                if (!nxt || nxt === curHost || nxt.tagName === "BODY" || nxt.tagName === "HTML") break;
                const tag = nxt.tagName || "";
                const role = (nxt.getAttribute?.("role") || "").toLowerCase();
                if (
                  tag === "YTCP-VIDEO-PICKER-DIALOG" ||
                  tag === "YTCP-SHORTS-RELATED-VIDEO-PICKER-DIALOG" ||
                  tag === "TP-YT-PAPER-DIALOG" ||
                  tag === "YTCP-DIALOG" ||
                  role === "dialog" ||
                  role === "alertdialog"
                ) {
                  pickerRoot = nxt;
                }
                curHost = nxt;
              }
              pushScope(pickerRoot);
              pushScope(dialogEl);

              const pickerStillOpen = () => {
                if (!isShownDeep(dialogEl)) return false;
                const dr = dialogEl.getBoundingClientRect();
                if (dr.bottom <= 0 || dr.right <= 0 || dr.top >= window.innerHeight || dr.left >= window.innerWidth) {
                  return false;
                }
                return true;
              };

              const deepElementAtPoint = (x, y) => {
                let root = document;
                let el = null;
                for (let i = 0; i < 12; i++) {
                  let found = null;
                  try {
                    found = root.elementFromPoint ? root.elementFromPoint(x, y) : null;
                  } catch (_) {
                    found = null;
                  }
                  if (!found) break;
                  el = found;
                  const sr = found.shadowRoot;
                  if (sr && sr.elementFromPoint) {
                    let inner = null;
                    try {
                      inner = sr.elementFromPoint(x, y);
                    } catch (_) {
                      inner = null;
                    }
                    if (inner && inner !== found) {
                      root = sr;
                      continue;
                    }
                  }
                  break;
                }
                return el;
              };

              const isUnder = (el, ancestor) => {
                let cur = el;
                for (let d = 0; d < 40 && cur; d++) {
                  if (cur === ancestor) return true;
                  if (cur.parentElement) cur = cur.parentElement;
                  else {
                    const rn = cur.getRootNode && cur.getRootNode();
                    cur = rn && rn.host ? rn.host : null;
                  }
                }
                return false;
              };

              const clickReal = (el) => {
                if (!el) return;
                try {
                  el.scrollIntoView({ behavior: "instant", block: "center" });
                } catch (_) {}
                const r = el.getBoundingClientRect();
                const x = r.left + Math.max(1, r.width / 2);
                const y = r.top + Math.max(1, r.height / 2);
                const fire = (type, buttons) => {
                  try {
                    const init = {
                      bubbles: true,
                      cancelable: true,
                      composed: true,
                      view: window,
                      clientX: x,
                      clientY: y,
                      button: 0,
                      buttons,
                    };
                    if (type.startsWith("pointer") && typeof PointerEvent !== "undefined") {
                      el.dispatchEvent(
                        new PointerEvent(type, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true }),
                      );
                    } else {
                      el.dispatchEvent(new MouseEvent(type, init));
                    }
                  } catch (_) {}
                };
                fire("pointerdown", 1);
                fire("mousedown", 1);
                fire("pointerup", 0);
                fire("mouseup", 0);
                try {
                  if (typeof el.click === "function") el.click();
                  else fire("click", 0);
                } catch (_) {}
              };

              const isDisabledControl = (b) => {
                if (!b) return true;
                if (b.disabled) return true;
                if (b.hasAttribute?.("disabled")) return true;
                if (b.getAttribute?.("aria-disabled") === "true") return true;
                if (/(^|\s)disabled(\s|$)/i.test(b.getAttribute?.("class") || "")) return true;
                return false;
              };

              const isEnabledControl = (el) => {
                if (!el || !isShownDeep(el)) return false;
                if (isDisabledControl(el)) return false;
                const innerBtns = walkDeep(el).filter(
                  (c) =>
                    c === el
                      ? false
                      : c.tagName === "BUTTON" ||
                        c.tagName === "TP-YT-PAPER-BUTTON" ||
                        c.getAttribute("role") === "button",
                );
                for (const b of innerBtns) {
                  if (isDisabledControl(b)) return false;
                }
                return true;
              };

              const isInsideVisibleDialog = (el) => {
                let p = el;
                for (let d = 0; d < 20 && p; d++) {
                  const tag = p.tagName || "";
                  const role = (p.getAttribute?.("role") || "").toLowerCase();
                  if (
                    tag === "YTCP-VIDEO-PICKER-DIALOG" ||
                    tag === "YTCP-SHORTS-RELATED-VIDEO-PICKER-DIALOG" ||
                    tag === "TP-YT-PAPER-DIALOG" ||
                    tag === "YTCP-DIALOG" ||
                    role === "dialog" ||
                    role === "alertdialog"
                  ) {
                    return isShownDeep(p);
                  }
                  p = getParentHost(p);
                }
                return false;
              };

              const isConfirmLabel = (raw) => {
                const t = norm(raw || "");
                if (!t || t.length > 48) return false;
                if (/\b(cancel|close|back|search|clear|upload|create|delete|remove|edit|more)\b/.test(t)) return false;
                return /^(select|choose|pick|link|attach|add|use|done|confirm|apply|save|ok|okay|continue|next|insert|update|finish)(\b|\s)/.test(
                  t,
                );
              };

              const isConfirmId = (el) => {
                const id = (el.id || "").toLowerCase();
                const al = norm(el.getAttribute("aria-label") || "");
                if (/\b(cancel|close|search|clear)\b/.test(id) || /\b(cancel|close)\b/.test(al)) return false;
                if (isConfirmLabel(al)) return true;
                return /(^|[-_])(select|done|confirm|apply|link|save|ok|submit|choose|use|add|finish)([-_]|$)/.test(id);
              };

              const isButtonLike = (el) => {
                const tag = el.tagName;
                const role = (el.getAttribute("role") || "").toLowerCase();
                return (
                  tag === "BUTTON" ||
                  tag === "YTCP-BUTTON" ||
                  tag === "TP-YT-PAPER-BUTTON" ||
                  tag === "PAPER-BUTTON" ||
                  tag === "YT-BUTTON-SHAPE" ||
                  role === "button"
                );
              };

              const collectConfirmCandidates = () => {
                const found = [];
                const seen = new Set();
                const checkScope = (sc) => {
                  if (!sc) return;
                  for (const el of walkDeep(sc)) {
                    if (seen.has(el) || !isShownDeep(el) || !isButtonLike(el)) continue;
                    const lbl = norm(getDeepText(el) || el.textContent || "");
                    const al = norm(el.getAttribute("aria-label") || "");
                    if (!isConfirmLabel(lbl) && !isConfirmLabel(al) && !isConfirmId(el)) continue;
                    seen.add(el);
                    found.push(el);
                  }
                };
                for (const sc of pickerScopes) checkScope(sc);
                if (!found.length) {
                  for (const el of walkDeep(document)) {
                    if (seen.has(el) || !isShownDeep(el) || !isButtonLike(el)) continue;
                    if (!isInsideVisibleDialog(el)) continue;
                    const lbl = norm(getDeepText(el) || el.textContent || "");
                    const al = norm(el.getAttribute("aria-label") || "");
                    if (!isConfirmLabel(lbl) && !isConfirmLabel(al) && !isConfirmId(el)) continue;
                    seen.add(el);
                    found.push(el);
                  }
                }
                const rank = (e) =>
                  e.tagName === "BUTTON" ? 0 : e.tagName === "TP-YT-PAPER-BUTTON" ? 1 : e.tagName === "YTCP-BUTTON" ? 2 : 3;
                found.sort((a, b) => rank(a) - rank(b) || a.getBoundingClientRect().height - b.getBoundingClientRect().height);
                return found;
              };

              const rowLooksSelected = (row) => {
                if (!row || !row.isConnected) return false;
                const looksOn = (el) => {
                  if (!el || el.nodeType !== 1) return false;
                  if (el.getAttribute?.("aria-selected") === "true") return true;
                  if (el.getAttribute?.("aria-checked") === "true") return true;
                  if (el.getAttribute?.("aria-checked") === "checked") return true;
                  if (el.hasAttribute?.("selected")) return true;
                  if (el.hasAttribute?.("checked")) return true;
                  if (el.checked === true) return true;
                  if (/(^|\s)(selected|checked|is-selected|is-checked|selected-card|card-selected|selected-item)(\s|$)/i.test(el.getAttribute?.("class") || "")) {
                    return true;
                  }
                  return false;
                };
                if (looksOn(row)) return true;
                for (const el of walkDeep(row)) {
                  if (!isShownDeep(el)) continue;
                  if (looksOn(el)) return true;
                }
                return false;
              };

              const relatedSectionShowsSelection = () => {
                if (!sectionContainer || !isShownDeep(sectionContainer)) return false;
                const txt = norm(getDeepText(sectionContainer));
                if (cleanTitleNeedle && cleanTitleNeedle.length >= 8 && txt.includes(cleanTitleNeedle)) return true;
                if (
                  resolvedLongId &&
                  walkDeep(sectionContainer).some((c) => {
                    const src = c.getAttribute?.("src") || "";
                    const href = c.getAttribute?.("href") || "";
                    const vid = c.getAttribute?.("video-id") || c.getAttribute?.("data-video-id") || "";
                    return src.includes(resolvedLongId) || href.includes(resolvedLongId) || vid === resolvedLongId;
                  })
                ) {
                  return true;
                }
                return walkDeep(sectionContainer).some(
                  (c) =>
                    isShownDeep(c) &&
                    (norm(c.getAttribute("aria-label")).includes("remove") ||
                      norm(c.getAttribute("aria-label")).includes("clear")),
                );
              };

              try {
                matchedRow.scrollIntoView({ behavior: "instant", block: "center" });
              } catch (_) {}
              await wait(300);

              const rowTargets = [];
              const seenTargets = new Set();
              const addRowTarget = (el, label) => {
                if (!el || seenTargets.has(el) || !isShownDeep(el)) return;
                seenTargets.add(el);
                rowTargets.push({ el, label: label || el.tagName.toLowerCase() });
              };

              const rowRect = matchedRow.getBoundingClientRect();
              const centerX = Math.min(window.innerWidth - 2, Math.max(1, rowRect.left + rowRect.width * 0.45));
              const centerY = Math.min(window.innerHeight - 2, Math.max(1, rowRect.top + rowRect.height / 2));
              const centerEl = deepElementAtPoint(centerX, centerY);
              if (centerEl && isUnder(centerEl, matchedRow)) {
                addRowTarget(centerEl, "center:" + centerEl.tagName.toLowerCase());
              }

              const rowDeep = walkDeep(matchedRow);
              for (const el of rowDeep) {
                const tag = el.tagName;
                const role = (el.getAttribute("role") || "").toLowerCase();
                if (
                  tag === "TP-YT-PAPER-RADIO-BUTTON" ||
                  tag === "TP-YT-PAPER-CHECKBOX" ||
                  (tag === "INPUT" && (el.type === "radio" || el.type === "checkbox")) ||
                  role === "radio" ||
                  role === "checkbox"
                ) {
                  addRowTarget(el, "check:" + tag.toLowerCase());
                }
              }
              for (const el of rowDeep) {
                if (isButtonLike(el)) {
                  const lbl = norm(getDeepText(el) || el.getAttribute("aria-label") || "");
                  if (!lbl.includes("more") && !lbl.includes("option") && !lbl.includes("menu")) {
                    addRowTarget(el, "btn:" + lbl.slice(0, 16));
                  }
                }
              }
              for (const el of rowDeep) {
                const id = (el.id || "").toLowerCase();
                if (["content", "card", "container", "title", "video-title", "thumbnail"].includes(id)) {
                  addRowTarget(el, "id:" + id);
                }
                if (el.tagName === "IMG") addRowTarget(el, "img");
              }
              addRowTarget(matchedRow, "row");
              const targetsToTry = rowTargets.slice(0, 8);
              trace.push("targets=" + targetsToTry.map((t) => t.label.slice(0, 22)).join(","));

              let activated = rowLooksSelected(matchedRow);
              if (activated) trace.push("row_preselected=1");

              for (const t of targetsToTry) {
                if (!pickerStillOpen()) break;
                if (activated) break;
                trace.push("click=" + t.label.slice(0, 26));
                clickReal(t.el);
                for (let i = 0; i < 9; i++) {
                  await wait(220);
                  if (!pickerStillOpen()) break;
                  if (rowLooksSelected(matchedRow)) {
                    activated = true;
                    trace.push("row_selected=1");
                    break;
                  }
                  if (relatedSectionShowsSelection()) {
                    activated = true;
                    trace.push("section_selected=1");
                    break;
                  }
                  if (collectConfirmCandidates().some((b) => isEnabledControl(b))) {
                    activated = true;
                    trace.push("confirm_enabled=1");
                    break;
                  }
                }
                if (!pickerStillOpen()) break;
                if (activated) break;
              }

              if (pickerStillOpen()) {
                let lastSig = "";
                let clickedConfirm = false;
                for (let attempt = 0; attempt < 25 && pickerStillOpen(); attempt++) {
                  const candidates = collectConfirmCandidates();
                  const enabledBtn = candidates.find((b) => isEnabledControl(b)) || null;
                  const sig =
                    candidates
                      .map(
                        (c) =>
                          `${norm(getDeepText(c) || c.getAttribute("aria-label") || c.id).slice(0, 20)}::${
                            isEnabledControl(c) ? "on" : "off"
                          }`,
                      )
                      .slice(0, 6)
                      .join(",") + (enabledBtn ? " ->click" : "");
                  if (sig !== lastSig) {
                    trace.push("confirm_btns=" + (sig || "none"));
                    lastSig = sig;
                  }
                  if (enabledBtn) {
                    clickedConfirm = true;
                    const labelNow = norm(
                      getDeepText(enabledBtn) || enabledBtn.getAttribute("aria-label") || enabledBtn.id,
                    ).slice(0, 30);
                    trace.push("confirm_click=" + labelNow);
                    clickReal(enabledBtn);
                    let closed = false;
                    for (let i = 0; i < 15; i++) {
                      await wait(200);
                      if (!pickerStillOpen()) {
                        closed = true;
                        break;
                      }
                    }
                    if (!closed) {
                      trace.push("confirm_retry=1");
                      const innerBtn = walkDeep(enabledBtn).find(
                        (c) =>
                          c !== enabledBtn &&
                          isShownDeep(c) &&
                          (c.tagName === "BUTTON" ||
                            c.tagName === "TP-YT-PAPER-BUTTON" ||
                            c.getAttribute("role") === "button"),
                      );
                      if (innerBtn) clickReal(innerBtn);
                      else {
                        try {
                          enabledBtn.focus?.();
                          enabledBtn.dispatchEvent(
                            new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, bubbles: true, composed: true }),
                          );
                          enabledBtn.dispatchEvent(
                            new KeyboardEvent("keyup", { key: "Enter", code: "Enter", keyCode: 13, bubbles: true, composed: true }),
                          );
                        } catch (_) {}
                      }
                      for (let i = 0; i < 15; i++) {
                        await wait(200);
                        if (!pickerStillOpen()) {
                          closed = true;
                          break;
                        }
                      }
                    }
                    if (closed) break;
                    trace.push("confirm_no_close=1");
                    break;
                  }
                  await wait(240);
                }
                if (pickerStillOpen() && !activated && !clickedConfirm) {
                  trace.push("confirm_none=" + (lastSig || "none"));
                }
                if (pickerStillOpen() && clickedConfirm) {
                  await closePickerDialog(dialogEl);
                }
              }

              if (!pickerStillOpen() || relatedSectionShowsSelection()) {
                relatedStatus = "linked";
                trace.push("related=linked");
              } else {
                const sample = walkDeep(pickerRoot)
                  .filter((el) => isShownDeep(el) && isButtonLike(el))
                  .map(
                    (el) =>
                      `${el.tagName.toLowerCase()}("${norm(getDeepText(el) || el.getAttribute("aria-label") || "").slice(0, 28)}")`,
                  )
                  .slice(0, 10);
                trace.push("picker_btns=" + sample.join("; "));
                trace.push("row_selected=" + (rowLooksSelected(matchedRow) ? "1" : "0"));
                trace.push("activated=" + (activated ? "1" : "0"));
                await closePickerDialog(dialogEl);
                relatedError = `Clicked row (${matchedRow.tagName}), but picker dialog did not close. buttons=[${sample.join("; ").slice(0, 160)}]`;
                trace.push("related=click_not_accepted");
              }
            }
          }
        }
      }
    }
  }

  // Step B: Ensure Video location is set to "United States" (works identically on Longs and Shorts)
  async function ensureVideoLocationUS() {
    const TARGET = "United States";
    const TARGET_NORM = "united states";

    function findLocationElements() {
      const nodes = walkDeep();
      const inputs = nodes.filter(
        (el) =>
          isVisible(el) &&
          (el.tagName === "INPUT" || el.getAttribute("role") === "textbox" || el.getAttribute("role") === "combobox") &&
          norm(el.getAttribute("aria-label")).includes("video location")
      );
      const wrappers = nodes.filter(
        (el) =>
          isVisible(el) &&
          (el.tagName === "BUTTON" ||
            el.getAttribute("role") === "button" ||
            el.tagName === "YTCP-FORM-AUTOCOMPLETE" ||
            el.tagName === "YTCP-DROPDOWN-TRIGGER") &&
          norm(el.getAttribute("aria-label")).startsWith("video location")
      );
      let input = inputs[0] || null;
      const wrapper = wrappers[0] || null;
      if (!input && wrapper) {
        input = walkDeep(wrapper).find((c) => isVisible(c) && c.tagName === "INPUT") || null;
      }
      return { input, wrapper };
    }

    function isExactlyUS(input, wrapper) {
      const val = norm(input?.value || "");
      if (val) return val === TARGET_NORM;
      const lbl = norm(wrapper?.getAttribute?.("aria-label") || "");
      if (lbl.startsWith("video location ")) {
        return norm(lbl.slice("video location ".length)) === TARGET_NORM;
      }
      if (wrapper) {
        const chipHit = walkDeep(wrapper).some(
          (c) => isVisible(c) && c.childElementCount === 0 && norm(c.textContent) === TARGET_NORM
        );
        if (chipHit) return true;
      }
      return false;
    }

    let loc = findLocationElements();
    if (!loc.input && !loc.wrapper) {
      const toggleBtn = findDeep((el) => {
        if (!isVisible(el)) return false;
        const tag = el.tagName;
        if (tag !== "YTCP-BUTTON" && tag !== "BUTTON" && el.getAttribute("role") !== "button") return false;
        const dt = norm(getDeepText(el));
        const al = norm(el.getAttribute("aria-label"));
        return dt === "show more" || al === "show more" || al.includes("show advanced settings");
      })[0];

      if (toggleBtn) {
        trace.push("expand=show_more");
        clickDeepTarget(toggleBtn);
        for (let i = 0; i < 12; i++) {
          await wait(450);
          loc = findLocationElements();
          if (loc.input || loc.wrapper) break;
        }
      }
    }

    if (!loc.input && !loc.wrapper) {
      trace.push("loc=not_found");
      return { status: "failed", error: "Could not find 'Video location' field after expanding Show more." };
    }

    if (isExactlyUS(loc.input, loc.wrapper)) {
      trace.push("loc=already_us");
      return { status: "already_us" };
    }

    if (dryRun) {
      const cur = loc.input?.value || loc.wrapper?.getAttribute?.("aria-label") || "";
      trace.push("loc=would_set_us");
      return { status: "would_set_us", current: cur };
    }

    const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;

    function setLocInputValue(inp, text) {
      inp.focus();
      inp.select?.();
      try {
        document.execCommand("selectAll", false, null);
        document.execCommand("insertText", false, text);
      } catch (_) {}
      if (inp.value !== text) {
        if (nativeSetter) nativeSetter.call(inp, text);
        else inp.value = text;
      }
      const host = getParentHost(inp);
      if (host && "bindValue" in host) host.bindValue = text;
      const host2 = getParentHost(host);
      if (host2 && "value" in host2) host2.value = text;
      inp.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, data: text, inputType: "insertText" }));
      inp.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
      inp.dispatchEvent(new KeyboardEvent("keyup", { key: "s", bubbles: true, composed: true }));
    }

    function findUSOption(inputEl, wrapperEl) {
      const excluded = ["minor", "virgin", "outlying", "samoa", "kingdom", "arab emirates"];
      const allNow = walkDeep();
      const optionPool = allNow.filter((el) => {
        if (!isVisible(el) || el === inputEl || el === wrapperEl) return false;
        const r = el.getBoundingClientRect();
        if (r.height < 20 || r.height > 90 || r.width < 80) return false;
        const tag = el.tagName;
        const role = el.getAttribute("role");
        const inMenu =
          tag === "TP-YT-PAPER-ITEM" ||
          tag === "YTCP-MENU-ITEM" ||
          tag === "LI" ||
          role === "option" ||
          role === "menuitem" ||
          role === "listitem";
        if (inMenu) return true;
        let p = getParentHost(el);
        for (let d = 0; d < 4 && p; d++) {
          if (
            p.tagName === "TP-YT-PAPER-LISTBOX" ||
            p.tagName === "TP-YT-IRON-DROPDOWN" ||
            p.tagName === "YTCP-TEXT-MENU" ||
            p.getAttribute?.("role") === "listbox"
          ) {
            return el.childElementCount <= 4;
          }
          p = getParentHost(p);
        }
        return false;
      });

      const exact = [];
      const primary = [];
      for (const el of optionPool) {
        const txt = norm(getDeepText(el));
        if (!txt || !txt.includes(TARGET_NORM)) continue;
        if (excluded.some((bad) => txt.includes(bad))) continue;
        const nonEmptyLines = (el.innerText || el.textContent || "").split("\n").map(norm).filter(Boolean);
        const firstLine = nonEmptyLines[0] || "";
        if (txt === TARGET_NORM) exact.push(el);
        else if (firstLine === TARGET_NORM && txt.length <= 45) primary.push(el);
      }
      const picked = exact.length ? exact : primary;
      if (!picked.length) return { option: null, sample: optionPool.slice(0, 5).map((e) => norm(getDeepText(e)).slice(0, 40)) };
      picked.sort((a, b) => {
        const aScore = a.tagName === "TP-YT-PAPER-ITEM" || a.getAttribute("role") === "option" ? 0 : 1;
        const bScore = b.tagName === "TP-YT-PAPER-ITEM" || b.getAttribute("role") === "option" ? 0 : 1;
        if (aScore !== bScore) return aScore - bScore;
        return a.getBoundingClientRect().height - b.getBoundingClientRect().height;
      });
      return { option: picked[0], sample: [] };
    }

    let lastSeenSample = [];
    for (let attempt = 1; attempt <= 2; attempt++) {
      loc = findLocationElements();
      const targetContainer = loc.wrapper || loc.input;
      if (!targetContainer) break;
      targetContainer.scrollIntoView({ behavior: "instant", block: "center" });
      await wait(250);
      if (loc.wrapper) {
        loc.wrapper.click();
        await wait(250);
      }
      loc = findLocationElements();
      if (!loc.input) {
        trace.push("loc=no_input_a" + attempt);
        continue;
      }

      setLocInputValue(loc.input, TARGET);
      let optFound = null;
      for (let i = 0; i < 14; i++) {
        await wait(350);
        const searchRes = findUSOption(loc.input, loc.wrapper);
        if (searchRes.option) {
          optFound = searchRes.option;
          break;
        }
        if (searchRes.sample.length) lastSeenSample = searchRes.sample;
      }

      if (optFound) {
        clickDeepTarget(optFound);
        await wait(600);
        loc = findLocationElements();
        if (!isExactlyUS(loc.input, loc.wrapper)) {
          optFound.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, composed: true }));
          optFound.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, composed: true }));
          optFound.click();
          await wait(600);
          loc = findLocationElements();
        }
        if (isExactlyUS(loc.input, loc.wrapper)) {
          trace.push("loc=set_us");
          return { status: "set_us" };
        }
      }

      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      await wait(400);
    }

    loc = findLocationElements();
    trace.push("loc=failed");
    return {
      status: "failed",
      error: `Could not select 'United States' in Video location dropdown (val='${loc.input?.value || ""}', sample=[${lastSeenSample.join("; ")}])`,
    };
  }

  let locRes = { status: "skipped" };
  if (wantLocation) {
    locRes = await ensureVideoLocationUS();
  }

  const hasUnsavedChange = relatedStatus === "linked" || locRes.status === "set_us";
  const relFailure = wantRelated && relatedStatus === "failed";
  const locFailure = wantLocation && locRes.status === "failed";

  if (dryRun) {
    return {
      ok: !relFailure && !locFailure,
      dryRun: true,
      long_id: resolvedLongId,
      relatedStatus,
      alreadyLinked: relatedStatus === "already_linked",
      matchedTitle: matchedText.replace(/\s+/g, " ").trim().slice(0, 90),
      locationStatus: locRes.status,
      locationCurrent: locRes.current || "",
      error: relatedError || locRes.error || "",
      trace,
    };
  }

  if (!hasUnsavedChange) {
    if (relFailure || locFailure) {
      return {
        ok: false,
        saved: false,
        long_id: resolvedLongId,
        relatedStatus,
        locationStatus: locRes.status,
        error: [relatedError, locRes.error].filter(Boolean).join(" | "),
        seenInputs,
        seenSample,
        trace,
      };
    }
    return {
      ok: true,
      alreadySet: true,
      long_id: resolvedLongId,
      relatedStatus,
      locationStatus: locRes.status,
      note: "Already configured — skipped Save.",
      trace,
    };
  }

  // Wait up to 3s for Save button to enable
  let saveBtn = null;
  let saveEnabled = false;
  for (let i = 0; i < 7; i++) {
    saveBtn =
      findDeep(
        (el) =>
          isVisible(el) &&
          (el.id === "save" || norm(el.getAttribute("aria-label")) === "save") &&
          (el.tagName === "YTCP-BUTTON" || el.tagName === "BUTTON")
      )[0] ||
      findDeep(
        (el) => isVisible(el) && (el.tagName === "YTCP-BUTTON" || el.tagName === "BUTTON") && norm(getDeepText(el)) === "save"
      )[0];

    if (saveBtn) {
      const innerBtn = saveBtn.shadowRoot?.querySelector("button");
      const disabled =
        saveBtn.hasAttribute("disabled") ||
        saveBtn.getAttribute("disabled") !== null ||
        saveBtn.getAttribute("aria-disabled") === "true" ||
        innerBtn?.hasAttribute("disabled") ||
        innerBtn?.getAttribute("aria-disabled") === "true";
      if (!disabled) {
        saveEnabled = true;
        break;
      }
    }
    await wait(450);
  }

  if (!saveBtn) {
    return {
      ok: false,
      long_id: resolvedLongId,
      relatedStatus,
      locationStatus: locRes.status,
      error: "Applied changes, but Save button not found.",
      trace,
    };
  }

  if (saveEnabled) {
    clickDeepTarget(saveBtn);
    for (let i = 0; i < 22; i++) {
      await wait(500);
      const bodyNow = norm(getDeepText(document.body));
      const innerBtnNow = saveBtn.shadowRoot?.querySelector("button");
      const stillEnabled =
        saveBtn.getAttribute("aria-disabled") !== "true" &&
        !saveBtn.hasAttribute("disabled") &&
        innerBtnNow?.getAttribute("aria-disabled") !== "true" &&
        !innerBtnNow?.hasAttribute("disabled");
      if (bodyNow.includes("changes saved") || !stillEnabled) {
        return {
          ok: !relFailure && !locFailure,
          saved: true,
          long_id: resolvedLongId,
          relatedStatus,
          alreadyLinked: relatedStatus === "already_linked",
          matchedTitle: matchedText.replace(/\s+/g, " ").trim().slice(0, 90),
          locationStatus: locRes.status,
          error: [relatedError, locRes.error].filter(Boolean).join(" | "),
          seenInputs,
          seenSample,
          trace,
        };
      }
    }
    return {
      ok: false,
      long_id: resolvedLongId,
      relatedStatus,
      locationStatus: locRes.status,
      error: "Clicked Save, but confirmation timed out.",
      trace,
    };
  }

  return {
    ok: !relFailure && !locFailure,
    saved: false,
    long_id: resolvedLongId,
    relatedStatus,
    locationStatus: locRes.status,
    error: [relatedError, locRes.error].filter(Boolean).join(" | ") || "Save remained disabled.",
    trace,
  };
}

async function runBatch(opts) {
  if (activeOperation) {
    const err = `Already running (${activeOperation}). Wait or Pause first.`;
    await updateRunnerState({ lastMessage: err });
    return { ok: false, error: err };
  }
  activeOperation = "batch";
  startKeepAlive();
  try {
    return await runBatchInner(opts);
  } finally {
    stopRequested = false;
    stopKeepAlive();
    try {
      const st = await getStorage([STORAGE_KEYS.runner]);
      if (st[STORAGE_KEYS.runner]?.running) {
        await updateRunnerState({ running: false, lastMessage: "Run ended." });
      }
    } catch (_) {}
    activeOperation = "";
  }
}

async function runBatchInner(opts) {
  const {
    channel = "wisebuyer",
    actionMode = "smart",
    fromDate = "",
    toDate = "",
    includeLongs = true,
    includeShorts = true,
    onlyPublicLongs = true,
    dryRun = false,
    limit = 0,
    delayMs = 2500,
  } = opts || {};

  stopRequested = false;
  const state = await loadStateData();
  const { items, doneLocation, doneRelated, failed, longsByChannel } = state;

  const pending = [];
  for (const it of items) {
    if (!matchesScope(it, { channel, fromDate, toDate, includeLongs, includeShorts })) continue;
    const fl = getItemFlags(it, { actionMode, onlyPublicLongs }, doneLocation, doneRelated);
    if (fl.inScope && !fl.done) {
      pending.push({ item: it, flags: fl });
    }
  }

  if (!pending.length) {
    await updateRunnerState({
      running: false,
      channel,
      currentShortId: "",
      doneInBatch: 0,
      totalInBatch: 0,
      lastMessage: "No pending videos matching current filters.",
    });
    return;
  }

  let targetTab = await getOrOpenStudioTab(true);
  if (!targetTab) {
    await updateRunnerState({
      running: false,
      lastMessage: "Could not open a YouTube Studio tab. Open studio.youtube.com first.",
    });
    return;
  }
  const batchEntries = dryRun ? pending.slice(0, 1) : limit > 0 ? pending.slice(0, limit) : pending;

  await updateRunnerState({
    running: true,
    channel,
    currentShortId: batchEntries[0].item.video_id,
    doneInBatch: 0,
    totalInBatch: batchEntries.length,
    lastMessage: (dryRun ? "[Dry Run] " : "") + `Starting ${batchEntries.length} video(s)...`,
  });

  let doneCount = 0;

  for (let idx = 0; idx < batchEntries.length; idx++) {
    const { item, flags } = batchEntries[idx];
    if (stopRequested) {
      await updateRunnerState({ running: false, lastMessage: "Paused by user." });
      return;
    }

    await updateRunnerState({
      running: true,
      currentShortId: item.video_id,
      doneInBatch: doneCount,
      totalInBatch: batchEntries.length,
      lastMessage: `Opening [${item.kind.toUpperCase()}] ${item.video_id}...`,
    });

    const editUrl = `https://studio.youtube.com/video/${item.video_id}/edit`;
    try {
      let curTab = null;
      try {
        curTab = await chrome.tabs.get(targetTab.id);
      } catch (_) {
        curTab = null;
      }
      if (!curTab) {
        let created = null;
        try {
          created = await chrome.tabs.create({ windowId: targetTab.windowId, active: false });
        } catch (_) {
          created = await chrome.tabs.create({ active: false });
        }
        targetTab = created;
        curTab = created;
      }
      await activateTabInItsWindow(targetTab.id);
      if (!curTab?.url?.includes(`/video/${item.video_id}/edit`)) {
        const waitLoad = waitForTabComplete(targetTab.id);
        await chrome.tabs.update(targetTab.id, { url: editUrl });
        await waitLoad;
        await sleep(1600);
      } else {
        await sleep(600);
      }
      await activateTabInItsWindow(targetTab.id);

      const results = await chrome.scripting.executeScript({
        target: { tabId: targetTab.id },
        func: pageProcessStudioVideo,
        args: [
          item,
          {
            dryRun,
            inspectOnly: false,
            wantRelated: flags.needsRel,
            wantLocation: flags.needsLoc,
            channelLongs: longsByChannel[item.channel] || {},
          },
        ],
      });

      const res = results?.[0]?.result || { ok: false, error: "Empty script result." };

      // Persist whichever step succeeded even if the other step failed
      if (!dryRun) {
        if (res.locationStatus === "set_us" || res.locationStatus === "already_us") {
          doneLocation[item.video_id] = { ts: new Date().toISOString(), status: res.locationStatus };
        }
        if (res.relatedStatus === "linked" || res.relatedStatus === "already_linked") {
          doneRelated[item.video_id] = {
            ts: new Date().toISOString(),
            long_id: res.long_id || item.long_id || "",
            status: res.relatedStatus,
          };
        }
        if (res.ok) {
          delete failed[item.video_id];
        } else {
          failed[item.video_id] = res.error || "Unknown error";
        }
        await setStorage({
          [STORAGE_KEYS.doneLocation]: doneLocation,
          [STORAGE_KEYS.doneRelated]: doneRelated,
          [STORAGE_KEYS.failed]: failed,
        });
      }

      const locTag =
        res.locationStatus === "set_us"
          ? "Loc:US"
          : res.locationStatus === "already_us"
          ? "Loc:alreadyUS"
          : res.locationStatus === "would_set_us"
          ? "Loc:wouldUS"
          : res.locationStatus === "failed"
          ? "Loc:FAIL"
          : "";
      const relTag =
        res.relatedStatus === "linked"
          ? `Rel:${res.long_id || "OK"}`
          : res.relatedStatus === "already_linked"
          ? "Rel:already"
          : res.relatedStatus === "wait_public_long"
          ? "Rel:waitPub"
          : res.relatedStatus === "matched_dry"
          ? `Rel:match(${res.matchedTitle?.slice(0, 28) || res.long_id})`
          : res.relatedStatus === "failed"
          ? "Rel:FAIL"
          : "";
      const summaryTags = [locTag, relTag].filter(Boolean).join(" | ");

      if (res.ok) {
        doneCount++;
        await updateRunnerState({
          doneInBatch: doneCount,
          lastMessage: dryRun
            ? `[Dry OK] ${item.video_id}: ${summaryTags}`
            : `Updated ${item.video_id} (${doneCount}/${batchEntries.length}) — ${summaryTags}`,
          lastDebug: JSON.stringify({ video_id: item.video_id, kind: item.kind, ...res }, null, 2),
        });
      } else {
        await updateRunnerState({
          lastMessage: `Partial/Failed ${item.video_id}: ${res.error}`,
          lastDebug: JSON.stringify({ video_id: item.video_id, kind: item.kind, ...res }, null, 2),
        });
        if (res.fatal) {
          await updateRunnerState({ running: false, lastMessage: res.error });
          return;
        }
      }
    } catch (err) {
      failed[item.video_id] = err.message;
      await setStorage({ [STORAGE_KEYS.failed]: failed });
      await updateRunnerState({
        lastMessage: `Error ${item.video_id}: ${err.message}`,
        lastDebug: JSON.stringify({ video_id: item.video_id, error: err.message }, null, 2),
      });
    }

    if (!dryRun && idx < batchEntries.length - 1) {
      const jitter = Math.floor(Math.random() * 800);
      await sleep(Math.max(1200, delayMs) + jitter);
    }
  }

  await updateRunnerState({
    running: false,
    currentShortId: "",
    doneInBatch: doneCount,
    totalInBatch: batchEntries.length,
    lastMessage: dryRun
      ? `Dry Run checked ${batchEntries[0].item.video_id} cleanly.`
      : `Batch complete! Processed ${doneCount}/${batchEntries.length} video(s).`,
  });
}

if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.onMessage) {
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    (async () => {
      if (msg.type === "GET_STATE") {
        await reconcileStaleRunner();
        const state = await loadStateData();
        sendResponse({ ok: true, ...state });
      } else if (msg.type === "SCAN_CHANNEL") {
        if (activeOperation) {
          sendResponse({ ok: false, error: `Already running (${activeOperation}). Wait or Pause first.` });
          return;
        }
        scanOpenStudioChannel({
          fromDate: msg.fromDate || "",
          toDate: msg.toDate || "",
          includeLongs: msg.includeLongs !== false,
          includeShorts: msg.includeShorts !== false,
        }).catch(async (err) => {
          await updateRunnerState({ running: false, lastMessage: "Scan error: " + (err?.message || err) });
        });
        sendResponse({ ok: true });
      } else if (msg.type === "START_BATCH") {
        if (activeOperation) {
          sendResponse({ ok: false, error: `Already running (${activeOperation}). Wait or Pause first.` });
          return;
        }
        runBatch({
          channel: msg.channel || "wisebuyer",
          actionMode: msg.actionMode || "smart",
          fromDate: msg.fromDate || "",
          toDate: msg.toDate || "",
          includeLongs: msg.includeLongs !== false,
          includeShorts: msg.includeShorts !== false,
          onlyPublicLongs: msg.onlyPublicLongs !== false,
          dryRun: !!msg.dryRun,
          limit: Number(msg.limit || 0),
          delayMs: Number(msg.delayMs || 2500),
        }).catch(async (err) => {
          await updateRunnerState({ running: false, lastMessage: "Batch error: " + (err?.message || err) });
        });
        sendResponse({ ok: true });
      } else if (msg.type === "PAUSE_BATCH") {
        stopRequested = true;
        await updateRunnerState({ running: false, lastMessage: "Pause requested..." });
        sendResponse({ ok: true });
      } else if (msg.type === "INSPECT_TAB") {
        const activeTabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
        let tab = activeTabs[0]?.url?.includes("studio.youtube.com") ? activeTabs[0] : null;
        if (!tab) {
          tab = await getOrOpenStudioTab(false);
        }
        if (!tab?.url?.includes("studio.youtube.com")) {
          const err = { ok: false, error: "Open a YouTube Studio video edit page first." };
          await updateRunnerState({ lastMessage: err.error, lastDebug: JSON.stringify(err, null, 2) });
          sendResponse(err);
          return;
        }
        const res = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: pageProcessStudioVideo,
          args: [{ video_id: "", kind: "short" }, { inspectOnly: true }],
        });
        const out = res?.[0]?.result || { ok: false, error: "Inspect failed." };
        await updateRunnerState({
          lastMessage: out.ok ? "Inspect OK — check Debug Log." : out.error,
          lastDebug: JSON.stringify(out, null, 2),
        });
        sendResponse(out);
      } else if (msg.type === "RESET_CHANNEL") {
        const state = await loadStateData();
        const st = await getStorage([STORAGE_KEYS.completed]);
        const completed = st[STORAGE_KEYS.completed] || {};
        for (const it of state.items) {
          if (msg.channel === "all" || it.channel === msg.channel) {
            delete state.doneLocation[it.video_id];
            delete state.doneRelated[it.video_id];
            delete state.failed[it.video_id];
            delete completed[it.video_id];
          }
        }
        await setStorage({
          [STORAGE_KEYS.doneLocation]: state.doneLocation,
          [STORAGE_KEYS.doneRelated]: state.doneRelated,
          [STORAGE_KEYS.failed]: state.failed,
          [STORAGE_KEYS.completed]: completed,
        });
        await updateRunnerState({ lastMessage: "Cleared local progress for " + msg.channel });
        sendResponse({ ok: true });
      } else if (msg.type === "CLEAR_SCANNED") {
        const st = await getStorage([STORAGE_KEYS.scannedByChannel]);
        const scannedByChannel = st[STORAGE_KEYS.scannedByChannel] || {};
        if (msg.channel === "all") {
          await setStorage({ [STORAGE_KEYS.scannedByChannel]: {}, [STORAGE_KEYS.customQueue]: [] });
        } else {
          delete scannedByChannel[msg.channel];
          await setStorage({ [STORAGE_KEYS.scannedByChannel]: scannedByChannel });
        }
        await updateRunnerState({ lastMessage: "Restored default queue.json for " + msg.channel });
        sendResponse({ ok: true });
      } else if (msg.type === "IMPORT_JSON") {
        await setStorage({ [STORAGE_KEYS.customQueue]: msg.items || [] });
        await updateRunnerState({ lastMessage: `Imported ${(msg.items || []).length} custom items.` });
        sendResponse({ ok: true });
      }
    })();
    return true;
  });
}

if (typeof chrome !== "undefined" && chrome.runtime) {
  chrome.runtime.onStartup?.addListener(() => {
    reconcileStaleRunner().catch(() => {});
  });
  chrome.runtime.onInstalled?.addListener(() => {
    reconcileStaleRunner().catch(() => {});
  });
  reconcileStaleRunner().catch(() => {});
}
