"""State persistence and GitHub Pages dashboard JSON generation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "campaign.json"
STATE_PATH = ROOT_DIR / "data" / "state.json"
DASHBOARD_JSON_PATH = ROOT_DIR / "docs" / "data" / "dashboard.json"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def default_state() -> dict[str, Any]:
    return {
        "processed_video_ids": [],
        "channels": [],
        "discovered_videos": [],
        "clips": [],
        "runs": [],
        "pipeline_stages": {
            "discovery": {"status": "idle", "detail": "Waiting for first run"},
            "download": {"status": "idle", "detail": "Waiting for source video"},
            "scoring": {"status": "idle", "detail": "Waiting for transcript & audio"},
            "compliance": {"status": "idle", "detail": "TJR rules validator ready"},
            "editing": {"status": "idle", "detail": "9:16 FFmpeg renderer ready"},
            "storage": {"status": "idle", "detail": "MEGA Cloud (/TJR-Clips) + Preview Player"},
            "youtube_upload": {"status": "paused", "detail": "Paused (Phase 2 — later)"},
        },
        "updated_at": utc_now_iso(),
    }


def load_state(path: Path = STATE_PATH) -> dict[str, Any]:
    if not path.exists():
        return default_state()
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    base = default_state()
    base.update(data)
    return base


def save_state(state: dict[str, Any], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = utc_now_iso()
    state["runs"] = state.get("runs", [])[:100]
    state["clips"] = state.get("clips", [])[:500]
    state["discovered_videos"] = state.get("discovered_videos", [])[:60]
    with path.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)


def export_dashboard_json(
    state: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    out_path: Path = DASHBOARD_JSON_PATH,
) -> dict[str, Any]:
    """Compile KPIs, channels, discovered videos, runs, and clips into dashboard.json."""
    state = state or load_state()
    config = config or load_config()
    campaign = config["campaign"]
    mvr = int(campaign.get("min_view_requirement", 5000))
    cpm = float(campaign.get("cpm_rate_usd", 0.50))

    clips: list[dict[str, Any]] = state.get("clips", [])
    runs: list[dict[str, Any]] = state.get("runs", [])

    uploaded_clips = [c for c in clips if c.get("status") == "uploaded"]
    stored_clips = [c for c in clips if c.get("status") in ("stored", "uploaded")]
    total_views = sum(int(c.get("views", 0)) for c in uploaded_clips)
    mvr_eligible_clips = [c for c in uploaded_clips if int(c.get("views", 0)) >= mvr]
    est_earnings = sum(
        (int(c.get("views", 0)) / 1000.0) * cpm for c in mvr_eligible_clips
    )

    payload = {
        "generated_at": utc_now_iso(),
        "campaign": campaign,
        "sources": config.get("sources", {}).get("youtube_channels", []),
        "channels": state.get("channels", []),
        "discovered_videos": state.get("discovered_videos", [])[:30],
        "summary": {
            "total_clips_generated": len(clips),
            "total_stored": len(stored_clips),
            "total_uploaded": len(uploaded_clips),
            "total_rejected": sum(1 for c in clips if c.get("status") == "rejected"),
            "total_dry_run": sum(1 for c in clips if c.get("status") == "dry_run"),
            "total_discovered": len(state.get("discovered_videos", [])),
            "total_views": total_views,
            "mvr_eligible_count": len(mvr_eligible_clips),
            "estimated_earnings_usd": round(est_earnings, 2),
            "total_runs": len(runs),
            "last_run_status": runs[0]["status"] if runs else "never_run",
            "last_run_at": runs[0]["finished_at"] if runs else None,
        },
        "pipeline_stages": state.get("pipeline_stages", default_state()["pipeline_stages"]),
        "clips": clips,
        "runs": runs[:30],
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return payload
