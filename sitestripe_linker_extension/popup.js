const DEFAULT_TRACKING_MAP = {
  wisebuyer: "wisebuyerpick-20",
  desktech: "desktechusa-20",
  homelab: "homelabusa-20",
  gearlab: "gearlabusa-20",
};

let stateCache = { items: [], saved: {}, failed: {}, runner: {} };

function sendBg(msg) {
  return chrome.runtime.sendMessage(msg);
}

function getTrackingMap() {
  return {
    wisebuyer: (document.getElementById("tagWisebuyer").value || DEFAULT_TRACKING_MAP.wisebuyer).trim(),
    desktech: (document.getElementById("tagDesktech").value || DEFAULT_TRACKING_MAP.desktech).trim(),
    homelab: (document.getElementById("tagHomelab").value || DEFAULT_TRACKING_MAP.homelab).trim(),
    gearlab: (document.getElementById("tagGearlab").value || DEFAULT_TRACKING_MAP.gearlab).trim(),
  };
}

function expectedTagFor(it) {
  const override = (document.getElementById("trackingIdInput").value || "").trim();
  const ch = document.getElementById("channelSelect").value;
  if (override && ch !== "all" && it.channel === ch) return override;
  const map = getTrackingMap();
  return map[it.channel] || override || "";
}

function getSavedRec(it) {
  const chKey = `${it.channel}:${it.asin}`;
  const exp = expectedTagFor(it);
  const matchesTag = (rec) => {
    if (!rec || !rec.short_url) return false;
    if (!exp) return true;
    return !!(rec.tracking_id && rec.tracking_id.toLowerCase() === exp.toLowerCase());
  };
  if (matchesTag(stateCache.saved[chKey])) return stateCache.saved[chKey];
  const leg = stateCache.saved[it.asin];
  if (matchesTag(leg)) return leg;
  return null;
}

function getSavedUrl(it) {
  const rec = getSavedRec(it);
  if (rec && rec.short_url) return rec.short_url;
  return it.short_url || "";
}

function getScopedItems() {
  const ch = document.getElementById("channelSelect").value;
  const vf = document.getElementById("videoSelect").value;
  return stateCache.items.filter((it) => {
    if (ch !== "all" && it.channel !== ch) return false;
    const vidKey = `${it.channel}:${it.video_id || it.batch || "v" + it.video_num}`;
    if (vf !== "all" && vidKey !== vf) return false;
    return true;
  });
}

function populateVideoSelect() {
  const ch = document.getElementById("channelSelect").value;
  const sel = document.getElementById("videoSelect");
  const prev = sel.value;

  const map = new Map();
  for (const it of stateCache.items) {
    if (ch !== "all" && it.channel !== ch) continue;
    const vidKey = `${it.channel}:${it.video_id || it.batch || "v" + it.video_num}`;
    if (!map.has(vidKey)) {
      map.set(vidKey, {
        key: vidKey,
        label: `[${it.channel}] #${it.video_num || "?"} ${it.video_title || it.video_id}`.slice(0, 56),
      });
    }
  }

  sel.innerHTML = `<option value="all">All Videos (${map.size})</option>`;
  for (const v of map.values()) {
    const opt = document.createElement("option");
    opt.value = v.key;
    opt.textContent = v.label;
    sel.appendChild(opt);
  }
  if ([...sel.options].some((o) => o.value === prev)) {
    sel.value = prev;
  } else {
    sel.value = "all";
  }
}

