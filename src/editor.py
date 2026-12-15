"""FFmpeg vertical 9:16 Shorts renderer with burned-in English captions (zero watermarks)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from src.fetcher import TranscriptSegment
from src.scorer import ClipCandidate


def _fmt_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hrs}:{mins:02d}:{secs:02d}.{centis:02d}"


def _chunk_caption_events(
    segments: list[TranscriptSegment], clip_start: float, clip_end: float
) -> list[tuple[float, float, str]]:
    """Split transcript segments into punchy 3-5 word Shorts caption blocks."""
    events: list[tuple[float, float, str]] = []
    for seg in segments:
        s = max(clip_start, seg.start) - clip_start
        e = min(clip_end, seg.end) - clip_start
        if e <= s + 0.15:
            continue
        words = seg.text.strip().split()
        if not words:
            continue
        chunk_size = 4
        chunks = [words[i : i + chunk_size] for i in range(0, len(words), chunk_size)]
        total_words = len(words)
        cursor = s
        for chunk in chunks:
            frac = len(chunk) / total_words
            chunk_dur = max(0.25, (e - s) * frac)
            chunk_end = min(clip_end - clip_start, cursor + chunk_dur)
            line = " ".join(chunk).replace("{", "").replace("}", "")
            events.append((cursor, chunk_end, line.upper()))
            cursor = chunk_end
    return events


def write_ass_subtitles(
    cand: ClipCandidate, ass_path: Path, width: int = 1080, height: int = 1920, font_size: int = 58
) -> None:
    """Create a clean, watermark-free ASS subtitle file for YouTube Shorts."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,380,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = _chunk_caption_events(cand.segments, cand.start_sec, cand.end_sec)
    lines = [header]
    for start_t, end_t, text in events:
        lines.append(
            f"Dialogue: 0,{_fmt_ass_time(start_t)},{_fmt_ass_time(end_t)},Shorts,,0,0,0,,{text}\n"
        )
    ass_path.write_text("".join(lines), encoding="utf-8")


def render_short(
    source_video_path: Path,
    cand: ClipCandidate,
    output_path: Path,
    config: dict[str, Any],
    work_dir: Path,
) -> Path:
    """Cut and render a 1080x1920 vertical YouTube Short with optional burned-in captions."""
    clip_cfg = config.get("clipping", {})
    w = int(clip_cfg.get("output_width", 1080))
    h = int(clip_cfg.get("output_height", 1920))
    fps = int(clip_cfg.get("fps", 30))
    burn_captions = bool(clip_cfg.get("burn_captions", True))
    font_size = int(clip_cfg.get("caption_font_size", 58))
    crop_mode = clip_cfg.get("crop_mode", "center_zoom_with_blur_bg")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    ass_name = f"{output_path.stem}.ass"
    ass_path = work_dir / ass_name
    if burn_captions and cand.segments:
        write_ass_subtitles(cand, ass_path, width=w, height=h, font_size=font_size)
        has_subs = True
    else:
        has_subs = False

    if crop_mode == "vertical_crop":
        base_filter = (
            f"[0:v]crop=ih*9/16:ih:(iw-ih*9/16)/2:0,scale={w}:{h}:flags=lanczos,setsar=1"
        )
    else:
        # Preserves full trading chart + facecam width inside a blurred 9:16 frame (safe for 16:9 & 9:16 inputs)
        base_filter = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},boxblur=24:6,eq=brightness=-0.12[bg_blur];"
            f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"scale=trunc(iw/2)*2:trunc(ih/2)*2[fg_scaled];"
            f"[bg_blur][fg_scaled]overlay=(W-w)/2:max(0\\,(H-h)/2-70)"
        )

    if has_subs:
        vf_complex = f"{base_filter}[composed];[composed]ass={ass_name}[vout]"
    else:
        vf_complex = f"{base_filter}[vout]"

    dur = max(1.0, cand.end_sec - cand.start_sec)
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{cand.start_sec:.2f}",
        "-i",
        str(source_video_path.resolve()),
        "-t",
        f"{dur:.2f}",
        "-filter_complex",
        vf_complex,
        "-map",
        "[vout]",
        "-map",
        "0:a?",
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "21",
        "-r",
        str(fps),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path.resolve()),
    ]
    subprocess.run(cmd, cwd=str(work_dir), check=True)
    return output_path
