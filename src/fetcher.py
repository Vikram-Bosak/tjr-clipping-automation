"""Bot-proof YouTube RSS channel scanner + yt-dlp downloader (with Node JS runtime & cookies)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yt_dlp

ROOT_DIR = Path(__file__).resolve().parent.parent
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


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


def _fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _format_usa_ist(iso_ts: str) -> tuple[str, str, str, str]:
    dt_utc = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    dt_ist = dt_utc.astimezone(ZoneInfo("Asia/Kolkata"))
    dt_usa = dt_utc.astimezone(ZoneInfo("America/New_York"))
    return (
        dt_usa.strftime("%Y-%m-%d"),
        dt_usa.strftime("%I:%M %p %Z"),
        dt_ist.strftime("%Y-%m-%d"),
        dt_ist.strftime("%I:%M %p IST"),
    )


def _resolve_channel_meta(channel_cfg: dict[str, Any]) -> dict[str, Any]:
    """Resolve channel_id and subscriber text from @handle page (no API key)."""
    handle = channel_cfg.get("handle", "").strip()
    base_url = f"https://www.youtube.com/{handle}" if handle.startswith("@") else channel_cfg["url"]
    html = _fetch_text(base_url)

    cid_match = (
        re.search(r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', html)
        or re.search(r'channel_id=(UC[A-Za-z0-9_-]{20,})', html)
        or re.search(r'https://www\.youtube\.com/channel/(UC[A-Za-z0-9_-]{20,})', html)
    )
    if not cid_match:
        raise RuntimeError(f"Could not resolve YouTube channel ID for {handle or base_url}")
    subs_match = re.search(
        r'([\d.,]+\s*(?:billion|million|thousand|[KMB])?\s+subscribers)',
        html,
        re.IGNORECASE,
    )
    return {
        "name": channel_cfg.get("name", handle),
        "handle": handle,
        "channel_id": cid_match.group(1),
        "url": base_url,
        "subscribers": subs_match.group(1).strip() if subs_match else "TJR Official",
    }


def scan_tjr_channels_rss(config: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan TJR YouTube channels via Atom RSS (bot-proof, zero API keys)."""
    sources_cfg = config.get("sources", {})
    channels_out: list[dict[str, Any]] = []
    videos_out: list[dict[str, Any]] = []

    for ch in sources_cfg.get("youtube_channels", []):
        try:
            meta = _resolve_channel_meta(ch)
            rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={meta['channel_id']}"
            xml_text = _fetch_text(rss_url)
            root = ET.fromstring(xml_text)
            ns = {
                "a": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
            }
            ch_videos: list[dict[str, Any]] = []
            for entry in root.findall("a:entry", ns):
                vid_el = entry.find("yt:videoId", ns)
                title_el = entry.find("a:title", ns)
                pub_el = entry.find("a:published", ns)
                if vid_el is None or title_el is None or pub_el is None:
                    continue
                vid = (vid_el.text or "").strip()
                title = (title_el.text or "").strip()
                pub_iso = (pub_el.text or "").strip()
                if not vid or not pub_iso:
                    continue
                usa_date, usa_time, ist_date, ist_time = _format_usa_ist(pub_iso)
                ch_videos.append(
                    {
                        "video_id": vid,
                        "title": title,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        "channel_name": meta["name"],
                        "channel_handle": meta["handle"],
                        "published_utc": pub_iso,
                        "upload_date": pub_iso[:10].replace("-", ""),
                        "usa_date": usa_date,
                        "usa_time": usa_time,
                        "ist_date": ist_date,
                        "ist_time": ist_time,
                    }
                )
            meta["recent_count"] = len(ch_videos)
            meta["latest_video_title"] = ch_videos[0]["title"] if ch_videos else ""
            meta["latest_published_utc"] = ch_videos[0]["published_utc"] if ch_videos else ""
            channels_out.append(meta)
            videos_out.extend(ch_videos)
        except Exception as exc:
            channels_out.append(
                {
                    "name": ch.get("name", ch.get("handle", "TJR")),
                    "handle": ch.get("handle", ""),
                    "url": ch.get("url", ""),
                    "subscribers": "Unavailable",
                    "recent_count": 0,
                    "error": str(exc),
                }
            )

    videos_out.sort(key=lambda v: v.get("published_utc", ""), reverse=True)
    return channels_out, videos_out


def _find_yt_dlp() -> str:
    venv_bin = Path(sys.executable).parent / "yt-dlp"
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which("yt-dlp")
    return found or "yt-dlp"


