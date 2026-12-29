import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageEnhance

_REMBG_SESSION = None
_REMBG_FAILED = False


def _get_rembg_session():
    """Lazily create and cache a rembg ONNX session (prefers isnet-general-use)."""
    global _REMBG_SESSION, _REMBG_FAILED
    if _REMBG_FAILED:
        return None
    if _REMBG_SESSION is not None:
        return _REMBG_SESSION
    try:
        from rembg import new_session

        for model_name in ("isnet-general-use", "u2net"):
            try:
                _REMBG_SESSION = new_session(model_name)
                return _REMBG_SESSION
            except Exception:
                continue
    except Exception:
        pass
    _REMBG_FAILED = True
    return None


def _clean_alpha_and_reflections(pil_rgba: Image.Image) -> Image.Image:
    """Clean alpha fringes and drop tiny specks/reflections while keeping twin/multi-part products."""
    arr = np.array(pil_rgba)
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3].copy()

    # Strip near-transparent fringe halo
    alpha[alpha < 24] = 0
    fg_bin = (alpha > 127).astype(np.uint8)

    # Strip bottom glossy white/grey mirror reflections (Amazon studio puddle)
    # Only scans the bottom 30% of the foreground bbox and only removes rows
    # where >= 62% of visible pixels are bright low-saturation white/grey reflection.
    ys, _xs = np.where(fg_bin > 0)
    if len(ys) > 0:
        y_top, y_bot = int(ys.min()), int(ys.max())
        fg_h = max(1, y_bot - y_top + 1)
        scan_start = y_top + int(fg_h * 0.70)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        chroma = np.max(rgb, axis=2).astype(np.int16) - np.min(rgb, axis=2).astype(np.int16)
        refl_px = (gray >= 205) & (chroma < 24)
        for y in range(y_bot, scan_start - 1, -1):
            row_fg = fg_bin[y, :] > 0
            n_fg = int(np.sum(row_fg))
            if n_fg < 10:
                continue
            white_ratio = float(np.sum(refl_px[y, :] & row_fg)) / n_fg
            if white_ratio >= 0.62:
                alpha[y, :] = 0
                fg_bin[y, :] = 0
            else:
                break

    # Keep all components >= 10% of total foreground area (preserves twin/multi-part products)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg_bin, connectivity=8)
    if num_labels > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        total_area = float(np.sum(areas)) if len(areas) else 0.0
        min_keep = max(400.0, total_area * 0.10)
        keep_mask = np.zeros_like(fg_bin)
        best_label = 1 + int(np.argmax(areas))
        for lbl in range(1, num_labels):
            if lbl == best_label or stats[lbl, cv2.CC_STAT_AREA] >= min_keep:
                keep_mask[labels == lbl] = 1
        alpha = np.where(keep_mask > 0, alpha, 0).astype(np.uint8)

    # Erode 1px to remove bright white halo speckles around edges, then feather smoothly
    alpha = cv2.erode(alpha, np.ones((3, 3), np.uint8), iterations=1)
    alpha = cv2.GaussianBlur(alpha, (3, 3), 0.6)
    return Image.fromarray(np.dstack([rgb, alpha]), mode="RGBA")


def _extract_cutout_opencv_fallback(im: Image.Image, white_thresh: int = 245) -> Image.Image:
    """Safe perimeter flood-fill fallback WITHOUT the white-eating ring_mean heuristic."""
    arr = np.array(im)
    h, w = arr.shape[:2]

    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    chroma = np.max(arr, axis=2).astype(np.int16) - np.min(arr, axis=2).astype(np.int16)
    gx = cv2.Sobel(gray, cv2.CV_16S, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_16S, 0, 1, ksize=3)
    grad = np.abs(gx) + np.abs(gy)
    is_white = (gray >= white_thresh) & (chroma < 16) & (grad < 16)
    ff = is_white.astype(np.uint8) * 255

    pts = (
        [(x, 0) for x in range(0, w, 4)]
        + [(x, h - 1) for x in range(0, w, 4)]
        + [(0, y) for y in range(0, h, 4)]
        + [(w - 1, y) for y in range(0, h, 4)]
    )
    bg_mask = np.zeros((h, w), np.uint8)
    for sx, sy in pts:
        if ff[sy, sx] == 255 and bg_mask[sy, sx] == 0:
            tmp_ff = ff.copy()
            tmp_m = np.zeros((h + 2, w + 2), np.uint8)
            cv2.floodFill(tmp_ff, tmp_m, (sx, sy), 128)
            bg_mask[tmp_m[1:-1, 1:-1] == 1] = 255

    dil = cv2.dilate(bg_mask, np.ones((5, 5), np.uint8))
    bg_mask[(dil > 0) & (gray >= max(white_thresh + 2, 247)) & (chroma < 14)] = 255

    fg_bin = (255 - bg_mask > 0).astype(np.uint8)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg_bin, connectivity=8)
    if num_labels > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        total_area = float(np.sum(areas)) if len(areas) else 0.0
        min_keep = max(400.0, total_area * 0.10)
        keep_mask = np.zeros_like(fg_bin)
        best_label = 1 + int(np.argmax(areas))
        for lbl in range(1, num_labels):
            if lbl == best_label or stats[lbl, cv2.CC_STAT_AREA] >= min_keep:
                keep_mask[labels == lbl] = 1
        fg_bin = keep_mask

    fg_bin = cv2.erode(fg_bin, np.ones((3, 3), np.uint8), iterations=1)
    fg_alpha = cv2.GaussianBlur(fg_bin * 255, (5, 5), 0.9)
    return Image.fromarray(np.dstack([arr, fg_alpha]), mode="RGBA")


def extract_clean_cutout(img_path: Path, crop_box=None, white_thresh: int = 245, enhance: bool = True) -> Image.Image:
    """Remove product background cleanly using rembg AI segmentation with safe OpenCV fallback."""
    im = Image.open(img_path).convert("RGB")
    if crop_box is not None:
        w, h = im.size
        im = im.crop((int(w * crop_box[0]), int(h * crop_box[1]), int(w * crop_box[2]), int(h * crop_box[3])))

    pil_rgba = None
    session = _get_rembg_session()
    if session is not None:
        try:
            from rembg import remove

            buf = io.BytesIO()
            im.save(buf, format="PNG")
            out_bytes = remove(buf.getvalue(), session=session)
            raw_rgba = Image.open(io.BytesIO(out_bytes)).convert("RGBA")
            pil_rgba = _clean_alpha_and_reflections(raw_rgba)
        except Exception:
            pil_rgba = None

    if pil_rgba is None:
        pil_rgba = _extract_cutout_opencv_fallback(im, white_thresh=white_thresh)

    if enhance:
        rgb = pil_rgba.convert("RGB")
        alpha = pil_rgba.getchannel("A")
        rgb = ImageEnhance.Contrast(rgb).enhance(1.14)
        rgb = ImageEnhance.Color(rgb).enhance(1.16)
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.30)
        pil_rgba = Image.merge("RGBA", (*rgb.split(), alpha))

    bbox = pil_rgba.getbbox()
    if bbox:
        pil_rgba = pil_rgba.crop(bbox)
    return pil_rgba
