"""Crash-safe atomic job state manager for WiseBuyerPicks 4-Channel Studio.

Tracks per-channel step completion across power cuts, crashes, and MemoryErrors.
All writes use atomic .tmp -> fsync -> os.replace so job_state.json is never corrupted.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "dashboard" / "data"
INBOX_DIR = ROOT_DIR / "dashboard" / "inbox"
STATE_FILE = DATA_DIR / "job_state.json"

CHANNELS: List[str] = ["wisebuyer", "desktech", "homelab", "gearlab"]

CHANNEL_META: Dict[str, Dict[str, str]] = {
    "wisebuyer": {"label": "WiseBuyerPicks", "handle": "@WiseBuyerPicks", "color": "#16C45E"},
    "desktech":  {"label": "Desk Tech USA",  "handle": "@desktechusa",    "color": "#00E5FF"},
    "homelab":   {"label": "HomeLab USA",    "handle": "@homelabusa",     "color": "#10CD8E"},
    "gearlab":   {"label": "GearLab USA",    "handle": "@gearlabusa",     "color": "#FF7E0C"},
}

STEPS: List[str] = [
    "queued",
    "imported",
    "tts_done",
    "render_done",
    "shorts_done",
    "thumbnail_done",
    "audit_pending",
    "audit_approved",
    "drive_done",
    "uploaded",
    "archived",
]

_STATE_LOCK = threading.Lock()


def _default_channel_state(channel: str) -> Dict[str, Any]:
    return {
        "channel": channel,
        "label": CHANNEL_META[channel]["label"],
        "handle": CHANNEL_META[channel]["handle"],
        "color": CHANNEL_META[channel]["color"],
        "topic": "",
        "archive_dir": "",
        "step": "queued",
        "completed_steps": [],
        "running": False,
        "last_error": "",
        "missing_asins": [],
        "audit_approved": False,
        "upload_mode": "api",  # "api" | "extension"
        "pending_upload": False,
        "video_id": "",
        "short_ids": [],
        "updated_at": _now_iso(),
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _default_state() -> Dict[str, Any]:
    return {
        "round_name": "",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "active_channel": None,
        "channels": {ch: _default_channel_state(ch) for ch in CHANNELS},
    }


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    (ROOT_DIR / "logs").mkdir(parents=True, exist_ok=True)


def _atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    ensure_dirs()
    tmp_path = path.with_suffix(".json.tmp")
    raw = json.dumps(payload, indent=2, ensure_ascii=False)
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def load_state() -> Dict[str, Any]:
    ensure_dirs()
    with _STATE_LOCK:
        if not STATE_FILE.exists():
            st = _default_state()
            _atomic_write(STATE_FILE, st)
            return st
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            st = _default_state()
            _atomic_write(STATE_FILE, st)
            return st
        # Ensure all 4 channels exist after upgrades
        data.setdefault("channels", {})
        for ch in CHANNELS:
            if ch not in data["channels"]:
                data["channels"][ch] = _default_channel_state(ch)
        return data


def save_state(state: Dict[str, Any]) -> Dict[str, Any]:
    with _STATE_LOCK:
        state["updated_at"] = _now_iso()
        _atomic_write(STATE_FILE, state)
        return state


def update_channel(channel: str, **updates: Any) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel: {channel}")
    st = load_state()
    ch = st["channels"][channel]
    ch.update(updates)
    ch["updated_at"] = _now_iso()
    return save_state(st)


def mark_step_done(channel: str, step: str, next_step: Optional[str] = None) -> Dict[str, Any]:
    st = load_state()
    ch = st["channels"][channel]
    done = list(ch.get("completed_steps", []))
    if step not in done:
        done.append(step)
    ch["completed_steps"] = done
    ch["step"] = next_step or step
    ch["last_error"] = ""
    ch["updated_at"] = _now_iso()
    return save_state(st)


def reset_channel(channel: str, topic: str = "", archive_dir: str = "") -> Dict[str, Any]:
    st = load_state()
    fresh = _default_channel_state(channel)
    fresh["topic"] = topic
    fresh["archive_dir"] = archive_dir
    st["channels"][channel] = fresh
    return save_state(st)


def clear_running_flags() -> None:
    """Called on dashboard startup to recover cleanly after a power cut."""
    st = load_state()
    changed = False
    if st.get("active_channel"):
        st["active_channel"] = None
        changed = True
    for ch in CHANNELS:
        if st["channels"][ch].get("running"):
            st["channels"][ch]["running"] = False
            st["channels"][ch]["last_error"] = "Recovered after restart — ready to Resume."
            changed = True
    if changed:
        save_state(st)


def detect_resume_sections() -> List[str]:
    """Return list of already-rendered section MP4s (>200 KB) for --resume visibility."""
    sec_dir = ROOT_DIR / "tmp_refs" / "render_v5"
    if not sec_dir.exists():
        return []
    found = []
    for p in sorted(sec_dir.glob("*.mp4")):
        try:
            if p.stat().st_size > 200 * 1024:
                found.append(p.name)
        except OSError:
            pass
    return found
