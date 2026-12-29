import argparse
import json
import zlib
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

FONTS_DIR = Path(__file__).resolve().parent.parent / "STYLE_ASSETS" / "fonts"


def load_font(size: int, italic: bool = False):
    bundled = (
        [FONTS_DIR / "Font-BlackItalic.ttf", FONTS_DIR / "Font-Black.ttf", FONTS_DIR / "Font-Bold.ttf"]
        if italic
        else [FONTS_DIR / "Font-Black.ttf", FONTS_DIR / "Font-Bold.ttf"]
    )
    sys_cands = (
        [
            "C:/Windows/Fonts/seguibli.ttf",
            "C:/Windows/Fonts/arialbi.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-BoldItalic.ttf",
        ]
        if italic
        else [
            "C:/Windows/Fonts/seguibl.ttf",
            "C:/Windows/Fonts/ariblk.ttf",
            "C:/Windows/Fonts/impact.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        ]
    )
    for c in [str(p) for p in bundled] + sys_cands:
        try:
            return ImageFont.truetype(c, size)
        except Exception:
            pass
    usr_fonts = Path("/usr/share/fonts")
    if usr_fonts.exists():
        for p in sorted(usr_fonts.rglob("*.ttf")):
            if "bold" in p.name.lower() or "black" in p.name.lower():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def pick_channel_backdrop(channel: str, niche: str) -> Path | None:
    """Pick a deterministic channel-specific 16:9 backdrop from templates/thumbnails/thumbnail_rotation.json."""
    root = Path(__file__).resolve().parent.parent
    rot_path = root / "templates" / "thumbnails" / "thumbnail_rotation.json"
    if rot_path.exists():
        try:
            rot = json.loads(rot_path.read_text(encoding="utf-8"))
            tpls = rot.get("channels", {}).get(channel, {}).get("templates", [])
            valid = [root / t["file"] for t in tpls if (root / t["file"]).exists()]
            if valid:
                idx = zlib.crc32(f"{channel}:{niche}".encode("utf-8")) % len(valid)
                return valid[idx]
        except Exception:
            pass
    return None


def make_wood_table_backdrop(W: int, H: int, table_y: int = 515, outdoor_bg: Path | None = None, channel: str = "wisebuyer", niche: str = "") -> Image.Image:
    """Use channel-specific 16:9 backdrop template when available, else clean wood tabletop."""
    ch_bg = pick_channel_backdrop(channel, niche)
    if ch_bg is not None:
        bg = Image.open(ch_bg).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        bg = ImageEnhance.Color(bg).enhance(1.10)
        bg = ImageEnhance.Contrast(bg).enhance(1.06)
        return bg.convert("RGBA")

    trusted_bg = Path(__file__).resolve().parent.parent / "STYLE_ASSETS" / "trusted_backdrop.jpg"
    if outdoor_bg is None and channel == "wisebuyer" and trusted_bg.exists():
        bg = Image.open(trusted_bg).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        bg = ImageEnhance.Color(bg).enhance(1.12)
        bg = ImageEnhance.Contrast(bg).enhance(1.06)
        return bg.convert("RGBA")

    yy, xx = np.mgrid[0:H, 0:W]

    if outdoor_bg and outdoor_bg.exists():
        bg = Image.open(outdoor_bg).convert("RGB").resize((W, H), Image.Resampling.BILINEAR)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=16))
        bg = ImageEnhance.Color(bg).enhance(1.35)
        bg = ImageEnhance.Brightness(bg).enhance(0.90)
        arr = np.array(bg, dtype=np.float32)
    else:
        # Vibrant studio green gradient (matches reference Car Vacuum / Microscope / Coffee Grinder)
        dist = np.sqrt(((xx - W * 0.5) / (W * 0.55)) ** 2 + ((yy - H * 0.42) / (H * 0.48)) ** 2)
        glow = np.clip(1.0 - dist, 0.0, 1.0) ** 1.3
        arr = np.zeros((H, W, 3), dtype=np.float32)
        arr[:, :, 0] = 18 + glow * 45
        arr[:, :, 1] = 85 + glow * 95
        arr[:, :, 2] = 16 + glow * 28

    # Warm wooden tabletop across bottom (y >= table_y)
    table_h = H - table_y
    ty = np.clip((yy[table_y:, :] - table_y) / max(1, table_h), 0.0, 1.0)
    # Subtle horizontal wood grain streaks
    rng = np.random.default_rng(42)
    grain_noise = rng.normal(0, 6, (table_h, 1)).astype(np.float32)
    wood_r = 212 - 36 * ty + grain_noise
    wood_g = 172 - 34 * ty + grain_noise * 0.8
    wood_b = 128 - 28 * ty + grain_noise * 0.6

    arr[table_y:, :, 0] = np.clip(wood_r, 0, 255)
    arr[table_y:, :, 1] = np.clip(wood_g, 0, 255)
    arr[table_y:, :, 2] = np.clip(wood_b, 0, 255)

    # Subtle horizon shadow line on back edge of wood table
    for dy in range(14):
        alpha = (1.0 - dy / 14.0) * 0.35
        arr[table_y + dy, :, :] *= (1.0 - alpha)

    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")


