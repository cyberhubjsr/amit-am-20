import json
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def extract_video_thumb(vid_path: Path, out_jpg: Path) -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-ss", "00:00:02", "-i", str(vid_path), "-vframes", "1", "-q:v", "2", str(out_jpg)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return out_jpg.exists()
    except Exception:
        return False


def main():
    products = json.loads(Path("products.json").read_text(encoding="utf-8"))["products"]
    items = []
    tmp_dir = Path("tmp_refs")
    tmp_dir.mkdir(exist_ok=True)

    for prod in products:
        pid = prod["id"]
        pdir = Path("assets") / pid
        for f in sorted(pdir.iterdir()):
            if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                items.append((f"{pid}/{f.name}", f))
            elif f.suffix.lower() == ".mp4":
                thumb = tmp_dir / f"{pid}_{f.stem}_thumb.jpg"
                if extract_video_thumb(f, thumb):
                    items.append((f"{pid}/{f.name}", thumb))

    cols = 6
    cell_w, cell_h = 320, 240
    rows = (len(items) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * cell_w, max(1, rows) * cell_h), (24, 24, 24))
    draw = ImageDraw.Draw(canvas)

    font_cands = [
        str(Path(__file__).resolve().parent.parent / "STYLE_ASSETS" / "fonts" / "Font-Bold.ttf"),
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    font = None
    for fc in font_cands:
        if Path(fc).exists():
            try:
                font = ImageFont.truetype(fc, 16)
                break
            except Exception:
                pass
    if font is None:
        try:
            font = ImageFont.load_default(size=16)
        except TypeError:
            font = ImageFont.load_default()

    mapping = {}
    for idx, (label, img_path) in enumerate(items, 1):
        r, c = divmod(idx - 1, cols)
        x, y = c * cell_w, r * cell_h
        try:
            im = Image.open(img_path).convert("RGB")
            im.thumbnail((cell_w - 10, cell_h - 30))
            ox = x + (cell_w - im.width) // 2
            oy = y + 24 + (cell_h - 30 - im.height) // 2
            canvas.paste(im, (ox, oy))
        except Exception:
            pass
        draw.rectangle([x, y, x + cell_w, y + 22], fill=(0, 0, 0))
        draw.text((x + 6, y + 3), f"#{idx} {label}", fill=(255, 220, 0), font=font)
        mapping[idx] = label

    out_grid = Path("assets/audit_grid_1.jpg")
    canvas.save(out_grid, quality=85)
    Path("assets/audit_mapping.json").write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    print(f"GRID_SAVED: {out_grid} ({len(items)} items)")


if __name__ == "__main__":
    main()
