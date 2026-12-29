"""Local, API-free media screening and delivery checks for GitHub Actions.

The person detector is intentionally conservative: it flags any visible person,
not a person's gender. Flagged source assets are moved to a recoverable
quarantine. Rendered-video detections fail the gate and produce a contact sheet
for human review before upload.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import cv2
from PIL import Image, ImageDraw, ImageFont

from audit_faces import IMG_EXTS, VID_EXTS, count_people, load_detector

BAD_TEXT_TERMS = ("amazon", "prime", "best seller", "amazon's choice", "amazons choice")
POST_BAD_TEXT_TERMS = ("best seller", "amazon's choice", "amazons choice")


def detect_bad_text(frame, terms: tuple[str, ...] = BAD_TEXT_TERMS) -> list[str]:
    """Read visible badge/logo text locally; OCR is a signal, not logo proof."""
    try:
        import pytesseract
        h, w = frame.shape[:2]
        scale = min(1.0, 1280.0 / max(h, w, 1))
        if scale < 1.0:
            frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        text = pytesseract.image_to_string(gray, config="--psm 11").lower()
        normalized = " ".join(text.replace("'", "").split())
        return [term for term in terms if term.replace("'", "") in normalized]
    except Exception as exc:
        raise RuntimeError(f"Local OCR unavailable or failed: {exc}") from exc


def run_json(cmd: list[str]) -> dict[str, Any]:
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(result.stdout or "{}")


def probe(path: Path) -> dict[str, Any]:
    return run_json([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path),
    ])


def _font(size: int = 18):
    for candidate in (
        "STYLE_ASSETS/fonts/Font-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def save_contact_sheet(items: list[tuple[str, Image.Image]], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    cols, cell_w, cell_h = 4, 480, 300
    rows = max(1, (len(items) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (20, 24, 29))
    draw = ImageDraw.Draw(sheet)
    font = _font(15)
    for i, (label, frame) in enumerate(items):
        x, y = (i % cols) * cell_w, (i // cols) * cell_h
        frame = frame.convert("RGB")
        frame.thumbnail((cell_w - 12, cell_h - 42), Image.Resampling.LANCZOS)
        sheet.paste(frame, (x + (cell_w - frame.width) // 2, y + 28))
        draw.rectangle((x, y, x + cell_w, y + 26), fill=(0, 0, 0))
        draw.text((x + 7, y + 5), label[:80], font=font, fill=(255, 225, 90))
    sheet.save(output, quality=88, optimize=True)


def inspect_video(path: Path, mode: str, detector, conf: float,
                  contact_items: list[tuple[str, Image.Image]],
                  every_second: bool = True,
                  ocr_terms: tuple[str, ...] = BAD_TEXT_TERMS) -> list[dict[str, Any]]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frames / fps if fps > 0 else 0.0
    # Scan each second; always include the final decodable frame.
    seconds = list(range(0, max(1, int(duration)))) if every_second else [0]
    if duration > 0 and (not seconds or seconds[-1] < duration - 0.5):
        seconds.append(max(0, int(duration - 0.1)))
    detections: list[dict[str, Any]] = []
    for second in seconds:
        cap.set(cv2.CAP_PROP_POS_MSEC, second * 1000.0)
        ok, frame = cap.read()
        if not ok:
            continue
        # Keep a review sample every 15 seconds, plus every detected frame.
        sample = second < 10 or second % 15 == 0
        people = count_people(frame, mode, detector, conf=conf)
        bad_text = detect_bad_text(frame, terms=ocr_terms)
        if sample or people or bad_text:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            label = f"{path.name} @ {second}s"
            if people:
                label += f" | PERSON x{people}"
            if bad_text:
                label += " | TEXT: " + ", ".join(bad_text)
            contact_items.append((label, Image.fromarray(rgb)))
        if people or bad_text:
            detections.append({"file": str(path), "second": second,
                               "people": people, "blocked_text": bad_text})
    cap.release()
    return detections


def source_scan(args: argparse.Namespace, mode: str, detector) -> int:
    root = Path(args.assets)
    if not root.is_dir():
        print(f"ERROR: asset directory is missing: {root}")
        return 1
    candidates = sorted(p for d in root.glob("product_*") if d.is_dir() for p in d.rglob("*")
                        if p.is_file() and p.suffix.lower() in IMG_EXTS | VID_EXTS)
    flagged: list[dict[str, Any]] = []
    review: list[tuple[str, Image.Image]] = []
    for path in candidates:
        if path.suffix.lower() in IMG_EXTS:
            frame = cv2.imread(str(path))
            n = count_people(frame, mode, detector, conf=args.conf)
            bad_text = detect_bad_text(frame) if frame is not None else []
            if frame is not None and (path.name.lower().startswith("img_") or n or bad_text):
                label = f"{path.relative_to(root)}"
                if n:
                    label += f" | PERSON x{n}"
                if bad_text:
                    label += " | TEXT: " + ", ".join(bad_text)
                review.append((label,
                               Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))))
            if n or bad_text:
                flagged.append({"file": str(path), "people": n, "blocked_text": bad_text})
        else:
            flagged.extend(inspect_video(path, mode, detector, args.conf, review))

    quarantine = root / "_quality_quarantine"
    for row in flagged:
        path = Path(row["file"])
        if args.quarantine and path.exists():
            destination = quarantine / path.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(destination))
            row["quarantined_to"] = str(destination)

    # Every product needs at least one remaining still image to render safely.
    empty_products = []
    for folder in sorted(p for p in root.glob("product_*") if p.is_dir()):
        stills = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMG_EXTS]
        if not stills:
            empty_products.append(str(folder))

    report = {"phase": "pre_render", "detector": "YOLO person detector" if mode == "yolo" else "OpenCV Haar fallback",
              "conf": args.conf, "scanned_files": len(candidates), "flagged": flagged,
              "products_without_still_images": empty_products,
              "policy": "Any detected person or blocked OCR term is conservatively quarantined; gender is not inferred. OCR cannot prove a logo is absent."}
    report_path = Path("logs/quality_gate_pre.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if review:
        save_contact_sheet(review, Path("assets/pre_quality_review.jpg"))
    print(json.dumps(report, indent=2))
    return 1 if empty_products else 0


def validate_video(path: Path, kind: str) -> list[str]:
    errors: list[str] = []
    try:
        info = probe(path)
    except Exception as exc:
        return [f"{path}: ffprobe failed: {exc}"]
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(info.get("format", {}).get("duration", 0) or 0)
    if not video:
        return [f"{path}: missing video stream"]
    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    expected = (1920, 1080) if kind == "long" else (1080, 1920)
    if (width, height) != expected:
        errors.append(f"{path}: expected {expected[0]}x{expected[1]}, got {width}x{height}")
    if video.get("codec_name") != "h264":
        errors.append(f"{path}: expected H.264, got {video.get('codec_name')}")
    rate = str(video.get("avg_frame_rate", "0/1"))
    try:
        num, den = rate.split("/", 1)
        fps = float(num) / float(den)
        if abs(fps - 30.0) > 0.2:
            errors.append(f"{path}: expected 30 fps, got {fps:.3f}")
    except (ValueError, ZeroDivisionError):
        errors.append(f"{path}: could not read frame rate ({rate})")
    if not audio:
        errors.append(f"{path}: missing audio stream")
    if kind == "long" and not 300 <= duration <= 480:
        errors.append(f"{path}: long video duration {duration:.1f}s is outside 300-480s")
    if kind == "short" and not 5 <= duration <= 180:
        errors.append(f"{path}: Short duration {duration:.1f}s is outside 5-180s")
    return errors


def output_scan(args: argparse.Namespace, mode: str, detector) -> int:
    output = Path(args.output)
    long_video = output / "final_review_video.mp4"
    thumbnail = output / "thumbnail.jpg"
    subtitles = output / "subtitles_us.srt"
    errors: list[str] = []
    detections: list[dict[str, Any]] = []
    contact: list[tuple[str, Image.Image]] = []
    if not long_video.is_file():
        errors.append(f"Missing {long_video}")
    else:
        errors.extend(validate_video(long_video, "long"))
    shorts = sorted((output / "shorts").glob("*.mp4")) if (output / "shorts").is_dir() else []
    if args.require_shorts and len(shorts) != 3:
        errors.append(f"Expected 3 Shorts, found {len(shorts)}")
    for short in shorts:
        errors.extend(validate_video(short, "short"))
    if not thumbnail.is_file():
        errors.append(f"Missing {thumbnail}")
    else:
        try:
            with Image.open(thumbnail) as im:
                if im.size != (1280, 720):
                    errors.append(f"Thumbnail must be 1280x720, got {im.width}x{im.height}")
        except Exception as exc:
            errors.append(f"Thumbnail cannot be opened: {exc}")
    if not subtitles.is_file() or subtitles.stat().st_size < 20:
        errors.append(f"Missing or empty subtitles: {subtitles}")
    elif not re.search(r"(?m)^\d{2}:\d{2}:\d{2},\d{3}\s+-->\s+\d{2}:\d{2}:\d{2},\d{3}$",
                       subtitles.read_text(encoding="utf-8", errors="replace")):
        errors.append(f"Subtitles do not contain a valid SRT cue: {subtitles}")

    if not args.tech_only:
        for video in ([long_video] if long_video.is_file() else []) + shorts:
            detections.extend(inspect_video(video, mode, detector, args.conf, contact, ocr_terms=POST_BAD_TEXT_TERMS))
    report = {"phase": "post_render", "detector": "YOLO person detector" if mode == "yolo" else "OpenCV Haar fallback",
              "conf": args.conf, "videos_scanned": [str(long_video)] + [str(x) for x in shorts],
              "person_detections": detections, "technical_errors": errors,
              "policy": "Any person or blocked OCR term blocks upload and requires human review; gender is not inferred. OCR cannot prove a logo is absent."}
    if detections:
        errors.append(f"AI media screen flagged {len(detections)} sampled frame(s); review contact sheet before upload")
    report["technical_errors"] = errors
    report_path = Path("logs/quality_gate_post.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if contact:
        save_contact_sheet(contact, Path("assets/video_audit.jpg"))
    print(json.dumps(report, indent=2))
    return 1 if errors else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("pre", "post"))
    parser.add_argument("--assets", default="assets")
    parser.add_argument("--output", default="output")
    parser.add_argument("--conf", type=float, default=0.30)
    parser.add_argument("--model", default="yolov8n.pt")
    parser.add_argument("--quarantine", action="store_true")
    parser.add_argument("--tech-only", action="store_true", help="Validate technical specs only without blocking on person/OCR frames")
    parser.add_argument("--require-shorts", action="store_true", help="Require 3 rendered Shorts (disabled in Long-Video-Only mode)")
    args = parser.parse_args()
    if args.phase == "post" and args.tech_only:
        return output_scan(args, "tech_only", None)
    mode, detector = load_detector(args.model)
    if mode != "yolo":
        print("ERROR: YOLO model unavailable; refusing to run the release gate with a weaker Haar fallback.")
        return 2
    return source_scan(args, mode, detector) if args.phase == "pre" else output_scan(args, mode, detector)


if __name__ == "__main__":
    raise SystemExit(main())
