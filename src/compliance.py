"""Compliance rules validator for the TJR Reach Clipping Campaign."""

from __future__ import annotations

import re
from typing import Any


def validate_clip_compliance(
    title: str,
    description: str,
    duration_sec: float,
    transcript_text: str,
    config: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Verify a candidate clip meets Reach Clipping TJR rules."""
    notes: list[str] = []
    campaign = config.get("campaign", {})
    compliance = config.get("compliance", {})
    clip_cfg = config.get("clipping", {})

    required_tag = campaign.get("required_hashtag", "#TJR").lower()
    combined_meta = f"{title}\n{description}".lower()
    if compliance.get("require_hashtag", True) and required_tag not in combined_meta:
        notes.append(f"Missing required hashtag {campaign.get('required_hashtag', '#TJR')}")

    min_s = float(clip_cfg.get("min_clip_seconds", 15))
    max_s = float(clip_cfg.get("max_clip_seconds", 59))
    if duration_sec < min_s or duration_sec > max_s:
        notes.append(f"Duration {duration_sec:.1f}s outside Shorts window [{min_s}s, {max_s}s]")

    blocked = [kw.lower() for kw in compliance.get("blocked_keywords", [])]
    full_text = f"{title} {description} {transcript_text}".lower()
    hits = [kw for kw in blocked if re.search(rf"\b{re.escape(kw)}\b", full_text)]
    if hits:
        notes.append(f"Blocked negative/hate-farming keyword(s): {', '.join(hits)}")

    # Check for foreign-script caption spam (Reach Clipping forbids unrelated Japanese/spam descriptions)
    non_ascii_ratio = sum(1 for ch in title if ord(ch) > 127) / max(len(title), 1)
    if non_ascii_ratio > 0.35:
        notes.append("Title has excessive non-ASCII characters; English required for Tier-1 audience")

    if not transcript_text.strip():
        notes.append("Empty speech transcript; clip may lack spoken TJR hook")

    return len(notes) == 0, notes
