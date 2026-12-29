import urllib.request
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops

ARTIFACT_LOGO = Path("assets/dt_tech_channel_logo_v2.jpg")
BG_URL = "https://images.unsplash.com/photo-1619597455322-4fbbd820250a?w=2560&q=95"
BG_CACHE = Path("tmp_refs/cand_2_hi.jpg")
OUT_LOGO = Path("assets/desktech_logo.jpg")
OUT_BANNER = Path("assets/desktech_banner.png")


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        f"C:/Windows/Fonts/{name}",
        "C:/Windows/Fonts/seguibl.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for p in candidates:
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


def build_logo():
    OUT_LOGO.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(ARTIFACT_LOGO).convert("RGB").resize((1024, 1024), Image.Resampling.LANCZOS)

    # Add subtle circular ambient rim inside YouTube's round avatar crop so it pops on dark & light YouTube themes
    overlay = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.ellipse([26, 26, 998, 998], outline=(0, 229, 255, 115), width=8)
    od.ellipse([36, 36, 988, 988], outline=(37, 99, 235, 70), width=4)
    overlay = overlay.filter(ImageFilter.GaussianBlur(2.0))

    comp = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    comp.save(OUT_LOGO, quality=96, subsampling=0)
    print(f"SAVED_LOGO: {OUT_LOGO}")


