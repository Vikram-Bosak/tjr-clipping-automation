"""Real-time activity logger that streams Python pipeline progress to a GitHub Release."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


class LiveActivityLogger:
    """Buffers timestamped logs and syncs them live to GitHub Release `run-<run_id>`."""

    def __init__(self) -> None:
        self.token = os.getenv("GITHUB_TOKEN", "").strip()
        self.repo = os.getenv("GITHUB_REPOSITORY", "").strip()
        self.run_id = os.getenv("GITHUB_RUN_ID", "").strip()
        self.run_number = os.getenv("GITHUB_RUN_NUMBER", "").strip()
        self.enabled = bool(self.token and self.repo and self.run_id)
        self.release_id: int | None = None
        self.lines: list[str] = []
        self._lock = threading.Lock()
        self._last_flush = 0.0
        self._min_interval = 2.5

        if self.enabled:
            self._init_release()

    def _api(self, method: str, path: str, payload: dict | None = None) -> dict | None:
        url = f"https://api.github.com{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "tjr-clipping-logger",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            print(f"[live_logger] GitHub API {method} {path} -> {exc.code}: {err_body[:160]}")
            return None
        except Exception as exc:
            print(f"[live_logger] GitHub API {method} {path} error: {exc}")
            return None

    def _init_release(self) -> None:
        tag = f"run-{self.run_id}"
        existing = self._api("GET", f"/repos/{self.repo}/releases/tags/{tag}")
        if existing and existing.get("id"):
            self.release_id = int(existing["id"])
            return

        created = self._api(
            "POST",
            f"/repos/{self.repo}/releases",
            {
                "tag_name": tag,
                "target_commitish": "main",
                "name": f"TJR Run #{self.run_number or self.run_id}",
                "body": self._format_body(),
                "draft": False,
                "prerelease": True,
            },
        )
        if created and created.get("id"):
            self.release_id = int(created["id"])

    def _format_body(self) -> str:
        log_text = "\n".join(self.lines[-100:])
        return (
            f"Live processing logs for workflow run {self.run_id}\n\n"
            "<!-- LIVE_LOGS_START -->\n"
            f"{log_text}\n"
            "<!-- LIVE_LOGS_END -->\n"
        )

    def log(self, message: str, force_flush: bool = False) -> None:
        stamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        entry = f"[{stamp}] {message}"
        print(entry, flush=True)
        with self._lock:
            self.lines.append(entry)
            if len(self.lines) > 120:
                del self.lines[:-120]

        if not self.enabled or self.release_id is None:
            return

        now = time.monotonic()
        if force_flush or (now - self._last_flush >= self._min_interval):
            self.flush()

    def flush(self) -> None:
        if not self.enabled or self.release_id is None:
            return
        with self._lock:
            body = self._format_body()
            self._last_flush = time.monotonic()
        self._api(
            "PATCH",
            f"/repos/{self.repo}/releases/{self.release_id}",
            {"body": body},
        )

    def get_logs_text(self) -> str:
        with self._lock:
            return "\n".join(self.lines[-120:])
