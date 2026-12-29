import asyncio
import json
import re
import subprocess
from pathlib import Path

import cv2
import edge_tts
from PIL import Image, ImageDraw, ImageFilter, ImageFont

cv2.setUseOptimized(True)
cv2.setNumThreads(0)

W, H = 1080, 1920
FPS = 30


def _pick_h264_encoder() -> list[str]:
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
            return ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "23"]
    except Exception:
        pass
    return ["-c:v", "libx264", "-preset", "superfast"]


VIDEO_ENC_ARGS = _pick_h264_encoder()

SHORTS_DEFS = [
    {
        "id": "short_1_dewalt_dcw210b",
        "product_id": "product_1",
        "hook_top": "1.9 LBS • 14,000 OPM",
        "hook_sub": "DEWALT XR DCW210B",
        "text": (
            "Over 16,000 buyers agree this 95-dollar DEWALT XR beats sanders costing fifty bucks more. "
            "It weighs just 1.9 pounds bare yet packs a brushless motor hitting 14,000 orbits per minute with low-profile grip control. "
            "Tap the related video below for all 5 cordless orbital sanders ranked!"
        ),
    },
    {
        "id": "short_2_milwaukee_2648",
        "product_id": "product_2",
        "hook_top": "NO MORE CLOTH BAGS",
        "hook_sub": "MILWAUKEE M18 SANDER",
        "text": (
            "Hate floppy cloth sander bags that puff sawdust back into your face? "
            "The Milwaukee M18 2648-20 snaps on a rigid plastic dust canister that empties in two seconds, plus a universal shop-vac adapter in the box. "
            "Tap the related video below for our full Top 5 comparison!"
        ),
    },
    {
        "id": "short_3_makita_xob01z",
        "product_id": "product_3",
        "hook_top": "4.8★ SWIRL-FREE FINISH",
        "hook_sub": "MAKITA 18V LXT XOB01Z",
        "text": (
            "There is a reason 5,200+ woodworkers rate the Makita XOB01Z 4.8 stars. "
            "It pairs a wider one-eighth-inch orbit with a 3-speed electronic button and a pad brake that stops instantly so you never gouge hardwood. "
            "Tap the related video below to see where it ranks!"
        ),
    },
]


FONTS_DIR = Path(__file__).resolve().parent.parent / "STYLE_ASSETS" / "fonts"


