"""Pre-render person/human safety scanner for assets/product_*.

Uses YOLOv8n (ultralytics, class 0 = person) for accurate full-body detection
from any angle (front, side, back, far away). Falls back safely to OpenCV Haar
face cascades if ultralytics is not installed.

Install YOLO (one-time, free & offline):
  pip install ultralytics

Usage:
  python scripts/audit_faces.py                 # Scan assets/product_*
  python scripts/audit_faces.py --dir archive/XX/assets
  python scripts/audit_faces.py --quarantine    # Move flagged files to assets/_flagged_faces/
  python scripts/audit_faces.py --conf 0.35     # YOLO confidence threshold (default: 0.35)
"""
import argparse
import shutil
from pathlib import Path

import cv2

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VID_EXTS = {".mp4", ".mov", ".webm", ".mkv"}


def load_detector(yolo_model_name: str = "yolov8n.pt"):
    try:
        from ultralytics import YOLO

        model = YOLO(yolo_model_name)
        print(f"DETECTOR: YOLO ({yolo_model_name}, full-body person detection)", flush=True)
        return "yolo", model
    except Exception:
        if hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data"):
            base = Path(cv2.data.haarcascades)
            f_xml = base / "haarcascade_frontalface_default.xml"
            p_xml = base / "haarcascade_profileface.xml"
            if f_xml.exists() and p_xml.exists():
                front = cv2.CascadeClassifier(str(f_xml))
                prof = cv2.CascadeClassifier(str(p_xml))
                print("DETECTOR: OpenCV Haar fallback (install `pip install ultralytics` for YOLO person detection)", flush=True)
                return "haar", (front, prof)
        print("DETECTOR: NONE (cv2 build has no CascadeClassifier and ultralytics is not installed). Skipping auto-scan — run manual grid audit or `pip install ultralytics`.", flush=True)
        return "none", None


def count_people(frame, mode: str, detector, conf: float = 0.35) -> int:
    if mode == "none" or detector is None or frame is None or frame.size == 0:
        return 0
    if mode == "yolo":
        results = detector.predict(frame, classes=[0], conf=conf, verbose=False)
        if not results:
            return 0
        return len(results[0].boxes)

    front, prof = detector
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    scale = min(1.0, 960.0 / max(h, w, 1))
    if scale < 1.0:
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)))
    faces = front.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
    if len(faces) > 0:
        return len(faces)
    faces_p = prof.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
    return len(faces_p)


def scan_video(path: Path, mode: str, detector, conf: float = 0.30, max_samples: int = 16) -> int:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return 0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    step = max(1, total // max_samples) if total > 0 else 20
    hits = 0
    for i in range(max_samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i * step)
        ok, frame = cap.read()
        if not ok:
            break
        if count_people(frame, mode, detector, conf=conf) > 0:
            hits += 1
            break
    cap.release()
    return hits


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default="assets", help="Assets directory containing product_* folders")
    parser.add_argument("--quarantine", action="store_true", help="Move flagged files to <dir>/_flagged_faces/")
    parser.add_argument("--conf", type=float, default=0.30, help="YOLO person confidence threshold (default: 0.30)")
    parser.add_argument("--model", default="yolov8n.pt", help="YOLO weights file (default: yolov8n.pt)")
    args = parser.parse_args()

    assets_dir = Path(args.dir)
    if not assets_dir.exists():
        print(f"Directory not found: {assets_dir}")
        return

    mode, detector = load_detector(args.model)
    if mode == "none":
        return
    flagged = []
    prod_dirs = sorted(p for p in assets_dir.glob("product_*") if p.is_dir())
    if not prod_dirs:
        prod_dirs = [assets_dir]

    for pdir in prod_dirs:
        for f in sorted(pdir.rglob("*")):
            if not f.is_file() or "_flagged_faces" in f.parts:
                continue
            ext = f.suffix.lower()
            if ext in IMG_EXTS:
                img = cv2.imread(str(f))
                count = count_people(img, mode, detector, conf=args.conf)
                if count > 0:
                    flagged.append((f, f"image ({count} person(s))"))
            elif ext in VID_EXTS:
                hits = scan_video(f, mode, detector, conf=args.conf)
                if hits > 0:
                    flagged.append((f, f"video ({hits} sampled frame(s))"))

    if not flagged:
        print(f"CLEAN: 0 people detected in {assets_dir}")
        return

    print(f"FLAGGED {len(flagged)} file(s) with possible people:")
    q_dir = assets_dir / "_flagged_faces"
    for f, info in flagged:
        print(f"  [FLAG] {f} -> {info}")
        if args.quarantine:
            dest = q_dir / f.relative_to(assets_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(dest))
    if args.quarantine:
        print(f"Moved flagged files to {q_dir}")
        # Never leave a product_* folder with zero images (restore img_01 studio shot if all images quarantined)
        for pdir in prod_dirs:
            rem_imgs = [x for x in pdir.iterdir() if x.is_file() and x.suffix.lower() in IMG_EXTS]
            if not rem_imgs:
                cand_dir = q_dir / pdir.relative_to(assets_dir)
                q_imgs = sorted(cand_dir.glob("img_*")) if cand_dir.exists() else []
                if q_imgs:
                    shutil.move(str(q_imgs[0]), str(pdir / q_imgs[0].name))
                    print(f"  [SAFEGUARD] Restored {q_imgs[0].name} so {pdir.name} stays non-empty")


if __name__ == "__main__":
    main()
