let stateCache = {
  items: [],
  doneLocation: {},
  doneRelated: {},
  failed: {},
  scannedByChannel: {},
  runner: {},
};

const PRESET_CHANNELS = new Set(["wisebuyer", "desktech", "homelab", "gearlab", "all"]);

async function sendBg(msg) {
  return chrome.runtime.sendMessage(msg);
}

function localDateIso(daysOffset = 0) {
  const d = new Date(Date.now() + daysOffset * 86400000);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function getUIFilters() {
  return {
    channel: document.getElementById("channelSelect").value,
    actionMode: document.getElementById("actionModeSelect").value,
    fromDate: document.getElementById("fromDateInput").value,
    toDate: document.getElementById("toDateInput").value,
    includeLongs: document.getElementById("includeLongsChk").checked,
    includeShorts: document.getElementById("includeShortsChk").checked,
    onlyPublicLongs: document.getElementById("filterSelect").value === "ready",
    delayMs: Number(document.getElementById("delaySelect").value || 2500),
  };
}

function matchesScope(item, opts) {
  if (opts.channel !== "all" && item.channel !== opts.channel) return false;
  if (item.kind === "long" && !opts.includeLongs) return false;
  if (item.kind !== "long" && !opts.includeShorts) return false;
  if (opts.fromDate && item.date_iso && item.date_iso < opts.fromDate) return false;
  if (opts.toDate && item.date_iso && item.date_iso > opts.toDate) return false;
  return true;
}

function getItemFlags(item, opts, doneLocation, doneRelated) {
  const vid = item.video_id || item.short_id;
  const kind = item.kind || "short";
  const hasLoc = !!(doneLocation[vid] || item.location_done);
  const hasRel = kind === "long" ? true : !!(doneRelated[vid] || item.related_done);
  const longPriv = (item.long_privacy || "").toLowerCase();
  const longReady = !longPriv || longPriv === "public";

  if (opts.actionMode === "location_only") {
    return { inScope: true, needsLoc: !hasLoc, needsRel: false, done: hasLoc };
  }
  if (opts.actionMode === "related_only") {
    if (kind !== "short") return { inScope: false, needsLoc: false, needsRel: false, done: true };
    if (opts.onlyPublicLongs && !longReady) return { inScope: false, needsLoc: false, needsRel: false, done: true };
    return { inScope: true, needsLoc: false, needsRel: !hasRel, done: hasRel };
  }
  if (opts.actionMode === "related_plus_location") {
    if (kind !== "short") return { inScope: false, needsLoc: false, needsRel: false, done: true };
    if (opts.onlyPublicLongs && !longReady) return { inScope: false, needsLoc: false, needsRel: false, done: true };
    return { inScope: true, needsLoc: !hasLoc, needsRel: !hasRel, done: hasLoc && hasRel };
  }
  if (kind === "long") {
    return { inScope: true, needsLoc: !hasLoc, needsRel: false, done: hasLoc };
  }
  const canTryRel = !opts.onlyPublicLongs || longReady;
  const needsLoc = !hasLoc;
  const needsRel = !hasRel && canTryRel;
  if (hasLoc && !hasRel && !canTryRel) {
    return { inScope: false, needsLoc: false, needsRel: false, done: true };
  }
  return { inScope: true, needsLoc, needsRel, done: !needsLoc && !needsRel };
}

function ensureChannelOptions() {
  const sel = document.getElementById("channelSelect");
  const curVal = sel.value;
  for (const [ch, pack] of Object.entries(stateCache.scannedByChannel || {})) {
    if (!PRESET_CHANNELS.has(ch) && !Array.from(sel.options).some((o) => o.value === ch)) {
      const opt = document.createElement("option");
      opt.value = ch;
      opt.textContent = pack?.handle || ch;
      sel.appendChild(opt);
    }
  }
  if (curVal && Array.from(sel.options).some((o) => o.value === curVal)) {
    sel.value = curVal;
  }
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderUI() {
  ensureChannelOptions();
  const opts = getUIFilters();
  const doneLocation = stateCache.doneLocation || {};
  const doneRelated = stateCache.doneRelated || {};
  const failedMap = stateCache.failed || {};

  const pending = [];
  const done = [];
  const failed = [];

  for (const it of stateCache.items || []) {
    if (!matchesScope(it, opts)) continue;
    const fl = getItemFlags(it, opts, doneLocation, doneRelated);
    if (!fl.inScope) continue;
    const vid = it.video_id || it.short_id;
    if (fl.done) {
      done.push(it);
    } else {
      pending.push({ item: it, flags: fl });
      if (failedMap[vid]) failed.push(it);
    }
  }

  document.getElementById("pendingCount").textContent = pending.length;
  document.getElementById("doneCount").textContent = done.length;
  document.getElementById("failCount").textContent = failed.length;

  const runner = stateCache.runner || {};
  document.getElementById("runnerBadge").textContent = runner.running
    ? `Running (${runner.doneInBatch || 0}/${runner.totalInBatch || 0})`
    : "Idle";
  document.getElementById("status").textContent = runner.lastMessage || "Ready";
  const debugEl = document.getElementById("debugBox");
  if (debugEl) {
    debugEl.value = runner.lastDebug || runner.lastMessage || "";
  }

  const scanInfo = (stateCache.scannedByChannel || {})[opts.channel];
  const hintEl = document.getElementById("scanSummaryHint");
  if (hintEl) {
    if (scanInfo) {
      const nL = (scanInfo.items || []).filter((x) => x.kind === "long").length;
      const nS = (scanInfo.items || []).filter((x) => x.kind !== "long").length;
      hintEl.textContent = `Live Studio scan active for ${scanInfo.handle}: ${nL} Longs + ${nS} Shorts (${scanInfo.fromDate || "All"}..${scanInfo.toDate || "Latest"}).`;
    } else {
      hintEl.textContent = "Open any channel in studio.youtube.com & click Scan to pull videos directly without API/tokens.";
    }
  }

  document.getElementById("scanChannelBtn").disabled = !!runner.running;
  document.getElementById("startBtn").disabled = !!runner.running || pending.length === 0;
  document.getElementById("linkOneBtn").disabled = !!runner.running || pending.length === 0;
  document.getElementById("dryRunBtn").disabled = !!runner.running || pending.length === 0;
  document.getElementById("pauseBtn").disabled = !runner.running;

  const previewEl = document.getElementById("queuePreview");
  if (!pending.length) {
    previewEl.innerHTML = `<div style="color:#34d399;">All ${done.length} videos matching filters are complete!</div>`;
    return;
  }

  previewEl.innerHTML = pending
    .slice(0, 15)
    .map(({ item: it, flags: fl }) => {
      const vid = it.video_id || it.short_id;
      const err = failedMap[vid];
      const kindTag = it.kind === "long" ? `<span style="color:#60a5fa;">[LONG]</span>` : `<span style="color:#f472b6;">[SHORT]</span>`;
      const tasks = [];
      if (fl.needsLoc) tasks.push(`<span style="color:#fbbf24;">US Loc</span>`);
      if (fl.needsRel) tasks.push(`<span style="color:#34d399;">Related</span>`);
      const vis = it.visibility ? `(${it.visibility})` : "";
      const longSub =
        it.kind !== "long" && fl.needsRel
          ? `<div class="q-long">↳ ${escapeHtml(it.long_id || "auto-desc")}: ${escapeHtml((it.long_title || "Detect from description").slice(0, 50))}</div>`
          : "";
      return `
        <div class="q-item">
          <div class="q-short">${kindTag} ${escapeHtml(it.date_iso || "")} ${escapeHtml(vis)} • ${escapeHtml(vid)} [${tasks.join("+")}]</div>
          <div style="font-size:10.5px;color:#cbd5e1;">${escapeHtml((it.title || "").slice(0, 54))}</div>
          ${longSub}
          ${err ? `<div class="q-err">⚠ ${escapeHtml(err)}</div>` : ""}
        </div>
      `;
    })
    .join("");
}

async function saveUIPrefs() {
  const opts = getUIFilters();
  await chrome.storage.local.set({
    selectedChannel: opts.channel,
    selectedActionMode: opts.actionMode,
    selectedFromDate: opts.fromDate,
    selectedToDate: opts.toDate,
    selectedIncludeLongs: opts.includeLongs,
    selectedIncludeShorts: opts.includeShorts,
    selectedFilter: opts.onlyPublicLongs ? "ready" : "all",
    selectedDelay: String(opts.delayMs),
  });
}

async function refreshState() {
  const saved = await chrome.storage.local.get([
    "selectedChannel",
    "selectedActionMode",
    "selectedFromDate",
    "selectedToDate",
    "selectedIncludeLongs",
    "selectedIncludeShorts",
    "selectedDelay",
    "selectedFilter",
  ]);

  const res = await sendBg({ type: "GET_STATE" });
  if (res && res.ok) {
    stateCache = res;
    ensureChannelOptions();
  }

  if (saved.selectedChannel && Array.from(document.getElementById("channelSelect").options).some((o) => o.value === saved.selectedChannel)) {
    document.getElementById("channelSelect").value = saved.selectedChannel;
  }
  if (saved.selectedActionMode) document.getElementById("actionModeSelect").value = saved.selectedActionMode;
  if (typeof saved.selectedFromDate === "string") document.getElementById("fromDateInput").value = saved.selectedFromDate;
  if (typeof saved.selectedToDate === "string") document.getElementById("toDateInput").value = saved.selectedToDate;
  if (typeof saved.selectedIncludeLongs === "boolean") document.getElementById("includeLongsChk").checked = saved.selectedIncludeLongs;
  if (typeof saved.selectedIncludeShorts === "boolean") document.getElementById("includeShortsChk").checked = saved.selectedIncludeShorts;
  if (saved.selectedDelay) document.getElementById("delaySelect").value = saved.selectedDelay;
  if (saved.selectedFilter) document.getElementById("filterSelect").value = saved.selectedFilter;

  renderUI();
}

for (const id of [
  "channelSelect",
  "actionModeSelect",
  "fromDateInput",
  "toDateInput",
  "includeLongsChk",
  "includeShortsChk",
  "filterSelect",
  "delaySelect",
]) {
  document.getElementById(id).addEventListener("change", async () => {
    await saveUIPrefs();
    renderUI();
  });
}

document.getElementById("presetTodayBtn").addEventListener("click", async () => {
  document.getElementById("fromDateInput").value = localDateIso(0);
  document.getElementById("toDateInput").value = "";
  await saveUIPrefs();
  renderUI();
});

document.getElementById("preset3dBtn").addEventListener("click", async () => {
  document.getElementById("fromDateInput").value = localDateIso(-3);
  document.getElementById("toDateInput").value = "";
  await saveUIPrefs();
  renderUI();
});

document.getElementById("preset7dBtn").addEventListener("click", async () => {
  document.getElementById("fromDateInput").value = localDateIso(-7);
  document.getElementById("toDateInput").value = "";
  await saveUIPrefs();
  renderUI();
});

document.getElementById("presetClearBtn").addEventListener("click", async () => {
  document.getElementById("fromDateInput").value = "";
  document.getElementById("toDateInput").value = "";
  await saveUIPrefs();
  renderUI();
});

document.getElementById("scanChannelBtn").addEventListener("click", async () => {
  const opts = getUIFilters();
  await saveUIPrefs();
  await sendBg({
    type: "SCAN_CHANNEL",
    fromDate: opts.fromDate,
    toDate: opts.toDate,
    includeLongs: opts.includeLongs,
    includeShorts: opts.includeShorts,
  });
  await refreshState();
});

document.getElementById("copyDebugBtn").addEventListener("click", async () => {
  const txt = document.getElementById("debugBox").value || "";
  if (txt) await navigator.clipboard.writeText(txt);
  document.getElementById("status").textContent = "Debug log copied!";
});

document.getElementById("linkOneBtn").addEventListener("click", async () => {
  const opts = getUIFilters();
  await saveUIPrefs();
  await sendBg({ type: "START_BATCH", ...opts, dryRun: false, limit: 1 });
  await refreshState();
});

document.getElementById("dryRunBtn").addEventListener("click", async () => {
  const opts = getUIFilters();
  await saveUIPrefs();
  await sendBg({ type: "START_BATCH", ...opts, dryRun: true, limit: 1 });
  await refreshState();
});

document.getElementById("startBtn").addEventListener("click", async () => {
  const opts = getUIFilters();
  await saveUIPrefs();
  await sendBg({ type: "START_BATCH", ...opts, dryRun: false, limit: 0 });
  await refreshState();
});

document.getElementById("pauseBtn").addEventListener("click", async () => {
  await sendBg({ type: "PAUSE_BATCH" });
  await refreshState();
});

document.getElementById("inspectBtn").addEventListener("click", async () => {
  document.getElementById("status").textContent = "Inspecting active Studio tab...";
  const res = await sendBg({ type: "INSPECT_TAB" });
  document.getElementById("status").textContent = res.ok
    ? `Related: ${(res.relatedNodes || []).length} | Loc: ${(res.locationNodes || []).join(", ") || "collapsed"} | Save: ${(res.saveNodes || []).join(", ")}`
    : `Inspect error: ${res.error}`;
});

document.getElementById("resetBtn").addEventListener("click", async () => {
  const channel = document.getElementById("channelSelect").value;
  await sendBg({ type: "RESET_CHANNEL", channel });
  await refreshState();
});

document.getElementById("clearScannedBtn").addEventListener("click", async () => {
  const channel = document.getElementById("channelSelect").value;
  await sendBg({ type: "CLEAR_SCANNED", channel });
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

chrome.storage.onChanged.addListener(async (changes) => {
  if (changes.runnerState && !changes.runnerState.newValue?.running && changes.runnerState.newValue?.channel) {
    const scannedCh = changes.runnerState.newValue.channel;
    const saved = await chrome.storage.local.get(["selectedChannel"]);
    if (changes.scannedChannelsMap && scannedCh && saved.selectedChannel !== scannedCh) {
      await chrome.storage.local.set({ selectedChannel: scannedCh });
    }
  }
  refreshState();
});

refreshState();
