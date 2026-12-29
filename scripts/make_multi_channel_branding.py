import math
import urllib.request
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

TOOLS_URL = "https://images.unsplash.com/photo-1530124566582-a618bc2615dc?w=2560&q=95"
KITCHEN_URL = "https://images.unsplash.com/photo-1556911220-bff31c812dba?w=2560&q=95"
TOOLS_CACHE = Path("tmp_refs/tools_hi.jpg")
KITCHEN_CACHE = Path("tmp_refs/kitchen_hi.jpg")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    for p in [
        f"C:/Windows/Fonts/{name}",
        "C:/Windows/Fonts/seguibl.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def draw_tracked_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, fnt, fill, tracking: int = 0):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        bbox = fnt.getbbox(ch)
        w = bbox[2] - bbox[0]
        if ch == " ":
            w = int(fnt.size * 0.30)
        x += w + tracking
    return x


def measure_tracked_text(text: str, fnt, tracking: int = 0) -> int:
    total = 0
    for i, ch in enumerate(text):
        bbox = fnt.getbbox(ch)
        w = bbox[2] - bbox[0]
        if ch == " ":
            w = int(fnt.size * 0.30)
        total += w + (tracking if i < len(text) - 1 else 0)
    return total


def metallic_gradient(size: int, angle_deg: float = 35.0, dark=(95, 106, 122), light=(232, 238, 246)) -> Image.Image:
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size
    rad = math.radians(angle_deg)
    proj = xx * math.cos(rad) + yy * math.sin(rad)
    # Multi-band brushed metal specular sheen
    wave = 0.5 + 0.42 * np.sin(proj * 7.5) + 0.14 * np.cos((xx - yy) * 14.0)
    wave = np.clip(wave, 0.0, 1.0)[..., None]
    d = np.array(dark, dtype=np.float32)
    l = np.array(light, dtype=np.float32)
    rgb = np.clip(d * (1.0 - wave) + l * wave, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb).convert("RGBA")


def make_gear_polygon(cx: float, cy: float, r_outer: float, r_root: float, teeth: int = 12) -> list[tuple[float, float]]:
    pts = []
    step = 2 * math.pi / teeth
    for i in range(teeth):
        a0 = i * step
        pts.append((cx + r_root * math.cos(a0 - step * 0.28), cy + r_root * math.sin(a0 - step * 0.28)))
        pts.append((cx + r_outer * math.cos(a0 - step * 0.15), cy + r_outer * math.sin(a0 - step * 0.15)))
        pts.append((cx + r_outer * math.cos(a0 + step * 0.15), cy + r_outer * math.sin(a0 + step * 0.15)))
        pts.append((cx + r_root * math.cos(a0 + step * 0.28), cy + r_root * math.sin(a0 + step * 0.28)))
    return pts


def build_gearlab_logo() -> Image.Image:
    S = 2048  # 2x supersampling
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    dist = np.sqrt(((xx - S / 2) / (S * 0.5)) ** 2 + ((yy - S / 2) / (S * 0.5)) ** 2)

    bg = np.zeros((S, S, 3), dtype=np.float32)
    bg[..., 0] = 15 + 22 * np.clip(1.0 - dist, 0, 1)
    bg[..., 1] = 17 + 16 * np.clip(1.0 - dist, 0, 1)
    bg[..., 2] = 24 + 14 * np.clip(1.0 - dist, 0, 1)
    # Warm industrial amber floor reflection
    refl = np.exp(-(((xx - S / 2) / 560) ** 2 + ((yy - S * 0.80) / 140) ** 2))
    bg[..., 0] += refl * 95
    bg[..., 1] += refl * 42
    bg[..., 2] += refl * 6

    canvas = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8)).convert("RGBA")

    # Outer avatar glowing ring
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.ellipse([54, 54, S - 54, S - 54], outline=(255, 115, 0, 165), width=16)
    rd.ellipse([74, 74, S - 74, S - 74], outline=(251, 191, 36, 85), width=8)
    ring = ring.filter(ImageFilter.GaussianBlur(4))
    canvas = Image.alpha_composite(canvas, ring)

    # Ambient orange glow behind 3D CNC gear
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([430, 430, S - 430, S - 430], fill=(255, 107, 0, 105))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    canvas = Image.alpha_composite(canvas, glow)

    # Drop shadow of gear
    g_pts = make_gear_polygon(S / 2, S / 2, r_outer=690, r_root=585, teeth=12)
    g_shadow_pts = [(x + 12, y + 26) for (x, y) in g_pts]
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon(g_shadow_pts, fill=(0, 0, 0, 210))
    sh = sh.filter(ImageFilter.GaussianBlur(36))
    canvas = Image.alpha_composite(canvas, sh)

    # Brushed titanium CNC gear body
    metal = metallic_gradient(S, angle_deg=32, dark=(78, 86, 100), light=(228, 234, 242))
    g_mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(g_mask)
    md.polygon(g_pts, fill=255)
    # Cut dark obsidian core inside gear
    md.ellipse([S // 2 - 475, S // 2 - 475, S // 2 + 475, S // 2 + 475], fill=0)
    canvas.paste(metal, (0, 0), g_mask)

    # Gear bevel highlight & dark inner core plate
    core = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    cd.polygon(g_pts, outline=(255, 255, 255, 150), width=6)
    cd.ellipse([S // 2 - 480, S // 2 - 480, S // 2 + 480, S // 2 + 480], fill=(13, 17, 26, 248), outline=(210, 220, 232, 190), width=10)
    canvas = Image.alpha_composite(canvas, core)

    # Glowing blazing-orange -> amber neon inner ring inside gear core
    neon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    nd = ImageDraw.Draw(neon)
    nd.ellipse([S // 2 - 432, S // 2 - 432, S // 2 + 432, S // 2 + 432], outline=(255, 115, 0, 245), width=22)
    neon_blur = neon.filter(ImageFilter.GaussianBlur(22))
    canvas = Image.alpha_composite(canvas, neon_blur)
    nd2 = ImageDraw.Draw(canvas)
    nd2.ellipse([S // 2 - 432, S // 2 - 432, S // 2 + 432, S // 2 + 432], outline=(255, 165, 36, 255), width=12)

    # 3D Metallic "GL" Monogram in center
    f_mono = font("seguibl.ttf", 470)
    txt = "GL"
    tb = f_mono.getbbox(txt)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    tx = (S - tw) // 2 - tb[0]
    ty = (S - th) // 2 - tb[1] - 10

    t_sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(t_sh).text((tx + 10, ty + 20), txt, font=f_mono, fill=(0, 0, 0, 225))
    t_sh = t_sh.filter(ImageFilter.GaussianBlur(22))
    canvas = Image.alpha_composite(canvas, t_sh)

    t_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(t_mask).text((tx, ty), txt, font=f_mono, fill=255)
    bright_metal = metallic_gradient(S, angle_deg=55, dark=(135, 146, 164), light=(252, 254, 255))
    canvas.paste(bright_metal, (0, 0), t_mask)

    # Crisp rim stroke + subtle orange accent bar below GL
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hld = ImageDraw.Draw(hl)
    hld.text((tx, ty), txt, font=f_mono, fill=(0, 0, 0, 0), stroke_width=4, stroke_fill=(255, 255, 255, 175))
    hld.rounded_rectangle([S // 2 - 170, ty + tb[3] + 34, S // 2 + 170, ty + tb[3] + 56], radius=11, fill=(255, 122, 0, 255))
    canvas = Image.alpha_composite(canvas, hl)

    out_1024 = canvas.resize((1024, 1024), Image.Resampling.LANCZOS).convert("RGB")
    out_1024.save("assets/gearlab_logo.jpg", quality=96, subsampling=0)
    print("SAVED: assets/gearlab_logo.jpg")
    return canvas.resize((1024, 1024), Image.Resampling.LANCZOS)


def build_homepick_logo() -> Image.Image:
    S = 2048
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    dist = np.sqrt(((xx - S / 2) / (S * 0.5)) ** 2 + ((yy - S / 2) / (S * 0.5)) ** 2)

    bg = np.zeros((S, S, 3), dtype=np.float32)
    bg[..., 0] = 10 + 12 * np.clip(1.0 - dist, 0, 1)
    bg[..., 1] = 20 + 24 * np.clip(1.0 - dist, 0, 1)
    bg[..., 2] = 22 + 22 * np.clip(1.0 - dist, 0, 1)
    refl = np.exp(-(((xx - S / 2) / 560) ** 2 + ((yy - S * 0.80) / 140) ** 2))
    bg[..., 0] += refl * 12
    bg[..., 1] += refl * 88
    bg[..., 2] += refl * 64

    canvas = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8)).convert("RGBA")

    # Outer avatar glowing ring (emerald -> teal)
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.ellipse([54, 54, S - 54, S - 54], outline=(16, 185, 129, 175), width=16)
    rd.ellipse([74, 74, S - 74, S - 74], outline=(45, 212, 191, 90), width=8)
    ring = ring.filter(ImageFilter.GaussianBlur(4))
    canvas = Image.alpha_composite(canvas, ring)

    # Ambient emerald glow
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([440, 440, S - 440, S - 440], fill=(16, 185, 129, 95))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    canvas = Image.alpha_composite(canvas, glow)

    # Architectural Modern Home Pentagon/Shield Frame
    outer_pts = [
        (S / 2, 350),        # Roof peak
        (1650, 815),         # Right eave
        (1535, 1590),        # Bottom right
        (513, 1590),         # Bottom left
        (398, 815),          # Left eave
    ]
    inner_pts = [
        (S / 2, 465),
        (1535, 865),
        (1440, 1495),
        (608, 1495),
        (513, 865),
    ]
    neon_pts = [
        (S / 2, 510),
        (1492, 885),
        (1404, 1456),
        (644, 1456),
        (556, 885),
    ]

    # Shadow
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon([(x + 12, y + 26) for (x, y) in outer_pts], fill=(0, 0, 0, 215))
    sh = sh.filter(ImageFilter.GaussianBlur(36))
    canvas = Image.alpha_composite(canvas, sh)

    # Brushed platinum frame
    metal = metallic_gradient(S, angle_deg=38, dark=(88, 102, 108), light=(236, 244, 246))
    f_mask = Image.new("L", (S, S), 0)
    fmd = ImageDraw.Draw(f_mask)
    fmd.polygon(outer_pts, fill=255)
    fmd.polygon(inner_pts, fill=0)
    canvas.paste(metal, (0, 0), f_mask)

    # Dark interior + bevel lines
    core = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    cd.polygon(outer_pts, outline=(255, 255, 255, 165), width=6)
    cd.polygon(inner_pts, fill=(10, 19, 20, 248), outline=(215, 232, 228, 185), width=8)
    canvas = Image.alpha_composite(canvas, core)

    # Glowing emerald neon inner contour
    neon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(neon).polygon(neon_pts, outline=(16, 185, 129, 245), width=20)
    canvas = Image.alpha_composite(canvas, neon.filter(ImageFilter.GaussianBlur(20)))
    ImageDraw.Draw(canvas).polygon(neon_pts, outline=(52, 211, 153, 255), width=11)

    # 3D Metallic "HL" Monogram
    f_mono = font("seguibl.ttf", 450)
    txt = "HL"
    tb = f_mono.getbbox(txt)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    tx = (S - tw) // 2 - tb[0]
    ty = (S - th) // 2 - tb[1] + 55

    t_sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(t_sh).text((tx + 10, ty + 20), txt, font=f_mono, fill=(0, 0, 0, 225))
    canvas = Image.alpha_composite(canvas, t_sh.filter(ImageFilter.GaussianBlur(22)))

    t_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(t_mask).text((tx, ty), txt, font=f_mono, fill=255)
    bright_metal = metallic_gradient(S, angle_deg=52, dark=(142, 158, 162), light=(252, 255, 254))
    canvas.paste(bright_metal, (0, 0), t_mask)

    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hld = ImageDraw.Draw(hl)
    hld.text((tx, ty), txt, font=f_mono, fill=(0, 0, 0, 0), stroke_width=4, stroke_fill=(255, 255, 255, 175))
    # Warm champagne-emerald accent bar below HP
    hld.rounded_rectangle([S // 2 - 165, ty + tb[3] + 32, S // 2 + 165, ty + tb[3] + 54], radius=11, fill=(16, 185, 129, 255))
    canvas = Image.alpha_composite(canvas, hl)

    out_1024 = canvas.resize((1024, 1024), Image.Resampling.LANCZOS).convert("RGB")
    out_1024.save("assets/homelab_logo.jpg", quality=96, subsampling=0)
    print("SAVED: assets/homelab_logo.jpg")
    return canvas.resize((1024, 1024), Image.Resampling.LANCZOS)


def save_watermark(logo_im: Image.Image, accent_rgba: tuple[int, int, int, int], out_path: Path):
    m = int(logo_im.width * 0.14)
    cropped = logo_im.crop((m, m, logo_im.width - m, logo_im.height - m)).resize((150, 150), Image.Resampling.LANCZOS)
    mask = Image.new("L", (150, 150), 0)
    ImageDraw.Draw(mask).rounded_rectangle([2, 2, 147, 147], radius=30, fill=238)
    out = Image.new("RGBA", (150, 150), (0, 0, 0, 0))
    out.paste(cropped, (0, 0), mask)
    ImageDraw.Draw(out).rounded_rectangle([2, 2, 147, 147], radius=30, outline=accent_rgba, width=3)
    out.save(out_path, optimize=True)
    print(f"SAVED_WATERMARK: {out_path} ({out_path.stat().st_size} bytes)")


def build_studio_banner(
    bg_url: str,
    bg_cache: Path,
    logo_im: Image.Image,
    out_banner: Path,
    rgb_mul: tuple[float, float, float],
    glow_left: tuple[int, int, int],
    glow_right: tuple[int, int, int],
    accent: tuple[int, int, int],
    badge_grad_end: tuple[int, int, int],
    eyebrow: str,
    hero_main: str,
    hero_badge: str,
    categories: list[str],
    tagline: str,
):
    bg_cache.parent.mkdir(parents=True, exist_ok=True)
    if not bg_cache.exists():
        urllib.request.urlretrieve(bg_url, str(bg_cache))

    W, H = 2560, 1440
    bg = Image.open(bg_cache).convert("RGB")
    scale = max(W / bg.width, H / bg.height)
    nw, nh = int(bg.width * scale), int(bg.height * scale)
    bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
    left, top = (nw - W) // 2, (nh - H) // 2
    bg = bg.crop((left, top, left + W, top + H))

    bg_blur = bg.filter(ImageFilter.GaussianBlur(radius=7))
    arr = np.asarray(bg_blur, dtype=np.float32)
    arr[..., 0] *= rgb_mul[0]
    arr[..., 1] *= rgb_mul[1]
    arr[..., 2] *= rgb_mul[2]

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g1 = np.exp(-(((xx - 760) / 520) ** 2 + ((yy - 720) / 340) ** 2))
    g2 = np.exp(-(((xx - 1820) / 560) ** 2 + ((yy - 720) / 360) ** 2))
    for c in range(3):
        arr[..., c] += g1 * glow_left[c] + g2 * glow_right[c]

    vign = 1.0 - 0.46 * np.clip((((xx - W / 2) / (W * 0.58)) ** 2 + ((yy - H / 2) / (H * 0.62)) ** 2), 0, 1.2)
    arr *= vign[..., None]

    dots = ((xx.astype(int) % 36 == 0) & (yy.astype(int) % 36 == 0)).astype(np.float32)
    arr += dots[..., None] * (np.array(accent, dtype=np.float32) * 0.16)

    base = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")

    strip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(strip).rectangle([0, 500, W, 940], fill=(8, 11, 18, 138))
    base = Image.alpha_composite(base, strip.filter(ImageFilter.GaussianBlur(18)))

    lines = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    for x in range(180, W - 180):
        dist = abs(x - W / 2) / (W / 2 - 180)
        alpha = int(max(0, (1.0 - dist ** 1.6)) * 140)
        ld.point((x, 508), fill=(*accent, alpha))
        ld.point((x, 931), fill=(*badge_grad_end, alpha))
    base = Image.alpha_composite(base, lines)

    cx1, cy1, cx2, cy2 = 536, 534, 2024, 906
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([cx1 - 8, cy1 + 10, cx2 + 8, cy2 + 18], radius=34, fill=(0, 0, 0, 190))
    base = Image.alpha_composite(base, shadow.filter(ImageFilter.GaussianBlur(22)))

    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([cx1, cy1, cx2, cy2], radius=30, fill=(10, 15, 24, 214), outline=(*accent, 130), width=3)
    cd.rounded_rectangle([cx1 + 3, cy1 + 3, cx2 - 3, cy2 - 3], radius=28, outline=(255, 255, 255, 24), width=1)
    base = Image.alpha_composite(base, card)

    tile_size = 276
    tx, ty = cx1 + 48, (cy1 + cy2 - tile_size) // 2
    tglow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(tglow).rounded_rectangle(
        [tx - 10, ty - 10, tx + tile_size + 10, ty + tile_size + 10], radius=36, fill=(*accent, 85)
    )
    base = Image.alpha_composite(base, tglow.filter(ImageFilter.GaussianBlur(18)))

    m = int(logo_im.width * 0.11)
    tile_im = logo_im.crop((m, m, logo_im.width - m, logo_im.height - m)).resize(
        (tile_size, tile_size), Image.Resampling.LANCZOS
    )
    mask = Image.new("L", (tile_size, tile_size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, tile_size, tile_size], radius=28, fill=255)
    base.paste(tile_im, (tx, ty), mask)

    ui = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ud = ImageDraw.Draw(ui)
    ud.rounded_rectangle([tx, ty, tx + tile_size, ty + tile_size], radius=28, outline=(*accent, 200), width=3)

    div_x = tx + tile_size + 42
    ud.line([(div_x, cy1 + 54), (div_x, cy2 - 54)], fill=(*accent, 70), width=2)

    text_x = div_x + 40

    # 1) Eyebrow Pill
    f_eye = font("segoeuib.ttf", 22)
    ew = measure_tracked_text(eyebrow, f_eye, tracking=3)
    pill_y1, pill_y2 = cy1 + 48, cy1 + 88
    ud.rounded_rectangle(
        [text_x, pill_y1, text_x + ew + 46, pill_y2],
        radius=20,
        fill=(*accent, 30),
        outline=(*accent, 155),
        width=2,
    )
    ud.ellipse([text_x + 15, pill_y1 + 14, text_x + 27, pill_y1 + 26], fill=(*accent, 255))
    eye_light = tuple(min(255, int(c * 0.55 + 140)) for c in accent) + (255,)
    draw_tracked_text(ud, (text_x + 36, pill_y1 + 7), eyebrow, f_eye, fill=eye_light, tracking=3)

    # 2) Hero Title + Gradient Badge
    f_hero = font("seguibl.ttf", 110)
    hero_y = cy1 + 98
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_tracked_text(ImageDraw.Draw(sh_layer), (text_x + 4, hero_y + 6), hero_main, f_hero, fill=(0, 0, 0, 195), tracking=3)
    base = Image.alpha_composite(base, sh_layer.filter(ImageFilter.GaussianBlur(6)))

    end_x = draw_tracked_text(ud, (text_x, hero_y), hero_main, f_hero, fill=(248, 250, 252, 255), tracking=3)

    f_badge = font("seguibl.ttf", 70)
    bw = measure_tracked_text(hero_badge, f_badge, tracking=3)
    bx1 = end_x + 22
    by1 = hero_y + 22
    bx2 = bx1 + bw + 46
    by2 = by1 + 88

    grad_w, grad_h = bx2 - bx1, by2 - by1
    gx = np.linspace(0, 1, grad_w, dtype=np.float32)[None, :]
    grad_rgb = np.zeros((grad_h, grad_w, 4), dtype=np.uint8)
    for c in range(3):
        grad_rgb[..., c] = (accent[c] * (1 - gx) + badge_grad_end[c] * gx).astype(np.uint8)
    grad_rgb[..., 3] = 255
    grad_im = Image.fromarray(grad_rgb)
    bmask = Image.new("L", (grad_w, grad_h), 0)
    ImageDraw.Draw(bmask).rounded_rectangle([0, 0, grad_w, grad_h], radius=18, fill=255)

    base = Image.alpha_composite(base, ui)
    base.paste(grad_im, (bx1, by1), bmask)

    ui2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ud2 = ImageDraw.Draw(ui2)
    ud2.rounded_rectangle([bx1, by1, bx2, by2], radius=18, outline=(255, 255, 255, 175), width=2)
    b_bbox = f_badge.getbbox(hero_badge)
    b_th = b_bbox[3] - b_bbox[1]
    b_tx = bx1 + (grad_w - bw) // 2
    b_ty = by1 + (grad_h - b_th) // 2 - b_bbox[1]
    draw_tracked_text(ud2, (b_tx, b_ty), hero_badge, f_badge, fill=(10, 14, 22, 255), tracking=3)

    # 3) Category Feature Row
    f_cat = font("segoeuib.ttf", 27)
    cat_y = hero_y + 140
    cx_cur = text_x
    for idx, c_txt in enumerate(categories):
        cx_cur = draw_tracked_text(ud2, (cx_cur, cat_y), c_txt, f_cat, fill=(226, 232, 240, 245), tracking=1)
        if idx < len(categories) - 1:
            ud2.ellipse([cx_cur + 15, cat_y + 14, cx_cur + 23, cat_y + 22], fill=(*accent, 245))
            cx_cur += 38

    # 4) Bottom Tagline
    f_bot = font("segoeuib.ttf", 23)
    bot_y = cat_y + 52
    ud2.rounded_rectangle([text_x, bot_y + 5, text_x + 8, bot_y + 27], radius=3, fill=(*accent, 255))
    draw_tracked_text(ud2, (text_x + 20, bot_y), tagline, f_bot, fill=(156, 170, 188, 245), tracking=2)

    final = Image.alpha_composite(base, ui2).convert("RGB")
    final.save(out_banner, optimize=True)
    sz_mb = out_banner.stat().st_size / (1024 * 1024)
    print(f"SAVED_BANNER: {out_banner} ({sz_mb:.2f} MB) | max_x={max(bx2, cx_cur)} (safe<=2024)")


if __name__ == "__main__":
    gl_logo = build_gearlab_logo()
    save_watermark(gl_logo, (255, 130, 16, 230), Path("assets/gearlab_watermark.png"))
    build_studio_banner(
        bg_url=TOOLS_URL,
        bg_cache=TOOLS_CACHE,
        logo_im=gl_logo,
        out_banner=Path("assets/gearlab_banner.png"),
        rgb_mul=(0.34, 0.31, 0.30),
        glow_left=(72, 34, 4),
        glow_right=(58, 22, 6),
        accent=(255, 138, 16),
        badge_grad_end=(245, 84, 14),
        eyebrow="AMAZON GARAGE, AUTO & POWER TOOL GUIDES",
        hero_main="GEARLAB",
        hero_badge="USA",
        categories=["POWER TOOLS", "GARAGE GEAR", "CAR TECH", "TOP 5 REVIEWS"],
        tagline="REAL SPECS & TORQUE TESTED  —  HONEST BUY / SKIP VERDICTS",
    )

    hp_logo = build_homepick_logo()
    save_watermark(hp_logo, (16, 185, 129, 230), Path("assets/homelab_watermark.png"))
    build_studio_banner(
        bg_url=KITCHEN_URL,
        bg_cache=KITCHEN_CACHE,
        logo_im=hp_logo,
        out_banner=Path("assets/homelab_banner.png"),
        rgb_mul=(0.24, 0.30, 0.30),
        glow_left=(8, 62, 44),
        glow_right=(12, 52, 64),
        accent=(16, 205, 142),
        badge_grad_end=(14, 159, 175),
        eyebrow="AMAZON SMART HOME & KITCHEN BUYING GUIDES",
        hero_main="HOMELAB",
        hero_badge="USA",
        categories=["KITCHEN TECH", "ESPRESSO", "AIR PURIFIERS", "ROBOT VACUUMS"],
        tagline="NO PAID HYPE  —  REAL HOME SPECS & HONEST BUY / SKIP VERDICTS",
    )