function buildMarkdown(items, trackingId) {
  const groups = new Map();
  for (const it of items) {
    const gKey = `${it.channel}:${it.video_id || it.batch || "v" + it.video_num}`;
    if (!groups.has(gKey)) groups.set(gKey, { meta: it, rows: [] });
    groups.get(gKey).rows.push(it);
  }

  const lines = [
    "# Amazon Product Affiliate Links (Video-Wise)",
    "",
  ];
  let idx = 1;
  for (const g of groups.values()) {
    const m = g.meta;
    lines.push(`## ${idx}. [${m.handle || m.channel}] ${m.video_title}`);
    if (m.video_id) {
      lines.push(`- **YouTube Video:** https://youtu.be/${m.video_id} (\`${m.video_id}\`)`);
    }
    const sortedRows = [...g.rows].sort((a, b) => (b.rank || 0) - (a.rank || 0));
    for (const r of sortedRows) {
      const rec = getSavedRec(r);
      const shortUrl = getSavedUrl(r);
      const expTag = expectedTagFor(r);
      const usedTag = (rec && rec.tracking_id) || "";
      const tagged = expTag ? `https://www.amazon.com/dp/${r.asin}/ref=nosim?tag=${expTag}` : "";
      const finalLink = shortUrl || (rec && rec.full_url) || tagged;
      const tagNote = usedTag ? ` [tag: ${usedTag}]` : (expTag ? ` [expected: ${expTag}]` : "");
      lines.push(`- **#${r.rank}** ${r.name} — ${r.url}`);
      if (finalLink) {
        lines.push(`  ${finalLink}${tagNote}`);
      } else {
        lines.push(`  *(pending SiteStripe link)*${tagNote}`);
      }
    }
    lines.push("", "---", "");
    idx++;
  }
  return lines.join("\n").trim() + "\n";
}

function renderUI() {
  const scoped = getScopedItems();
  const pending = [];
  const saved = [];
  const failed = [];

  for (const it of scoped) {
    const url = getSavedUrl(it);
    if (url) saved.push(it);
    else {
      pending.push(it);
      if (stateCache.failed[`${it.channel}:${it.asin}`] || stateCache.failed[it.asin]) failed.push(it);
    }
  }

  document.getElementById("pendingCount").textContent = pending.length;
  document.getElementById("savedCount").textContent = saved.length;
  document.getElementById("failCount").textContent = failed.length;

  const runner = stateCache.runner || {};
  document.getElementById("runnerBadge").textContent = runner.running
    ? `Running (${runner.doneInBatch || 0}/${runner.totalInBatch || 0})`
    : "Idle";
  document.getElementById("status").textContent = runner.lastMessage || "Ready";
  document.getElementById("debugBox").value = runner.lastDebug || runner.lastMessage || "";

  document.getElementById("nextOneBtn").disabled = !!runner.running || pending.length === 0;
  document.getElementById("runBatchBtn").disabled = !!runner.running || pending.length === 0;
  document.getElementById("openNextOnlyBtn").disabled = pending.length === 0;
  document.getElementById("pauseBtn").disabled = !runner.running;

  const previewEl = document.getElementById("queuePreview");
  const showItems = [...pending.slice(0, 10), ...saved.slice(0, Math.max(0, 12 - pending.length))];
  if (!showItems.length) {
    previewEl.innerHTML = `<div style="color:#94a3b8;">No products match this filter.</div>`;
    return;
  }

  previewEl.innerHTML = showItems
    .map((it) => {
      const rec = getSavedRec(it);
      const sUrl = getSavedUrl(it);
      const err = !sUrl ? (stateCache.failed[`${it.channel}:${it.asin}`] || stateCache.failed[it.asin]) : "";
      const expTag = expectedTagFor(it);
      const tagBadge = rec?.tracking_id
        ? ` <span style="color:${!expTag || rec.tracking_id.toLowerCase() === expTag.toLowerCase() ? '#a7f3d0' : '#fca5a5'};">[${rec.tracking_id}]</span>`
        : "";
      return `
        <div class="q-item">
          <div class="q-title">[${it.channel} → ${expTag}] #${it.rank} ${it.asin} — ${(it.name || "").slice(0, 32)}</div>
          <div class="q-wait">V${it.video_num || "?"}: ${(it.video_title || "").slice(0, 48)}</div>
          ${sUrl ? `<div class="q-ok">✓ ${sUrl}${tagBadge}</div>` : err ? `<div class="q-err">⚠ ${err}</div>` : `<div class="q-wait">Pending SiteStripe</div>`}
        </div>
      `;
    })
    .join("");
}

