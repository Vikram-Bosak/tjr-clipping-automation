"""End-to-end TJR Clipping Campaign pipeline for GitHub Actions."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path
from typing import Any

from src.cloud_storage import detect_storage_provider, upload_to_storage
from src.compliance import validate_clip_compliance
from src.editor import render_short
from src.fetcher import discover_candidate_videos, download_source_video
from src.scorer import find_best_clips
from src.storage import (
    ROOT_DIR,
    export_dashboard_json,
    load_config,
    load_state,
    save_state,
    utc_now_iso,
)
from src.uploader import has_youtube_credentials, upload_short


def run_pipeline(
    dry_run: bool = False,
    manual_url: str | None = None,
    max_uploads_override: int | None = None,
) -> dict[str, Any]:
    config = load_config()
    state = load_state()
    started_at = utc_now_iso()
    run_id = f"run_{started_at.replace(':', '-')}"
    events: list[dict[str, str]] = []

    def log(level: str, step: str, detail: str) -> None:
        events.append({"time": utc_now_iso(), "level": level, "step": step, "detail": detail})
        print(f"[{level.upper()}] {step}: {detail}")

    work_dir = ROOT_DIR / "tmp" / run_id
    rendered_dir = ROOT_DIR / "rendered" / run_id
    work_dir.mkdir(parents=True, exist_ok=True)
    rendered_dir.mkdir(parents=True, exist_ok=True)

    processed_ids = set(state.get("processed_video_ids", []))
    yt_cfg = config.get("youtube_upload", {})
    yt_enabled = bool(yt_cfg.get("enabled", False)) and has_youtube_credentials()
    storage_backend = detect_storage_provider(config)

    if dry_run:
        log("info", "mode", "Dry-run mode: clips will be rendered as workflow artifacts only.")
    else:
        log(
            "info",
            "mode",
            f"Storage backend: {storage_backend or 'artifact_only'} | YouTube upload: {'enabled' if yt_enabled else 'deferred (Phase 1)'}",
        )

    max_uploads = (
        max_uploads_override
        if max_uploads_override is not None
        else int(config.get("clipping", {}).get("max_uploads_per_run", 2))
    )
    compliance_cfg = config.get("compliance", {})

    source_checked = 0
    clips_extracted = 0
    clips_uploaded = 0
    clips_stored = 0
    clips_rejected = 0
    status = "success"
    summary_msg = ""

    stages: dict[str, dict[str, str]] = {
        "discovery": {"status": "running", "detail": "Checking @TJRTrades / @TRichesTrades..."},
        "download": {"status": "pending", "detail": "Waiting for discovery"},
        "scoring": {"status": "pending", "detail": "Waiting for download"},
        "compliance": {"status": "pending", "detail": "Waiting for clip scoring"},
        "editing": {"status": "pending", "detail": "Waiting for compliance check"},
        "storage": {
            "status": "skipped" if dry_run else "pending",
            "detail": "Skipped (dry-run)" if dry_run else f"Target: {storage_backend or 'artifact_only'}",
        },
        "youtube_upload": {
            "status": "pending" if yt_enabled else "paused",
            "detail": "Ready for YouTube upload" if yt_enabled else "Paused (Phase 2 — MEGA storage active)",
        },
    }

    try:
        candidates = discover_candidate_videos(config, processed_ids, manual_url=manual_url)
        source_checked = len(candidates)
        if not candidates:
            status = "no_new_videos"
            summary_msg = "No new long-form TJR videos found within age/duration window."
            log("info", "discover", summary_msg)
            stages["discovery"] = {"status": "done", "detail": "Checked channels — 0 new videos"}
            for k in ("download", "scoring", "compliance", "editing", "storage"):
                stages[k] = {"status": "skipped", "detail": "No new source videos"}
        else:
            log("info", "discover", f"Found {len(candidates)} candidate source video(s).")
            stages["discovery"] = {"status": "done", "detail": f"Found {source_checked} source video(s)"}

        for vid_meta in candidates:
            if clips_extracted >= max_uploads:
                break

            log("info", "download", f"Downloading {vid_meta['title']} ({vid_meta['video_id']})")
            source = download_source_video(vid_meta, work_dir)
            stages["download"] = {"status": "done", "detail": f"Downloaded {source.video_id} ({len(source.segments)} captions)"}

            best_clips = find_best_clips(source, config, work_dir)
            log(
                "info",
                "score",
                f"Selected {len(best_clips)} best clip(s) from {source.video_id}",
            )
            stages["scoring"] = {"status": "done", "detail": f"Picked {len(best_clips)} best clip(s)"}

            for idx, cand in enumerate(best_clips, start=1):
                if clips_extracted >= max_uploads:
                    break

                description = yt_cfg.get(
                    "description_template",
                    "{hook}\n\nClipped from {source_channel} ({source_url})\n\n#TJR #Shorts",
                ).format(
                    hook=cand.hook_text,
                    source_channel=source.channel_name,
                    source_url=source.url,
                )

                ok, notes = validate_clip_compliance(
                    title=cand.title,
                    description=description,
                    duration_sec=cand.duration_sec,
                    transcript_text=cand.transcript_text,
                    config=config,
                )

                clip_id = f"{source.video_id}_{int(cand.start_sec)}_{int(cand.end_sec)}"
                clip_record: dict[str, Any] = {
                    "clip_id": clip_id,
                    "source_video_id": source.video_id,
                    "source_channel": source.channel_name,
                    "source_title": source.title,
                    "source_url": source.url,
                    "start_sec": cand.start_sec,
                    "end_sec": cand.end_sec,
                    "duration_sec": cand.duration_sec,
                    "viral_score": cand.viral_score,
                    "score_reason": cand.score_reason,
                    "title": cand.title,
                    "hook_text": cand.hook_text,
                    "tags": compliance_cfg.get("default_tags", ["TJR", "Shorts"]),
                    "compliance_passed": ok,
                    "compliance_notes": notes,
                    "status": "rejected",
                    "storage_provider": None,
                    "storage_path": None,
                    "storage_url": None,
                    "youtube_video_id": None,
                    "youtube_url": None,
                    "uploaded_at": None,
                    "whop_submitted": False,
                    "views": 0,
                    "likes": 0,
                    "comments": 0,
                    "mvr_eligible": False,
                    "estimated_earnings_usd": 0.0,
                    "last_synced_at": None,
                }

                if not ok:
                    clips_rejected += 1
                    log("warn", "compliance", f"Rejected {clip_id}: {'; '.join(notes)}")
                    stages["compliance"] = {"status": "done", "detail": f"Passed {clips_extracted}, rejected {clips_rejected}"}
                    state["clips"].insert(0, clip_record)
                    continue

                out_mp4 = rendered_dir / f"{clip_id}.mp4"
                render_short(source.video_path, cand, out_mp4, config, work_dir)
                clips_extracted += 1
                stages["compliance"] = {"status": "done", "detail": f"Passed {clips_extracted}, rejected {clips_rejected}"}
                stages["editing"] = {"status": "done", "detail": f"Rendered {clips_extracted} Short(s) (1080x1920)"}
                log("info", "render", f"Rendered 9:16 Short #{idx}: {out_mp4.name}")

                if dry_run:
                    clip_record["status"] = "dry_run"
                    log("info", "storage", f"Dry-run enabled; kept {out_mp4.name} as artifact only.")
                else:
                    stored_meta = upload_to_storage(out_mp4, config)
                    clip_record.update(stored_meta)
                    clip_record["status"] = "stored"
                    clips_stored += 1
                    stages["storage"] = {
                        "status": "done",
                        "detail": f"Saved {clips_stored} clip(s) to {stored_meta['storage_provider']}",
                    }
                    log(
                        "info",
                        "storage",
                        f"Saved to {stored_meta['storage_provider']}: {stored_meta.get('storage_url') or stored_meta.get('storage_path')}",
                    )

                    if yt_enabled:
                        up = upload_short(
                            video_path=out_mp4,
                            title=cand.title,
                            description=description,
                            tags=clip_record["tags"],
                            config=config,
                        )
                        clip_record.update(up)
                        clip_record["status"] = "uploaded"
                        clips_uploaded += 1
                        stages["youtube_upload"] = {"status": "done", "detail": f"Uploaded {clips_uploaded} Short(s)"}
                        log("info", "upload", f"Uploaded Short to YouTube: {up['youtube_url']}")

                state["clips"].insert(0, clip_record)

            if source.video_id not in processed_ids:
                state["processed_video_ids"].append(source.video_id)
                processed_ids.add(source.video_id)

        if not summary_msg:
            summary_msg = (
                f"Checked {source_checked} source video(s), rendered {clips_extracted} Short(s), "
                f"stored {clips_stored}, uploaded to YouTube {clips_uploaded}."
            )
    except Exception as exc:
        status = "failed"
        summary_msg = f"Pipeline error: {exc}"
        log("error", "pipeline", summary_msg)
        for key, st in stages.items():
            if st["status"] in ("running", "pending"):
                stages[key] = {"status": "failed", "detail": str(exc)[:140]}
                break
    finally:
        # Clean up large temporary downloads (keep rendered/ for GitHub Actions artifact upload)
        shutil.rmtree(work_dir, ignore_errors=True)

    state["pipeline_stages"] = stages

    finished_at = utc_now_iso()
    run_entry = {
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": finished_at,
        "mode": "manual" if manual_url else "auto",
        "dry_run": dry_run,
        "status": status,
        "source_videos_checked": source_checked,
        "clips_extracted": clips_extracted,
        "clips_stored": clips_stored,
        "clips_uploaded": clips_uploaded,
        "message": summary_msg,
        "events": events,
    }
    state.setdefault("runs", []).insert(0, run_entry)
    save_state(state)
    export_dashboard_json(state, config)
    return run_entry


def main() -> None:
    parser = argparse.ArgumentParser(description="TJR Clipping Automation Pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Render clips without uploading to YouTube")
    parser.add_argument("--video-url", type=str, default="", help="Optional specific YouTube video URL to clip")
    parser.add_argument("--max-uploads", type=int, default=None, help="Override max uploads for this run")
    args = parser.parse_args()

    res = run_pipeline(
        dry_run=args.dry_run,
        manual_url=args.video_url.strip() or None,
        max_uploads_override=args.max_uploads,
    )
    if res["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
