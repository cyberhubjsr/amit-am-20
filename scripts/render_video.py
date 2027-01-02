import argparse
import gc
import json
import math
import re
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

cv2.setUseOptimized(True)
cv2.setNumThreads(0)

W, H = 1920, 1080
FPS = 30


def _pick_h264_encoder() -> list[str]:
    """Auto-detect working NVIDIA NVENC (e.g. Colab T4 GPU) and fall back safely to libx264."""
    try:
        test = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                "-frames:v", "1", "-c:v", "h264_nvenc", "-f", "null", "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        if test.returncode == 0:
            print("ENCODER: h264_nvenc (GPU acceleration ENABLED - p1 superfast)", flush=True)
            return ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "23"]
    except Exception:
        pass
    print("ENCODER: libx264 (CPU superfast fallback)", flush=True)
    return ["-c:v", "libx264", "-preset", "superfast"]


VIDEO_ENC_ARGS = _pick_h264_encoder()

CHANNEL_THEMES = {
    "wisebuyer": {
        "brand_main": "WISEBUYER",
        "brand_badge": "PICKS",
        "eyebrow": "USA LAWN, GARDEN & OUTDOOR BUYING GUIDES",
        "accent": (22, 196, 94),       # Forest Emerald
        "accent2": (250, 204, 21),     # Warm Gold
        "dark_bg": (9, 20, 15),
        "ring_style": "laurel_gold",
        "stage_layout": "emerald_wood",
        "xfade_style": "smoothleft",
        "bumper_style": "editorial_rise",
        "card_style": "editorial_trust",
        "sfx_style": "soft_whoosh",
        "font_pack": "wisebuyer",
        "logo_path": None,
        "monogram": "WB",
    },
    "desktech": {
        "brand_main": "DESKTECH",
        "brand_badge": "USA",
        "eyebrow": "PC PERIPHERALS • ERGONOMIC WORKSPACE • TECH REVIEWS",
        "accent": (0, 229, 255),       # Electric Cyan
        "accent2": (37, 99, 235),      # Royal Cobalt
        "dark_bg": (8, 13, 24),
        "ring_style": "cyber_hud",
        "stage_layout": "split_cyber",
        "xfade_style": "wiperight",
        "bumper_style": "cyber_scan",
        "card_style": "cyber_hud",
        "sfx_style": "digital_tick",
        "font_pack": "desktech",
        "logo_path": "assets/desktech_logo.jpg",
        "monogram": "DT",
    },
    "homelab": {
        "brand_main": "HOMELAB",
        "brand_badge": "USA",
        "eyebrow": "SMART HOME & MODERN KITCHEN APPLIANCE GUIDES",
        "accent": (16, 205, 142),      # Mint Emerald
        "accent2": (20, 184, 166),     # Luxury Teal
        "dark_bg": (8, 18, 18),
        "ring_style": "luxury_halo",
        "stage_layout": "architectural_card",
        "xfade_style": "circleopen",
        "bumper_style": "glass_iris",
        "card_style": "luxury_glass",
        "sfx_style": "soft_chime",
        "font_pack": "homelab",
        "logo_path": "assets/homelab_logo.jpg",
        "monogram": "HL",
    },
    "gearlab": {
        "brand_main": "GEARLAB",
        "brand_badge": "USA",
        "eyebrow": "POWER TOOLS • GARAGE GEAR • REAL SPEC TESTS",
        "accent": (255, 126, 12),      # Blazing Industrial Orange
        "accent2": (245, 158, 11),     # Torque Amber
        "dark_bg": (12, 15, 22),
        "ring_style": "cnc_gear",
        "stage_layout": "workshop_meter",
        "xfade_style": "slideright",
        "bumper_style": "industrial_slam",
        "card_style": "industrial_spec",
        "sfx_style": "mech_thump",
        "font_pack": "gearlab",
        "logo_path": "assets/gearlab_logo.jpg",
        "monogram": "GL",
    },
}


FONTS_DIR = Path(__file__).resolve().parent.parent / "STYLE_ASSETS" / "fonts"

# Channel-specific Google Font pairings (static TTFs bundled in STYLE_ASSETS/fonts/)
# so every channel has its own unmistakable studio identity on both Windows & Linux CI.
FONT_PACKS = {
    "wisebuyer": {
        "black": FONTS_DIR / "wisebuyer" / "Display-Black.ttf",   # Plus Jakarta Sans 800
        "bold": FONTS_DIR / "shared" / "Inter-Bold.ttf",          # Inter 700
        "regular": FONTS_DIR / "shared" / "Inter-Medium.ttf",     # Inter 500
    },
    "desktech": {
        "black": FONTS_DIR / "desktech" / "Display-Black.ttf",    # Space Grotesk 700
        "bold": FONTS_DIR / "shared" / "Inter-Bold.ttf",          # Inter 700
        "regular": FONTS_DIR / "shared" / "Inter-Medium.ttf",     # Inter 500
    },
    "homelab": {
        "black": FONTS_DIR / "homelab" / "Display-Black.ttf",     # Outfit 800
        "bold": FONTS_DIR / "homelab" / "Body-Bold.ttf",          # DM Sans 700
        "regular": FONTS_DIR / "homelab" / "Body-Regular.ttf",    # DM Sans 500
    },
    "gearlab": {
        "black": FONTS_DIR / "gearlab" / "Display-Black.ttf",     # Barlow Condensed 800
        "bold": FONTS_DIR / "shared" / "Inter-Bold.ttf",          # Inter 700
        "regular": FONTS_DIR / "shared" / "Inter-Medium.ttf",     # Inter 500
    },
}

_ACTIVE_FONT_PACK = "default"


def set_active_font_pack(pack_name: str):
    global _ACTIVE_FONT_PACK
    _ACTIVE_FONT_PACK = pack_name if pack_name in FONT_PACKS else "default"