def paste_source_image(canvas: Image.Image, source_image: Image.Image, center_x: int, bottom_y: int, target_h: int = 400, max_w: int = 235):
    """Place a full source product photo on the thumbnail while preserving its background."""
    im = source_image.copy().convert("RGBA")
    scale = min(target_h / max(1, im.height), max_w / max(1, im.width))
    im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.LANCZOS)

    # Ground contact shadow oval on tabletop
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sw = int(im.width * 0.82)
    sh_h = 26
    ImageDraw.Draw(sh).ellipse(
        [center_x - sw // 2, bottom_y - sh_h // 2, center_x + sw // 2, bottom_y + sh_h // 2],
        fill=(15, 10, 5, 135),
    )
    canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(radius=9)))

    px = center_x - im.width // 2
    py = bottom_y - im.height
    frame_shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(frame_shadow).rectangle(
        [px + 5, py + 7, px + im.width + 5, py + im.height + 7],
        fill=(0, 0, 0, 105),
    )
    canvas.alpha_composite(frame_shadow.filter(ImageFilter.GaussianBlur(radius=9)))
    canvas.alpha_composite(im, (px, py))
    ImageDraw.Draw(canvas).rectangle([px, py, px + im.width - 1, py + im.height - 1], outline=(245, 245, 245, 170), width=2)


