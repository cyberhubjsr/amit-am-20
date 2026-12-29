document.getElementById('fillBtn').addEventListener('click', async () => {
  const statusEl = document.getElementById('status');
  const channel = document.getElementById('channelSelect').value;

  try {
    const resp = await fetch(chrome.runtime.getURL('upload_queue.json'));
    const data = await resp.json();
    const item = (data.items || []).find((x) => x.channel === channel);
    if (!item) {
      statusEl.textContent = `No queued item for ${channel} in upload_queue.json.`;
      return;
    }

    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.url || !tab.url.startsWith('https://studio.youtube.com/')) {
      statusEl.textContent = 'Please open a YouTube Studio tab first.';
      return;
    }

    chrome.tabs.sendMessage(tab.id, { type: 'AUTO_FILL_UPLOAD', item }, (reply) => {
      if (chrome.runtime.lastError) {
        statusEl.textContent = 'Reload YouTube Studio tab and try again.';
        return;
      }
      if (reply && reply.ok) {
        const done = (reply.filledFields || []).join(', ');
        const manual = (reply.manualNeeded || []).join(', ');
        statusEl.textContent = `OK (${reply.filled}): ${done}` + (manual ? ` | Manual: ${manual}` : '');
      } else {
        statusEl.textContent = reply && reply.error ? `Error: ${reply.error}` : 'Could not find upload form fields.';
      }
    });
  } catch (err) {
    statusEl.textContent = 'Export upload_queue.json from Dashboard first.';
  }
});