def load_font(size: int):
    for c in [
        str(FONTS_DIR / "Font-Black.ttf"),
        str(FONTS_DIR / "Font-Bold.ttf"),
        "C:/Windows/Fonts/seguibl.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]:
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


def get_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def sec_to_ts(s: float) -> str:
    h, r = divmod(max(0.0, s), 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"


def ts_to_sec(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def shorten_srt(srt_path: Path, max_chars: int = 28):
    txt = srt_path.read_text(encoding="utf-8").strip()
    out_blocks = []
    idx = 1
    for b in re.split(r"\n\s*\n", txt):
        lines = [l.strip() for l in b.splitlines() if l.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        t0, t1 = [ts_to_sec(x.strip()) for x in lines[1].split("-->")]
        words = " ".join(lines[2:]).split()
        chunks, cur = [], ""
        for w in words:
            if len((cur + " " + w).strip()) > max_chars and cur:
                chunks.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        if cur:
            chunks.append(cur)
        total_chars = max(1, sum(len(c) for c in chunks))
        cur_t = t0
        for c in chunks:
            dt = (t1 - t0) * (len(c) / total_chars)
            out_blocks.append(f"{idx}\n{sec_to_ts(cur_t)} --> {sec_to_ts(cur_t + dt)}\n{c}")
            cur_t += dt
            idx += 1
    srt_path.write_text("\n\n".join(out_blocks) + "\n", encoding="utf-8")


async def synth_short_audio(text: str, voice: str, raw_mp3: Path, norm_mp3: Path, srt_path: Path):
    for attempt in range(5):
        try:
            comm = edge_tts.Communicate(text, voice)
            sub = edge_tts.SubMaker()
            with open(raw_mp3, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                        sub.feed(chunk)
            break
        except Exception as e:
            if attempt == 4:
                raise
            print(f"  Short TTS retry {attempt + 1}/4 after error: {e}", flush=True)
            await asyncio.sleep(3 * (attempt + 1))
    srt_path.write_text(sub.get_srt(), encoding="utf-8")
    shorten_srt(srt_path, max_chars=28)

    subprocess.run(
        ["ffmpeg", "-y", "-i", str(raw_mp3), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "44100", "-b:a", "192k", str(norm_mp3)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )


def make_vertical_slide(src_img: Path, out_jpg: Path):
    im = Image.open(src_img).convert("RGB")
    bg = im.resize((W, H), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=36))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (10, 14, 24)), 0.45)

    fg = im.copy()
    fg.thumbnail((W - 60, 960), Image.Resampling.LANCZOS)
    ox = (W - fg.width) // 2
    oy = 420 + (960 - fg.height) // 2
    bg.paste(fg, (ox, oy))
    bg.save(out_jpg, quality=92)


def make_hook_overlay(hook_top: str, hook_sub: str, out_png: Path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    f_top = load_font(54)
    f_sub = load_font(36)

    # Top safe header card (y: 150..360)
    d.rounded_rectangle([55, 145, W - 55, 255], radius=16, fill=(220, 25, 25, 245), outline=(255, 255, 255, 255), width=4)
    tb = d.textbbox((0, 0), hook_top, font=f_top)
    d.text((W // 2 - (tb[2] - tb[0]) // 2 - tb[0], 200 - (tb[3] - tb[1]) // 2 - tb[1]), hook_top, fill=(255, 255, 255, 255), font=f_top)

    d.rounded_rectangle([120, 272, W - 120, 345], radius=12, fill=(15, 23, 42, 235), outline=(251, 191, 36, 255), width=3)
    sb = d.textbbox((0, 0), hook_sub, font=f_sub)
    d.text((W // 2 - (sb[2] - sb[0]) // 2 - sb[0], 308 - (sb[3] - sb[1]) // 2 - sb[1]), hook_sub, fill=(253, 224, 71, 255), font=f_sub)

    img.save(out_png)


def render_vertical_image_clip(img_path: Path, dur: float, out_mp4: Path, log_file, zoom_in: bool = True):
    frames = max(1, int(round(dur * FPS)))
    img = cv2.imread(str(img_path))
    if img is None:
        raise RuntimeError(f"Cannot load {img_path}")
    if img.shape[1] != W or img.shape[0] != H:
        img = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
            "-an", *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(out_mp4),
        ],
        stdin=subprocess.PIPE,
        stdout=log_file,
        stderr=log_file,
    )
    cx, cy = W / 2.0, H / 2.0
    denom = max(1, frames - 1)
    for i in range(frames):
        t = i / denom
        scale = (1.0 + 0.06 * t) if zoom_in else (1.06 - 0.06 * t)
        M = cv2.getRotationMatrix2D((cx, cy), 0.0, scale)
        warped = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        proc.stdin.write(warped.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"FFmpeg pipe failed on {out_mp4}")


def render_vertical_video_clip(vid_path: Path, start_s: float, dur: float, out_mp4: Path, log_file):
    vf = (
        f"split[bg][fg];"
        f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:6,eq=brightness=-0.12[bgb];"
        f"[fg]scale={W-40}:960:force_original_aspect_ratio=decrease[fgf];"
        f"[bgb][fgf]overlay=(W-w)/2:420+(960-h)/2,fps={FPS},format=yuv420p"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{start_s:.2f}", "-i", str(vid_path), "-t", f"{dur:.3f}", "-filter_complex", vf, "-an", *VIDEO_ENC_ARGS, "-r", str(FPS), str(out_mp4)],
        stdout=log_file,
        stderr=log_file,
        check=True,
    )


CHANNEL_VOICES = {
    "wisebuyer": "en-US-ChristopherNeural",
    "desktech": "en-US-AndrewNeural",
    "homelab": "en-US-BrianNeural",
    "gearlab": "en-US-EricNeural",
}


async def main():
    products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8"))
    ch = products_cfg.get("channel", "wisebuyer")
    voice = products_cfg.get("voice") or CHANNEL_VOICES.get(ch, "en-US-ChristopherNeural")

    out_dir = Path("output/shorts")
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path("tmp_refs/shorts_work")
    work_dir.mkdir(parents=True, exist_ok=True)
    log_file = open("logs/shorts_build.log", "w", encoding="utf-8")

    results = []
    short_meta_path = Path("output/shorts_meta.json")
    short_defs = SHORTS_DEFS
    if short_meta_path.exists():
        meta = json.loads(short_meta_path.read_text(encoding="utf-8"))
        dynamic_defs = []
        for k, v in meta.items():
            if isinstance(v, dict) and v.get("text") and v.get("hook_top"):
                dynamic_defs.append({
                    "id": k,
                    "product_id": v.get("product_id", "product_1"),
                    "hook_top": v["hook_top"],
                    "hook_sub": v.get("hook_sub", ""),
                    "text": v["text"],
                })
        if dynamic_defs:
            short_defs = dynamic_defs

    for sdef in short_defs:
        sid = sdef["id"]
        pid = sdef["product_id"]
        raw_mp3 = work_dir / f"{sid}_raw.mp3"
        norm_mp3 = work_dir / f"{sid}.mp3"
        srt_path = work_dir / f"{sid}.srt"

        await synth_short_audio(sdef["text"], voice, raw_mp3, norm_mp3, srt_path)
        dur = get_duration(norm_mp3)

        pdir = Path("assets") / pid
        imgs = sorted(pdir.glob("img_*.jpg")) + sorted(pdir.glob("img_*.png"))
        vids = sorted(pdir.glob("vid_*.mp4"))

        clips = []
        rem = dur
        if vids:
            for vp in vids:
                try:
                    vdur = get_duration(vp)
                except Exception:
                    vdur = 0.0
                if vdur >= 4.0:
                    vlen = min(12.0, max(5.0, vdur - 2.0))
                    vc = work_dir / f"{sid}_vid.mp4"
                    render_vertical_video_clip(vp, 1.0, vlen, vc, log_file)
                    clips.append(vc)
                    rem -= vlen
                    break

        sel_imgs = imgs[:5] if len(imgs) >= 5 else imgs
        per_im = rem / max(1, len(sel_imgs))
        for idx, im in enumerate(sel_imgs):
            slide_jpg = work_dir / f"{sid}_s_{idx}.jpg"
            make_vertical_slide(im, slide_jpg)
            ic = work_dir / f"{sid}_im_{idx}.mp4"
            render_vertical_image_clip(slide_jpg, per_im, ic, log_file, zoom_in=(idx % 2 == 0))
            clips.append(ic)

        clist = work_dir / f"{sid}_list.txt"
        clist.write_text("\n".join([f"file '{c.resolve().as_posix()}'" for c in clips]), encoding="utf-8")
        raw_vid = work_dir / f"{sid}_raw.mp4"
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(clist), "-c", "copy", str(raw_vid)], stdout=log_file, stderr=log_file, check=True)

        hook_png = work_dir / f"{sid}_hook.png"
        make_hook_overlay(sdef["hook_top"], sdef["hook_sub"], hook_png)

        final_short = out_dir / f"{sid}.mp4"
        fc = "[0:v][1:v]overlay=0:0[vout]"
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_vid), "-i", str(hook_png), "-i", str(norm_mp3),
                "-filter_complex", fc, "-map", "[vout]", "-map", "2:a",
                *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.3f}", str(final_short),
            ],
            stdout=log_file,
            stderr=log_file,
            check=True,
        )
        results.append((final_short, dur))
        print(f"SHORT_RENDERED: {final_short.name} ({dur:.2f}s)")

    log_file.close()


if __name__ == "__main__":
    asyncio.run(main())