def draw_clean_header_bar(canvas: Image.Image, category_label: str):
    """Sharp Black [TOP 5] + Bright Red [Category] banner matching @TrustedTop5Picks."""
    draw = ImageDraw.Draw(canvas)
    f_top = load_font(68)
    f_cat = load_font(64)

    # Top-left Black Box: TOP 5 (@TrustedTop5Picks style)
    tb = draw.textbbox((0, 0), "TOP 5", font=f_top)
    top_w = (tb[2] - tb[0]) + 52
    blk_box = [34, 24, 34 + top_w, 122]
    draw.rectangle(blk_box, fill=(14, 14, 14, 255))
    draw.text(
        ((blk_box[0] + blk_box[2]) // 2 - (tb[2] - tb[0]) // 2 - tb[0], (blk_box[1] + blk_box[3]) // 2 - (tb[3] - tb[1]) // 2 - tb[1]),
        "TOP 5",
        fill=(255, 255, 255, 255),
        font=f_top,
    )

    # Top-right Bright Red Box: Category Name (@TrustedTop5Picks style)
    rx1 = blk_box[2] + 30
    max_red_w = canvas.width - rx1 - 34
    cb = draw.textbbox((0, 0), category_label, font=f_cat)
    if (cb[2] - cb[0]) + 56 <= max_red_w:
        cat_w = (cb[2] - cb[0]) + 56
        red_box = [rx1, 24, rx1 + cat_w, 122]
        draw.rectangle(red_box, fill=(237, 20, 20, 255))
        draw.text(
            ((red_box[0] + red_box[2]) // 2 - (cb[2] - cb[0]) // 2 - cb[0], (red_box[1] + red_box[3]) // 2 - (cb[3] - cb[1]) // 2 - cb[1]),
            category_label,
            fill=(255, 255, 255, 255),
            font=f_cat,
        )
    else:
        f_cat2 = load_font(54)
        words = category_label.split()
        mid = max(1, len(words) // 2)
        l1 = " ".join(words[:mid])
        l2 = " ".join(words[mid:])
        b1 = draw.textbbox((0, 0), l1, font=f_cat2)
        b2 = draw.textbbox((0, 0), l2, font=f_cat2)
        tw = min(max_red_w, max(b1[2] - b1[0], b2[2] - b2[0]) + 56)
        red_box = [rx1, 24, rx1 + tw, 174]
        draw.rectangle(red_box, fill=(237, 20, 20, 255))
        cx = (red_box[0] + red_box[2]) // 2
        draw.text((cx - (b1[2] - b1[0]) // 2 - b1[0], 36 - b1[1]), l1, fill=(255, 255, 255, 255), font=f_cat2)
        draw.text((cx - (b2[2] - b2[0]) // 2 - b2[0], 102 - b2[1]), l2, fill=(255, 255, 255, 255), font=f_cat2)


def draw_outlier_banner(canvas: Image.Image, category_label: str):
    """High-CTR tilted TOP 5 BEST + yellow/white outlined category header."""
    W, H = canvas.size
    banner = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(banner)

    # Red pill for TOP 5 BEST
    f_top = load_font(54, italic=True)
    top_txt = "TOP 5 BEST"
    tb = bd.textbbox((0, 0), top_txt, font=f_top)
    tw = (tb[2] - tb[0]) + 56
    bx0 = (W - tw) // 2
    bd.rectangle([bx0, 24, bx0 + tw, 102], fill=(225, 20, 20, 255), outline=(255, 255, 255, 255), width=4)
    bd.text((bx0 + 28 - tb[0], 63 - (tb[3] - tb[1]) // 2 - tb[1]), top_txt, fill=(255, 255, 255, 255), font=f_top)

    # Giant yellow outlined Category text
    f_cat = load_font(86, italic=True)
    cb = bd.textbbox((0, 0), category_label.upper(), font=f_cat)
    cx = (W - (cb[2] - cb[0])) // 2 - cb[0]
    bd.text((cx, 112), category_label.upper(), font=f_cat, fill=(253, 224, 71, 255), stroke_width=10, stroke_fill=(10, 10, 10, 255))

    tilted = banner.rotate(4.0, resample=Image.Resampling.BICUBIC, center=(W // 2, 120))
    canvas.alpha_composite(tilted)


def get_product_images():
    """Load original product images without altering or removing their backgrounds."""
    products = json.loads(Path("products.json").read_text(encoding="utf-8"))["products"]
    # Explicit clean crop overrides for current bypass pruner batch; generic fallback for any niche
    overrides = {
        "assets/product_5": ("img_01.jpg", None, 0),
        "assets/product_4": ("img_01.jpg", None, 0),
        "assets/product_3": ("img_01.jpg", None, 0),
        "assets/product_2": ("img_01.jpg", None, 0),
        "assets/product_1": ("img_01.jpg", None, 0),
    }
    images = []
    for prod in products:
        pdir = Path("assets") / prod["id"]
        key = f"assets/{prod['id']}"
        if key in overrides and (pdir / overrides[key][0]).exists():
            fn, cbox, rot = overrides[key]
            im = Image.open(pdir / fn).convert("RGBA")
            if rot:
                im = im.rotate(rot, resample=Image.Resampling.BICUBIC, expand=True)
            images.append(im)
        else:
            imgs = sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png"))
            if imgs:
                images.append(Image.open(imgs[0]).convert("RGBA"))
    return images


def draw_viral_buying_guide(canvas: Image.Image, category_label: str, channel_key: str = "wisebuyer"):
    """High-CTR 3D Shield + Tilted BEST / <CATEGORY> / BUYING GUIDE + Gold Seal style (programmatic fallback matching Nano Banana reference)."""
    W, H = canvas.size
    brand_map = {
        "wisebuyer": "WISE BUYER PICKS",
        "desktech": "DESKTECH USA",
        "homelab": "HOMELAB USA",
        "gearlab": "GEARLAB USA",
    }
    brand_txt = brand_map.get(channel_key, "WISE BUYER PICKS")

    # Warm golden sun-bloom glow upper-left
    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow_layer).ellipse([-120, -140, 560, 440], fill=(255, 240, 180, 75))
    canvas.alpha_composite(glow_layer.filter(ImageFilter.GaussianBlur(radius=65)))

    # 1) Top-Left 3D Metallic Gold & Navy Shield (x=34..294, y=22..322)
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_layer)
    scx = 166
    shield_pts = [
        (scx - 122, 56), (scx, 26), (scx + 122, 56),
        (scx + 116, 178), (scx + 76, 250), (scx, 304),
        (scx - 76, 250), (scx - 116, 178),
    ]
    sd.polygon([(x + 6, y + 10) for x, y in shield_pts], fill=(0, 0, 0, 185))
    canvas.alpha_composite(sh_layer.filter(ImageFilter.GaussianBlur(radius=14)))

    shd = ImageDraw.Draw(canvas)
    shd.polygon(shield_pts, fill=(245, 145, 24, 255), outline=(254, 240, 138, 255))
    inner_pts = [
        (scx - 108, 66), (scx, 40), (scx + 108, 66),
        (scx + 102, 174), (scx + 66, 238), (scx, 286),
        (scx - 66, 238), (scx - 102, 174),
    ]
    shd.polygon(inner_pts, fill=(14, 30, 48, 255), outline=(251, 191, 36, 230))

    f_brand = load_font(20)
    shd.text((scx, 78), brand_txt, font=f_brand, fill=(254, 240, 138, 255), anchor="mm")
    shd.text((scx - 16, 152), "5", font=load_font(118), fill=(251, 146, 36, 255), stroke_width=4, stroke_fill=(254, 243, 199, 255), anchor="mm")
    # Crisp white checkmark inside shield
    shd.line([(scx + 30, 142), (scx + 48, 162), (scx + 80, 118)], fill=(255, 255, 255, 255), width=11)

    # Gold ribbon across lower shield
    rb = [
        (scx - 134, 224), (scx + 134, 224), (scx + 120, 248),
        (scx + 134, 272), (scx - 134, 272), (scx - 120, 248),
    ]
    shd.polygon(rb, fill=(245, 194, 66, 255), outline=(146, 64, 14, 255))
    shd.text((scx, 248), "TOP PICKS", font=load_font(27), fill=(17, 24, 39, 255), anchor="mm")

    # 2) Top-Right Tilted Glossy 3D Banner Stack (BEST / <CATEGORY> / BUYING GUIDE)
    stk = Image.new("RGBA", (980, 340), (0, 0, 0, 0))
    stkd = ImageDraw.Draw(stk)
    # "BEST" capsule
    stkd.rounded_rectangle([140, 16, 390, 88], radius=18, fill=(24, 24, 32, 250), outline=(249, 115, 22, 255), width=5)
    stkd.text((265, 52), "BEST", font=load_font(54, italic=True), fill=(251, 191, 36, 255), anchor="mm")

    # Main category glossy pill
    cat_txt = category_label.upper().replace("BEST 5 ", "").replace("BEST ", "").strip()
    f_cat = load_font(86, italic=True)
    cb = stkd.textbbox((0, 0), cat_txt, font=f_cat)
    if (cb[2] - cb[0]) > 840:
        f_cat = load_font(68, italic=True)
        cb = stkd.textbbox((0, 0), cat_txt, font=f_cat)
    cw = min(920, (cb[2] - cb[0]) + 74)
    cx0 = (980 - cw) // 2
    stkd.rounded_rectangle([cx0, 88, cx0 + cw, 204], radius=28, fill=(18, 22, 30, 252), outline=(249, 115, 22, 255), width=7)
    stkd.text((490, 146), cat_txt, font=f_cat, fill=(255, 255, 255, 255), stroke_width=6, stroke_fill=(12, 12, 16, 255), anchor="mm")

    # Red "BUYING GUIDE" ribbon below
    stkd.rounded_rectangle([290, 200, 790, 266], radius=10, fill=(220, 30, 30, 255), outline=(255, 255, 255, 210), width=3)
    stkd.text((540, 233), "BUYING GUIDE", font=load_font(42, italic=True), fill=(255, 255, 255, 255), anchor="mm")

    stk_rot = stk.rotate(4.0, resample=Image.Resampling.BICUBIC, expand=True)
    # Soft drop shadow under tilted stack
    stk_sh = Image.new("RGBA", stk_rot.size, (0, 0, 0, 0))
    stk_sh.paste((0, 0, 0, 255), (0, 0), stk_rot.split()[3].point(lambda p: int(p * 0.6)))
    stk_sh = stk_sh.filter(ImageFilter.GaussianBlur(radius=12))
    canvas.alpha_composite(stk_sh, (290, 24))
    canvas.alpha_composite(stk_rot, (282, 16))

    # 3) Bottom-Left Slanted Red Ribbon: DON'T BUY UNTIL YOU WATCH!
    rib = Image.new("RGBA", (340, 110), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rib)
    rd.rectangle([10, 16, 326, 94], fill=(215, 24, 24, 255), outline=(127, 29, 29, 255), width=3)
    rd.text((168, 40), "DON'T BUY UNTIL", font=load_font(25, italic=True), fill=(255, 255, 255, 255), anchor="mm")
    rd.text((168, 70), "YOU WATCH!", font=load_font(26, italic=True), fill=(254, 240, 138, 255), anchor="mm")
    rib_rot = rib.rotate(5.0, resample=Image.Resampling.BICUBIC, expand=True)
    canvas.alpha_composite(rib_rot, (10, H - 108))

    # 4) Right Gold Rosette Seal: #1 BEST OVERALL + Small Product Gold Pills
    import math
    rx, ry = 1178, 608
    seal_pts = []
    for k in range(36):
        ang = math.radians(k * 10)
        rad = 56 if k % 2 == 0 else 48
        seal_pts.append((rx + rad * math.cos(ang), ry + rad * math.sin(ang)))
    # Ribbon tails below rosette
    d_ov = ImageDraw.Draw(canvas)
    d_ov.polygon([(rx - 26, ry + 36), (rx - 4, ry + 36), (rx - 12, ry + 86), (rx - 26, ry + 72), (rx - 38, ry + 86)], fill=(202, 138, 4, 255))
    d_ov.polygon([(rx + 4, ry + 36), (rx + 26, ry + 36), (rx + 38, ry + 86), (rx + 24, ry + 72), (rx + 12, ry + 86)], fill=(202, 138, 4, 255))
    d_ov.polygon(seal_pts, fill=(245, 194, 52, 255), outline=(161, 98, 7, 255))
    d_ov.ellipse([rx - 41, ry - 41, rx + 41, ry + 41], fill=(250, 204, 21, 255), outline=(146, 64, 14, 255), width=2)
    d_ov.text((rx, ry - 15), "#1", font=load_font(24), fill=(17, 24, 39, 255), anchor="mm")
    d_ov.text((rx, ry + 7), "BEST", font=load_font(16), fill=(17, 24, 39, 255), anchor="mm")
    d_ov.text((rx, ry + 23), "OVERALL", font=load_font(12), fill=(17, 24, 39, 255), anchor="mm")

    # Small gold pill tags over budget/value picks
    for px, py, line1 in [(415, 672, "BEST BUDGET"), (895, 672, "BEST VALUE")]:
        d_ov.rounded_rectangle([px - 68, py - 18, px + 68, py + 18], radius=10, fill=(245, 194, 52, 245), outline=(146, 64, 14, 255), width=2)
        d_ov.text((px, py), line1, font=load_font(16), fill=(17, 24, 39, 255), anchor="mm")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--style", choices=["tabletop", "outlier", "viral"], default="viral")
    parser.add_argument("--title", default="Bypass Pruning Shears")
    parser.add_argument("--out", default="output/thumbnail.jpg")
    args = parser.parse_args()

    W, H = 1280, 720
    pmeta = json.loads(Path("products.json").read_text(encoding="utf-8")) if Path("products.json").exists() else {}
    ch_key = pmeta.get("channel", "wisebuyer")
    niche = pmeta.get("niche", args.title)
    canvas = make_wood_table_backdrop(W, H, table_y=525, outdoor_bg=None, channel=ch_key, niche=niche)

    product_images = get_product_images()
    if args.style == "viral":
        # Arrange all 5 source photos across lower 56% leaving the header areas clear.
        xs = [165, 405, 645, 885, 1125]
        bys = [655, 670, 682, 686, 694]
        for idx, im in enumerate(product_images[:5]):
            paste_source_image(canvas, im, xs[idx], bottom_y=bys[idx], target_h=350, max_w=235)
        ch_key = json.loads(Path("products.json").read_text(encoding="utf-8")).get("channel", "wisebuyer")
        draw_viral_buying_guide(canvas, args.title, ch_key)
    else:
        avg_ar = sum(im.width / max(1, im.height) for im in product_images[:5]) / max(1, len(product_images[:5]))
        if len(product_images) >= 5 and avg_ar > 0.90:
            # Wide products: 3D staggered 2-back (#4, #2) + 3-front (#5, #3, #1) deck formation with clean separation
            back_slots = [(1, 410, 588, 370, 295), (3, 870, 588, 370, 295)]
            front_slots = [(0, 185, 696, 420, 325), (2, 640, 698, 445, 330), (4, 1095, 696, 420, 325)]
            for idx, cx, by, th, mw in back_slots + front_slots:
                paste_source_image(canvas, product_images[idx], cx, bottom_y=by, target_h=th, max_w=mw)
        else:
            xs = [135, 385, 640, 895, 1145]
            heights = [465, 505, 550, 505, 465]
            for idx, im in enumerate(product_images[:5]):
                paste_source_image(canvas, im, xs[idx], bottom_y=696, target_h=heights[idx], max_w=248)

        if args.style == "outlier":
            draw_outlier_banner(canvas, args.title)
        else:
            draw_clean_header_bar(canvas, args.title)

    out = Path(args.out)
    canvas.convert("RGB").save(out, quality=96)
    print(f"THUMBNAIL_SAVED: {out}")

    # Also generate Thumbnail B (High-CTR "DON'T WASTE $ vs #1 WINNER" A/B Test variant)
    if len(product_images) >= 5 and out.name == "thumbnail.jpg":
        ab = Image.new("RGBA", (W, H), (12, 16, 26, 255))
        abd = ImageDraw.Draw(ab)
        # Left half: dark red warning | Right half: rich emerald winner
        abd.rectangle([0, 0, W // 2, H], fill=(45, 12, 16, 255))
        abd.rectangle([W // 2, 0, W, H], fill=(10, 46, 28, 255))
        abd.line([(W // 2, 0), (W // 2, H)], fill=(255, 255, 255, 220), width=8)

        # Paste #5 (budget/compromise) on left, #1 (Winner) on right
        paste_source_image(ab, product_images[0], W // 4, bottom_y=640, target_h=430, max_w=460)
        paste_source_image(ab, product_images[4], (W * 3) // 4, bottom_y=640, target_h=460, max_w=480)

        f_hdr = load_font(54, italic=True)
        abd.rectangle([40, 28, W // 2 - 40, 112], fill=(220, 38, 38, 245), outline=(255, 255, 255, 255), width=4)
        abd.text((W // 4, 70), "DON'T BUY?", font=f_hdr, fill=(255, 255, 255, 255), anchor="mm")

        abd.rectangle([W // 2 + 40, 28, W - 40, 112], fill=(16, 185, 129, 245), outline=(255, 255, 255, 255), width=4)
        abd.text(((W * 3) // 4, 70), "#1 WINNER!", font=f_hdr, fill=(6, 22, 16, 255), anchor="mm")

        # VS circle in center
        abd.ellipse([W // 2 - 58, H // 2 - 58, W // 2 + 58, H // 2 + 58], fill=(250, 204, 21, 255), outline=(10, 10, 10, 255), width=6)
        abd.text((W // 2, H // 2), "VS", font=load_font(48, italic=True), fill=(10, 10, 10, 255), anchor="mm")

        ab_out = out.with_name("thumbnail_b_vs.jpg")
        ab.convert("RGB").save(ab_out, quality=96)
        print(f"THUMBNAIL_B_SAVED: {ab_out}")


if __name__ == "__main__":
    main()
