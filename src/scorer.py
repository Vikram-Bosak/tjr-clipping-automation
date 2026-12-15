"""Viral moment detection & scoring ('best clipping') for TJR videos."""

from __future__ import annotations

import json
import os
import re
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from src.fetcher import SourceVideo, TranscriptSegment

HOOK_WORDS = {
    "profit",
    "loss",
    "liquidated",
    "funded",
    "payout",
    "million",
    "thousand",
    "trade",
    "trading",
    "short",
    "long",
    "stop",
    "entry",
    "setup",
    "discipline",
    "mindset",
    "locked",
    "insane",
    "crazy",
    "watch",
    "listen",
    "truth",
    "secret",
    "never",
    "always",
    "mistake",
    "risk",
    "win",
    "money",
    "rich",
    "broke",
    "chart",
    "market",
}


@dataclass
class ClipCandidate:
    start_sec: float
    end_sec: float
    duration_sec: float
    viral_score: float
    score_reason: str
    title: str
    hook_text: str
    transcript_text: str
    segments: list[TranscriptSegment]


def _extract_audio_energy_profile(video_path: Path, work_dir: Path) -> np.ndarray:
    """Return 1-second resolution normalized RMS audio energy array."""
    wav_path = work_dir / f"{video_path.stem}_energy.wav"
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
            "8000",
            str(wav_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if samples.size == 0:
        return np.zeros(1, dtype=np.float32)

    sr = 8000
    n_secs = max(1, int(len(samples) // sr))
    trimmed = samples[: n_secs * sr].reshape(n_secs, sr)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1) + 1e-6)
    p95 = float(np.percentile(rms, 95)) or 1.0
    return np.clip(rms / p95, 0.0, 1.5)


def _heatmap_score(start: float, end: float, heatmap: list[dict[str, float]]) -> float:
    if not heatmap:
        return 0.0
    vals = [
        float(bucket.get("value", 0.0))
        for bucket in heatmap
        if float(bucket.get("end_time", 0.0)) >= start
        and float(bucket.get("start_time", 0.0)) <= end
    ]
    return float(np.mean(vals)) if vals else 0.0


def _transcript_in_window(
    segments: list[TranscriptSegment], start: float, end: float
) -> list[TranscriptSegment]:
    return [s for s in segments if s.end >= start and s.start <= end]


def _score_text_window(segs: list[TranscriptSegment], dur: float) -> tuple[float, str]:
    if not segs:
        return 0.0, ""
    text = " ".join(s.text for s in segs)
    words = re.findall(r"[a-zA-Z']+", text.lower())
    if not words:
        return 0.0, text
    wps = len(words) / max(dur, 1.0)
    hook_hits = sum(1 for w in words if w in HOOK_WORDS)
    exclamations = text.count("!") + text.count("?")
    # Ideal Shorts pacing: 2.2 - 3.6 words/sec
    pacing_score = max(0.0, 1.0 - abs(wps - 2.8) / 2.8)
    density_score = min(1.0, hook_hits / 6.0)
    punct_score = min(1.0, exclamations / 4.0)
    combined = 0.45 * density_score + 0.35 * pacing_score + 0.20 * punct_score
    return combined, text


def _build_default_title(text: str, source_title: str) -> tuple[str, str]:
    clean = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    hook = sentences[0] if sentences and sentences[0] else source_title
    hook = hook[:90].strip(" ,;:-")
    if len(hook) < 15:
        hook = source_title[:70].strip()
    title_core = hook[:68].rstrip(".")
    return f"{title_core} #TJR #Shorts", hook


def _refine_with_gemini(
    candidates: list[ClipCandidate], source: SourceVideo
) -> list[ClipCandidate]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not candidates:
        return candidates
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        payload = [
            {
                "index": idx,
                "start": round(c.start_sec, 1),
                "end": round(c.end_sec, 1),
                "heuristic_score": round(c.viral_score, 1),
                "transcript": c.transcript_text[:900],
            }
            for idx, c in enumerate(candidates[:6])
        ]
        prompt = (
            "You are a viral YouTube Shorts editor for day-trader streamer TJR "
            "(Reach Clipping campaign). Pick and rank the best clips that show funny moments, "
            "high-energy trading reactions, or sharp mindset quotes. Reject any clip that "
            "frames TJR negatively or promotes hate-farming.\n"
            f"Source video: {source.title}\n"
            "Return ONLY a JSON array of objects with keys: "
            "`index` (int), `viral_score` (0-100), `title` (max 70 chars, MUST include #TJR #Shorts, English), "
            "`hook_text` (punchy 1-line subtitle/description hook), `reason` (short explanation).\n"
            f"Candidates:\n{json.dumps(payload)}"
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw = (resp.text or "").strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        ranked = json.loads(raw)
        by_idx = {int(item["index"]): item for item in ranked if "index" in item}
        updated: list[ClipCandidate] = []
        for idx, cand in enumerate(candidates):
            if idx in by_idx:
                meta = by_idx[idx]
                cand.viral_score = float(meta.get("viral_score", cand.viral_score))
                title = str(meta.get("title", cand.title)).strip()
                if "#tjr" not in title.lower():
                    title = f"{title} #TJR"
                if "#shorts" not in title.lower():
                    title = f"{title} #Shorts"
                cand.title = title[:95]
                cand.hook_text = str(meta.get("hook_text", cand.hook_text)).strip()
                cand.score_reason = f"Gemini + Heuristic: {meta.get('reason', cand.score_reason)}"
            updated.append(cand)
        updated.sort(key=lambda c: c.viral_score, reverse=True)
        return updated
    except Exception:
        return candidates


def find_best_clips(
    source: SourceVideo,
    config: dict[str, Any],
    work_dir: Path,
) -> list[ClipCandidate]:
    """Scan a source video and extract top non-overlapping viral clip candidates."""
    clip_cfg = config.get("clipping", {})
    min_len = float(clip_cfg.get("min_clip_seconds", 18))
    max_len = float(clip_cfg.get("max_clip_seconds", 55))
    target_count = int(clip_cfg.get("clips_per_source_video", 2))
    target_len = min(max_len, max(min_len, 38.0))

    energy = _extract_audio_energy_profile(source.video_path, work_dir)
    duration = max(float(source.duration), float(len(energy)))
    if duration < min_len:
        return []

    raw_candidates: list[ClipCandidate] = []
    step = 6.0
    t = 5.0  # skip first 5s intro buffer when possible
    while t + min_len <= duration:
        # Snap window start/end to nearby transcript segment boundaries for clean speech cuts
        end_t = min(duration, t + target_len)
        segs = _transcript_in_window(source.segments, t, end_t)
        if segs:
            snapped_start = max(0.0, segs[0].start - 0.3)
            snapped_end = min(duration, segs[-1].end + 0.4)
            if snapped_end - snapped_start > max_len:
                snapped_end = snapped_start + max_len
                segs = _transcript_in_window(source.segments, snapped_start, snapped_end)
            elif snapped_end - snapped_start < min_len:
                snapped_end = min(duration, snapped_start + min_len)
        else:
            snapped_start, snapped_end = t, min(duration, t + target_len)

        dur = snapped_end - snapped_start
        if dur < min_len:
            t += step
            continue

        s_idx = max(0, int(snapped_start))
        e_idx = min(len(energy), max(s_idx + 1, int(snapped_end)))
        win_energy = energy[s_idx:e_idx]
        audio_peak = float(np.percentile(win_energy, 90)) if win_energy.size else 0.0
        audio_norm = min(1.0, audio_peak / 1.1)

        hm_score = _heatmap_score(snapped_start, snapped_end, source.heatmap)
        text_score, transcript_text = _score_text_window(segs, dur)

        if source.heatmap:
            final_score = 100.0 * (0.40 * hm_score + 0.35 * text_score + 0.25 * audio_norm)
            reason = f"Heatmap={hm_score:.2f}, Hook/Text={text_score:.2f}, Energy={audio_norm:.2f}"
        else:
            final_score = 100.0 * (0.60 * text_score + 0.40 * audio_norm)
            reason = f"Hook/Text={text_score:.2f}, AudioEnergy={audio_norm:.2f}"

        title, hook = _build_default_title(transcript_text, source.title)
        raw_candidates.append(
            ClipCandidate(
                start_sec=round(snapped_start, 2),
                end_sec=round(snapped_end, 2),
                duration_sec=round(dur, 2),
                viral_score=round(final_score, 2),
                score_reason=reason,
                title=title,
                hook_text=hook,
                transcript_text=transcript_text,
                segments=segs,
            )
        )
        t += step

    # Non-maximum suppression to avoid overlapping clips
    raw_candidates.sort(key=lambda c: c.viral_score, reverse=True)
    selected: list[ClipCandidate] = []
    for cand in raw_candidates:
        overlaps = any(
            not (cand.end_sec <= chosen.start_sec + 4.0 or cand.start_sec >= chosen.end_sec - 4.0)
            for chosen in selected
        )
        if not overlaps:
            selected.append(cand)
        if len(selected) >= max(target_count * 2, 4):
            break

    refined = _refine_with_gemini(selected, source)
    return refined[:target_count]