def _cookies_file() -> Path | None:
    env_cookies = os.getenv("YOUTUBE_COOKIES", "").strip()
    cpath = ROOT_DIR / "cookies.txt"
    if env_cookies and not cpath.exists():
        cpath.write_text(env_cookies + "\n", encoding="utf-8")
        try:
            cpath.chmod(0o600)
        except OSError:
            pass
    return cpath if cpath.exists() and cpath.stat().st_size > 0 else None


def _base_yt_dlp_cli() -> list[str]:
    cmd = [_find_yt_dlp()]
    node_bin = shutil.which("node")
    if node_bin:
        cmd.extend(["--js-runtimes", f"node:{node_bin}", "--remote-components", "ejs:github"])
    cookies = _cookies_file()
    if cookies:
        cmd.extend(["--cookies", str(cookies)])
    return cmd


def _probe_video_meta(url: str) -> dict[str, Any]:
    cmd = [*_base_yt_dlp_cli(), "--dump-single-json", "--no-warnings", url]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(err)
    return json.loads(proc.stdout)


def discover_candidate_videos(
    config: dict[str, Any],
    processed_ids: set[str],
    manual_url: str | None = None,
    rss_videos: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return unclipped candidate videos + any non-fatal discovery/probe warnings."""
    sources_cfg = config.get("sources", {})
    max_per_run = int(sources_cfg.get("max_source_videos_per_run", 2))
    max_age_days = int(sources_cfg.get("max_video_age_days", 180))
    min_duration = float(sources_cfg.get("min_source_duration_seconds", 120))
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    warnings: list[str] = []

    if manual_url:
        info = _probe_video_meta(manual_url)
        return [
            {
                "video_id": info["id"],
                "title": info.get("title", "TJR Clip Source"),
                "url": info.get("webpage_url", manual_url),
                "channel_name": info.get("channel") or info.get("uploader") or "TJR",
                "duration": float(info.get("duration") or 0),
                "upload_date": info.get("upload_date", ""),
            }
        ], warnings

    if rss_videos is None:
        _, rss_videos = scan_tjr_channels_rss(config)

    candidates: list[dict[str, Any]] = []
    for entry in rss_videos:
        vid = entry["video_id"]
        if vid in processed_ids:
            continue
        pub_iso = entry.get("published_utc", "")
        if pub_iso:
            try:
                dt = datetime.fromisoformat(pub_iso.replace("Z", "+00:00"))
                if dt < cutoff:
                    continue
            except ValueError:
                pass
        try:
            meta = _probe_video_meta(entry["url"])
        except Exception as exc:
            msg = str(exc)
            warnings.append(f"{vid}: {msg.splitlines()[-1] if msg else 'probe failed'}")
            if "Sign in to confirm" in msg or "cookies" in msg.lower():
                raise RuntimeError(
                    "YouTube bot check blocked GitHub Actions IP ('Sign in to confirm you are not a bot'). "
                    "Add a valid YOUTUBE_COOKIES secret in GitHub Secrets, or pass a Kick/Instagram/TikTok TJR URL."
                ) from exc
            continue

        full_dur = float(meta.get("duration") or 0)
        if full_dur < min_duration:
            continue
        candidates.append(
            {
                "video_id": vid,
                "title": meta.get("title", entry["title"]),
                "url": entry["url"],
                "channel_name": entry.get("channel_name", "TJR"),
                "duration": full_dur,
                "upload_date": meta.get("upload_date", entry.get("upload_date", "")),
            }
        )
        if len(candidates) >= max_per_run:
            break

    return candidates, warnings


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
    """Download source video (with Node JS runtime + cookies), heatmap, and English transcript."""
    work_dir.mkdir(parents=True, exist_ok=True)
    vid = candidate["video_id"]
    out_tmpl = str(work_dir / f"{vid}.%(ext)s")

    cmd = [
        *_base_yt_dlp_cli(),
        "-f",
        "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
        "--merge-output-format",
        "mp4",
        "--write-info-json",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "en,en-US,en-orig",
        "--sub-format",
        "vtt",
        "-o",
        out_tmpl,
        candidate["url"],
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"yt-dlp download failed for {vid}: {err[-400:]}")

    video_path = work_dir / f"{vid}.mp4"
    if not video_path.exists():
        matches = [p for p in work_dir.glob(f"{vid}.*") if p.suffix in {".mp4", ".mkv", ".webm"}]
        if not matches:
            raise RuntimeError(f"Downloaded media file not found for {vid}")
        video_path = matches[0]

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
