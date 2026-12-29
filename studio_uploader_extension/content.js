function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function setEditableText(el, value) {
  if (!el || !value) return false;
  el.focus();
  document.execCommand('selectAll', false, null);
  document.execCommand('insertText', false, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}

function setInputValue(el, value) {
  if (!el || !value) return false;
  el.focus();
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  if (setter) setter.call(el, value);
  else el.value = value;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}

function pressEnter(el) {
  for (const type of ['keydown', 'keypress', 'keyup']) {
    el.dispatchEvent(
      new KeyboardEvent(type, {
        key: 'Enter',
        code: 'Enter',
        keyCode: 13,
        which: 13,
        bubbles: true,
        cancelable: true,
      }),
    );
  }
}

async function expandShowMore() {
  const toggle =
    document.querySelector('#toggle-button[aria-expanded="false"]') ||
    Array.from(document.querySelectorAll('ytcp-button#toggle-button, button')).find((b) =>
      /show more/i.test((b.textContent || '').trim()),
    );
  if (toggle) {
    toggle.click();
    await sleep(450);
    return true;
  }
  return false;
}

async function fillTags(tags) {
  if (!Array.isArray(tags) || tags.length === 0) return false;
  const tagInput =
    document.querySelector('ytcp-form-input-container#tags-container input#text-input') ||
    document.querySelector('input#text-input[aria-label="Tags"]');
  if (!tagInput) return false;
  const joined = tags.join(', ');
  setInputValue(tagInput, joined);
  await sleep(120);
  pressEnter(tagInput);
  return true;
}

async function selectDropdownOption(triggerSelector, labelMatcher) {
  const trigger = document.querySelector(triggerSelector);
  if (!trigger) return false;
  trigger.click();
  await sleep(300);
  const items = Array.from(document.querySelectorAll('tp-yt-paper-item, ytcp-ve'));
  const target = items.find((el) => {
    const txt = (el.textContent || '').trim();
    return txt && labelMatcher.test(txt) && el.offsetParent !== null;
  });
  if (target) {
    target.click();
    await sleep(200);
    return true;
  }
  document.body.click();
  await sleep(100);
  return false;
}

async function fillLocation(locationText) {
  if (!locationText) return false;
  const locInput =
    document.querySelector('#location-input input') ||
    document.querySelector('input[aria-label*="location" i]') ||
    document.querySelector('input[placeholder*="Search" i]');
  if (!locInput) return false;
  setInputValue(locInput, locationText);
  await sleep(400);
  const opts = Array.from(document.querySelectorAll('tp-yt-paper-item'));
  const match = opts.find((el) => (el.textContent || '').trim().toLowerCase() === locationText.toLowerCase());
  if (match) {
    match.click();
    await sleep(150);
    return true;
  }
  pressEnter(locInput);
  return true;
}

async function handleAutoFill(item) {
  const filledFields = [];
  const manualNeeded = [];

  // 1. Title
  const titleBox = document.querySelector('#title-textarea #textbox[contenteditable="true"]');
  if (setEditableText(titleBox, item.title)) filledFields.push('Title');
  else manualNeeded.push('Title');

  // 2. Description
  const descBox = document.querySelector('#description-textarea #textbox[contenteditable="true"]');
  if (setEditableText(descBox, item.description)) filledFields.push('Description');
  else manualNeeded.push('Description');

  // 3. Audience: "No, it's not made for kids"
  const notKidsRadio = document.querySelector('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]');
  if (notKidsRadio) {
    notKidsRadio.click();
    filledFields.push('Not for kids');
  } else {
    manualNeeded.push('Not for kids');
  }

  // 4. Expand "Show more" for Tags / Language / Location / Category
  await expandShowMore();

  // 5. Tags
  if (Array.isArray(item.tags) && item.tags.length > 0) {
    if (await fillTags(item.tags)) filledFields.push(`Tags (${item.tags.length})`);
    else manualNeeded.push('Tags');
  }

  // 6. Video Language (English - United States)
  if (item.language) {
    const langOk = await selectDropdownOption(
      'ytcp-form-language-input#language-input ytcp-text-dropdown-trigger, #language-input #trigger',
      /english\s*\(united states\)/i,
    );
    if (langOk) filledFields.push('Language (US)');
    else manualNeeded.push(`Language (${item.language})`);
  }

  // 7. Recording Location (United States)
  if (item.location) {
    if (await fillLocation(item.location)) filledFields.push('Location (US)');
    else manualNeeded.push(`Location (${item.location})`);
  }

  // 8. Category (best effort)
  if (item.category) {
    const catPattern = /science/i.test(item.category) ? /science\s*&\s*technology/i : /how-?to\s*&\s*style/i;
    const catOk = await selectDropdownOption(
      'ytcp-form-select#category ytcp-text-dropdown-trigger, #category #trigger',
      catPattern,
    );
    if (catOk) filledFields.push(`Category (${item.category})`);
    else manualNeeded.push(`Category (${item.category})`);
  }

  // Always remind about file picker + schedule
  manualNeeded.push('Video MP4 / Thumbnail / Schedule');

  return {
    ok: filledFields.length > 0,
    filled: filledFields.length,
    filledFields,
    manualNeeded,
  };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.type !== 'AUTO_FILL_UPLOAD' || !msg.item) {
    return;
  }
  handleAutoFill(msg.item)
    .then((result) => sendResponse(result))
    .catch((err) => sendResponse({ ok: false, filled: 0, error: String(err) }));
  return true; // keep async message channel open
});