async function refreshState() {
  const prefs = await chrome.storage.local.get(["ssChannel", "ssVideo", "ssDelay", "ssTrackingId", "ssTrackingMap"]);
  if (prefs.ssChannel) document.getElementById("channelSelect").value = prefs.ssChannel;
  if (prefs.ssDelay) document.getElementById("delaySelect").value = prefs.ssDelay;
  if (typeof prefs.ssTrackingId === "string") document.getElementById("trackingIdInput").value = prefs.ssTrackingId;
  const tmap = { ...DEFAULT_TRACKING_MAP, ...(prefs.ssTrackingMap || {}) };
  document.getElementById("tagWisebuyer").value = tmap.wisebuyer;
  document.getElementById("tagDesktech").value = tmap.desktech;
  document.getElementById("tagHomelab").value = tmap.homelab;
  document.getElementById("tagGearlab").value = tmap.gearlab;

  const res = await sendBg({ type: "GET_STATE" });
  if (res && res.ok) {
    stateCache = res;
    populateVideoSelect();
    if (prefs.ssVideo && [...document.getElementById("videoSelect").options].some((o) => o.value === prefs.ssVideo)) {
      document.getElementById("videoSelect").value = prefs.ssVideo;
    }
    renderUI();
  }
}

document.getElementById("channelSelect").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ ssChannel: e.target.value, ssVideo: "all" });
  populateVideoSelect();
  renderUI();
});

document.getElementById("videoSelect").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ ssVideo: e.target.value });
  renderUI();
});

document.getElementById("delaySelect").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ ssDelay: e.target.value });
});

document.getElementById("trackingIdInput").addEventListener("input", async (e) => {
  await chrome.storage.local.set({ ssTrackingId: e.target.value.trim() });
});

for (const id of ["tagWisebuyer", "tagDesktech", "tagHomelab", "tagGearlab"]) {
  document.getElementById(id).addEventListener("input", async () => {
    await chrome.storage.local.set({ ssTrackingMap: getTrackingMap() });
    renderUI();
  });
}

document.getElementById("grabCurrentBtn").addEventListener("click", async () => {
  const channel = document.getElementById("channelSelect").value;
  const trackingMap = getTrackingMap();
  const override = document.getElementById("trackingIdInput").value.trim();
  const trackingId = override || (channel !== "all" ? trackingMap[channel] : "");
  await sendBg({ type: "GRAB_CURRENT_TAB", channel, trackingId, trackingMap });
  await refreshState();
});

document.getElementById("nextOneBtn").addEventListener("click", async () => {
  const channel = document.getElementById("channelSelect").value;
  const videoKey = document.getElementById("videoSelect").value;
  const delayMs = Number(document.getElementById("delaySelect").value);
  const trackingId = document.getElementById("trackingIdInput").value.trim();
  const trackingMap = getTrackingMap();
  await sendBg({ type: "START_BATCH", channel, videoKey, limit: 1, delayMs, trackingId, trackingMap });
  await refreshState();
});

document.getElementById("runBatchBtn").addEventListener("click", async () => {
  const channel = document.getElementById("channelSelect").value;
  const videoKey = document.getElementById("videoSelect").value;
  const delayMs = Number(document.getElementById("delaySelect").value);
  const trackingId = document.getElementById("trackingIdInput").value.trim();
  const trackingMap = getTrackingMap();
  await sendBg({ type: "START_BATCH", channel, videoKey, limit: 0, delayMs, trackingId, trackingMap });
  await refreshState();
});

document.getElementById("openNextOnlyBtn").addEventListener("click", async () => {
  const pending = getScopedItems().filter((it) => !getSavedUrl(it));
  if (!pending.length) return;
  const next = pending[0];
  await sendBg({ type: "OPEN_PRODUCT_URL", url: next.url, asin: next.asin, name: next.name });
  await refreshState();
});

document.getElementById("pauseBtn").addEventListener("click", async () => {
  await sendBg({ type: "PAUSE_BATCH" });
  await refreshState();
});

