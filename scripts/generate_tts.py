import argparse
import asyncio
import json
import random
import re
import subprocess
from pathlib import Path

import edge_tts


def get_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def fmt_ts(sec: float) -> str:
    m, s = divmod(int(round(sec)), 60)
    return f"{m:02d}:{s:02d}"


def fmt_srt_time(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    s_total, ms = divmod(ms_total, 1000)
    m_total, s = divmod(s_total, 60)
    h, m = divmod(m_total, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_srt_time(ts: str) -> float:
    ts = ts.strip().replace(".", ",")
    hms, ms = ts.split(",")
    h, m, s = [int(x) for x in hms.split(":")]
    return h * 3600 + m * 60 + s + int(ms) / 1000.0


def wrap_srt_cues(raw_srt: str, max_chars: int = 44) -> list[tuple[float, float, str]]:
    blocks = re.split(r"\n\s*\n", raw_srt.strip())
    cues = []
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        ts_line = lines[1] if "-->" in lines[1] else (lines[0] if "-->" in lines[0] else None)
        if not ts_line:
            continue
        t_start_s, t_end_s = [p.strip() for p in ts_line.split("-->")]
        start_sec = parse_srt_time(t_start_s)
        end_sec = parse_srt_time(t_end_s)
        text_lines = lines[2:] if ts_line == lines[1] else lines[1:]
        full_text = " ".join(text_lines).strip()
        if not full_text:
            continue

        words = full_text.split()
        # Split long cues into sub-cues of <= 2 lines (<= max_chars per line)
        chunks = []
        cur_lines = []
        cur_line = ""
        for w in words:
            if len(cur_line) + len(w) + (1 if cur_line else 0) <= max_chars:
                cur_line = f"{cur_line} {w}".strip()
            else:
                if cur_line:
                    cur_lines.append(cur_line)
                cur_line = w
                if len(cur_lines) == 2:
                    chunks.append("\n".join(cur_lines))
                    cur_lines = []
        if cur_line:
            cur_lines.append(cur_line)
            if len(cur_lines) > 2:
                chunks.append("\n".join(cur_lines[:2]))
                chunks.append("\n".join(cur_lines[2:]))
            else:
                chunks.append("\n".join(cur_lines))

        if not chunks:
            continue
        span = max(0.2, end_sec - start_sec)
        total_len = sum(len(c) for c in chunks) or 1
        cur_t = start_sec
        for ch in chunks:
            dt = span * (len(ch) / total_len)
            cues.append((cur_t, cur_t + dt, ch))
            cur_t += dt
    return cues


def format_srt_cues(cues: list[tuple[float, float, str]], offset: float = 0.0, start_idx: int = 1) -> tuple[str, int]:
    out = []
    idx = start_idx
    for s, e, txt in cues:
        out.append(f"{idx}\n{fmt_srt_time(s + offset)} --> {fmt_srt_time(e + offset)}\n{txt}")
        idx += 1
    return "\n\n".join(out) + ("\n" if out else ""), idx


def humanize_tts_text(text: str) -> str:
    """Normalize stiff punctuation into natural breath pauses without breaking SRT word alignment."""
    t = text.replace("\u2014", ", ").replace("—", ", ").replace(";", ". ")
    t = re.sub(r"\s*--\s*", ", ", t)
    t = re.sub(r"\s{2,}", " ", t)
    t = re.sub(r",\s*,+", ",", t)
    return t.strip()


def split_tts_chunks(text: str, max_words: int = 34) -> list[str]:
    """Split narration into short sentence chunks so Edge-TTS never drops long WebSocket payloads."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if not sents:
        return [text.strip()] if text.strip() else []
    chunks = []
    cur = []
    cur_w = 0
    for s in sents:
        sw = len(s.split())
        if cur and cur_w + sw > max_words:
            chunks.append(" ".join(cur))
            cur = [s]
            cur_w = sw
        else:
            cur.append(s)
            cur_w += sw
    if cur:
        chunks.append(" ".join(cur))
    return chunks


async def _synth_once(text: str, voice: str, out_mp3: Path, rate: str, pitch: str) -> list[tuple[float, float, str]]:
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    submaker = edge_tts.SubMaker()
    with open(out_mp3, "wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                submaker.feed(chunk)
    if not out_mp3.exists() or out_mp3.stat().st_size < 512:
        raise RuntimeError(f"Empty audio returned ({out_mp3.stat().st_size if out_mp3.exists() else 0} bytes)")
    return wrap_srt_cues(submaker.get_srt(), max_chars=44)


async def synth_section(text: str, voice: str, raw_mp3: Path, srt_path: Path, rate: str = "+0%", pitch: str = "+0Hz") -> list[tuple[float, float, str]]:
    text = humanize_tts_text(text)
    # First 2 attempts: full section with jittered backoff
    for attempt in range(2):
        try:
            cues = await _synth_once(text, voice, raw_mp3, rate, pitch)
            formatted, _ = format_srt_cues(cues, offset=0.0, start_idx=1)
            srt_path.write_text(formatted, encoding="utf-8")
            return cues
        except Exception as e:
            wait_s = (3.5 * (attempt + 1)) + random.uniform(0.5, 2.5)
            print(f"  TTS full retry {attempt + 1}/2 ({wait_s:.1f}s wait): {e}", flush=True)
            await asyncio.sleep(wait_s)

    # Fallback: split into short sentence chunks (far less prone to Azure 1006 drops)
    chunks = split_tts_chunks(text, max_words=34)
    print(f"  TTS switching to chunked mode: {len(chunks)} short chunks", flush=True)
    chunk_dir = raw_mp3.parent / f"{raw_mp3.stem}_chunks"
    chunk_dir.mkdir(exist_ok=True)
    chunk_files = []
    all_cues = []
    offset_sec = 0.0
    for idx, ch_txt in enumerate(chunks):
        c_mp3 = chunk_dir / f"c_{idx:02d}.mp3"
        c_cues = None
        last_err = None
        for c_att in range(6):
            try:
                c_cues = await _synth_once(ch_txt, voice, c_mp3, rate, pitch)
                break
            except Exception as e:
                last_err = e
                wait_s = min(35.0, 2.5 * (1.7 ** c_att)) + random.uniform(0.5, 2.5)
                print(f"    chunk {idx + 1}/{len(chunks)} retry {c_att + 1}/6 ({wait_s:.1f}s wait): {e}", flush=True)
                await asyncio.sleep(wait_s)
        if c_cues is None:
            raise last_err
        chunk_files.append(c_mp3)
        cdur = get_duration(c_mp3)
        for s0, s1, txt in c_cues:
            all_cues.append((s0 + offset_sec, s1 + offset_sec, txt))
        offset_sec += cdur
        if idx < len(chunks) - 1:
            await asyncio.sleep(random.uniform(0.7, 1.5))

    concat_txt = chunk_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in chunk_files), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100", str(raw_mp3)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    formatted, _ = format_srt_cues(all_cues, offset=0.0, start_idx=1)
    srt_path.write_text(formatted, encoding="utf-8")
    return all_cues


CHANNEL_VOICES = {
    "wisebuyer": "en-US-ChristopherNeural",
    "desktech": "en-US-AndrewNeural",
    "homelab": "en-US-BrianNeural",
    "gearlab": "en-US-EricNeural",
}

CHANNEL_VOICE_PROFILES = {
    "wisebuyer": {"rate": "+6%", "pitch": "-2Hz"},
    "desktech": {"rate": "+8%", "pitch": "+0Hz"},
    "homelab": {"rate": "+5%", "pitch": "-1Hz"},
    "gearlab": {"rate": "+6%", "pitch": "-3Hz"},
}

BROADCAST_MASTER_AF = (
    "highpass=f=80,"
    "equalizer=f=180:t=q:w=1.2:g=2.5,"
    "equalizer=f=3500:t=q:w=1.5:g=2.0,"
    "equalizer=f=7000:t=q:w=2.0:g=-2.5,"
    "acompressor=threshold=-18dB:ratio=2.5:attack=15:release=140,"
    "loudnorm=I=-14:TP=-1.5:LRA=9"
)


def audit_hook_first_script(script: dict, rules: dict) -> list[str]:
    warnings = []
    sections = script.get("sections", [])
    if sections and sections[0].get("type") == "intro":
        intro_text = sections[0].get("text", "")
        intro_w = len(intro_text.split())
        hi = rules.get("intro_target_words", [24, 36])[1]
        if intro_w > hi + 2:
            warnings.append(f"Intro has {intro_w} words (target <= {hi} words for 8-12s hook)")
        if re.search(r"in this\s+.{1,30}\s+guide", intro_text, re.I):
            warnings.append("Intro uses generic 'In this ... guide' phrasing; replace with an open loop")

    body_text = " ".join(s.get("text", "") for s in sections if s.get("type") == "product")
    sents = [s.strip() for s in re.split(r"[.!?]+", body_text) if s.strip()]
    if sents:
        lengths = [len(s.split()) for s in sents]
        avg_len = sum(lengths) / len(lengths)
        max_len = max(lengths)
        if avg_len > rules.get("avg_sentence_words_max", 17):
            warnings.append(f"Avg product sentence is {avg_len:.1f} words (target <= {rules.get('avg_sentence_words_max', 17)})")
        if max_len > rules.get("max_sentence_words", 24):
            warnings.append(f"Longest product sentence is {max_len} words (target <= {rules.get('max_sentence_words', 24)})")

    full_text = " ".join(s.get("text", "") for s in sections)
    ai_cliches = [
        "undisputed powerhouse",
        "game-changer",
        "game changer",
        "delve into",
        "look no further",
        "in this video we",
        "stands out with dependable",
        "boasts",
    ]
    found_cliches = [p for p in ai_cliches if p in full_text.lower()]
    if found_cliches:
        warnings.append(f"AI-cliche phrases detected (rewrite conversationally): {', '.join(found_cliches)}")
    hits = {}
    for phrase in rules.get("banned_filler_words", []):
        cnt = len(re.findall(r"\b" + re.escape(phrase) + r"\b", full_text, re.I))
        if cnt:
            hits[phrase] = cnt
    if hits:
        warnings.append(f"AI filler words found: {hits}")
    return warnings


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["classic", "hook_first"], default=None, help="Script/pacing profile (default: products.json render_mode or classic)")
    parser.add_argument("--rate", default=None, help="Override Edge-TTS rate, e.g. '+8%%'")
    args = parser.parse_args()

    products_cfg = json.loads(Path("products.json").read_text(encoding="utf-8"))
    style_lib = json.loads(Path("STYLE_LIBRARY.json").read_text(encoding="utf-8")) if Path("STYLE_LIBRARY.json").exists() else {}
    profiles = style_lib.get("script_profiles", {})
    mode = args.mode or products_cfg.get("render_mode") or style_lib.get("active_render_mode", "classic")
    profile = profiles.get(mode, {})
    tts_rate = args.rate or profile.get("tts_rate", "+0%")

    ch = products_cfg.get("channel", "wisebuyer")
    voice = products_cfg.get("voice") or CHANNEL_VOICES.get(ch, "en-US-ChristopherNeural")
    vp = CHANNEL_VOICE_PROFILES.get(ch, {"rate": "+6%", "pitch": "+0Hz"})
    tts_rate = args.rate or products_cfg.get("tts_rate") or vp["rate"]
    tts_pitch = products_cfg.get("tts_pitch") or vp["pitch"]
    script = json.loads(Path("output/script.json").read_text(encoding="utf-8"))

    total_words = sum(len(s.get("text", "").split()) for s in script["sections"])
    print(f"PREFLIGHT_WORDS: {total_words} | CHANNEL: {ch} | VOICE: {voice} | MODE: {mode} | RATE: {tts_rate} | PITCH: {tts_pitch}", flush=True)
    if mode == "hook_first" and profile.get("script_rules"):
        for w in audit_hook_first_script(script, profile["script_rules"]):
            print(f"RETENTION_WARNING: {w}", flush=True)

    audio_dir = Path("audio")
    audio_dir.mkdir(exist_ok=True)
    tmp_dir = Path("tmp_refs")
    tmp_dir.mkdir(exist_ok=True)
    Path("output").mkdir(exist_ok=True)

    timeline = []
    cum_sec = 0.0
    global_srt_blocks = []
    global_idx = 1

    for sec in script["sections"]:
        sid = sec["id"]
        raw_mp3 = tmp_dir / f"{sid}_raw.mp3"
        norm_mp3 = audio_dir / f"{sid}.mp3"
        srt_path = audio_dir / f"{sid}.srt"

        cues = await synth_section(sec["text"], voice, raw_mp3, srt_path, rate=tts_rate, pitch=tts_pitch)

        # Broadcast podcast mastering chain (zero BGM, studio EQ + de-ess + comp + -14 LUFS)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_mp3),
                "-af",
                BROADCAST_MASTER_AF,
                "-ar",
                "44100",
                "-b:a",
                "192k",
                str(norm_mp3),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )

        dur = get_duration(norm_mp3)
        sec_srt_global, global_idx = format_srt_cues(cues, offset=cum_sec, start_idx=global_idx)
        if sec_srt_global.strip():
            global_srt_blocks.append(sec_srt_global.strip())

        timeline.append(
            {
                "id": sid,
                "type": sec["type"],
                "title": sec["title"],
                "rank": sec.get("rank"),
                "product_id": sec.get("product_id"),
                "audio_file": str(norm_mp3).replace("\\", "/"),
                "srt_file": str(srt_path).replace("\\", "/"),
                "start_sec": round(cum_sec, 3),
                "start_ts": fmt_ts(cum_sec),
                "duration_sec": round(dur, 3),
            }
        )
        cum_sec += dur
        print(f"[{sid}] dur={dur:.2f}s | start={fmt_ts(timeline[-1]['start_sec'])}", flush=True)
        await asyncio.sleep(random.uniform(1.6, 3.0))

    out_tl = {
        "total_duration_sec": round(cum_sec, 3),
        "total_duration_ts": fmt_ts(cum_sec),
        "sections": timeline,
    }
    Path("output/timeline.json").write_text(json.dumps(out_tl, indent=2), encoding="utf-8")
    Path("output/subtitles_us.srt").write_text("\n\n".join(global_srt_blocks) + "\n", encoding="utf-8")

    print(f"TOTAL_WORDS: {total_words} | TOTAL_DURATION: {cum_sec:.2f}s ({fmt_ts(cum_sec)})", flush=True)
    if cum_sec < 300:
        print(f"WARNING: Duration {cum_sec:.2f}s is under 300s (5:00)!", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
