"""Free open-source pre-render media auto-audit (Zero Female / Zero Amazon Badge).

Scans images and sampled keyframes from MP4 clips in assets/product_*/.
- Gender check (optional): DeepFace (`actions=['gender']`) flags high-confidence 'Woman'.
- Badge/logo text check (optional): EasyOCR flags 'amazon', 'prime', "amazon's choice", 'best seller'.

Flagged files are moved (not permanently deleted) into `tmp_refs/quarantine/` so they
are excluded from rendering while remaining recoverable if needed.

Usage:
  python scripts/auto_audit_media.py
  python scripts/auto_audit_media.py --assets assets --woman-threshold 75 --dry-run
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import List, Tuple

BAD_TEXT_TERMS = (
    "amazon's choice",
    "amazons choice",
    "best seller",
    "prime",
    "amazon.com",
    "amazon",
)

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def extract_video_frames(video_path: Path, out_dir: Path, times_sec: Tuple[float, ...] = (1.5, 5.0, 9.0)) -> List[Path]:
    frames: List[Path] = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for idx, t in enumerate(times_sec):
        dst = out_dir / f"{video_path.stem}_f{idx}.jpg"
        res = subprocess.run(
            ["ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video_path), "-vframes", "1", "-q:v", "3", str(dst)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0 and dst.exists() and dst.stat().st_size > 1000:
            frames.append(dst)
    return frames


def check_woman_deepface(img_path: Path, threshold: float, deepface_mod) -> Tuple[bool, str]:
    try:
        results = deepface_mod.analyze(
            img_path=str(img_path),
            actions=["gender"],
            enforce_detection=True,
            silent=True,
        )
        if isinstance(results, dict):
            results = [results]
        for face in results:
            gender_scores = face.get("gender") or {}
            woman_score = float(gender_scores.get("Woman", 0.0))
            if woman_score >= threshold:
                return True, f"woman={woman_score:.1f}%"
    except Exception:
        # No face detected or analysis error -> leave file alone
        pass
    return False, ""


def check_bad_text_ocr(img_path: Path, reader) -> Tuple[bool, str]:
    try:
        lines = reader.readtext(str(img_path), detail=0)
        joined = " ".join(str(x).lower() for x in lines)
        for term in BAD_TEXT_TERMS:
            if term in joined:
                return True, f"ocr='{term}'"
    except Exception:
        pass
    return False, ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default="assets", help="Assets root directory")
    ap.add_argument("--quarantine", default="tmp_refs/quarantine", help="Where to move flagged media")
    ap.add_argument("--woman-threshold", type=float, default=75.0, help="Confidence threshold %% for Woman")
    ap.add_argument("--dry-run", action="store_true", help="Report only without moving files")
    args = ap.parse_args()

    assets_root = Path(args.assets)
    if not assets_root.exists():
        print(f"ERROR: Missing assets dir: {assets_root}")
        return 1

    deepface_mod = None
    try:
        from deepface import DeepFace  # type: ignore
        deepface_mod = DeepFace
        print("CHECKER ENABLED: DeepFace (gender)")
    except ImportError:
        print("CHECKER SKIPPED: DeepFace not installed (pip install deepface tf-keras)")

    ocr_reader = None
    try:
        import easyocr  # type: ignore
        ocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
        print("CHECKER ENABLED: EasyOCR (Amazon badge/text)")
    except ImportError:
        print("CHECKER SKIPPED: EasyOCR not installed (pip install easyocr)")

    if deepface_mod is None and ocr_reader is None:
        print("No optional checkers installed — exiting cleanly.")
        return 0

    tmp_frames = Path("tmp_refs/auto_audit_frames")
    q_root = Path(args.quarantine)
    flagged = []

    for pdir in sorted(assets_root.glob("product_*")):
        if not pdir.is_dir():
            continue
        for f in sorted(pdir.iterdir()):
            if not f.is_file():
                continue
            ext = f.suffix.lower()
            probe_paths: List[Path] = []
            if ext in IMG_EXTS:
                probe_paths = [f]
            elif ext == ".mp4":
                probe_paths = extract_video_frames(f, tmp_frames / pdir.name)
            else:
                continue

            hit_reason = ""
            for probe in probe_paths:
                if deepface_mod is not None:
                    bad, reason = check_woman_deepface(probe, args.woman_threshold, deepface_mod)
                    if bad:
                        hit_reason = f"{probe.name}: {reason}"
                        break
                if ocr_reader is not None:
                    bad, reason = check_bad_text_ocr(probe, ocr_reader)
                    if bad:
                        hit_reason = f"{probe.name}: {reason}"
                        break

            if hit_reason:
                flagged.append({"file": str(f), "reason": hit_reason})
                print(f"  FLAGGED: {f} -> {hit_reason}")
                if not args.dry_run:
                    dst_dir = q_root / pdir.name
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(f), str(dst_dir / f.name))

    report_path = Path("logs/auto_audit_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps({"dry_run": args.dry_run, "flagged": flagged}, indent=2), encoding="utf-8")
    print(f"AUTO_AUDIT_DONE: flagged={len(flagged)} | dry_run={args.dry_run} | report={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
