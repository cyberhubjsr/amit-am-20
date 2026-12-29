"""FastAPI Local Web Dashboard for WiseBuyerPicks 4-Channel Studio.

Run with: Start_Studio.bat  (or: uvicorn dashboard.app:app --port 8765)
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from dashboard.affiliate_validator import (
    extract_asins_from_products_json,
    sync_short_urls_to_queue,
    validate_round_links,
)
from dashboard.runner import (
    export_channel_to_extension_queue,
    start_all_async,
    start_channel_async,
    tail_log,
)
from dashboard.state import (
    CHANNELS,
    ROOT_DIR,
    clear_running_flags,
    detect_resume_sections,
    ensure_dirs,
    load_state,
    mark_step_done,
    reset_channel,
    update_channel,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    ensure_dirs()
    clear_running_flags()
    yield


app = FastAPI(title="WiseBuyerPicks 4-Channel Studio", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class UploadModeRequest(BaseModel):
    mode: str  # "api" | "extension"


class ChannelConfigRequest(BaseModel):
    topic: str = ""
    archive_dir: str = ""


class AutoShutdownRequest(BaseModel):
    enabled: bool


@app.get("/", response_class=HTMLResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
def get_status() -> Dict[str, Any]:
    st = load_state()
    resume_sections = detect_resume_sections()
    asins = extract_asins_from_products_json()
    aff = validate_round_links(asins=asins if asins else None)
    return {
        "state": st,
        "resume_sections_count": len(resume_sections),
        "resume_sections": resume_sections[:12],
        "affiliate_status": aff,
        "audit_images": {
            "audit_grid": (ROOT_DIR / "assets" / "audit_grid_1.jpg").exists(),
            "video_audit": (ROOT_DIR / "assets" / "video_audit.jpg").exists(),
            "thumbnail": (ROOT_DIR / "output" / "thumbnail.jpg").exists(),
        },
    }


@app.get("/api/media/{kind}")
def get_audit_media(kind: str) -> FileResponse:
    mapping = {
        "audit_grid": ROOT_DIR / "assets" / "audit_grid_1.jpg",
        "video_audit": ROOT_DIR / "assets" / "video_audit.jpg",
        "thumbnail": ROOT_DIR / "output" / "thumbnail.jpg",
    }
    p = mapping.get(kind)
    if not p or not p.exists():
        raise HTTPException(status_code=404, detail="Audit image not found")
    return FileResponse(p)


@app.post("/api/channel/{channel}/configure")
def configure_channel(channel: str, body: ChannelConfigRequest) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    st = update_channel(channel, topic=body.topic, archive_dir=body.archive_dir)
    return {"ok": True, "channel": st["channels"][channel]}


@app.post("/api/channel/{channel}/reset")
def api_reset_channel(channel: str, body: ChannelConfigRequest) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    st = reset_channel(channel, topic=body.topic, archive_dir=body.archive_dir)
    return {"ok": True, "channel": st["channels"][channel]}


@app.post("/api/channel/{channel}/upload-mode")
def set_upload_mode(channel: str, body: UploadModeRequest) -> Dict[str, Any]:
    if channel not in CHANNELS or body.mode not in ("api", "extension"):
        raise HTTPException(status_code=400, detail="Invalid channel or upload mode")
    st = update_channel(channel, upload_mode=body.mode)
    return {"ok": True, "upload_mode": st["channels"][channel]["upload_mode"]}


@app.post("/api/run/all")
def api_run_all() -> Dict[str, Any]:
    started = start_all_async()
    if not started:
        return {"ok": False, "message": "Another pipeline job is already running."}
    return {"ok": True, "message": "Started serial 4-channel pipeline."}


@app.post("/api/run/{channel}")
def api_run_channel(channel: str) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    started = start_channel_async(channel, start_from_upload=False)
    if not started:
        return {"ok": False, "message": "Another pipeline job is already running."}
    return {"ok": True, "message": f"Started/Resumed {channel}."}


@app.post("/api/audit/{channel}/approve")
def api_audit_approve(channel: str) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    mark_step_done(channel, "audit_approved", "drive_done")
    update_channel(channel, audit_approved=True)
    started = start_channel_async(channel, start_from_upload=True)
    return {
        "ok": True,
        "audit_approved": True,
        "upload_started": started,
    }


@app.post("/api/audit/{channel}/reject")
def api_audit_reject(channel: str) -> Dict[str, Any]:
    """Send channel back to render_done so bad image/clip can be deleted and re-rendered."""
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    st = load_state()
    ch = st["channels"][channel]
    drop = {"render_done", "shorts_done", "thumbnail_done", "audit_pending", "audit_approved"}
    done = [s for s in ch.get("completed_steps", []) if s not in drop]
    update_channel(channel, completed_steps=done, step="tts_done", audit_approved=False, last_error="Audit rejected — delete bad media and click Resume.")
    return {"ok": True, "step": "tts_done"}


@app.post("/api/upload/{channel}/export-extension")
def api_export_extension(channel: str) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    info = export_channel_to_extension_queue(channel)
    return {"ok": True, **info}


@app.post("/api/affiliate/sync")
def api_sync_affiliate() -> Dict[str, Any]:
    synced = sync_short_urls_to_queue()
    aff = validate_round_links()
    return {"ok": aff["ok"], "synced_to_queue": synced, "validation": aff}


@app.post("/api/settings/auto-shutdown")
def api_set_auto_shutdown(body: AutoShutdownRequest) -> Dict[str, Any]:
    from dashboard.state import save_state
    st = load_state()
    st["auto_shutdown"] = bool(body.enabled)
    save_state(st)
    return {"ok": True, "auto_shutdown": st["auto_shutdown"]}


@app.post("/api/settings/cancel-shutdown")
def api_cancel_shutdown() -> Dict[str, Any]:
    import subprocess
    res = subprocess.run(["shutdown", "/a"], capture_output=True, text=True)
    return {"ok": res.returncode == 0, "message": (res.stdout or res.stderr or "Cancelled").strip()}


@app.get("/api/logs/{channel}")
def api_logs(channel: str) -> Dict[str, Any]:
    if channel not in CHANNELS:
        raise HTTPException(status_code=404, detail="Unknown channel")
    return {"channel": channel, "log": tail_log(channel)}