def build_banner():
    BG_CACHE.parent.mkdir(parents=True, exist_ok=True)
    if not BG_CACHE.exists():
        urllib.request.urlretrieve(BG_URL, str(BG_CACHE))

    W, H = 2560, 1440
    bg = Image.open(BG_CACHE).convert("RGB")
    # Cover-crop to 2560x1440
    scale = max(W / bg.width, H / bg.height)
    nw, nh = int(bg.width * scale), int(bg.height * scale)
    bg = bg.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - W) // 2
    top = (nh - H) // 2
    bg = bg.crop((left, top, left + W, top + H))

    # Cinematic optical blur + rich obsidian-cyan color grade
    bg_blur = bg.filter(ImageFilter.GaussianBlur(radius=6))
    arr = np.asarray(bg_blur, dtype=np.float32)
    # Darken & shift into sleek deep slate-navy + electric cyan highlights
    arr[..., 0] *= 0.34  # R
    arr[..., 1] *= 0.44  # G
    arr[..., 2] *= 0.56  # B

    # Add volumetric radial lighting (cyan left-center, royal cobalt right-center, deep vignette edges)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    g_cyan = np.exp(-(((xx - 780) / 520) ** 2 + ((yy - 720) / 340) ** 2))
    g_blue = np.exp(-(((xx - 1820) / 560) ** 2 + ((yy - 720) / 360) ** 2))
    arr[..., 1] += g_cyan * 42.0
    arr[..., 2] += g_cyan * 68.0 + g_blue * 72.0
    arr[..., 0] += g_blue * 16.0

    # Subtle radial edge darkening
    vign = 1.0 - 0.45 * np.clip((((xx - W / 2) / (W * 0.58)) ** 2 + ((yy - H / 2) / (H * 0.62)) ** 2), 0, 1.2)
    arr *= vign[..., None]

    # Subtle tech dot-matrix pattern in the background
    dots = ((xx.astype(int) % 36 == 0) & (yy.astype(int) % 36 == 0)).astype(np.float32)
    arr += dots[..., None] * np.array([0, 28, 42], dtype=np.float32)

    base = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")

    # Horizontal sleek desktop-strip backing band (y: 508..931)
    strip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    sd.rectangle([0, 500, W, 940], fill=(6, 10, 20, 128))
    strip = strip.filter(ImageFilter.GaussianBlur(18))
    base = Image.alpha_composite(base, strip)

    # Subtle glowing horizontal accent lines across desktop width, fading at edges
    lines = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    for x in range(180, W - 180):
        dist = abs(x - W / 2) / (W / 2 - 180)
        alpha = int(max(0, (1.0 - dist ** 1.6)) * 135)
        ld.point((x, 508), fill=(0, 229, 255, alpha))
        ld.point((x, 509), fill=(0, 229, 255, alpha // 2))
        ld.point((x, 931), fill=(37, 99, 235, alpha))
        ld.point((x, 930), fill=(37, 99, 235, alpha // 2))
    base = Image.alpha_composite(base, lines)

    # SAFE ZONE CONSOLE: All-devices safe zone is x: 507..2053, y: 508..931 (1546 x 423)
    # Console card sits comfortably inside at x: 536..2024, y: 534..906
    cx1, cy1, cx2, cy2 = 536, 534, 2024, 906

    # Drop shadow under console
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shd = ImageDraw.Draw(shadow)
    shd.rounded_rectangle([cx1 - 8, cy1 + 10, cx2 + 8, cy2 + 18], radius=34, fill=(0, 0, 0, 185))
    shadow = shadow.filter(ImageFilter.GaussianBlur(22))
    base = Image.alpha_composite(base, shadow)

    # Frosted glass card fill
    card = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([cx1, cy1, cx2, cy2], radius=30, fill=(9, 15, 28, 208), outline=(56, 189, 248, 120), width=3)
    # Inner subtle highlight rim
    cd.rounded_rectangle([cx1 + 3, cy1 + 3, cx2 - 3, cy2 - 3], radius=28, outline=(255, 255, 255, 24), width=1)

    base = Image.alpha_composite(base, card)

    # Embed 3D Brushed-Titanium DT Logo Tile on the left of the safe-zone console
    tile_size = 276
    tx, ty = cx1 + 48, (cy1 + cy2 - tile_size) // 2  # x=584, y=582

    # Cyan glow behind logo tile
    tglow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    tgd = ImageDraw.Draw(tglow)
    tgd.rounded_rectangle([tx - 10, ty - 10, tx + tile_size + 10, ty + tile_size + 10], radius=36, fill=(0, 229, 255, 85))
    tglow = tglow.filter(ImageFilter.GaussianBlur(18))
    base = Image.alpha_composite(base, tglow)

    logo_im = Image.open(ARTIFACT_LOGO).convert("RGBA")
    # Crop slightly tighter so the 3D monitor emblem fills the tile richly
    m = int(logo_im.width * 0.08)
    logo_im = logo_im.crop((m, m, logo_im.width - m, logo_im.height - m)).resize(
        (tile_size, tile_size), Image.Resampling.LANCZOS
    )
    mask = Image.new("L", (tile_size, tile_size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, tile_size, tile_size], radius=28, fill=255)
    base.paste(logo_im, (tx, ty), mask)

    # Crisp metallic/cyan border around logo tile
    ui = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ud = ImageDraw.Draw(ui)
    ud.rounded_rectangle([tx, ty, tx + tile_size, ty + tile_size], radius=28, outline=(0, 229, 255, 190), width=3)

    # Vertical divider line between logo tile and typography
    div_x = tx + tile_size + 42  # x = 902
    ud.line([(div_x, cy1 + 54), (div_x, cy2 - 54)], fill=(56, 189, 248, 65), width=2)

    # TYPOGRAPHY BLOCK: x from 942 to 1985 (width = 1043 px, safely inside x <= 2024)
    text_x = div_x + 40  # 942

    # 1) Top Eyebrow Pill Badge
    f_eye = font("segoeuib.ttf", 22)
    eye_txt = "AMAZON TECH & WORKSPACE BUYING GUIDES"
    ew = measure_tracked_text(eye_txt, f_eye, tracking=3)
    pill_y1, pill_y2 = cy1 + 48, cy1 + 88  # 582..622
    ud.rounded_rectangle(
        [text_x, pill_y1, text_x + ew + 46, pill_y2],
        radius=20,
        fill=(0, 229, 255, 28),
        outline=(0, 229, 255, 150),
        width=2,
    )
    # Small glowing cyan dot inside pill
    ud.ellipse([text_x + 15, pill_y1 + 14, text_x + 27, pill_y1 + 26], fill=(0, 229, 255, 255))
    draw_tracked_text(ud, (text_x + 36, pill_y1 + 7), eye_txt, f_eye, fill=(125, 243, 255, 255), tracking=3)

    # 2) Hero Title: "DESKTECH" + electric cyan gradient badge "USA"
    f_hero = font("seguibl.ttf", 112)
    hero_y = cy1 + 98  # 632
    # Soft text shadow
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh_layer)
    draw_tracked_text(sh_d, (text_x + 4, hero_y + 6), "DESKTECH", f_hero, fill=(0, 0, 0, 190), tracking=3)
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(6))
    base = Image.alpha_composite(base, sh_layer)

    end_x = draw_tracked_text(ud, (text_x, hero_y), "DESKTECH", f_hero, fill=(248, 250, 252, 255), tracking=3)

    # "USA" vibrant gradient badge next to DESKTECH
    f_usa = font("seguibl.ttf", 72)
    usa_w = measure_tracked_text("USA", f_usa, tracking=3)
    bx1 = end_x + 22
    by1 = hero_y + 22
    bx2 = bx1 + usa_w + 46
    by2 = by1 + 88

    # Create cyan->blue horizontal gradient fill for USA badge
    grad_w, grad_h = bx2 - bx1, by2 - by1
    gx = np.linspace(0, 1, grad_w, dtype=np.float32)[None, :]
    grad_rgb = np.zeros((grad_h, grad_w, 4), dtype=np.uint8)
    grad_rgb[..., 0] = (0 * (1 - gx) + 37 * gx).astype(np.uint8)
    grad_rgb[..., 1] = (229 * (1 - gx) + 120 * gx).astype(np.uint8)
    grad_rgb[..., 2] = (255 * (1 - gx) + 245 * gx).astype(np.uint8)
    grad_rgb[..., 3] = 255
    grad_im = Image.fromarray(grad_rgb, mode="RGBA")
    bmask = Image.new("L", (grad_w, grad_h), 0)
    ImageDraw.Draw(bmask).rounded_rectangle([0, 0, grad_w, grad_h], radius=18, fill=255)

    base = Image.alpha_composite(base, ui)
    base.paste(grad_im, (bx1, by1), bmask)

    ui2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ud2 = ImageDraw.Draw(ui2)
    ud2.rounded_rectangle([bx1, by1, bx2, by2], radius=18, outline=(255, 255, 255, 175), width=2)
    usa_tw = measure_tracked_text("USA", f_usa, tracking=3)
    usa_bbox = f_usa.getbbox("USA")
    usa_th = usa_bbox[3] - usa_bbox[1]
    usa_tx = bx1 + (grad_w - usa_tw) // 2
    usa_ty = by1 + (grad_h - usa_th) // 2 - usa_bbox[1]
    draw_tracked_text(ud2, (usa_tx, usa_ty), "USA", f_usa, fill=(7, 12, 24, 255), tracking=3)

    # 3) Clean Category Feature Row
    f_cat = font("segoeuib.ttf", 28)
    cat_y = hero_y + 140  # 772
    cats = ["PC PERIPHERALS", "ERGONOMIC CHAIRS", "MONITORS", "TOP 5 REVIEWS"]
    cx_cur = text_x
    for idx, c_txt in enumerate(cats):
        cx_cur = draw_tracked_text(ud2, (cx_cur, cat_y), c_txt, f_cat, fill=(226, 232, 240, 245), tracking=1)
        if idx < len(cats) - 1:
            ud2.ellipse([cx_cur + 16, cat_y + 14, cx_cur + 24, cat_y + 22], fill=(0, 229, 255, 245))
            cx_cur += 40

    # 4) Bottom Tagline / Value Proposition
    f_bot = font("segoeuib.ttf", 23)
    bot_y = cat_y + 52  # 824
    ud2.rounded_rectangle([text_x, bot_y + 5, text_x + 8, bot_y + 27], radius=3, fill=(0, 229, 255, 255))
    draw_tracked_text(
        ud2,
        (text_x + 20, bot_y),
        "NO PAID HYPE  —  DATA-DRIVEN SPECS & HONEST BUY / SKIP VERDICTS",
        f_bot,
        fill=(148, 163, 184, 245),
        tracking=2,
    )

    final = Image.alpha_composite(base, ui2).convert("RGB")
    OUT_BANNER.parent.mkdir(parents=True, exist_ok=True)
    final.save(OUT_BANNER, optimize=True)
    sz_mb = OUT_BANNER.stat().st_size / (1024 * 1024)
    print(f"SAVED_BANNER: {OUT_BANNER} ({sz_mb:.2f} MB) | max_text_x={max(bx2, cx_cur)} (safe<=2024)")


if __name__ == "__main__":
    build_logo()
    build_banner()