def load_font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont:
    pack = FONT_PACKS.get(_ACTIVE_FONT_PACK, {})
    pack_cands = []
    if weight == "black":
        pack_cands = [str(pack["black"])] if "black" in pack else []
        if "bold" in pack:
            pack_cands.append(str(pack["bold"]))
    elif weight == "bold":
        pack_cands = [str(pack["bold"])] if "bold" in pack else []
        if "black" in pack:
            pack_cands.append(str(pack["black"]))
    else:
        pack_cands = [str(pack["regular"])] if "regular" in pack else []
        if "bold" in pack:
            pack_cands.append(str(pack["bold"]))

    if weight == "black":
        cands = pack_cands + [
            str(FONTS_DIR / "Font-Black.ttf"),
            str(FONTS_DIR / "Font-Bold.ttf"),
            "C:/Windows/Fonts/seguibl.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        ]
    elif weight == "bold":
        cands = pack_cands + [
            str(FONTS_DIR / "Font-Bold.ttf"),
            str(FONTS_DIR / "Font-Black.ttf"),
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        ]
    else:
        cands = pack_cands + [
            str(FONTS_DIR / "Font-Regular.ttf"),
            str(FONTS_DIR / "Font-Bold.ttf"),
            "C:/Windows/Fonts/seguisb.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        ]
    for c in cands:
        if Path(c).exists():
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    usr_fonts = Path("/usr/share/fonts")
    if usr_fonts.exists():
        for p in sorted(usr_fonts.rglob("*.ttf")):
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def fit_text(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int) -> str:
    text = text.replace("★", "/5").replace("☆", "/5").replace("✓", "v").strip()
    if draw.textbbox((0, 0), text, font=fnt)[2] <= max_w:
        return text
    while len(text) > 4 and draw.textbbox((0, 0), text + "...", font=fnt)[2] > max_w:
        text = text[:-1].rstrip()
    return text + "..."


def wrap_lines(draw: ImageDraw.ImageDraw, text: str, fnt: ImageFont.FreeTypeFont, max_w: int, max_lines: int = 2) -> list[str]:
    words = text.strip().split()
    if not words:
        return []
    lines, cur = [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textbbox((0, 0), cand, font=fnt)[2] <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) == max_lines - 1:
                break
    used = sum(len(x.split()) for x in lines)
    rem_txt = " ".join(words[used:])
    if rem_txt:
        lines.append(fit_text(draw, rem_txt, fnt, max_w))
    return lines[:max_lines]


def draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_out: float, fill):
    pts = []
    r_in = r_out * 0.44
    for i in range(10):
        ang = -math.pi / 2 + i * (math.pi / 5)
        r = r_out if i % 2 == 0 else r_in
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def draw_check(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color):
    draw.line(
        [(cx - size // 2, cy), (cx - size // 8, cy + size // 2 - 2), (cx + size // 2 + 2, cy - size // 2 + 2)],
        fill=color,
        width=max(3, size // 4),
    )


def draw_cross(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color):
    s = size // 2 - 1
    w = max(3, size // 4)
    draw.line([(cx - s, cy - s), (cx + s, cy + s)], fill=color, width=w)
    draw.line([(cx - s, cy + s), (cx + s, cy - s)], fill=color, width=w)


def make_gear_polygon(cx: float, cy: float, r_outer: float, r_root: float, teeth: int = 12, rot_rad: float = 0.0):
    pts = []
    step = 2 * math.pi / teeth
    for i in range(teeth):
        a0 = i * step + rot_rad
        pts.append((cx + r_root * math.cos(a0 - step * 0.28), cy + r_root * math.sin(a0 - step * 0.28)))
        pts.append((cx + r_outer * math.cos(a0 - step * 0.15), cy + r_outer * math.sin(a0 - step * 0.15)))
        pts.append((cx + r_outer * math.cos(a0 + step * 0.15), cy + r_outer * math.sin(a0 + step * 0.15)))
        pts.append((cx + r_root * math.cos(a0 + step * 0.28), cy + r_root * math.sin(a0 + step * 0.28)))
    return pts


def get_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def ease_out_cubic(t: float) -> float:
    return 1.0 - (1.0 - max(0.0, min(1.0, t))) ** 3


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.35
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def try_extract_studio_cutout(img_path: Path, white_thresh: int = 248) -> Image.Image | None:
    """Detect pure white-background studio product shots (skipping text-heavy infographics & lifestyle photos)
    and return a crisp alpha-feathered RGBA cutout in ~15ms. Returns None if image should stay full-frame."""
    im = Image.open(img_path).convert("RGB")
    arr = np.asarray(im)
    h, w = arr.shape[:2]
    if h < 180 or w < 180:
        return None

    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    chroma = np.max(arr, axis=2).astype(np.int16) - np.min(arr, axis=2).astype(np.int16)
    gx = cv2.Sobel(gray, cv2.CV_16S, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_16S, 0, 1, ksize=3)
    grad = np.abs(gx) + np.abs(gy)
    is_white = (gray >= white_thresh) & (chroma < 14) & (grad < 11)

    # Check outer 10px border whiteness (without grad barrier since border may be solid)
    b = max(4, min(12, min(h, w) // 30))
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:b, :] = True
    border_mask[-b:, :] = True
    border_mask[:, :b] = True
    border_mask[:, -b:] = True
    if float(np.mean((gray[border_mask] >= 242) & (chroma[border_mask] < 16))) < 0.45:
        return None

    ff = is_white.astype(np.uint8) * 255
    seeds = [(x, 0) for x in range(0, w, 4)] + [(x, h - 1) for x in range(0, w, 4)] + [(0, y) for y in range(0, h, 4)] + [(w - 1, y) for y in range(0, h, 4)]
    bg_mask = np.zeros((h, w), np.uint8)
    for sx, sy in seeds:
        if ff[sy, sx] == 255 and bg_mask[sy, sx] == 0:
            tmp_ff = ff.copy()
            tmp_m = np.zeros((h + 2, w + 2), np.uint8)
            cv2.floodFill(tmp_ff, tmp_m, (sx, sy), 128)
            bg_mask[tmp_m[1:-1, 1:-1] == 1] = 255

    dil = cv2.dilate(bg_mask, np.ones((5, 5), np.uint8))
    bg_mask[(dil > 0) & (gray >= max(white_thresh + 1, 249)) & (chroma < 14)] = 255

    raw_fg = (255 - bg_mask > 0).astype(np.uint8)
    total_fg = int(np.count_nonzero(raw_fg))
    fg_frac = total_fg / float(h * w)
    if fg_frac < 0.06 or fg_frac > 0.97:
        return None

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(raw_fg, connectivity=8)
    if num_labels <= 1:
        return None
    areas = stats[1:, cv2.CC_STAT_AREA]
    # Keep up to 3 substantial product pieces (e.g. drill + battery + charger kit) if each >= 3.5% of main piece,
    # but reject infographic slides that have dozens of tiny text/diagram components (> 16% scattered noise).
    max_area = int(np.max(areas))
    keep_mask = np.zeros((h, w), np.uint8)
    kept_area = 0
    for lbl_idx, area in enumerate(areas, start=1):
        if area >= max_area * 0.14:
            keep_mask[labels == lbl_idx] = 1
            kept_area += int(area)

    scattered_ratio = (total_fg - kept_area) / float(max(1, total_fg))
    if scattered_ratio > 0.25:
        # Likely an infographic / dimension diagram with text labels around the product -> keep full image!
        return None

    # Prefer AI segmentation (rembg isnet-general-use via cutout_utils) so enclosed white gaps
    # (laptop stands, handles, twin speakers) and glossy floor reflections are removed cleanly
    # while keeping 100% original product pixels and crisp screen text.
    try:
        from cutout_utils import extract_clean_cutout as _ai_cutout, _get_rembg_session

        if _get_rembg_session() is not None:
            ai_rgba = _ai_cutout(img_path, white_thresh=white_thresh, enhance=True)
            if ai_rgba is not None and ai_rgba.width >= 120 and ai_rgba.height >= 120:
                return ai_rgba
    except Exception:
        pass

    fg_bin = cv2.erode(keep_mask, np.ones((3, 3), np.uint8), iterations=1)
    fg_alpha = cv2.GaussianBlur(fg_bin * 255, (5, 5), 0.9)

    pop_im = ImageEnhance.Contrast(im).enhance(1.10)
    pop_im = ImageEnhance.Color(pop_im).enhance(1.10)
    pop_im = ImageEnhance.Sharpness(pop_im).enhance(1.22)

    rgba = np.dstack([np.asarray(pop_im), fg_alpha])
    pil_rgba = Image.fromarray(rgba)
    bbox = pil_rgba.getbbox()
    if not bbox:
        return None
    pil_rgba = pil_rgba.crop(bbox)
    if pil_rgba.width < 120 or pil_rgba.height < 120:
        return None
    return pil_rgba


def paste_source_photo(
    canvas: Image.Image,
    source_photo: Image.Image,
    center_x: int,
    bottom_y: int,
    max_w: int,
    max_h: int,
    glow_rgb=None,
    cutout: Image.Image | None = None,
):
    """Place a clean rembg AI cutout (floating with realistic contact shadow & zero white square)
    for studio white-bg photos, or a sleek rounded framed photo for lifestyle/infographic images."""
    if cutout is not None:
        im = cutout.copy().convert("RGBA")
        scale = min(max_w / max(1, im.width), max_h / max(1, im.height))
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.LANCZOS)
        px = max(24, min(canvas.width - im.width - 24, center_x - im.width // 2))
        py = max(24, min(canvas.height - im.height - 24, bottom_y - im.height))
        if glow_rgb:
            gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            gw, gh = int(im.width * 1.05), int(im.height * 0.88)
            cy = bottom_y - im.height // 2
            ImageDraw.Draw(gl).ellipse([center_x - gw // 2, cy - gh // 2, center_x + gw // 2, cy + gh // 2], fill=(*glow_rgb, 58))
            canvas.alpha_composite(gl.filter(ImageFilter.GaussianBlur(radius=56)))
        # Grounded contact shadow directly beneath the cutout base
        cs = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sw = max(90, int(im.width * 0.78))
        sh_h = max(18, int(min(38, im.height * 0.06)))
        ImageDraw.Draw(cs).ellipse([center_x - sw // 2, bottom_y - sh_h // 2 + 4, center_x + sw // 2, bottom_y + sh_h // 2 + 8], fill=(0, 0, 0, 145))
        canvas.alpha_composite(cs.filter(ImageFilter.GaussianBlur(radius=16)))
        canvas.alpha_composite(im, (px, py))
        return

    im = source_photo.copy().convert("RGBA")
    scale = min(max_w / max(1, im.width), max_h / max(1, im.height))
    im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.LANCZOS)

    if glow_rgb:
        gl = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        gw, gh = int(im.width * 0.95), int(im.height * 0.85)
        cy = bottom_y - im.height // 2
        ImageDraw.Draw(gl).ellipse([center_x - gw // 2, cy - gh // 2, center_x + gw // 2, cy + gh // 2], fill=(*glow_rgb, 52))
        canvas.alpha_composite(gl.filter(ImageFilter.GaussianBlur(radius=54)))

    px = max(24, min(canvas.width - im.width - 24, center_x - im.width // 2))
    py = max(24, min(canvas.height - im.height - 24, bottom_y - im.height))
    rad = 20
    frame_shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(frame_shadow).rounded_rectangle(
        [px + 6, py + 9, px + im.width + 6, py + im.height + 9],
        radius=rad,
        fill=(0, 0, 0, 118),
    )
    canvas.alpha_composite(frame_shadow.filter(ImageFilter.GaussianBlur(radius=16)))
    mask = Image.new("L", (im.width, im.height), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.width - 1, im.height - 1], radius=rad, fill=255)
    canvas.paste(im, (px, py), mask)
    ImageDraw.Draw(canvas).rounded_rectangle([px, py, px + im.width - 1, py + im.height - 1], radius=rad, outline=(255, 255, 255, 52), width=2)


def alpha_rounded_rect(canvas: Image.Image, box, radius: int, fill, outline=None, width: int = 1) -> Image.Image:
    """Alpha-composite a translucent rounded rectangle without overwriting underlying alpha."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    return Image.alpha_composite(canvas, layer)


def make_rounded_cinema_viewport(src_img: Path, theme: dict, out_path: Path, top_margin: int = 70, bottom_margin: int = 70):
    """Frame full-color lifestyle photos & infographic slides inside a sleek rounded dark-studio viewport."""
    acc = theme["accent"]
    dbg = theme["dark_bg"]
    im = Image.open(src_img).convert("RGB")

    bg = im.resize((W, H), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=34))
    bg_arr = np.asarray(bg, dtype=np.float32) * 0.36 + np.array(dbg, dtype=np.float32) * 0.64
    canvas = Image.fromarray(np.clip(bg_arr, 0, 255).astype(np.uint8)).convert("RGBA")

    avail_w = W - 150
    avail_h = max(200, H - top_margin - bottom_margin)
    fg = im.copy()
    fg.thumbnail((avail_w, avail_h), Image.Resampling.LANCZOS)
    fx = (W - fg.width) // 2
    fy = top_margin + (avail_h - fg.height) // 2

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([fx - 8, fy + 10, fx + fg.width + 8, fy + fg.height + 18], radius=28, fill=(0, 0, 0, 185))
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(radius=20)))

    mask = Image.new("L", (fg.width, fg.height), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, fg.width - 1, fg.height - 1], radius=24, fill=255)
    canvas.paste(fg, (fx, fy), mask)

    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([fx, fy, fx + fg.width - 1, fy + fg.height - 1], radius=24, outline=(*acc, 135), width=2)
    canvas.convert("RGB").save(out_path, quality=93)


def _render_fullscreen_photo(src_img: Path, out_path: Path):
    """Pure full-screen 1920x1080 product framing matching clean reference style (zero templates/borders)."""
    im = Image.open(src_img).convert("RGB")
    iw, ih = im.size
    arr = np.asarray(im, dtype=np.float32)

    top_b = arr[: min(10, ih), :, :].reshape(-1, 3)
    bot_b = arr[max(0, ih - 10):, :, :].reshape(-1, 3)
    lft_b = arr[:, : min(10, iw), :].reshape(-1, 3)
    rgt_b = arr[:, max(0, iw - 10):, :].reshape(-1, 3)
    border = np.vstack([top_b, bot_b, lft_b, rgt_b])
    mean_rgb = border.mean(axis=0)
    chroma = float(border.max(axis=1).mean() - border.min(axis=1).mean())
    is_white_studio = float(mean_rgb.mean()) >= 232.0 and chroma <= 18.0
    aspect = iw / float(max(1, ih))

    if (not is_white_studio) and (1.35 <= aspect <= 2.30):
        scale = max(W / float(iw), H / float(ih))
        nw, nh = max(W, int(round(iw * scale))), max(H, int(round(ih * scale)))
        resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - W) // 2, (nh - H) // 2
        resized.crop((left, top, left + W, top + H)).save(out_path, quality=94)
        return

    if is_white_studio:
        p92 = np.percentile(border, 92, axis=0)
        bg_col = (255, 255, 255) if float(p92.mean()) >= 246.0 else tuple(int(np.clip(round(v), 0, 255)) for v in p92)
        canvas = Image.new("RGB", (W, H), bg_col)
        scale = min((W * 0.94) / float(iw), (H * 0.80) / float(ih))
        fg = im.resize((max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))), Image.Resampling.LANCZOS)
        fx = (W - fg.width) // 2
        fy = max(32, (H - 115 - fg.height) // 2 + 8)
        canvas.paste(fg, (fx, fy))
        canvas.save(out_path, quality=94)
        return

    bg_scale = max(W / float(iw), H / float(ih))
    bw, bh = max(W, int(round(iw * bg_scale))), max(H, int(round(ih * bg_scale)))
    bg = im.resize((bw, bh), Image.Resampling.BILINEAR)
    bg = bg.crop(((bw - W) // 2, (bh - H) // 2, (bw - W) // 2 + W, (bh - H) // 2 + H))
    bg = bg.filter(ImageFilter.GaussianBlur(radius=32))
    bg_arr = np.asarray(bg, dtype=np.float32) * 0.62
    canvas = Image.fromarray(np.clip(bg_arr, 0, 255).astype(np.uint8))
    scale = min((W * 0.95) / float(iw), (H * 0.95) / float(ih))
    fg = im.resize((max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))), Image.Resampling.LANCZOS)
    canvas.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    canvas.save(out_path, quality=94)


def make_channel_product_stage(src_img: Path, prod: dict | None, theme: dict, out_path: Path, show_card: bool = True):
    """Pure full-screen product framing (no studio template, shelf, pedestal, or side box)."""
    _render_fullscreen_photo(src_img, out_path)


def make_chapter_progress_png(active_rank: int, theme: dict, out_png: Path):
    """Minimalist top-right rank pill (5 4 3 2 1) shown briefly (2.6s) after each bumper."""
    acc = theme["accent"]
    acc2 = theme["accent2"]
    cstyle = theme.get("card_style", "default")
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f_p = load_font(17, "black")
    items = [(5, "5"), (4, "4"), (3, "3"), (2, "2"), (1, "1")]
    x1 = W - 48
    y0, y1 = 26, 66
    step = 42
    total_w = 24 + step * 5
    x0 = x1 - total_w

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0 - 2, y0 + 4, x1 + 3, y1 + 6], radius=20 if cstyle in ("luxury_glass", "editorial_trust") else 6, fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(img)

    if cstyle == "editorial_trust":
        d.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=(250, 250, 246, 246), outline=(21, 128, 61, 165), width=2)
    elif cstyle == "luxury_glass":
        d.rounded_rectangle([x0, y0, x1, y1], radius=20, fill=(9, 20, 20, 224), outline=(*acc, 145), width=2)
    elif cstyle == "cyber_hud":
        d.rounded_rectangle([x0, y0, x1, y1], radius=5, fill=(8, 13, 24, 228), outline=(*acc, 140), width=1)
        for bx, by, sx, sy in [(x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)]:
            d.line([(bx, by), (bx + sx * 9, by)], fill=(*acc, 245), width=2)
            d.line([(bx, by), (bx, by + sy * 9)], fill=(*acc, 245), width=2)
    elif cstyle == "industrial_spec":
        d.polygon([(x0 + 9, y0), (x1, y0), (x1, y1 - 8), (x1 - 9, y1), (x0, y1), (x0, y0 + 8)], fill=(12, 16, 22, 240), outline=(*acc, 185))
    else:
        d.rounded_rectangle([x0, y0, x1, y1], radius=18, fill=(9, 15, 26, 232), outline=(*acc, 150), width=2)

    cx = x0 + 14
    for rk, lbl in items:
        bw = 34
        bb = d.textbbox((0, 0), lbl, font=f_p)
        tx = cx + (bw - (bb[2] - bb[0])) // 2 - bb[0]
        ty = y0 + ((y1 - y0) - (bb[3] - bb[1])) // 2 - bb[1]
        if rk == active_rank:
            fill_c = (21, 128, 61, 255) if cstyle == "editorial_trust" else (*acc, 255)
            tcol = (255, 255, 255, 255) if cstyle == "editorial_trust" else (8, 12, 18, 255)
            rad = 14 if cstyle == "luxury_glass" else (3 if cstyle in ("cyber_hud", "industrial_spec") else 8)
            d.rounded_rectangle([cx, y0 + 6, cx + bw, y1 - 6], radius=rad, fill=fill_c)
        elif rk < active_rank:
            tcol = (180, 83, 9, 255) if (cstyle == "editorial_trust" and rk == 1) else ((20, 83, 45, 220) if cstyle == "editorial_trust" else ((*acc2, 240) if rk == 1 else (203, 213, 225, 220)))
        else:
            tcol = (156, 163, 175, 210) if cstyle == "editorial_trust" else (100, 116, 139, 195)
        d.text((tx, ty), lbl, font=f_p, fill=tcol)
        cx += step
    img.save(out_png)
    return


def get_channel_emblem_tile(theme: dict, tile_size: int = 170) -> Image.Image:
    acc = theme["accent"]
    acc2 = theme["accent2"]
    lp = theme.get("logo_path")
    if lp and Path(lp).exists():
        im = Image.open(lp).convert("RGBA")
        m = int(im.width * 0.10)
        im = im.crop((m, m, im.width - m, im.height - m)).resize((tile_size, tile_size), Image.Resampling.LANCZOS)
    else:
        S = tile_size * 2
        im2 = Image.new("RGBA", (S, S), (*theme["dark_bg"], 255))
        d = ImageDraw.Draw(im2)
        d.rounded_rectangle([14, 14, S - 14, S - 14], radius=52, fill=(14, 28, 22, 255), outline=(*acc, 255), width=8)
        d.ellipse([44, 44, S - 44, S - 44], outline=(*acc2, 210), width=6)
        f_m = load_font(int(S * 0.36), "black")
        txt = theme["monogram"]
        bb = d.textbbox((0, 0), txt, font=f_m)
        d.text(((S - (bb[2] - bb[0])) // 2 - bb[0], (S - (bb[3] - bb[1])) // 2 - bb[1] - 4), txt, font=f_m, fill=(248, 250, 252, 255))
        im = im2.resize((tile_size, tile_size), Image.Resampling.LANCZOS)

    out = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
    mask = Image.new("L", (tile_size, tile_size), 0)
    rad = max(18, tile_size // 6)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, tile_size - 1, tile_size - 1], radius=rad, fill=255)
    out.paste(im, (0, 0), mask)
    ImageDraw.Draw(out).rounded_rectangle([1, 1, tile_size - 2, tile_size - 2], radius=rad, outline=(*acc, 225), width=3)
    return out


def ensure_channel_intro_stinger(channel: str, theme: dict, log_file) -> Path:
    tpl_dir = Path("templates")
    tpl_dir.mkdir(exist_ok=True)
    out_mp4 = tpl_dir / f"{channel}_intro_stinger_v2.mp4"
    if out_mp4.exists() and out_mp4.stat().st_size > 25_000:
        return out_mp4

    dur = 2.2
    frames = int(round(dur * FPS))
    acc = theme["accent"]
    acc2 = theme["accent2"]
    dbg = theme["dark_bg"]

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g1 = np.exp(-(((xx - W * 0.38) / 480) ** 2 + ((yy - H * 0.50) / 310) ** 2))
    g2 = np.exp(-(((xx - W * 0.65) / 520) ** 2 + ((yy - H * 0.50) / 320) ** 2))
    bg_arr = np.zeros((H, W, 3), dtype=np.float32)
    for c in range(3):
        bg_arr[..., c] = dbg[c] + g1 * (acc[c] * 0.24) + g2 * (acc2[c] * 0.20)
    dots = ((xx.astype(int) % 36 == 0) & (yy.astype(int) % 36 == 0)).astype(np.float32)
    bg_arr += dots[..., None] * (np.array(acc, dtype=np.float32) * 0.14)
    base_bg = Image.fromarray(np.clip(bg_arr, 0, 255).astype(np.uint8)).convert("RGBA")

    cw, ch_h = 1220, 260
    console = Image.new("RGBA", (cw, ch_h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(console)
    cd.rounded_rectangle([0, 0, cw - 1, ch_h - 1], radius=32, fill=(10, 15, 26, 225), outline=(*acc, 175), width=3)
    cd.rounded_rectangle([4, 4, cw - 5, ch_h - 5], radius=29, outline=(255, 255, 255, 28), width=1)

    tile = get_channel_emblem_tile(theme, tile_size=184)
    console.paste(tile, (42, (ch_h - 184) // 2), tile)
    cd.line([(260, 44), (260, ch_h - 44)], fill=(*acc, 85), width=2)

    f_eye = load_font(20, "bold")
    f_main = load_font(86, "black")
    f_badge = load_font(54, "black")

    tx = 296
    cd.rounded_rectangle([tx, 42, tx + 610, 76], radius=17, fill=(*acc, 34), outline=(*acc, 160), width=2)
    cd.ellipse([tx + 13, 53, tx + 23, 63], fill=(*acc, 255))
    cd.text((tx + 34, 45), fit_text(cd, theme["eyebrow"], f_eye, 560), font=f_eye, fill=(226, 232, 240, 255))

    cd.text((tx, 84), theme["brand_main"], font=f_main, fill=(248, 250, 252, 255))
    mb = cd.textbbox((tx, 84), theme["brand_main"], font=f_main)
    bx1 = mb[2] + 20
    bb_b = cd.textbbox((0, 0), theme["brand_badge"], font=f_badge)
    bw = (bb_b[2] - bb_b[0]) + 40
    by1, by2 = 104, 178
    cd.rounded_rectangle([bx1, by1, bx1 + bw, by2], radius=16, fill=(*acc, 255), outline=(255, 255, 255, 180), width=2)
    cd.text((bx1 + 20 - bb_b[0], by1 + (74 - (bb_b[3] - bb_b[1])) // 2 - bb_b[1]), theme["brand_badge"], font=f_badge, fill=(8, 12, 20, 255))

    f_sub = load_font(23, "regular")
    cd.text((tx, 196), "DATA-DRIVEN TOP 5 RANKINGS  •  HONEST BUY / SKIP VERDICTS", font=f_sub, fill=(165, 180, 198, 245))

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-an", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_mp4),
        ],
        stdin=subprocess.PIPE, stdout=log_file, stderr=log_file,
    )

    denom = max(1, frames - 1)
    for i in range(frames):
        t = i / denom
        e = ease_out_back(min(1.0, t / 0.42))
        alpha_mul = min(1.0, t / 0.22)
        frame = base_bg.copy()

        sc = max(0.75, 0.86 + 0.14 * e)
        sw, sh = int(cw * sc), int(ch_h * sc)
        c_scaled = console.resize((sw, sh), Image.Resampling.BILINEAR)
        if alpha_mul < 0.999:
            r_c, g_c, b_c, a_c = c_scaled.split()
            a_c = a_c.point(lambda p: int(p * alpha_mul))
            c_scaled = Image.merge("RGBA", (r_c, g_c, b_c, a_c))

        px = (W - sw) // 2
        py = (H - sh) // 2 + int((1.0 - min(1.0, t / 0.35)) * 36)
        frame.paste(c_scaled, (px, py), c_scaled)

        bar_e = ease_out_cubic(max(0.0, min(1.0, (t - 0.15) / 0.65)))
        if bar_e > 0.02:
            bd = ImageDraw.Draw(frame)
            bw_cur = int(520 * bar_e)
            bd.rounded_rectangle(
                [W // 2 - bw_cur // 2, (H + ch_h) // 2 + 26, W // 2 + bw_cur // 2, (H + ch_h) // 2 + 34],
                radius=4,
                fill=(*acc, 235),
            )

        bgr = cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2BGR)
        proc.stdin.write(bgr.tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"Failed to render channel intro stinger: {out_mp4}")
    return out_mp4


def make_intro_banner(title_text: str, niche: str, theme: dict, out_png: Path):
    acc = theme["accent"]
    acc2 = theme["accent2"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    bx1, by1, bx2, by2 = 190, 46, W - 190, 316
    sd.rounded_rectangle([bx1 - 12, by1 + 10, bx2 + 12, by2 + 18], radius=34, fill=(0, 0, 0, 205))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(22)))

    # Solid-rich dark obsidian card backing (alpha=248 prevents ANY product pixels bleeding through)
    img = alpha_rounded_rect(img, [bx1, by1, bx2, by2], radius=30, fill=(9, 14, 24, 248), outline=(*acc, 210), width=3)
    img = alpha_rounded_rect(img, [bx1 + 5, by1 + 5, bx2 - 5, by2 - 5], radius=26, fill=(0, 0, 0, 0), outline=(255, 255, 255, 36), width=1)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([bx1, by1 + 36, bx1 + 12, by2 - 36], radius=6, fill=(*acc, 255))
    draw.rounded_rectangle([bx2 - 12, by1 + 36, bx2, by2 - 36], radius=6, fill=(*acc2, 255))

    f_eye = load_font(23, "bold")
    eye = f"{theme['brand_main']} {theme['brand_badge']}  •  BUYER'S RANKING"
    eb = draw.textbbox((0, 0), eye, font=f_eye)
    ew = (eb[2] - eb[0]) + 64
    ex1 = (W - ew) // 2
    img = alpha_rounded_rect(img, [ex1, by1 + 26, ex1 + ew, by1 + 70], radius=22, fill=(*acc, 52), outline=(*acc, 210), width=2)
    draw = ImageDraw.Draw(img)
    draw_star(draw, ex1 + 24, by1 + 48, 9, (*acc2, 255))
    draw.text((ex1 + 42, by1 + 32), eye, font=f_eye, fill=(241, 245, 249, 255))

    clean_title = title_text.split("|")[0].replace("(2026)", "").replace("on Amazon", "").strip().upper()
    f_main = load_font(62, "black")
    if draw.textbbox((0, 0), clean_title, font=f_main)[2] > (bx2 - bx1 - 110):
        f_main = load_font(50, "black")
    clean_title = fit_text(draw, clean_title, f_main, bx2 - bx1 - 100)
    tb = draw.textbbox((0, 0), clean_title, font=f_main)
    draw.text(((W - (tb[2] - tb[0])) // 2 - tb[0], by1 + 88), clean_title, font=f_main, fill=(255, 255, 255, 255))

    f_sub = load_font(25, "bold")
    sub = "REAL SPECS COMPARED  •  VERIFIED BUYER CONSENSUS & BUY / SKIP VERDICTS"
    sb = draw.textbbox((0, 0), sub, font=f_sub)
    sw = (sb[2] - sb[0]) + 56
    sx1 = (W - sw) // 2
    draw.rounded_rectangle([sx1, by1 + 190, sx1 + sw, by1 + 240], radius=14, fill=(*acc, 255))
    draw.text((sx1 + 28, by1 + 198), sub, font=f_sub, fill=(8, 13, 22, 255))

    img.save(out_png)


def build_ring_emblem_rgba(rank: int, theme: dict, rot_deg: float, sweep_frac: float) -> Image.Image:
    S = 760
    cx = cy = S // 2
    acc = theme["accent"]
    acc2 = theme["accent2"]
    r_style = theme["ring_style"]

    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([110, 110, S - 110, S - 110], fill=(*acc, 90))
    im = Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(38)))
    d = ImageDraw.Draw(im)

    if r_style == "cnc_gear":
        pts = make_gear_polygon(cx, cy, r_outer=318, r_root=270, teeth=12, rot_rad=math.radians(rot_deg))
        d.polygon(pts, fill=(64, 73, 88, 245), outline=(226, 232, 240, 220), width=5)
        d.ellipse([cx - 232, cy - 232, cx + 232, cy + 232], fill=(12, 16, 24, 248), outline=(180, 192, 208, 200), width=6)
    elif r_style == "cyber_hud":
        d.ellipse([cx - 306, cy - 306, cx + 306, cy + 306], outline=(*acc2, 110), width=6)
        for k in range(36):
            ang = math.radians(k * 10 + rot_deg)
            r1 = 278 if k % 3 == 0 else 286
            r2 = 302
            col = (*acc, 230) if k % 3 == 0 else (148, 163, 184, 130)
            d.line(
                [(cx + r1 * math.cos(ang), cy + r1 * math.sin(ang)), (cx + r2 * math.cos(ang), cy + r2 * math.sin(ang))],
                fill=col,
                width=6 if k % 3 == 0 else 3,
            )
        d.ellipse([cx - 246, cy - 246, cx + 246, cy + 246], fill=(9, 15, 28, 246), outline=(*acc, 120), width=4)
    elif r_style == "laurel_gold":
        d.ellipse([cx - 308, cy - 308, cx + 308, cy + 308], outline=(*acc2, 195), width=8)
        for k in range(16):
            ang = math.radians(k * 22.5 - rot_deg * 0.8)
            px, py = cx + 308 * math.cos(ang), cy + 308 * math.sin(ang)
            d.ellipse([px - 9, py - 9, px + 9, py + 9], fill=(*acc2, 245))
        d.ellipse([cx - 252, cy - 252, cx + 252, cy + 252], fill=(10, 22, 16, 246), outline=(*acc, 160), width=6)
    else:
        d.ellipse([cx - 310, cy - 310, cx + 310, cy + 310], outline=(*acc2, 135), width=6)
        d.arc([cx - 292, cy - 292, cx + 292, cy + 292], start=rot_deg, end=rot_deg + 115, fill=(*acc, 230), width=12)
        d.arc([cx - 292, cy - 292, cx + 292, cy + 292], start=rot_deg + 180, end=rot_deg + 295, fill=(*acc2, 230), width=12)
        d.ellipse([cx - 248, cy - 248, cx + 248, cy + 248], fill=(9, 20, 20, 246), outline=(255, 255, 255, 65), width=4)

    end_ang = -90 + 360.0 * max(0.02, min(1.0, sweep_frac))
    d.ellipse([cx - 206, cy - 206, cx + 206, cy + 206], outline=(255, 255, 255, 32), width=18)
    d.arc([cx - 206, cy - 206, cx + 206, cy + 206], start=-90, end=end_ang, fill=(*acc, 255), width=20)

    f_lbl = load_font(38, "bold")
    lb = d.textbbox((0, 0), "RANK", font=f_lbl)
    d.text((cx - (lb[2] - lb[0]) // 2, cy - 146), "RANK", font=f_lbl, fill=(*acc, 245))

    f_num = load_font(215, "black")
    ntxt = f"#{rank}"
    nb = d.textbbox((0, 0), ntxt, font=f_num)
    nw, nh = nb[2] - nb[0], nb[3] - nb[1]
    d.text((cx - nw // 2 - nb[0], cy - nh // 2 - nb[1] + 22), ntxt, font=f_num, fill=(248, 250, 252, 255))

    return im.resize((380, 380), Image.Resampling.LANCZOS)


def build_reveal_card_rgba(prod: dict, theme: dict) -> Image.Image:
    cw, ch_h = 1120, 360
    acc = theme["accent"]
    acc2 = theme["accent2"]

    card = Image.new("RGBA", (cw, ch_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([0, 0, cw - 1, ch_h - 1], radius=30, fill=(10, 15, 26, 224), outline=(*acc, 185), width=3)
    d.rounded_rectangle([4, 4, cw - 5, ch_h - 5], radius=27, outline=(255, 255, 255, 28), width=1)
    d.rounded_rectangle([0, 42, 12, ch_h - 42], radius=6, fill=(*acc, 255))

    f_aw = load_font(24, "bold")
    badge_txt = prod.get("badge", f"TOP #{prod['rank']} PICK").upper()
    ab = d.textbbox((0, 0), badge_txt, font=f_aw)
    aw = (ab[2] - ab[0]) + 68
    d.rounded_rectangle([44, 38, 44 + aw, 86], radius=24, fill=(*acc, 245))
    draw_star(d, 70, 62, 10, (8, 13, 22, 255))
    d.text((90, 46), badge_txt, font=f_aw, fill=(8, 13, 22, 255))

    rating = str(prod.get("rating", "4.7"))
    r_txt = f"{rating} / 5.0 AMAZON RATING"
    rb = d.textbbox((0, 0), r_txt, font=f_aw)
    rw = (rb[2] - rb[0]) + 66
    rx1 = 44 + aw + 18
    if rx1 + rw < cw - 36:
        d.rounded_rectangle([rx1, 38, rx1 + rw, 86], radius=24, fill=(250, 204, 21, 32), outline=(250, 204, 21, 185), width=2)
        draw_star(d, rx1 + 26, 62, 10, (250, 204, 21, 255))
        d.text((rx1 + 46, 46), r_txt, font=f_aw, fill=(254, 240, 138, 255))

    f_name = load_font(56, "black")
    pname = prod.get("short_name") or prod.get("name", f"Product #{prod['rank']}")
    if d.textbbox((0, 0), pname, font=f_name)[2] > cw - 96:
        f_name = load_font(46, "black")
    pname = fit_text(d, pname, f_name, cw - 96)
    d.text((44, 114), pname, font=f_name, fill=(255, 255, 255, 255))

    d.line([(44, 206), (cw - 48, 206)], fill=(*acc, 75), width=2)
    f_sp = load_font(28, "bold")
    specs = fit_text(d, prod.get("key_specs") or prod.get("specs", ""), f_sp, cw - 96)
    d.text((44, 226), specs, font=f_sp, fill=(226, 232, 240, 250))

    pros = prod.get("pros") or []
    if pros:
        f_pro = load_font(24, "regular")
        ptxt = fit_text(d, f"KEY STRENGTH:  {pros[0]}", f_pro, cw - 125)
        d.ellipse([46, 294, 62, 310], fill=(*acc2, 255))
        d.text((74, 286), ptxt, font=f_pro, fill=(148, 163, 184, 245))

    return card


def render_animated_rank_bumper(prod: dict, hero_img_path: Path | None, theme: dict, dur: float, out_mp4: Path, log_file):
    frames = max(1, int(round(dur * FPS)))
    acc = theme["accent"]
    acc2 = theme["accent2"]
    dbg = theme["dark_bg"]

    if hero_img_path and hero_img_path.exists():
        src = Image.open(hero_img_path).convert("RGB").resize((W, H), Image.Resampling.BILINEAR)
        blur = src.filter(ImageFilter.GaussianBlur(radius=30))
        arr = np.asarray(blur, dtype=np.float32) * 0.26
    else:
        arr = np.zeros((H, W, 3), dtype=np.float32)

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g_left = np.exp(-(((xx - 360) / 420) ** 2 + ((yy - 540) / 340) ** 2))
    g_right = np.exp(-(((xx - 1250) / 620) ** 2 + ((yy - 540) / 360) ** 2))
    for c in range(3):
        arr[..., c] += dbg[c] * 0.75 + g_left * (acc[c] * 0.28) + g_right * (acc2[c] * 0.18)
    bg_bgr_base = cv2.cvtColor(np.clip(arr, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)

    card_rgba = build_reveal_card_rgba(prod, theme)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-an", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_mp4),
        ],
        stdin=subprocess.PIPE, stdout=log_file, stderr=log_file,
    )

    denom = max(1, frames - 1)
    ring_base = build_ring_emblem_rgba(prod["rank"], theme, rot_deg=0.0, sweep_frac=1.0)
    bstyle = theme.get("bumper_style", "editorial_rise")
    cy_base = (H - card_rgba.height) // 2

    # Pre-build subtle cyber grid overlay once for desktech
    grid_ov = None
    if bstyle == "cyber_scan":
        grid_ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grid_ov)
        for gx in range(0, W, 64):
            gd.line([(gx, 0), (gx, H)], fill=(acc[0], acc[1], acc[2], 22), width=1)
        for gy in range(0, H, 64):
            gd.line([(0, gy), (W, gy)], fill=(acc[0], acc[1], acc[2], 18), width=1)

    for i in range(frames):
        t = i / denom
        # Subtle channel-distinct camera zoom feel
        z_amt = 0.065 if bstyle == "industrial_slam" else (0.045 if bstyle == "cyber_scan" else 0.038)
        M = cv2.getRotationMatrix2D((W / 2.0, H / 2.0), 0.0, 1.0 + z_amt * t)
        warped_bgr = cv2.warpAffine(bg_bgr_base, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        frame_pil = Image.fromarray(cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")

        if grid_ov is not None:
            frame_pil = Image.alpha_composite(frame_pil, grid_ov)

        # Channel-signature sweep bar / curtain FX
        fx = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fx)
        if bstyle == "editorial_rise":
            # Smooth diagonal emerald-gold light ribbon sweep
            sw_x = int(-320 + ease_out_cubic(min(1.0, t / 0.65)) * (W + 640))
            fd.polygon([(sw_x, 0), (sw_x + 110, 0), (sw_x - 160, H), (sw_x - 270, H)], fill=(acc2[0], acc2[1], acc2[2], 42))
            fd.polygon([(sw_x + 120, 0), (sw_x + 155, 0), (sw_x - 115, H), (sw_x - 150, H)], fill=(acc[0], acc[1], acc[2], 65))
        elif bstyle == "cyber_scan":
            # Crisp electric-cyan HUD vertical scanline + corner ticks
            sx = int(ease_out_cubic(min(1.0, t / 0.55)) * (W + 80)) - 40
            fd.rectangle([sx - 4, 0, sx + 4, H], fill=(acc[0], acc[1], acc[2], 195))
            fd.rectangle([sx - 46, 0, sx, H], fill=(acc[0], acc[1], acc[2], 36))
            # Corner HUD brackets
            bl, bw = 54, 4
            for bx, by, dx, dy in [(44, 44, 1, 1), (W - 44, 44, -1, 1), (44, H - 44, 1, -1), (W - 44, H - 44, -1, -1)]:
                fd.line([(bx, by), (bx + dx * bl, by)], fill=(acc[0], acc[1], acc[2], 190), width=bw)
                fd.line([(bx, by), (bx, by + dy * bl)], fill=(acc[0], acc[1], acc[2], 190), width=bw)
        elif bstyle == "glass_iris":
            # Soft luxury horizontal frosted aperture lines
            ap = ease_out_cubic(min(1.0, t / 0.50))
            bar_h = int((1.0 - ap) * (H * 0.42))
            if bar_h > 2:
                fd.rectangle([0, 0, W, bar_h], fill=(dbg[0], dbg[1], dbg[2], 235))
                fd.rectangle([0, H - bar_h, W, H], fill=(dbg[0], dbg[1], dbg[2], 235))
                fd.line([(0, bar_h), (W, bar_h)], fill=(acc[0], acc[1], acc[2], 180), width=3)
                fd.line([(0, H - bar_h), (W, H - bar_h)], fill=(acc[0], acc[1], acc[2], 180), width=3)
        elif bstyle == "industrial_slam":
            # High-impact slanted orange hazard chevron wipe
            sw_x = int(-420 + ease_out_cubic(min(1.0, t / 0.42)) * (W + 840))
            fd.polygon([(sw_x, 0), (sw_x + 160, 0), (sw_x - 80, H), (sw_x - 240, H)], fill=(acc[0], acc[1], acc[2], 110))
            fd.polygon([(sw_x + 180, 0), (sw_x + 225, 0), (sw_x - 15, H), (sw_x - 60, H)], fill=(acc2[0], acc2[1], acc2[2], 140))
            # Top & bottom crisp industrial accent rails
            fd.rectangle([0, 0, W, 10], fill=(acc[0], acc[1], acc[2], 230))
            fd.rectangle([0, H - 10, W, H], fill=(acc[0], acc[1], acc[2], 230))
        frame_pil = Image.alpha_composite(frame_pil, fx)

        # Channel-distinct ring entrance & rotation
        if bstyle == "industrial_slam":
            e_ring = ease_out_back(min(1.0, t / 0.34))
            r_sc = max(0.60, 1.32 - 0.32 * e_ring)  # Heavy slam-down settle!
            rot = (1.0 - min(1.0, t / 0.55)) * -18.0
        elif bstyle == "cyber_scan":
            e_ring = ease_out_cubic(min(1.0, t / 0.40))
            r_sc = max(0.55, 0.78 + 0.22 * e_ring)
            rot = (1.0 - e_ring) * 14.0
        elif bstyle == "glass_iris":
            e_ring = ease_out_cubic(min(1.0, t / 0.52))
            r_sc = max(0.65, 0.86 + 0.14 * e_ring)
            rot = 0.0
        else:
            e_ring = ease_out_back(min(1.0, t / 0.45))
            r_sc = max(0.55, 0.72 + 0.28 * e_ring)
            rot = (1.0 - min(1.0, t / 0.45)) * -10.0

        ring_use = ring_base.rotate(rot, resample=Image.Resampling.BICUBIC) if abs(rot) > 0.2 else ring_base
        rw_s = int(380 * r_sc)
        ring_scaled = ring_use.resize((rw_s, rw_s), Image.Resampling.BILINEAR)
        rx = 345 - rw_s // 2
        ry = H // 2 - rw_s // 2
        frame_pil.paste(ring_scaled, (rx, ry), ring_scaled)

        # Channel-distinct reveal card glide
        if t > 0.06:
            tc = min(1.0, (t - 0.06) / 0.38)
            ec = ease_out_cubic(tc)
            if bstyle == "editorial_rise":
                cx_pos = 610
                cy_pos = int(cy_base + (1.0 - ec) * 110)
            elif bstyle == "glass_iris":
                cx_pos = int(610 + (1.0 - ec) * 80)
                cy_pos = int(cy_base + (1.0 - ec) * 28)
            elif bstyle == "industrial_slam":
                cx_pos = int(610 + (1.0 - ease_out_back(tc)) * 210)
                cy_pos = cy_base
            else:
                cx_pos = int(610 + (1.0 - ec) * 165)
                cy_pos = cy_base
            # Smooth fade-in alpha so card never pops sharply
            if tc < 0.55:
                ca = card_rgba.copy()
                alpha_ch = ca.split()[3].point(lambda p: int(p * min(1.0, tc / 0.45)))
                ca.putalpha(alpha_ch)
                frame_pil.paste(ca, (cx_pos, cy_pos), ca)
            else:
                frame_pil.paste(card_rgba, (cx_pos, cy_pos), card_rgba)

        # Brief clean exit fade in final 12% so handoff to product B-roll is silky smooth
        if t > 0.88:
            fade_t = min(1.0, (t - 0.88) / 0.12)
            ov_a = int(fade_t * 110)
            frame_pil = Image.alpha_composite(frame_pil, Image.new("RGBA", (W, H), (dbg[0], dbg[1], dbg[2], ov_a)))

        out_bgr = cv2.cvtColor(np.asarray(frame_pil.convert("RGB")), cv2.COLOR_RGB2BGR)
        proc.stdin.write(out_bgr.tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"Rank bumper pipe failed: {out_mp4}")


def _micro_phrase(text: str, max_words: int = 7, max_chars: int = 48) -> str:
    """Trim verbose review copy into a clean, complete minimalist phrase without mid-thought cuts."""
    t = re.sub(r"\s+", " ", (text or "").strip().strip('"\'“”'))
    if not t:
        return ""
    for prefix in (
        r"^(?:you\s+(?:just\s+|only\s+|mainly\s+)?want(?:\s+a|\s+an|\s+the)?\s+)",
        r"^(?:you\s+(?:just\s+|only\s+|mainly\s+)?(?:need|prefer|run|have)\s+)",
        r"^(?:you\s+(?:mainly\s+)?(?=\w+))",
        r"^(?:buyers\s+rave\s+about(?:\s+the)?\s+)",
        r"^(?:nearly|over)\s+[\d,]+\+?\s+(?:amazon\s+)?(?:buyers|reviewers|diyers|fans|owners)\s+(?:say|love|call|praise)\s+",
        r"^(?:buyers|owners|reviewers)\s+(?:say|love|praise|call)\s+",
    ):
        t2 = re.sub(prefix, "", t, flags=re.I).strip()
        if t2 and len(t2) < len(t):
            t = t2
            break
    t = re.sub(r"\b(?:or\s+more|or\s+higher|at\s+once|per\s+charge|long\s+term)\s*$", "", t, flags=re.I).strip(" .,;:-")
    # Prefer crisp complete clause before semicolon/em-dash/where/when if whole string is too long
    if len(t) > max_chars or len(t.split()) > max_words:
        for pat in (r"[;—–]", r"\s+(?:where|when|because|while|instead\s+of|that\s+handles|strictly\s+under|plus\s+the)\b", r"\s+or\s+"):
            parts = re.split(pat, t, maxsplit=1, flags=re.I)
            cand = parts[0].strip(" .,;:-")
            if cand and 3 <= len(cand.split()) <= max_words and len(cand) <= max_chars:
                t = cand
                break
    words = t.split()
    if len(words) > max_words:
        words = words[:max_words]
        while len(words) > 3 and words[-1].lower().rstrip(".,;:") in (
            "a", "an", "the", "to", "for", "of", "in", "on", "with", "and", "or", "if",
            "that", "as", "by", "at", "most", "more", "than", "strictly", "very",
            "down", "up", "out", "into", "from", "over", "under", "through", "between",
        ):
            words.pop()
        t = " ".join(words).rstrip(".,;:-")
    if len(t) > max_chars:
        t = t[:max_chars].rsplit(" ", 1)[0].rstrip(".,;:-")
        words = t.split()
        while len(words) > 3 and words[-1].lower() in (
            "a", "an", "the", "to", "for", "of", "in", "on", "with", "and", "or", "if", "at", "down", "up", "out", "into", "from",
        ):
            words.pop()
        t = " ".join(words).rstrip(".,;:-")
    # Drop trailing dangling adjective fragment after comma if first clause already stands cleanly
    if "," in t and len(t.split(",")[0].strip().split()) >= 3 and len(t.split(",")[-1].strip().split()) == 1:
        t = ",".join(t.split(",")[:-1]).rstrip(".,;:-")
    return (t[0].upper() + t[1:]) if t else ""


def _draw_channel_card_shell(img: Image.Image, box: tuple[int, int, int, int], theme: dict) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """Render each channel's clean signature card surface (shadow + fill + minimal accent)."""
    x0, y0, x1, y1 = box
    acc = theme["accent"]
    acc2 = theme["accent2"]
    cstyle = theme.get("card_style", "default")
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rad = 41 if cstyle == "luxury_glass" else (14 if cstyle == "editorial_trust" else (6 if cstyle == "cyber_hud" else 16))
    if cstyle == "industrial_spec":
        cut = 16
        ImageDraw.Draw(sh).polygon([(x0, y0 + 6), (x1 + 5, y0 + 6), (x1 + 5, y1 - cut + 8), (x1 - cut + 5, y1 + 8), (x0, y1 + 8)], fill=(0, 0, 0, 175))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(11)))
        d = ImageDraw.Draw(img)
        d.polygon([(x0, y0), (x1, y0), (x1, y1 - cut), (x1 - cut, y1), (x0, y1)], fill=(12, 16, 24, 238), outline=(*acc, 200))
        d.rectangle([x0, y0, x0 + 8, y1], fill=(*acc, 255))
        return img, d
    ImageDraw.Draw(sh).rounded_rectangle([x0 - 3, y0 + 6, x1 + 4, y1 + 9], radius=rad, fill=(0, 0, 0, 130 if cstyle == "editorial_trust" else 165))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(11)))
    d = ImageDraw.Draw(img)
    if cstyle == "editorial_trust":
        d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=(250, 250, 246, 248), outline=(21, 128, 61, 140), width=2)
        d.rounded_rectangle([x0 + 5, y0 + 13, x0 + 13, y1 - 13], radius=4, fill=(*acc2, 255))
    elif cstyle == "luxury_glass":
        d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=(9, 20, 20, 228), outline=(*acc, 155), width=2)
        d.line([(x0 + 30, y0 + 3), (x1 - 30, y0 + 3)], fill=(255, 255, 255, 60), width=1)
    elif cstyle == "cyber_hud":
        d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=(8, 13, 24, 232), outline=(*acc, 140), width=2)
        for bx, by, sx, sy in [(x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)]:
            d.line([(bx, by), (bx + sx * 16, by)], fill=(*acc, 255), width=3)
            d.line([(bx, by), (bx, by + sy * 16)], fill=(*acc, 255), width=3)
    else:
        d.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=(9, 15, 26, 234), outline=(*acc, 180), width=2)
    return img, d


def make_lower_third_png(prod: dict, theme: dict, out_png: Path):
    """Simple clean bottom-left name ribbon pill (~50px tall, crisp bold text on solid accent box)."""
    acc = theme["accent"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f_lbl = load_font(27, "black")
    name = (prod.get("short_name") or prod.get("name", "")).strip()
    txt = f"#{prod['rank']}  {name}"
    bb = d.textbbox((0, 0), txt, font=f_lbl)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    x0, y1 = 48, H - 46
    x1 = x0 + tw + 44
    y0 = y1 - 52
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0 - 2, y0 + 4, x1 + 4, y1 + 6], radius=8, fill=(0, 0, 0, 140))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(img)
    # High-contrast solid pill colors (razor-sharp white text on BOTH white studio & dark video frames)
    pill_map = {
        "editorial_trust": (21, 128, 61),
        "cyber_hud":       (2, 132, 199),
        "luxury_glass":    (13, 148, 136),
        "industrial_spec": (234, 88, 12),
    }
    pcol = pill_map.get(theme.get("card_style", ""), acc)
    d.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=(*pcol, 248))
    d.text((x0 + 22 - bb[0], y0 + ((y1 - y0) - th) // 2 - bb[1]), txt, font=f_lbl, fill=(255, 255, 255, 255))
    img.save(out_png)


def make_simple_pill_png(label: str, theme: dict, out_png: Path):
    """Tiny bottom-left CTA ribbon pill ('LINKS IN THE DESCRIPTION', shown briefly at end of intro)."""
    acc = theme["accent"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f_lbl = load_font(23, "black")
    bb = d.textbbox((0, 0), label, font=f_lbl)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    x0, y1 = 48, H - 46
    x1, y0 = x0 + tw + 40, y1 - 46
    pill_map = {
        "editorial_trust": (21, 128, 61),
        "cyber_hud":       (2, 132, 199),
        "luxury_glass":    (13, 148, 136),
        "industrial_spec": (234, 88, 12),
    }
    pcol = pill_map.get(theme.get("card_style", ""), acc)
    d.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=(*pcol, 246))
    d.text((x0 + 20 - bb[0], y0 + ((y1 - y0) - th) // 2 - bb[1]), label, font=f_lbl, fill=(255, 255, 255, 255))
    img.save(out_png)


def make_simple_intro_title_png(title_text: str, out_png: Path):
    """Clean borderless centered white title with soft shadow over full-screen intro footage (zero box)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f_t = load_font(62, "black")
    clean = fit_text(d, title_text, f_t, W - 220)
    bb = d.textbbox((0, 0), clean, font=f_t)
    tx = (W - (bb[2] - bb[0])) // 2 - bb[0]
    ty = (H - (bb[3] - bb[1])) // 2 - bb[1]
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((tx, ty + 4), clean, font=f_t, fill=(0, 0, 0, 210))
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(img).text((tx, ty), clean, font=f_t, fill=(255, 255, 255, 255))
    img.save(out_png)


def make_buyer_consensus_png(prod: dict, theme: dict, out_png: Path):
    """Minimalist 2-line centered buyer score pill: Rating/Reviews + 1 micro highlight (3.5s dwell)."""
    import math
    acc = theme["accent"]
    acc2 = theme["accent2"]
    cstyle = theme.get("card_style", "default")
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    probe_d = ImageDraw.Draw(img)

    rating_s = str(prod.get("rating", "4.5"))
    try:
        rating_f = max(0.0, min(5.0, float(rating_s)))
    except Exception:
        rating_f = 4.5
    rating_count = str(prod.get("rating_count", "")).strip()
    hdr = f"{rating_s} / 5.0" + (f"  •  {rating_count} REVIEWS" if rating_count else "")
    pros = prod.get("pros") or []
    raw_hl = prod.get("review_quote") or (pros[0] if pros else "")
    micro_hl = _micro_phrase(raw_hl, max_words=10, max_chars=66) or "High buyer satisfaction"

    f_hd = load_font(22, "black")
    f_tx = load_font(24, "bold")
    hdr_w = probe_d.textbbox((0, 0), hdr, font=f_hd)[2]
    tx_w = probe_d.textbbox((0, 0), micro_hl, font=f_tx)[2]
    cw = min(1160, max(540, max(hdr_w + 250, tx_w + 112)))
    y0, y1 = H - 158, H - 52  # 106px sleek card (922..1028)
    x0 = (W - cw) // 2
    x1 = x0 + cw

    img, draw = _draw_channel_card_shell(img, (x0, y0, x1, y1), theme)
    is_light = cstyle == "editorial_trust"
    pad_l = x0 + (34 if cstyle in ("editorial_trust", "industrial_spec") else 30)
    hdr_col = (21, 128, 61, 255) if is_light else ((*acc2, 255) if cstyle == "industrial_spec" else (*acc, 255))
    tx_col = (15, 23, 42, 255) if is_light else (241, 245, 249, 255)
    draw.text((pad_l, y0 + 18), hdr, font=f_hd, fill=hdr_col)

    # Channel-distinct compact rating meter on right of row 1
    if cstyle == "cyber_hud":
        bx0, by0 = x1 - 178, y0 + 21
        for bi in range(5):
            sx_b = bx0 + bi * 30
            draw.rectangle([sx_b, by0, sx_b + 24, by0 + 14], fill=(30, 41, 59, 255), outline=(*acc, 120), width=1)
            frac = max(0.0, min(1.0, rating_f - bi))
            if frac > 0:
                draw.rectangle([sx_b + 2, by0 + 2, sx_b + 2 + int(20 * frac), by0 + 12], fill=(*acc, 255))
    elif cstyle == "industrial_spec":
        bx0, by0, bx1, by1 = x1 - 178, y0 + 22, x1 - 28, y0 + 36
        draw.rectangle([bx0, by0, bx1, by1], fill=(38, 45, 56, 255), outline=(*acc, 140), width=1)
        draw.rectangle([bx0 + 2, by0 + 2, bx0 + 2 + int((bx1 - bx0 - 4) * (rating_f / 5.0)), by1 - 2], fill=(*acc, 255))
    else:
        sx0, sy_c = x1 - 156, y0 + 29
        def _sp(cx_s, cy_s, ro=10.5, ri=4.4):
            return [(cx_s + math.cos(-math.pi / 2 + k * math.pi / 5) * (ro if k % 2 == 0 else ri),
                     cy_s + math.sin(-math.pi / 2 + k * math.pi / 5) * (ro if k % 2 == 0 else ri)) for k in range(10)]
        star_fill = (234, 179, 8, 255) if is_light else (250, 204, 21, 255)
        star_empty = (214, 211, 209, 255) if is_light else (40, 56, 56, 230)
        for bi in range(5):
            st_cx = sx0 + bi * 28
            draw.polygon(_sp(st_cx, sy_c), fill=star_empty)
            frac = max(0.0, min(1.0, rating_f - bi))
            if frac >= 0.99:
                draw.polygon(_sp(st_cx, sy_c), fill=star_fill)
            elif frac > 0.05:
                sl = Image.new("RGBA", (28, 28), (0, 0, 0, 0))
                ImageDraw.Draw(sl).polygon(_sp(14, 14), fill=star_fill)
                img.alpha_composite(sl.crop((0, 0, max(2, int(round(3 + 22 * frac))), 28)), (int(st_cx - 14), int(sy_c - 14)))
                draw = ImageDraw.Draw(img)

    div_col = (21, 128, 61, 65) if is_light else (*acc, 70)
    draw.line([(pad_l, y0 + 51), (x1 - 28, y0 + 51)], fill=div_col, width=1)
    chk_col = (21, 128, 61, 255) if is_light else (*acc, 255)
    draw_check(draw, pad_l + 10, y0 + 76, 13, chk_col)
    draw.text((pad_l + 32, y0 + 62), micro_hl, font=f_tx, fill=tx_col)
    img.save(out_png)


def make_verdict_card_png(prod: dict, theme: dict, out_png: Path):
    """Minimalist side-by-side split verdict bar: [BUY] <micro>  |  [SKIP] <micro> (3.8s dwell)."""
    acc = theme["accent"]
    cstyle = theme.get("card_style", "default")
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    probe_d = ImageDraw.Draw(img)

    pros = prod.get("pros") or ["Strong everyday value"]
    buy_short = _micro_phrase(prod.get("buy_if") or pros[0], max_words=7, max_chars=44)
    skip_short = _micro_phrase(prod.get("skip_if") or prod.get("con") or "Need different budget", max_words=7, max_chars=44)

    f_tag = load_font(20, "black")
    f_val = load_font(23, "bold")
    bw = probe_d.textbbox((0, 0), buy_short, font=f_val)[2]
    sw = probe_d.textbbox((0, 0), skip_short, font=f_val)[2]
    half_w = max(360, max(bw, sw) + 148)
    cw = min(1720, half_w * 2 + 52)
    y0, y1 = H - 130, H - 52  # 78px ultra-slim verdict bar (950..1028)
    x0 = (W - cw) // 2
    x1 = x0 + cw

    img, draw = _draw_channel_card_shell(img, (x0, y0, x1, y1), theme)
    is_light = cstyle == "editorial_trust"
    mid_x = x0 + cw // 2
    cy = (y0 + y1) // 2
    pill_rad = 22 if cstyle == "luxury_glass" else (4 if cstyle in ("cyber_hud", "industrial_spec") else 8)

    # Left: BUY chip + short text
    lx = x0 + (30 if cstyle in ("editorial_trust", "industrial_spec") else 24)
    draw.rounded_rectangle([lx, cy - 21, lx + 92, cy + 21], radius=pill_rad, fill=(21, 128, 61, 255) if is_light else (16, 185, 129, 235))
    draw_check(draw, lx + 20, cy, 12, (255, 255, 255, 255) if is_light else (6, 22, 16, 255))
    bt_b = draw.textbbox((0, 0), "BUY", font=f_tag)
    draw.text((lx + 36, cy - (bt_b[3] - bt_b[1]) // 2 - bt_b[1]), "BUY", font=f_tag, fill=(255, 255, 255, 255) if is_light else (6, 22, 16, 255))
    bb = draw.textbbox((0, 0), buy_short, font=f_val)
    draw.text((lx + 108, cy - (bb[3] - bb[1]) // 2 - bb[1]), buy_short, font=f_val, fill=(15, 23, 42, 255) if is_light else (236, 253, 245, 255))

    # Crisp vertical center divider
    draw.line([(mid_x, y0 + 18), (mid_x, y1 - 18)], fill=(21, 128, 61, 70) if is_light else (*acc, 85), width=2)

    # Right: SKIP chip + short text
    rx = mid_x + 22
    draw.rounded_rectangle([rx, cy - 21, rx + 98, cy + 21], radius=pill_rad, fill=(190, 18, 60, 255) if is_light else (239, 68, 68, 235))
    draw_cross(draw, rx + 20, cy, 10, (255, 255, 255, 255))
    st_b = draw.textbbox((0, 0), "SKIP", font=f_tag)
    draw.text((rx + 36, cy - (st_b[3] - st_b[1]) // 2 - st_b[1]), "SKIP", font=f_tag, fill=(255, 255, 255, 255))
    sb = draw.textbbox((0, 0), skip_short, font=f_val)
    draw.text((rx + 114, cy - (sb[3] - sb[1]) // 2 - sb[1]), skip_short, font=f_val, fill=(127, 29, 29, 255) if is_light else (254, 226, 226, 255))
    img.save(out_png)


def _ordered_media(pdir: Path, found: list[Path], preferred: list[str] | None) -> list[Path]:
    """Return found media ordered by optional preferred filenames (missing skipped, extras appended)."""
    if not preferred:
        return found
    by_name = {p.name: p for p in found}
    ordered: list[Path] = []
    seen: set[str] = set()
    for name in preferred:
        if name in by_name and name not in seen:
            ordered.append(by_name[name])
            seen.add(name)
    for p in found:
        if p.name not in seen:
            ordered.append(p)
    return ordered


def make_outro_card(title_text: str, products_list: list[dict], theme: dict, out_path: Path):
    """Clean full-screen #1 winner outro (zero comparison grid, zero baked-in end-screen boxes)."""
    ordered = sorted(products_list, key=lambda p: p["rank"])
    if ordered:
        pdir = Path("assets") / ordered[0]["id"]
        imgs = _ordered_media(pdir, sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png")), ordered[0].get("image_order"))
        if imgs:
            _render_fullscreen_photo(imgs[0], out_path)
            return
    Image.fromarray(np.full((H, W, 3), theme["dark_bg"], dtype=np.uint8)).save(out_path, quality=93)


def _ordered_media(pdir: Path, found: list[Path], preferred: list[str] | None) -> list[Path]:
    """Return found media ordered by optional preferred filenames (missing skipped, extras appended)."""
    if not preferred:
        return found
    by_name = {p.name: p for p in found}
    ordered: list[Path] = []
    seen: set[str] = set()
    for name in preferred:
        if name in by_name and name not in seen:
            ordered.append(by_name[name])
            seen.add(name)
    for p in found:
        if p.name not in seen:
            ordered.append(p)
    return ordered


def make_outro_card(title_text: str, products_list: list[dict], theme: dict, out_path: Path):
    """v5 5-Product Side-by-Side Comparison Matrix & Final Winner Leaderboard (zero baked-in end-screen boxes)."""
    acc = theme["accent"]
    acc2 = theme["accent2"]
    dbg = theme["dark_bg"]

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g1 = np.exp(-(((xx - W * 0.25) / 560) ** 2 + ((yy - H * 0.30) / 380) ** 2))
    g2 = np.exp(-(((xx - W * 0.78) / 560) ** 2 + ((yy - H * 0.70) / 380) ** 2))
    arr = np.zeros((H, W, 3), dtype=np.float32)
    for c in range(3):
        arr[..., c] = dbg[c] + g1 * (acc[c] * 0.22) + g2 * (acc2[c] * 0.18)
    dots = ((xx.astype(int) % 36 == 0) & (yy.astype(int) % 36 == 0)).astype(np.float32)
    arr += dots[..., None] * (np.array(acc, dtype=np.float32) * 0.12)

    canvas = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")
    d = ImageDraw.Draw(canvas)

    tile = get_channel_emblem_tile(theme, tile_size=90)
    canvas.paste(tile, (84, 48), tile)

    f_ey = load_font(21, "bold")
    f_hd = load_font(42, "black")
    d.text((196, 48), f"{theme['brand_main']} {theme['brand_badge']}  •  SIDE-BY-SIDE SPEC COMPARISON MATRIX", font=f_ey, fill=(*acc, 255))
    clean_t = fit_text(d, title_text.upper(), f_hd, W - 280)
    d.text((196, 78), clean_t, font=f_hd, fill=(255, 255, 255, 255))

    # 5-Row Horizontal Comparison Table (#1 at top down to #5 so buyers pause & compare!)
    ordered = sorted(products_list, key=lambda p: p["rank"])
    tx0, tx1 = 84, W - 84
    hy0, hy1 = 156, 204
    d.rounded_rectangle([tx0, hy0, tx1, hy1], radius=12, fill=(18, 28, 44, 240), outline=(*acc, 120), width=1)

    f_th = load_font(19, "black")
    cols = [(tx0 + 24, "RANK"), (tx0 + 185, "MODEL"), (tx0 + 625, "KEY SPECS & PERFORMANCE"), (tx0 + 1295, "RATING"), (tx0 + 1455, "BEST FOR")]
    for cx_col, c_lbl in cols:
        d.text((cx_col, hy0 + 12), c_lbl, font=f_th, fill=(*acc, 255))

    f_rk = load_font(24, "black")
    f_nm = load_font(25, "black")
    f_sp = load_font(22, "regular")
    f_bd = load_font(20, "bold")

    ry = 216
    row_h = 132
    for prod in ordered:
        is_win = prod["rank"] == 1
        r_fill = (14, 28, 38, 238) if is_win else (10, 16, 27, 214)
        r_out = (*acc, 255) if is_win else (148, 163, 184, 75)
        d.rounded_rectangle([tx0, ry, tx1, ry + row_h], radius=18, fill=r_fill, outline=r_out, width=(3 if is_win else 1))

        # Rank pill
        rlbl = "#1" if is_win else f"#{prod['rank']}"
        d.rounded_rectangle([tx0 + 20, ry + 36, tx0 + 96, ry + 96], radius=14, fill=((*acc, 255) if is_win else (30, 41, 59, 255)))
        rb = d.textbbox((0, 0), rlbl, font=f_rk)
        d.text(
            (tx0 + 20 + (76 - (rb[2] - rb[0])) // 2 - rb[0], ry + 36 + (60 - (rb[3] - rb[1])) // 2 - rb[1]),
            rlbl,
            font=f_rk,
            fill=((8, 12, 20, 255) if is_win else (241, 245, 249, 255)),
        )

        # Mini product thumbnail square
        pdir = Path("assets") / prod["id"]
        cands = sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png"))
        tbox = Image.new("RGB", (96, 96), (255, 255, 255))
        if cands:
            pim = Image.open(cands[0]).convert("RGB")
            pim.thumbnail((88, 88), Image.Resampling.LANCZOS)
            tbox.paste(pim, ((96 - pim.width) // 2, (96 - pim.height) // 2))
        tmask = Image.new("L", (96, 96), 0)
        ImageDraw.Draw(tmask).rounded_rectangle([0, 0, 95, 95], radius=14, fill=255)
        canvas.paste(tbox, (tx0 + 112, ry + 18), tmask)

        # Model Name
        sname = fit_text(d, prod.get("short_name") or prod["name"], f_nm, 390)
        d.text((tx0 + 226, ry + 46), sname, font=f_nm, fill=(255, 255, 255, 255))

        # Key Specs
        ksp = fit_text(d, prod.get("key_specs") or prod.get("specs", ""), f_sp, 635)
        d.text((tx0 + 625, ry + 48), ksp, font=f_sp, fill=(203, 213, 225, 248))

        # Rating
        r_str = f"{prod.get('rating', '4.7')} / 5"
        draw_star(d, tx0 + 1306, ry + 65, 11, (250, 204, 21, 255))
        d.text((tx0 + 1326, ry + 48), r_str, font=f_bd, fill=(254, 240, 138, 255))

        # Best-For Award Pill
        btxt = fit_text(d, (prod.get("badge") or "Top Pick").upper(), f_bd, 250)
        bb = d.textbbox((0, 0), btxt, font=f_bd)
        d.rounded_rectangle(
            [tx0 + 1445, ry + 38, tx1 - 22, ry + 94],
            radius=14,
            fill=((*acc, 245) if is_win else (*acc, 34)),
            outline=(*acc, 185),
            width=2,
        )
        d.text(
            (tx0 + 1445 + ((tx1 - 22 - (tx0 + 1445)) - (bb[2] - bb[0])) // 2 - bb[0], ry + 51),
            btxt,
            font=f_bd,
            fill=((8, 12, 20, 255) if is_win else (241, 245, 249, 255)),
        )

        ry += row_h + 12

    f_ft = load_font(23, "bold")
    ft_txt = f"PAUSE TO COMPARE SPECS  •  SUBSCRIBE TO {theme['brand_main']} {theme['brand_badge']} FOR WEEKLY BUYING GUIDES"
    fb = d.textbbox((0, 0), ft_txt, font=f_ft)
    d.text(((W - (fb[2] - fb[0])) // 2, H - 72), ft_txt, font=f_ft, fill=(148, 163, 184, 235))

    canvas.convert("RGB").save(out_path, quality=94)


def render_image_clip(img_path: Path, dur: float, out_mp4: Path, log_file, zoom_in: bool = True):
    frames = max(1, int(round(dur * FPS)))
    img = cv2.imread(str(img_path))
    if img is None:
        raise RuntimeError(f"Failed to load image: {img_path}")
    if img.shape[1] != W or img.shape[0] != H:
        img = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-an", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_mp4),
        ],
        stdin=subprocess.PIPE, stdout=log_file, stderr=log_file,
    )

    cx, cy = W / 2.0, H / 2.0
    denom = max(1, frames - 1)
    for i in range(frames):
        t = i / denom
        scale = (1.0 + 0.035 * t) if zoom_in else (1.035 - 0.035 * t)
        M = cv2.getRotationMatrix2D((cx, cy), 0.0, scale)
        warped = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        proc.stdin.write(warped.tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"FFmpeg pipe failed for {out_mp4}")


def render_video_clip(vid_path: Path, start_s: float, dur: float, out_mp4: Path, log_file):
    vf = (
        "split[bg][fg];"
        "[bg]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=25:5,eq=brightness=-0.10[bgb];"
        "[fg]scale=1800:980:force_original_aspect_ratio=decrease[fgf];"
        "[bgb][fgf]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-ss", f"{start_s:.2f}", "-i", str(vid_path),
            "-t", f"{dur:.3f}", "-filter_complex", vf,
            "-an", *VIDEO_ENC_ARGS, "-r", str(FPS), str(out_mp4),
        ],
        stdout=log_file, stderr=log_file, check=True,
    )


def concat_with_xfade(clips: list[Path], out_mp4: Path, xfade_sec: float, log_file, transition: str = "fade", first_transition: str | None = None):
    if len(clips) == 1:
        subprocess.run(["ffmpeg", "-y", "-i", str(clips[0]), "-c", "copy", str(out_mp4)], stdout=log_file, stderr=log_file, check=True)
        return

    durs = [get_duration(c) for c in clips]
    inputs = []
    for c in clips:
        inputs.extend(["-i", str(c)])

    filters = []
    cur_label = "[0:v]"
    offset = durs[0] - xfade_sec
    for i in range(1, len(clips)):
        out_lbl = "[vout]" if i == len(clips) - 1 else f"[vx{i}]"
        tr = first_transition if (i == 1 and first_transition) else transition
        filters.append(f"{cur_label}[{i}:v]xfade=transition={tr}:duration={xfade_sec:.2f}:offset={max(0.1, offset):.3f}{out_lbl}")
        cur_label = out_lbl
        offset += durs[i] - xfade_sec

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
        str(out_mp4),
    ]
    subprocess.run(cmd, stdout=log_file, stderr=log_file, check=True)


def ensure_transition_sfx(work_dir: Path, sfx_style: str = "soft_whoosh") -> Path:
    sfx_path = work_dir / f"sfx_{sfx_style}.wav"
    if sfx_path.exists() and sfx_path.stat().st_size > 1000:
        return sfx_path
    sr = 44100
    dur = 0.28
    n = int(sr * dur)
    rng = np.random.default_rng(42)
    noise = rng.standard_normal(n).astype(np.float32)
    # Soft bandpass air-whoosh (zero music, smooth moving-average sweep)
    k_lo = np.ones(14, dtype=np.float32) / 14.0
    k_hi = np.ones(56, dtype=np.float32) / 56.0
    band = np.convolve(noise, k_lo, mode="same") - np.convolve(noise, k_hi, mode="same")
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    env = np.maximum(0.0, np.sin(np.pi * t)) ** 1.6
    sig = band * env
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = (sig / peak) * 0.20
    if sfx_style == "soft_chime":
        # Gentle warm architectural glass chime (C5 + subtle G5 harmonic, zero BGM)
        t_sec = np.linspace(0.0, dur, n, dtype=np.float32)
        attack = np.minimum(1.0, t_sec / 0.008)
        decay = np.exp(-t_sec * 12.5)
        chime = (0.72 * np.sin(2.0 * np.pi * 523.25 * t_sec) + 0.28 * np.sin(2.0 * np.pi * 783.99 * t_sec)) * attack * decay * 0.14
        sig = np.clip(sig * 0.45 + chime, -0.95, 0.95)
    elif sfx_style == "digital_tick":
        # Crisp subtle high-tech micro-click + airy sweep (zero BGM)
        t_sec = np.linspace(0.0, dur, n, dtype=np.float32)
        click = np.sin(2.0 * np.pi * 1650.0 * t_sec) * np.exp(-t_sec * 55.0) * 0.14
        sig = np.clip(sig + click, -0.95, 0.95)
    elif sfx_style == "mech_thump":
        # Subtle industrial low-end pitch-drop punch (zero BGM, 82Hz -> 42Hz)
        t_sec = np.linspace(0.0, dur, n, dtype=np.float32)
        freq = 82.0 * np.exp(-t_sec * 3.8) + 42.0
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        thump = np.sin(phase) * np.exp(-t_sec * 16.0) * 0.26
        sig = np.clip(sig + thump, -0.95, 0.95)
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(sfx_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return sfx_path


def trim_stinger_clip(stinger_mp4: Path, trim_dur: float, out_mp4: Path, log_file) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(stinger_mp4),
            "-t", f"{trim_dur:.3f}",
            "-an", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_mp4),
        ],
        stdout=log_file, stderr=log_file, check=True,
    )
    return out_mp4


def enrich_products_with_reviews(products: list[dict], assets_root: Path = Path("assets")) -> None:
    """Attach rating_count, price & review_quote from assets/<id>/reviews.json when missing."""
    for p in products:
        pid = p.get("id")
        if not pid:
            continue
        rpath = assets_root / pid / "reviews.json"
        if not rpath.exists():
            continue
        try:
            rdata = json.loads(rpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not p.get("rating_count") and rdata.get("rating_count"):
            p["rating_count"] = str(rdata["rating_count"])
        if not p.get("price") and rdata.get("price"):
            p["price"] = str(rdata["price"])
        if not p.get("rating") and rdata.get("rating"):
            p["rating"] = str(rdata["rating"])
        if not p.get("review_quote"):
            pos = rdata.get("top_positive_reviews") or []
            if pos:
                cand = (pos[0].get("title") or pos[0].get("body") or "").strip()
                if cand:
                    p["review_quote"] = cand[:92].rstrip()


def validate_product_proof_fields(products: list[dict], strict: bool = False) -> list[str]:
    issues = []
    for p in products:
        pid = p.get("id", "unknown")
        missing = []
        if not p.get("pros"):
            missing.append("pros")
        if not (p.get("con") or "").strip():
            missing.append("con")
        if not (p.get("buy_if") or "").strip():
            missing.append("buy_if")
        if not (p.get("skip_if") or "").strip():
            missing.append("skip_if")
        if missing:
            issues.append(f"{pid} ({p.get('short_name', '')}) missing: {', '.join(missing)}")
    if issues and strict:
        raise RuntimeError(
            "PRODUCT_DATA_GUARDRAIL: Refusing to render generic fallback cards in hook_first mode!\n  - "
            + "\n  - ".join(issues)
            + "\nPopulate pros, con, buy_if, skip_if (plus optional review_quote/rating_count from assets/*/reviews.json) "
              "in products.json, or pass --allow-generic-cards."
        )
    return issues



# ------------------------------------------------------------------
# Hybrid script-to-visual cue sync (photos + muted video clips)
# ------------------------------------------------------------------
def _norm_cue_text(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(s or "").lower())).strip()


def _parse_srt_blocks(srt_path: Path) -> list[tuple[float, float, str]]:
    if not srt_path or not srt_path.is_file():
        return []
    try:
        raw = srt_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", raw.strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        ts_idx = 1 if "-->" in lines[1] else (0 if "-->" in lines[0] else -1)
        if ts_idx < 0:
            continue
        parts = lines[ts_idx].split("-->")
        if len(parts) != 2:
            continue
        def _t(ts: str) -> float:
            ts = ts.strip().replace(".", ",")
            hms, ms = ts.split(",")
            h, m, sec = [int(x) for x in hms.split(":")]
            return h * 3600 + m * 60 + sec + int(ms) / 1000.0
        try:
            st, en = _t(parts[0]), _t(parts[1])
        except Exception:
            continue
        txt = " ".join(lines[ts_idx + 1 :]).strip()
        if txt:
            out.append((st, en, txt))
    return out


def _find_cue_start_sec(
    phrase: str,
    srt_blocks: list[tuple[float, float, str]],
    sec_text: str,
    total_dur: float,
    min_t: float,
) -> float:
    needle = _norm_cue_text(phrase)
    if not needle:
        return -1.0
    # 1) Exact match in single SRT block or 2-block sliding window
    n_blk = len(srt_blocks)
    for i, (st, en, txt) in enumerate(srt_blocks):
        if st < min_t - 0.15:
            continue
        t1 = _norm_cue_text(txt)
        if needle in t1:
            return st
        if i + 1 < n_blk:
            st2, _, txt2 = srt_blocks[i + 1]
            t2 = _norm_cue_text(txt2)
            comb = (t1 + " " + t2).strip()
            pos = comb.find(needle)
            if pos >= 0:
                return st if pos < len(t1) else st2
    # 2) Fallback: proportional character offset in sec_text
    norm_sec = _norm_cue_text(sec_text)
    if norm_sec and total_dur > 0:
        min_pos = max(0, int((max(0.0, min_t) / total_dur) * len(norm_sec)) - 12)
        pos = norm_sec.find(needle, min_pos)
        if pos < 0:
            pos = norm_sec.find(needle)
        if pos >= 0:
            return (pos / max(1, len(norm_sec))) * total_dur
    return -1.0


def _resolve_hybrid_visual_cues(
    raw_cues: list[dict],
    pdir: Path,
    srt_path: Path,
    sec_text: str,
    total_dur: float,
    bumper_dur: float,
    vids: list[Path],
    imgs: list[Path],
    probe_dur_fn=None,
) -> list[tuple[Path, float, float, str]]:
    """Return list of (media_path, slot_dur_sec, vid_start_sec, kind['img'|'vid'])."""
    if not raw_cues or total_dur <= bumper_dur + 3.0:
        return []
    content_dur = total_dur - bumper_dur
    srt_blocks = _parse_srt_blocks(srt_path)
    min_shot = 2.0

    # 1) Keep only cues whose media file exists on disk
    valid_raw = []
    for c in raw_cues:
        if not isinstance(c, dict):
            continue
        mf = str(c.get("media") or "").strip()
        if not mf:
            continue
        mp = pdir / mf
        if not mp.is_file():
            continue
        valid_raw.append((c, mp))
    if len(valid_raw) < 2:
        return []

    # 2) Resolve timestamps monotonically inside [0, content_dur - min_shot]
    resolved = []  # (local_t, mp, cue_dict)
    prev_t = -min_shot
    for c, mp in valid_raw:
        phrase = str(c.get("match") or "").strip()
        if not phrase and not resolved:
            t_local = 0.0
        else:
            t_srt = _find_cue_start_sec(phrase, srt_blocks, sec_text, total_dur, max(0.0, prev_t + bumper_dur + min_shot * 0.4))
            if t_srt < 0:
                continue
            t_local = max(0.0, t_srt - bumper_dur)
        if resolved and t_local < prev_t + min_shot:
            continue
        if t_local > content_dur - min_shot:
            continue
        resolved.append((t_local, mp, c))
        prev_t = t_local

    if len(resolved) < 2:
        return []

    # 3) Ensure coverage starts at t=0.0
    if resolved[0][0] > 1.0:
        opener = imgs[0] if imgs else (vids[0] if vids else resolved[0][1])
        resolved.insert(0, (0.0, opener, {"media": opener.name}))
    else:
        resolved[0] = (0.0, resolved[0][1], resolved[0][2])

    # 4) Auto-preserve existing muted video clips if NO manual cue used an .mp4
    has_manual_vid = any(mp.suffix.lower() == ".mp4" for _, mp, _ in resolved)
    if (not has_manual_vid) and vids:
        good_vids = []
        for vp in vids:
            try:
                vd = probe_dur_fn(vp) if probe_dur_fn else 10.0
            except Exception:
                continue
            if vd >= 4.0:
                good_vids.append(vp)
        if good_vids:
            # Place up to 2 clean video clips on opening & mid slots while keeping photo cues
            slot_idxs = [0] + ([len(resolved) // 2] if len(good_vids) >= 2 and len(resolved) >= 4 else [])
            for vi, si in enumerate(slot_idxs):
                if vi < len(good_vids):
                    orig_t, orig_mp, orig_c = resolved[si]
                    nc = dict(orig_c)
                    nc.setdefault("fallback_img", orig_mp.name if orig_mp.suffix.lower() != ".mp4" else (imgs[0].name if imgs else ""))
                    resolved[si] = (orig_t, good_vids[vi], nc)

    # 5) Build exact duration slots; extend short video clips cleanly with fallback image
    plan = []
    for i, (t_s, mp, c) in enumerate(resolved):
        t_e = resolved[i + 1][0] if (i + 1 < len(resolved)) else content_dur
        slot = max(min_shot, t_e - t_s)
        if mp.suffix.lower() == ".mp4":
            vstart = float(c.get("start", 0.8) or 0.0)
            try:
                vd = probe_dur_fn(mp) if probe_dur_fn else slot + 1.0
            except Exception:
                vd = 0.0
            if vd < 2.2:
                # Too short / unreadable -> fallback to image
                fb_name = str(c.get("fallback_img") or "")
                fb_p = (pdir / fb_name) if fb_name and (pdir / fb_name).is_file() else (imgs[0] if imgs else None)
                if fb_p:
                    plan.append((fb_p, slot, 0.0, "img"))
                continue
            if vstart + 2.0 > vd:
                vstart = 0.0
            usable = min(slot, max(2.0, vd - vstart - 0.55))
            plan.append((mp, usable, vstart, "vid"))
            rem_s = slot - usable
            if rem_s >= 1.8:
                fb_name = str(c.get("fallback_img") or "")
                fb_p = (pdir / fb_name) if fb_name and (pdir / fb_name).is_file() else (imgs[i % len(imgs)] if imgs else None)
                if fb_p:
                    plan.append((fb_p, rem_s, 0.0, "img"))
            elif rem_s > 0:
                # Fold tiny leftover into clip if video allows, else extend last image slightly
                if vd - vstart - 0.45 >= slot:
                    plan[-1] = (mp, slot, vstart, "vid")
                elif imgs:
                    plan[-1] = (imgs[i % len(imgs)], slot, 0.0, "img")
        else:
            plan.append((mp, slot, 0.0, "img"))

    return plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", choices=list(CHANNEL_THEMES.keys()), default=None)
    parser.add_argument("--mode", choices=["classic", "hook_first"], default=None, help="classic=Option 1 default; hook_first=Option 2 high-retention")
    parser.add_argument("--allow-generic-cards", action="store_true", help="Bypass missing pros/con/buy_if/skip_if guardrail in hook_first mode")
    parser.add_argument("--resume", action="store_true", help="Skip already-rendered section MP4s in tmp_refs/render_v5")
    args = parser.parse_args()

    products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8"))
    enrich_products_with_reviews(products_cfg.get("products", []))
    style_lib = json.loads(Path("STYLE_LIBRARY.json").read_text(encoding="utf-8")) if Path("STYLE_LIBRARY.json").exists() else {}
    profiles = style_lib.get("script_profiles", {})
    mode = args.mode or products_cfg.get("render_mode") or style_lib.get("active_render_mode", "classic")
    profile = profiles.get(mode, {})
    is_hook_first = (mode == "hook_first")

    guard_issues = validate_product_proof_fields(
        products_cfg.get("products", []),
        strict=(is_hook_first and not args.allow_generic_cards),
    )
    for gi in guard_issues:
        print(f"CARD_DATA_WARNING: {gi}", flush=True)

    channel = args.channel or products_cfg.get("channel", "wisebuyer")
    if channel not in CHANNEL_THEMES:
        channel = "wisebuyer"
    theme = CHANNEL_THEMES[channel]
    set_active_font_pack(theme.get("font_pack", "default"))
    print(f"FONT_PACK: {_ACTIVE_FONT_PACK}", flush=True)
    dbg_r, dbg_g, dbg_b = theme["dark_bg"]
    fade_hex = f"0x{dbg_r:02x}{dbg_g:02x}{dbg_b:02x}"

    timeline = json.loads(Path("output/timeline.json").read_text(encoding="utf-8"))
    video_title = products_cfg.get("video_title", "Top 5 Best Products on Amazon (2026)")
    niche = products_cfg.get("niche", "Amazon Picks")

    prod_map = {p["id"]: p for p in products_cfg["products"]}
    script_cues_map = {}
    script_text_map = {}
    try:
        sp_path = Path("output/script.json")
        if sp_path.is_file():
            sp_data = json.loads(sp_path.read_text(encoding="utf-8"))
            for _s in sp_data.get("sections", []):
                if _s.get("id"):
                    script_cues_map[_s["id"]] = _s.get("visual_cues") or []
                    script_text_map[_s["id"]] = _s.get("text") or ""
    except Exception as _e:
        print(f"Note: visual_cues load skipped ({_e})", flush=True)
    work_dir = Path("tmp_refs/render_v5")
    work_dir.mkdir(parents=True, exist_ok=True)
    Path("logs").mkdir(exist_ok=True)
    log_file = open("logs/build.log", "w", encoding="utf-8")
    segment_files = []
    xfade_sec = float(profile.get("xfade_sec", 0.25 if is_hook_first else 0.35))
    use_sfx = bool(profile.get("subtle_sfx", False)) and not bool(products_cfg.get("no_sfx", False))
    sfx_wav = ensure_transition_sfx(work_dir, theme.get("sfx_style", "soft_whoosh")) if use_sfx else None

    sub_style = "FontName=Inter,FontSize=17,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H66000000,Outline=2,Shadow=1,MarginV=24"
    hook_sub_style = "FontName=Inter,Bold=1,FontSize=21,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H88000000,BorderStyle=1,Outline=3,Shadow=1,MarginV=44,Alignment=2"
    fonts_esc = (FONTS_DIR / "shared").resolve().as_posix().replace(":", "\\:")

    stinger_mp4 = ensure_channel_intro_stinger(channel, theme, log_file)
    stinger_dur = get_duration(stinger_mp4)
    stinger_trim_dur = min(stinger_dur, float(profile.get("stinger_trim_sec", 1.0 if is_hook_first else stinger_dur)))

    for sec in timeline["sections"]:
        sid = sec["id"]
        dur = sec["duration_sec"]
        audio_path = Path(sec["audio_file"])
        srt_path = Path(sec["srt_file"])
        sec_type = sec["type"]
        resume_seg = work_dir / f"{sid}.mp4"
        if args.resume and resume_seg.exists() and resume_seg.stat().st_size > 200_000:
            segment_files.append(resume_seg)
            print(f"Resumed (skipped): {resume_seg.name} ({resume_seg.stat().st_size // 1024} KB)", flush=True)
            continue

        if sec_type == "intro":
            banner_png = work_dir / "intro_banner.png"
            make_intro_banner(video_title, niche, theme, banner_png)
            raw_concat = work_dir / f"{sid}_raw.mp4"
            seg_out = work_dir / f"{sid}.mp4"
            srt_esc = srt_path.resolve().as_posix().replace(":", "\\:")

            if is_hook_first:
                # Option 2: Start immediately at 0:00 with real muted product motion clips,
                # burn crisp hook captions, and put a trimmed 1.0s brand bump AFTER the hook.
                stinger_tail = trim_stinger_clip(stinger_mp4, stinger_trim_dur, work_dir / f"{sid}_stinger_1s.mp4", log_file)
                max_cuts = 4 if dur >= 7.0 else 3
                rem_intro = max(4.0, dur + xfade_sec)
                per = (rem_intro + xfade_sec * max(0, max_cuts - 1)) / max(1, max_cuts)

                hook_clips = []
                for idx, pid in enumerate(["product_1", "product_2", "product_3", "product_4", "product_5"]):
                    if len(hook_clips) >= max_cuts:
                        break
                    pdir = Path("assets") / pid
                    p_obj = prod_map.get(pid) or {}
                    vids = _ordered_media(pdir, sorted(pdir.glob("vid_*.mp4")), p_obj.get("video_order"))
                    picked_clip = None
                    if profile.get("intro_use_video_clips", True):
                        for vp in vids:
                            try:
                                vdur = get_duration(vp)
                            except Exception:
                                continue
                            if vdur >= per + 0.2:
                                start_s = min(3.2, max(0.0, vdur - per - 0.5)) if vdur >= per + 2.5 else (0.5 if vdur >= per + 0.7 else 0.0)
                                cpath = work_dir / f"{sid}_hv_{idx}.mp4"
                                render_video_clip(vp, start_s, per, cpath, log_file)
                                picked_clip = cpath
                                break
                    if picked_clip is None:
                        cand = _ordered_media(pdir, sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png")), p_obj.get("image_order"))
                        if cand:
                            framed = work_dir / f"{sid}_hbg_{idx}.jpg"
                            make_channel_product_stage(cand[0], prod_map.get(pid), theme, framed, show_card=False)
                            cpath = work_dir / f"{sid}_hi_{idx}.mp4"
                            render_image_clip(framed, per, cpath, log_file, zoom_in=(idx % 2 == 0))
                            picked_clip = cpath
                    if picked_clip is not None:
                        hook_clips.append(picked_clip)

                parts = hook_clips if hook_clips else [stinger_tail]
                concat_with_xfade(parts, raw_concat, xfade_sec, log_file)

                clean_title_png = work_dir / f"{sid}_clean_title.png"
                cat_title = f"Top 5 Best {niche.title()}" if niche else video_title
                make_simple_intro_title_png(cat_title, clean_title_png)
                links_pill_png = work_dir / f"{sid}_links_pill.png"
                make_simple_pill_png("LINKS IN THE DESCRIPTION", theme, links_pill_png)

                t_s, t_e = 0.40, min(max(1.5, dur - 2.6), 4.8)
                lk_s, lk_e = max(t_e + 0.15, dur - 3.0), max(t_e + 0.9, dur - 0.35)
                fc_parts = [
                    f"[1:v]format=rgba,fade=t=in:st={t_s:.2f}:d=0.35:alpha=1,fade=t=out:st={max(t_s+0.4, t_e-0.30):.2f}:d=0.30:alpha=1[ov_t];"
                    f"[2:v]format=rgba,fade=t=in:st={lk_s:.2f}:d=0.26:alpha=1,fade=t=out:st={max(lk_s+0.3, lk_e-0.22):.2f}:d=0.22:alpha=1[ov_lk];"
                    f"[0:v][ov_t]overlay=x=0:y=0:enable='between(t,{t_s:.2f},{t_e:.2f})'[v1];"
                    f"[v1][ov_lk]overlay=x=0:y='if(lt(t,{lk_s:.2f}+0.26),20*pow(1-(t-{lk_s:.2f})/0.26,3),0)':enable='between(t,{lk_s:.2f},{lk_e:.2f})'[v2];"
                    f"[v2]fade=t=out:st={max(0.0, dur-0.24):.3f}:d=0.24:color={fade_hex}[vout]"
                ]
                cmd = [
                    "ffmpeg", "-y", "-i", str(raw_concat),
                    "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(clean_title_png),
                    "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(links_pill_png),
                    "-i", str(audio_path),
                ]
                if sfx_wav is not None:
                    delay_ms = max(0, int(round((dur - stinger_trim_dur - 0.05) * 1000)))
                    cmd.extend(["-i", str(sfx_wav)])
                    fc_parts.append(
                        f";[3:a]aformat=sample_rates=44100:channel_layouts=stereo[a0];"
                        f"[4:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay={delay_ms}|{delay_ms},volume=0.28[a1];"
                        f"[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
                    )
                    a_map = "[aout]"
                else:
                    a_map = "3:a"
                cmd.extend([
                    "-filter_complex", "".join(fc_parts), "-map", "[vout]", "-map", a_map,
                    *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-t", f"{dur:.3f}", str(seg_out),
                ])
                subprocess.run(cmd, stdout=log_file, stderr=log_file, check=True)
                segment_files.append(seg_out)
                print(f"Rendered: {seg_out.name} (channel={channel}, mode={mode}, cuts={len(hook_clips)})", flush=True)
            else:
                hero_pairs = []
                for pid in ["product_1", "product_2", "product_3", "product_4", "product_5"]:
                    pdir = Path("assets") / pid
                    p_obj = prod_map.get(pid) or {}
                    cand = _ordered_media(pdir, sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png")), p_obj.get("image_order"))
                    if cand:
                        hero_pairs.append((cand[0], prod_map.get(pid)))

                parts = [stinger_mp4]
                rem_intro = max(4.0, dur - stinger_dur + xfade_sec)
                per = (rem_intro + xfade_sec * max(0, len(hero_pairs) - 1)) / max(1, len(hero_pairs))
                for idx, (hp, p_obj) in enumerate(hero_pairs):
                    framed = work_dir / f"{sid}_bg_{idx}.jpg"
                    make_channel_product_stage(hp, p_obj, theme, framed, show_card=False)
                    cpath = work_dir / f"{sid}_c_{idx}.mp4"
                    render_image_clip(framed, per, cpath, log_file, zoom_in=(idx % 2 == 0))
                    parts.append(cpath)

                concat_with_xfade(parts, raw_concat, xfade_sec, log_file)

                b_s = stinger_dur + 0.20
                b_e = max(b_s + 4.0, dur - 0.55)
                fc = (
                    f"[0:v][1:v]overlay=x=0:y='if(lt(t,{b_s:.2f}),-380,if(lt(t,{b_s+0.45:.2f}),-380+380*(1-pow(1-(t-{b_s:.2f})/0.45,3)),0))':enable='between(t,{b_s:.2f},{b_e:.2f})'[v1];"
                    f"[v1]fade=t=out:st={max(0.0, dur-0.24):.3f}:d=0.24:color={fade_hex}[vout]"
                )
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(raw_concat), "-i", str(banner_png), "-i", str(audio_path),
                        "-filter_complex", fc, "-map", "[vout]", "-map", "2:a",
                        *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                        "-t", f"{dur:.3f}", str(seg_out),
                    ],
                    stdout=log_file, stderr=log_file, check=True,
                )
                segment_files.append(seg_out)
                print(f"Rendered: {seg_out.name} (channel={channel}, mode={mode}, v5_stage={theme['stage_layout']})", flush=True)

        elif sec_type == "outro":
            outro_jpg = work_dir / f"{sid}_bg.jpg"
            make_outro_card(video_title, products_cfg["products"], theme, outro_jpg)
            raw_mp4 = work_dir / f"{sid}_raw.mp4"
            render_image_clip(outro_jpg, dur, raw_mp4, log_file, zoom_in=True)

            seg_out = work_dir / f"{sid}.mp4"
            srt_esc = srt_path.resolve().as_posix().replace(":", "\\:")
            outro_cmd = [
                "ffmpeg", "-y", "-i", str(raw_mp4), "-i", str(audio_path),
                "-vf", f"fade=t=in:st=0:d=0.25:color={fade_hex}",
                *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            ]
            if is_hook_first:
                outro_cmd.extend(["-ar", "44100", "-ac", "2"])
            outro_cmd.extend(["-t", f"{dur:.3f}", str(seg_out)])
            subprocess.run(outro_cmd, stdout=log_file, stderr=log_file, check=True)
            segment_files.append(seg_out)
            print(f"Rendered: {seg_out.name}", flush=True)

        else:
            pid = sec["product_id"]
            prod = prod_map[pid]
            pdir = Path("assets") / pid
            imgs = _ordered_media(pdir, sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png")), prod.get("image_order"))
            vids = _ordered_media(pdir, sorted(pdir.glob("vid_*.mp4")), prod.get("video_order"))

            # Fullscreen-Simple: skip bumper card; use hybrid script-synced visual_cues when provided!
            bumper_dur = 0.0
            max_vids = 6
            v_cap = 16.0
            v_min = 4.0
            sub_clips = []
            cue_plan = _resolve_hybrid_visual_cues(
                script_cues_map.get(sid) or [],
                pdir,
                srt_path,
                sec.get("text") or script_text_map.get(sid) or "",
                dur,
                bumper_dur,
                vids,
                imgs,
                probe_dur_fn=get_duration,
            )
            if cue_plan:
                print(f"  [{sid}] visual_cues active: {len(cue_plan)} synced shots (vids={sum(1 for x in cue_plan if x[3]=='vid')}, imgs={sum(1 for x in cue_plan if x[3]=='img')})", flush=True)
                for cidx, (mp, slot_d, vstart, kind) in enumerate(cue_plan):
                    clip_d = slot_d + (xfade_sec if cidx < len(cue_plan) - 1 else 0.0)
                    if kind == "vid":
                        vc_out = work_dir / f"{sid}_cv_{cidx}.mp4"
                        render_video_clip(mp, vstart, clip_d, vc_out, log_file)
                        sub_clips.append(vc_out)
                    else:
                        framed = work_dir / f"{sid}_cim_{cidx}.jpg"
                        make_channel_product_stage(mp, prod, theme, framed)
                        imp4 = work_dir / f"{sid}_cim_{cidx}.mp4"
                        render_image_clip(framed, clip_d, imp4, log_file, zoom_in=(cidx % 2 == 0))
                        sub_clips.append(imp4)
            else:
                rem = dur
                used_vids = []
                for vidx, vp in enumerate(vids[:max_vids]):
                    if rem <= 14.0:
                        break
                    try:
                        vdur = get_duration(vp)
                    except Exception:
                        continue
                    if vdur < 4.0:
                        continue
                    vlen = min(v_cap, max(v_min, vdur - 1.5))
                    vc_out = work_dir / f"{sid}_vid_{vidx}.mp4"
                    render_video_clip(vp, 0.8, vlen, vc_out, log_file)
                    used_vids.append((vc_out, vlen))
                    rem -= vlen

                sel_imgs = imgs[:7] if len(imgs) >= 7 else imgs
                n_total = len(sel_imgs) + len(used_vids)
                rem_adj = max(4.0, rem + xfade_sec * n_total)
                per_img = rem_adj / max(1, len(sel_imgs))

                img_clips = []
                for idx, im in enumerate(sel_imgs):
                    framed = work_dir / f"{sid}_im_{idx}.jpg"
                    make_channel_product_stage(im, prod, theme, framed)
                    imp4 = work_dir / f"{sid}_im_{idx}.mp4"
                    render_image_clip(framed, per_img, imp4, log_file, zoom_in=(idx % 2 == 0))
                    img_clips.append(imp4)

                if len(used_vids) == 1:
                    sub_clips.append(used_vids[0][0])
                    sub_clips.extend(img_clips)
                elif len(used_vids) == 2 and len(img_clips) >= 3:
                    mid = len(img_clips) // 2
                    sub_clips.append(used_vids[0][0])
                    sub_clips.extend(img_clips[:mid])
                    sub_clips.append(used_vids[1][0])
                    sub_clips.extend(img_clips[mid:])
                elif len(used_vids) >= 3 and len(img_clips) >= 3:
                    c1 = max(1, len(img_clips) // 3)
                    c2 = max(c1 + 1, (2 * len(img_clips)) // 3)
                    sub_clips.append(used_vids[0][0])
                    sub_clips.extend(img_clips[:c1])
                    sub_clips.append(used_vids[1][0])
                    sub_clips.extend(img_clips[c1:c2])
                    sub_clips.append(used_vids[2][0])
                    sub_clips.extend(img_clips[c2:])
                else:
                    sub_clips.extend([uv[0] for uv in used_vids])
                    sub_clips.extend(img_clips)

            raw_sec = work_dir / f"{sid}_raw.mp4"
            concat_with_xfade(sub_clips, raw_sec, xfade_sec, log_file, transition="fade", first_transition=theme.get("xfade_style", "fade"))

            lt_png = work_dir / f"{sid}_lt.png"
            make_lower_third_png(prod, theme, lt_png)

            seg_out = work_dir / f"{sid}.mp4"
            lt_s = 0.35
            lt_e = min(dur - 1.5, lt_s + 5.5)

            # Reference-simple: 1 sleek bottom-left ribbon pill (5.5s, gentle float+fade) -> 92%+ pure full-screen product!
            fc_parts = [
                f"[1:v]format=rgba,fade=t=in:st={lt_s:.2f}:d=0.28:alpha=1,fade=t=out:st={max(lt_s+0.3, lt_e-0.24):.2f}:d=0.24:alpha=1[ov_lt];"
                f"[0:v][ov_lt]overlay=x=0:y='if(lt(t,{lt_s:.2f}+0.28),22*pow(1-(t-{lt_s:.2f})/0.28,3),if(gt(t,{lt_e:.2f}-0.24),14*pow((t-({lt_e:.2f}-0.24))/0.24,3),0))':enable='between(t,{lt_s:.2f},{lt_e:.2f})'[v1];"
                f"[v1]fade=t=in:st=0:d=0.18:color={fade_hex},fade=t=out:st={max(0.0, dur-0.22):.3f}:d=0.22:color={fade_hex}[vout]"
            ]
            cmd = [
                "ffmpeg", "-y",
                "-i", str(raw_sec),
                "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(lt_png),
                "-i", str(audio_path),
            ]
            if sfx_wav is not None:
                cmd.extend(["-i", str(sfx_wav)])
                fc_parts.append(
                    ";[2:a]aformat=sample_rates=44100:channel_layouts=stereo[a0];"
                    "[3:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay=40|40,volume=0.28[a1];"
                    "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
                )
                a_map = "[aout]"
            else:
                a_map = "2:a"
            cmd.extend([
                "-filter_complex", "".join(fc_parts), "-map", "[vout]", "-map", a_map,
                *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            ])
            if is_hook_first:
                cmd.extend(["-ar", "44100", "-ac", "2"])
            cmd.extend(["-t", f"{dur:.3f}", str(seg_out)])
            subprocess.run(cmd, stdout=log_file, stderr=log_file, check=True)
            segment_files.append(seg_out)
            print(f"Rendered: {seg_out.name}", flush=True)
        gc.collect()

    final_concat = work_dir / "final_concat.txt"
    final_concat.write_text("\n".join([f"file '{s.resolve().as_posix()}'" for s in segment_files]), encoding="utf-8")
    final_out = Path("output/final_review_video.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(final_concat), "-c", "copy", str(final_out)],
        stdout=log_file, stderr=log_file, check=True,
    )
    log_file.close()
    print(f"FINAL_VIDEO_RENDERED: {final_out} (channel={channel}, mode={mode}, v5_stage={theme['stage_layout']})", flush=True)


if __name__ == "__main__":
    main()
