"""Sync YouTube views/likes/comments and MVR (5,000 view) progress into dashboard."""

from __future__ import annotations

import argparse
from typing import Any

from src.storage import (
    export_dashboard_json,
    load_config,
    load_state,
    save_state,
    utc_now_iso,
)
from src.uploader import get_youtube_service, has_youtube_credentials


def sync_youtube_metrics() -> dict[str, Any]:
    config = load_config()
    state = load_state()
    campaign = config["campaign"]
    mvr = int(campaign.get("min_view_requirement", 5000))
    cpm = float(campaign.get("cpm_rate_usd", 0.50))

    clips = state.get("clips", [])
    uploaded = [c for c in clips if c.get("status") == "uploaded" and c.get("youtube_video_id")]

    if not uploaded:
        export_dashboard_json(state, config)
        return {"synced": 0, "message": "No uploaded YouTube Shorts to sync yet."}

    if not has_youtube_credentials():
        export_dashboard_json(state, config)
        return {"synced": 0, "message": "YouTube credentials not configured; skipped API sync."}

    youtube = get_youtube_service()
    video_ids = [c["youtube_video_id"] for c in uploaded]
    stats_map: dict[str, dict[str, int]] = {}

    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        resp = youtube.videos().list(part="statistics", id=",".join(batch)).execute()
        for item in resp.get("items", []):
            s = item.get("statistics", {})
            stats_map[item["id"]] = {
                "views": int(s.get("viewCount", 0)),
                "likes": int(s.get("likeCount", 0)),
                "comments": int(s.get("commentCount", 0)),
            }

    now = utc_now_iso()
    updated_count = 0
    for clip in uploaded:
        vid = clip["youtube_video_id"]
        if vid in stats_map:
            views = stats_map[vid]["views"]
            clip["views"] = views
            clip["likes"] = stats_map[vid]["likes"]
            clip["comments"] = stats_map[vid]["comments"]
            clip["mvr_eligible"] = views >= mvr
            clip["estimated_earnings_usd"] = round((views / 1000.0) * cpm, 2) if views >= mvr else 0.0
            clip["last_synced_at"] = now
            updated_count += 1

    state.setdefault("runs", []).insert(
        0,
        {
            "run_id": f"sync_{now}",
            "started_at": now,
            "finished_at": now,
            "mode": "analytics",
            "dry_run": False,
            "status": "success",
            "source_videos_checked": 0,
            "clips_extracted": 0,
            "clips_uploaded": 0,
            "message": f"Synced YouTube metrics for {updated_count} uploaded Short(s).",
            "events": [
                {
                    "time": now,
                    "level": "info",
                    "step": "analytics_sync",
                    "detail": f"Updated stats for {updated_count} videos.",
                }
            ],
        },
    )
    save_state(state)
    export_dashboard_json(state, config)
    return {"synced": updated_count, "message": f"Synced {updated_count} clips."}


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync YouTube Shorts analytics")
    parser.parse_args()
    result = sync_youtube_metrics()
    print(result["message"])


if __name__ == "__main__":
    main()
