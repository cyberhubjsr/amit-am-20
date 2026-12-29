"""Serial, crash-safe pipeline runner for WiseBuyerPicks 4-Channel Studio.

Runs one channel at a time to protect low-RAM machines, logs all output to
./logs/dashboard_<channel>.log, automatically passes --resume to render_video.py,
and handles YouTube API quota exhaustion by flagging pending_upload cleanly.
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from dashboard.affiliate_validator import (
    extract_asins_from_products_json,
    sync_short_urls_to_queue,
    validate_round_links,
)
from dashboard.state import (
    CHANNELS,
    ROOT_DIR,
    load_state,
    mark_step_done,
    save_state,
    update_channel,
)

LOGS_DIR = ROOT_DIR / "logs"
EXT_UPLOAD_QUEUE = ROOT_DIR / "studio_uploader_extension" / "upload_queue.json"
_WORKER_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()


def _log_path(channel: str) -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    return LOGS_DIR / f"dashboard_{channel}.log"


def _append_log(channel: str, msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    with open(_log_path(channel), "a", encoding="utf-8") as f:
        f.write(line)


def tail_log(channel: str, max_lines: int = 80) -> str:
    p = _log_path(channel)
    if not p.exists():
        return "(no logs yet)"
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except OSError as exc:
        return f"(failed reading log: {exc})"


def _run_cmd(channel: str, args: List[str], step_label: str) -> subprocess.CompletedProcess[str]:
    _append_log(channel, f"=== START {step_label}: {' '.join(args)} ===")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        args,
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if proc.stdout:
        _append_log(channel, proc.stdout.strip())
    if proc.stderr:
        _append_log(channel, f"[STDERR] {proc.stderr.strip()}")
    _append_log(channel, f"=== END {step_label} (exit={proc.returncode}) ===")
    return proc


def _normalize_shorts_meta(meta_path: Path) -> None:
    """Guard against legacy list format in output/shorts_meta.json."""
    if not meta_path.exists():
        return
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            converted: Dict[str, Any] = {}
            for idx, item in enumerate(data, start=1):
                if isinstance(item, dict):
                    key = str(item.get("id") or f"short_{idx}")
                    converted[key] = item
            tmp = meta_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(converted, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, meta_path)
    except (json.JSONDecodeError, OSError):
        pass


def _rename_prefixed_product_dirs(assets_dir: Path) -> List[str]:
    """Normalize assets/<prefix>_product_1..5 -> assets/product_1..5."""
    renamed: List[str] = []
    if not assets_dir.exists():
        return renamed
    for child in sorted(assets_dir.iterdir()):
        if not child.is_dir():
            continue
        name = child.name
        if "_product_" in name and not name.startswith("product_"):
            suffix = "product_" + name.split("_product_", 1)[1]
            target = assets_dir / suffix
            if not target.exists():
                child.rename(target)
                renamed.append(f"{name} -> {suffix}")
    return renamed


def _read_products_meta() -> Dict[str, Any]:
    p = ROOT_DIR / "products.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _check_channel_token(channel: str) -> tuple[bool, str]:
    """Check single channel token health via `renew_token.py --check` (no mutually exclusive flags)."""
    proc = _run_cmd(channel, [sys.executable, "scripts/renew_token.py", "--check"], "token_check")
    stdout = proc.stdout or ""
    tag = f"[{channel}"
    for line in stdout.splitlines():
        if line.startswith(tag):
            if "] OK " in line:
                return True, line.strip()
            return False, line.strip()
    if proc.returncode == 0:
        return True, "OK"
    return False, (proc.stderr or stdout).strip()[:300] or f"Token check exit {proc.returncode}"


def _parse_seo_fields(channel: str) -> Dict[str, Any]:
    """Extract real title, full description, and tags from products.json + SEO markdown."""
    meta = _read_products_meta()
    title = str(meta.get("video_title") or f"Top 5 Best Review — {channel}").strip()
    description = ""
    tags: List[str] = []

    seo_path = ROOT_DIR / "output" / "youtube_seo_and_description.md"
    if seo_path.exists():
        raw = seo_path.read_text(encoding="utf-8", errors="replace")
        # Title fallback from Full SEO Title section
        if "## Full SEO Title" in raw:
            after = raw.split("## Full SEO Title", 1)[1].strip().splitlines()
            if after and after[0].strip():
                title = after[0].strip()
        # Version 1 description
        if "## Description — Version 1" in raw:
            part = raw.split("## Description — Version 1", 1)[1]
            lines = part.splitlines()
            body = "\n".join(lines[1:]).split("\n---\n", 1)[0].split("\n## ", 1)[0].strip()
            description = body
        else:
            description = raw.strip()
        # Tags section
        if "## Tags" in raw:
            tpart = raw.split("## Tags", 1)[1]
            tlines = "\n".join(tpart.splitlines()[1:]).split("\n---", 1)[0].split("\n## ", 1)[0]
            tclean = tlines.replace("`", "").strip()
            tags = [t.strip() for t in tclean.split(",") if t.strip()][:25]

    return {"title": title[:100], "description": description[:4900], "tags": tags}


def _load_channel_workspace(channel: str) -> Optional[Path]:
    """Sync channel bundle (products.json, assets/product_*, script/shorts_meta) into root workspace."""
    st = load_state()
    ch = st["channels"][channel]
    arch_str = ch.get("archive_dir", "").strip()
    if not arch_str:
        return None
    arch = ROOT_DIR / arch_str
    if not arch.exists():
        return None

    # Clear cached render sections if switching to a different channel (prevents cross-channel --resume mixups!)
    prev_ch = st.get("workspace_channel")
    if prev_ch and prev_ch != channel:
        sec_dir = ROOT_DIR / "tmp_refs" / "render_v5"
        if sec_dir.exists():
            shutil.rmtree(sec_dir)
        out_dir = ROOT_DIR / "output"
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        _append_log(channel, f"Switched workspace from {prev_ch} -> {channel} (cleared previous render cache).")
    st["workspace_channel"] = channel
    save_state(st)

    if (arch / "products.json").exists():
        shutil.copy2(arch / "products.json", ROOT_DIR / "products.json")

    # Sync channel assets/product_1..5 if present in bundle
    arch_assets = arch / "assets"
    if arch_assets.exists():
        root_assets = ROOT_DIR / "assets"
        root_assets.mkdir(parents=True, exist_ok=True)
        for pdir in sorted(arch_assets.iterdir()):
            if pdir.is_dir() and pdir.name.startswith("product_"):
                dst = root_assets / pdir.name
                if dst.exists() and prev_ch != channel:
                    shutil.rmtree(dst)
                if not dst.exists():
                    shutil.copytree(pdir, dst)

    # Sync AI-prepped output inputs (script.json, shorts_meta.json, SEO markdown)
    arch_out = arch / "output"
    root_out = ROOT_DIR / "output"
    root_out.mkdir(parents=True, exist_ok=True)
    if arch_out.exists():
        for fname in ("script.json", "shorts_meta.json", "youtube_seo_and_description.md"):
            src = arch_out / fname
            dst = root_out / fname
            if src.exists() and (not dst.exists() or prev_ch != channel):
                shutil.copy2(src, dst)

    return arch


def run_channel_pipeline(channel: str, start_from_upload: bool = False) -> Dict[str, Any]:
    """Execute remaining steps for a single channel serially with resume safety."""
    st = load_state()
    ch = st["channels"][channel]
    done = set(ch.get("completed_steps", []))
    py = sys.executable

    st = load_state()
    st["active_channel"] = channel
    st["channels"][channel]["running"] = True
    st["channels"][channel]["last_error"] = ""
    save_state(st)

    try:
        arch = _load_channel_workspace(channel)

        if not start_from_upload:
            # 1. Import
            if "imported" not in done:
                proc = _run_cmd(channel, [py, "scripts/import_downloads.py"], "import_downloads")
                if proc.returncode != 0:
                    raise RuntimeError(f"import_downloads failed (exit {proc.returncode})")
                renamed = _rename_prefixed_product_dirs(ROOT_DIR / "assets")
                if renamed:
                    _append_log(channel, "Normalized dirs: " + ", ".join(renamed))
                mark_step_done(channel, "imported", "tts_done")
                done.add("imported")

            # 1.5 Pre-Render Audit Gate (catch female frames / Amazon logos BEFORE wasting render time!)
            if "audit_approved" not in done and "render_done" not in done:
                _run_cmd(channel, [py, "scripts/make_grid.py"], "pre_render_audit_grid")
                update_channel(channel, step="audit_pending", running=False)
                _append_log(channel, "PRE-RENDER AUDIT GATE: Review audit_grid_1.jpg, delete any bad # image/clip, then click Approve Audit to start TTS & Render.")
                return {"ok": True, "status": "audit_pending", "channel": channel}

            # 2. TTS
            if "tts_done" not in done:
                pmeta = _read_products_meta()
                rmode = str(pmeta.get("render_mode") or "hook_first")
                proc = _run_cmd(channel, [py, "scripts/generate_tts.py", "--mode", rmode], "generate_tts")
                if proc.returncode != 0:
                    raise RuntimeError(f"generate_tts failed (exit {proc.returncode})")
                mark_step_done(channel, "tts_done", "render_done")
                done.add("tts_done")

            # 3. Video Render (--resume)
            if "render_done" not in done:
                pmeta = _read_products_meta()
                rmode = str(pmeta.get("render_mode") or "hook_first")
                proc = _run_cmd(
                    channel,
                    [py, "scripts/render_video.py", "--channel", channel, "--mode", rmode, "--resume"],
                    "render_video",
                )
                gc.collect()
                if proc.returncode != 0:
                    raise RuntimeError(f"render_video failed (exit {proc.returncode})")
                mark_step_done(channel, "render_done", "shorts_done")
                done.add("render_done")

            # 4. Shorts
            if "shorts_done" not in done:
                _normalize_shorts_meta(ROOT_DIR / "output" / "shorts_meta.json")
                proc = _run_cmd(channel, [py, "scripts/make_shorts.py"], "make_shorts")
                gc.collect()
                if proc.returncode != 0:
                    raise RuntimeError(f"make_shorts failed (exit {proc.returncode})")
                mark_step_done(channel, "shorts_done", "thumbnail_done")
                done.add("shorts_done")

            # 5. Thumbnail
            if "thumbnail_done" not in done:
                pmeta = _read_products_meta()
                thumb_title = str(pmeta.get("thumb_title") or pmeta.get("niche") or channel).strip()
                proc = _run_cmd(
                    channel,
                    [py, "scripts/make_thumbnail.py", "--style", "tabletop", "--title", thumb_title],
                    "make_thumbnail",
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"make_thumbnail failed (exit {proc.returncode})")
                mark_step_done(channel, "thumbnail_done", "audit_pending")
                done.add("thumbnail_done")

            # 6. Audit Grid (Human Audit Gate — stop here until user approves)
            if "audit_approved" not in done:
                _run_cmd(channel, [py, "scripts/make_grid.py"], "make_grid")
                # Also snapshot outputs back into bundle dir if configured
                if arch and (ROOT_DIR / "output").exists():
                    arch_out = arch / "output"
                    arch_out.mkdir(parents=True, exist_ok=True)
                    for fname in ("final_review_video.mp4", "thumbnail.jpg", "subtitles_us.srt", "timeline.json"):
                        src = ROOT_DIR / "output" / fname
                        if src.exists():
                            shutil.copy2(src, arch_out / fname)
                update_channel(channel, step="audit_pending", running=False)
                _append_log(channel, "WAITING FOR HUMAN AUDIT APPROVAL (Zero Female / Zero Amazon Logo).")
                return {"ok": True, "status": "audit_pending", "channel": channel}

        # 7. Offline Affiliate Validator (0 HTTP hits)
        asins = extract_asins_from_products_json(ROOT_DIR / "products.json")
        aff_check = validate_round_links(asins=asins)
        if not aff_check["ok"]:
            msg = (
                f"Affiliate check blocked upload: missing={aff_check['missing']}, "
                f"empty={aff_check['empty']}, bad_format={len(aff_check['bad_format'])}, "
                f"duplicates={len(aff_check['duplicates'])}"
            )
            _append_log(channel, msg)
            update_channel(channel, last_error=msg, running=False)
            return {"ok": False, "status": "affiliate_blocked", "details": aff_check}

        sync_short_urls_to_queue()

        # 8. Google Drive Backup
        if "drive_done" not in done:
            proc = _run_cmd(channel, [py, "scripts/backup_to_drive.py", "--channel", channel], "backup_to_drive")
            if proc.returncode != 0:
                raise RuntimeError(f"backup_to_drive failed (exit {proc.returncode})")
            mark_step_done(channel, "drive_done", "uploaded")
            done.add("drive_done")

        # 9. Upload (API or Extension)
        st = load_state()
        upload_mode = st["channels"][channel].get("upload_mode", "api")
        if upload_mode == "extension":
            export_info = export_channel_to_extension_queue(channel)
            update_channel(channel, pending_upload=True, running=False)
            return {"ok": True, "status": "exported_to_extension", "details": export_info}

        # Check single channel token health cleanly
        tok_ok, tok_msg = _check_channel_token(channel)
        if not tok_ok:
            msg = f"OAuth token issue for {channel}: {tok_msg}. Run: python scripts/renew_token.py --channel {channel}"
            update_channel(channel, pending_upload=True, last_error=msg, running=False)
            return {"ok": False, "status": "token_expired", "error": msg}

        proc = _run_cmd(
            channel,
            [py, "scripts/upload_youtube.py", "--channel", channel, "--shorts", "--auto-schedule"],
            "upload_youtube",
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode != 0:
            if any(k in combined for k in ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded")):
                export_channel_to_extension_queue(channel)
                msg = "YouTube API quota exceeded — exported to studio_uploader_extension/upload_queue.json!"
                update_channel(channel, pending_upload=True, last_error=msg, running=False)
                return {"ok": False, "status": "quota_exceeded", "error": msg}
            raise RuntimeError(f"upload_youtube failed (exit {proc.returncode})")

        if arch and (ROOT_DIR / "output" / "related_links.json").exists():
            shutil.copy2(ROOT_DIR / "output" / "related_links.json", arch / "output" / "related_links.json")

        mark_step_done(channel, "uploaded", "archived")
        update_channel(channel, pending_upload=False, running=False)
        return {"ok": True, "status": "uploaded", "channel": channel}

    except Exception as exc:
        err = str(exc)
        _append_log(channel, f"ERROR: {err}")
        update_channel(channel, running=False, last_error=err)
        return {"ok": False, "status": "error", "error": err}
    finally:
        st = load_state()
        if st.get("active_channel") == channel:
            st["active_channel"] = None
            save_state(st)


def start_channel_async(channel: str, start_from_upload: bool = False) -> bool:
    """Start a channel pipeline on a background thread (non-blocking)."""
    if _WORKER_LOCK.locked():
        return False

    def _worker() -> None:
        with _WORKER_LOCK:
            run_channel_pipeline(channel, start_from_upload=start_from_upload)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return True


def start_all_async() -> bool:
    """Start all non-archived channels serially on a single background thread."""
    if _WORKER_LOCK.locked():
        return False
    _STOP_EVENT.clear()

    def _worker() -> None:
        with _WORKER_LOCK:
            had_error = False
            for ch in CHANNELS:
                if _STOP_EVENT.is_set():
                    had_error = True
                    break
                st = load_state()
                if st["channels"][ch].get("step") in ("archived", "uploaded", "audit_pending"):
                    continue
                res = run_channel_pipeline(ch)
                if not res.get("ok"):
                    had_error = True
                    break
            if not had_error:
                st_end = load_state()
                if st_end.get("auto_shutdown"):
                    _append_log("wisebuyer", "AUTO-SHUTDOWN: All queued videos finished. Shutting down in 60s (shutdown /a to cancel).")
                    subprocess.run(
                        ["shutdown", "/s", "/t", "60", "/c", "WiseBuyerPicks Studio finished all queued videos. Run 'shutdown /a' to cancel."],
                        check=False,
                    )

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return True


def export_channel_to_extension_queue(channel: str) -> Dict[str, Any]:
    """Build studio_uploader_extension/upload_queue.json entry for 0-quota Studio upload."""
    EXT_UPLOAD_QUEUE.parent.mkdir(parents=True, exist_ok=True)
    existing: Dict[str, Any] = {"items": []}
    if EXT_UPLOAD_QUEUE.exists():
        try:
            existing = json.loads(EXT_UPLOAD_QUEUE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            existing = {"items": []}

    seo = _parse_seo_fields(channel)

    entry = {
        "channel": channel,
        "video_path": str((ROOT_DIR / "output" / "final_review_video.mp4").resolve()),
        "thumbnail_path": str((ROOT_DIR / "output" / "thumbnail.jpg").resolve()),
        "subtitles_path": str((ROOT_DIR / "output" / "subtitles_us.srt").resolve()),
        "title": seo["title"],
        "description": seo["description"],
        "tags": seo["tags"],
        "language": "English (United States)",
        "location": "United States",
        "made_for_kids": False,
        "category": "Science & Technology" if channel == "desktech" else "Howto & Style",
        "status": "pending",
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    # Replace existing pending entry for same channel
    items = [it for it in existing.get("items", []) if it.get("channel") != channel]
    items.append(entry)
    existing["items"] = items

    tmp = EXT_UPLOAD_QUEUE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, EXT_UPLOAD_QUEUE)
    _append_log(channel, f"Exported to {EXT_UPLOAD_QUEUE} for 0-quota Studio upload.")
    return {"queue_file": str(EXT_UPLOAD_QUEUE), "channel": channel, "total_items": len(items)}
