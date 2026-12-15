"""Fetch source videos and transcripts from TJR's official YouTube channels."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yt_dlp


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str


@dataclass
class SourceVideo:
    video_id: str
    title: str
    url: str
    channel_name: str
    duration: float
    upload_date: str
    video_path: Path
    info_json_path: Path
    heatmap: list[dict[str, float]] = field(default_factory=list)
    segments: list[TranscriptSegment] = field(default_factory=list)


def _parse_upload_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def discover_candidate_videos(
    config: dict[str, Any],
    processed_ids: set[str],
    manual_url: str | None = None,
) -> list[dict[str, Any]]:
    """Return metadata dicts for unclipped source videos."""
    sources_cfg = config.get("sources", {})
    max_per_run = int(sources_cfg.get("max_source_videos_per_run", 3))
    max_age_days = int(sources_cfg.get("max_video_age_days", 14))
    min_duration = float(sources_cfg.get("min_source_duration_seconds", 120))
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    if manual_url:
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(manual_url, download=False)
        return [
            {
                "video_id": info["id"],
                "title": info.get("title", "TJR Video"),
                "url": info.get("webpage_url", manual_url),
                "channel_name": info.get("channel", "TJR"),
                "duration": float(info.get("duration") or 0),
                "upload_date": info.get("upload_date", ""),
            }
        ]

    candidates: list[dict[str, Any]] = []
    for ch in sources_cfg.get("youtube_channels", []):
        ydl_opts = {
            "quiet": True,
            "extract_flat": "in_playlist",
            "playlistend": 8,
            "ignoreerrors": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            listing = ydl.extract_info(ch["url"], download=False)
        if not listing or "entries" not in listing:
            continue

        for entry in listing["entries"]:
            if not entry or not entry.get("id"):
                continue
            vid = entry["id"]
            if vid in processed_ids:
                continue
            duration = float(entry.get("duration") or 0)
            if duration and duration < min_duration:
                continue
            video_url = f"https://www.youtube.com/watch?v={vid}"
            # Fetch full metadata to check exact upload_date and duration
            with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True, "ignoreerrors": True}) as ydl:
                meta = ydl.extract_info(video_url, download=False)
            if not meta:
                continue
            full_dur = float(meta.get("duration") or 0)
            if full_dur < min_duration:
                continue
            dt = _parse_upload_date(meta.get("upload_date"))
            if dt and dt < cutoff:
                continue
            candidates.append(
                {
                    "video_id": vid,
                    "title": meta.get("title", entry.get("title", "TJR Video")),
                    "url": video_url,
                    "channel_name": ch.get("name", meta.get("channel", "TJR")),
                    "duration": full_dur,
                    "upload_date": meta.get("upload_date", ""),
                }
            )
            if len(candidates) >= max_per_run:
                return candidates

    return candidates[:max_per_run]


def _parse_vtt_timestamp(ts: str) -> float:
    parts = ts.replace(",", ".").split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(parts[0])


def _parse_vtt_file(vtt_path: Path) -> list[TranscriptSegment]:
    text = vtt_path.read_text(encoding="utf-8", errors="ignore")
    blocks = re.split(r"\r?\n\r?\n", text)
    segments: list[TranscriptSegment] = []
    time_re = re.compile(r"(\d{1,2}:?\d{2}:\d{2}\.\d{3})\s*-->\s*(\d{1,2}:?\d{2}:\d{2}\.\d{3})")

    last_clean = ""
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        match = None
        content_start = 0
        for idx, ln in enumerate(lines):
            m = time_re.search(ln)
            if m:
                match = m
                content_start = idx + 1
                break
        if not match:
            continue
        start = _parse_vtt_timestamp(match.group(1))
        end = _parse_vtt_timestamp(match.group(2))
        raw = " ".join(lines[content_start:])
        # Remove inline VTT tags like <00:01:02.000><c>word</c>
        clean = re.sub(r"<[^>]+>", "", raw)
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean or clean == last_clean:
            continue
        last_clean = clean
        segments.append(TranscriptSegment(start=start, end=end, text=clean))
    return segments


def _transcribe_with_whisper(video_path: Path, work_dir: Path) -> list[TranscriptSegment]:
    wav_path = work_dir / f"{video_path.stem}_16k.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(wav_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    from faster_whisper import WhisperModel

    model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    segs_iter, _ = model.transcribe(str(wav_path), vad_filter=True)
    return [
        TranscriptSegment(start=float(s.start), end=float(s.end), text=s.text.strip())
        for s in segs_iter
        if s.text.strip()
    ]


def download_source_video(candidate: dict[str, Any], work_dir: Path) -> SourceVideo:
    """Download video, info JSON (with heatmap), and English transcript."""
    work_dir.mkdir(parents=True, exist_ok=True)
    vid = candidate["video_id"]
    out_tmpl = str(work_dir / f"{vid}.%(ext)s")

    ydl_opts = {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": out_tmpl,
        "writeinfojson": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["en", "en-US", "en-orig"],
        "subtitlesformat": "vtt",
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([candidate["url"]])

    video_path = work_dir / f"{vid}.mp4"
    info_json_path = work_dir / f"{vid}.info.json"

    heatmap: list[dict[str, float]] = []
    if info_json_path.exists():
        info = json.loads(info_json_path.read_text(encoding="utf-8"))
        heatmap = info.get("heatmap") or []

    vtt_candidates = sorted(work_dir.glob(f"{vid}*.vtt"))
    segments: list[TranscriptSegment] = []
    if vtt_candidates:
        segments = _parse_vtt_file(vtt_candidates[0])
    if not segments and video_path.exists():
        segments = _transcribe_with_whisper(video_path, work_dir)

    return SourceVideo(
        video_id=vid,
        title=candidate["title"],
        url=candidate["url"],
        channel_name=candidate["channel_name"],
        duration=candidate["duration"],
        upload_date=candidate.get("upload_date", ""),
        video_path=video_path,
        info_json_path=info_json_path,
        heatmap=heatmap,
        segments=segments,
    )