document.getElementById("inspectBtn").addEventListener("click", async () => {
  document.getElementById("status").textContent = "Inspecting SiteStripe toolbar...";
  const res = await sendBg({ type: "INSPECT_TAB" });
  document.getElementById("status").textContent = res.ok
    ? `Inspect OK: ${(res.ssNodes || []).length} SiteStripe node(s)`
    : res.error;
  await refreshState();
});

document.getElementById("saveManualBtn").addEventListener("click", async () => {
  const raw = document.getElementById("manualLinkInput").value.trim();
  const scoped = getScopedItems();
  const pending = scoped.filter((it) => !getSavedUrl(it));
  const targetItem = pending[0] || scoped[0] || null;
  const chSelect = document.getElementById("channelSelect").value;
  const channel = targetItem?.channel || (chSelect !== "all" ? chSelect : "");
  const trackingId = targetItem ? expectedTagFor(targetItem) : (document.getElementById("trackingIdInput").value.trim() || "");
  const fallbackAsin = pending[0]?.asin || "";
  const res = await sendBg({ type: "SAVE_MANUAL_LINK", link: raw, fallbackAsin, channel, trackingId });
  if (res?.ok) {
    document.getElementById("manualLinkInput").value = "";
  }
  await refreshState();
});

document.getElementById("copyDebugBtn").addEventListener("click", async () => {
  const txt = document.getElementById("debugBox").value || "";
  if (txt) await navigator.clipboard.writeText(txt);
  document.getElementById("status").textContent = "Debug log copied!";
});

document.getElementById("copyVideoBtn").addEventListener("click", async () => {
  const trackingId = document.getElementById("trackingIdInput").value.trim();
  const md = buildMarkdown(getScopedItems(), trackingId);
  await navigator.clipboard.writeText(md);
  document.getElementById("status").textContent = "Copied filtered video links!";
});

document.getElementById("exportMdBtn").addEventListener("click", () => {
  const trackingId = document.getElementById("trackingIdInput").value.trim();
  const md = buildMarkdown(getScopedItems(), trackingId);
  const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const ch = document.getElementById("channelSelect").value;
  chrome.downloads.download({ url, filename: `amazon_affiliate_links_${ch}.md`, saveAs: true });
});

document.getElementById("exportJsonBtn").addEventListener("click", () => {
  const items = getScopedItems().map((it) => {
    const rec = getSavedRec(it) || {};
    const sUrl = getSavedUrl(it);
    const expTag = expectedTagFor(it);
    const usedTag = rec.tracking_id || "";
    return {
      ...it,
      expected_tracking_id: expTag,
      tracking_id: usedTag,
      store_id: rec.store_id || "",
      tracking_verified: !!(expTag && usedTag && usedTag.toLowerCase() === expTag.toLowerCase()),
      short_url: sUrl,
      full_url: rec.full_url || "",
      tagged_url: expTag ? `https://www.amazon.com/dp/${it.asin}/ref=nosim?tag=${expTag}` : "",
    };
  });
  const blob = new Blob([JSON.stringify({ exported_at: new Date().toISOString(), items }, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const ch = document.getElementById("channelSelect").value;
  chrome.downloads.download({ url, filename: `amazon_affiliate_links_${ch}.json`, saveAs: true });
});

document.getElementById("resetBtn").addEventListener("click", async () => {
  const scoped = getScopedItems();
  const keys = scoped.flatMap((it) => [`${it.channel}:${it.asin}`, it.asin]);
  await sendBg({ type: "RESET_FILTERED", asins: keys });
  await refreshState();
});

document.getElementById("importTriggerBtn").addEventListener("click", () => {
  document.getElementById("importInput").click();
});

document.getElementById("importInput").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  try {
    const parsed = JSON.parse(await file.text());
    const items = Array.isArray(parsed) ? parsed : parsed.items || [];
    await sendBg({ type: "IMPORT_JSON", items });
    await refreshState();
  } catch (err) {
    document.getElementById("status").textContent = "Invalid JSON: " + err.message;
  }
});

chrome.storage.onChanged.addListener(() => {
  refreshState();
});

refreshState();
