"""Simple no-API-key cloud storage uploaders (MEGA, WebDAV, and GitHub Release Vault)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import requests


def _upload_to_mega(file_path: Path, folder: str) -> dict[str, str]:
    email = os.getenv("MEGA_EMAIL", "").strip()
    password = os.getenv("MEGA_PASSWORD", "").strip()
    if not (email and password):
        raise RuntimeError("MEGA_EMAIL and MEGA_PASSWORD are required for MEGA storage.")

    obscured = subprocess.check_output(["rclone", "obscure", password], text=True).strip()
    env = os.environ.copy()
    env["RCLONE_CONFIG_MEGA_TYPE"] = "mega"
    env["RCLONE_CONFIG_MEGA_USER"] = email
    env["RCLONE_CONFIG_MEGA_PASS"] = obscured

    folder_clean = folder.strip("/")
    subprocess.run(["rclone", "mkdir", f"mega:{folder_clean}"], env=env, check=False)
    remote_path = f"mega:{folder_clean}/{file_path.name}"
    subprocess.run(["rclone", "copyto", str(file_path), remote_path], env=env, check=True)

    share_url = ""
    try:
        share_url = subprocess.check_output(
            ["rclone", "link", remote_path], env=env, text=True
        ).strip()
    except subprocess.CalledProcessError:
        share_url = "https://mega.nz"

    return {
        "storage_provider": "mega",
        "storage_path": f"/{folder.strip('/')}/{file_path.name}",
        "storage_url": share_url,
    }


def _upload_to_webdav(file_path: Path, folder: str) -> dict[str, str]:
    base_url = os.getenv("WEBDAV_URL", "").strip().rstrip("/")
    user = os.getenv("WEBDAV_USER", "").strip()
    password = os.getenv("WEBDAV_PASSWORD", "").strip()
    if not (base_url and user and password):
        raise RuntimeError("WEBDAV_URL, WEBDAV_USER, and WEBDAV_PASSWORD are required.")

    folder_clean = folder.strip("/")
    dir_url = f"{base_url}/{folder_clean}"
    # Create target folder if WebDAV server supports MKCOL (ignore 405 Already Exists)
    requests.request("MKCOL", dir_url, auth=(user, password), timeout=30)

    target_url = f"{dir_url}/{file_path.name}"
    with file_path.open("rb") as fh:
        resp = requests.put(target_url, data=fh, auth=(user, password), timeout=300)
    resp.raise_for_status()

    return {
        "storage_provider": "webdav",
        "storage_path": f"/{folder_clean}/{file_path.name}",
        "storage_url": target_url,
    }


def _upload_to_github_release(file_path: Path, tag: str) -> dict[str, str]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    if not (token and repo):
        raise RuntimeError("GITHUB_TOKEN and GITHUB_REPOSITORY not available.")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }
    api_base = f"https://api.github.com/repos/{repo}"

    # Get or create rolling release for edited clips
    rel_resp = requests.get(f"{api_base}/releases/tags/{tag}", headers=headers, timeout=30)
    if rel_resp.status_code == 404:
        create_resp = requests.post(
            f"{api_base}/releases",
            headers=headers,
            json={
                "tag_name": tag,
                "name": "TJR Edited Shorts Vault",
                "body": "Automatically rendered TJR vertical Shorts ready for review/upload.",
                "draft": False,
                "prerelease": False,
            },
            timeout=30,
        )
        create_resp.raise_for_status()
        release = create_resp.json()
    else:
        rel_resp.raise_for_status()
        release = rel_resp.json()

    upload_url = release["upload_url"].split("{")[0]
    # Replace existing asset with same name if re-run
    for asset in release.get("assets", []):
        if asset.get("name") == file_path.name:
            requests.delete(
                f"{api_base}/releases/assets/{asset['id']}", headers=headers, timeout=30
            )

    with file_path.open("rb") as fh:
        up_resp = requests.post(
            f"{upload_url}?name={file_path.name}",
            headers={**headers, "Content-Type": "video/mp4"},
            data=fh,
            timeout=300,
        )
    up_resp.raise_for_status()
    asset_data = up_resp.json()

    return {
        "storage_provider": "github_release",
        "storage_path": f"{tag}/{file_path.name}",
        "storage_url": asset_data.get("browser_download_url", release.get("html_url", "")),
    }


def detect_storage_provider(config: dict[str, Any]) -> str | None:
    """Pick active storage backend from secrets & campaign.json."""
    storage_cfg = config.get("storage", {})
    pref = storage_cfg.get("provider", "auto").lower()

    has_mega = bool(os.getenv("MEGA_EMAIL", "").strip() and os.getenv("MEGA_PASSWORD", "").strip())
    has_webdav = bool(
        os.getenv("WEBDAV_URL", "").strip()
        and os.getenv("WEBDAV_USER", "").strip()
        and os.getenv("WEBDAV_PASSWORD", "").strip()
    )
    has_gh = bool(
        storage_cfg.get("github_release_fallback", True)
        and os.getenv("GITHUB_TOKEN", "").strip()
        and os.getenv("GITHUB_REPOSITORY", "").strip()
    )

    if pref == "mega" and has_mega:
        return "mega"
    if pref == "webdav" and has_webdav:
        return "webdav"
    if pref == "github_release" and has_gh:
        return "github_release"

    if has_mega:
        return "mega"
    if has_webdav:
        return "webdav"
    if has_gh:
        return "github_release"
    return None


def upload_to_storage(file_path: Path, config: dict[str, Any]) -> dict[str, str]:
    """Upload a rendered Short to MEGA, WebDAV, or GitHub Release Vault."""
    storage_cfg = config.get("storage", {})
    folder = storage_cfg.get("folder", "TJR-Clips")
    tag = storage_cfg.get("github_release_tag", "tjr-clips-vault")

    provider = detect_storage_provider(config)
    if provider == "mega":
        return _upload_to_mega(file_path, folder)
    if provider == "webdav":
        return _upload_to_webdav(file_path, folder)
    if provider == "github_release":
        return _upload_to_github_release(file_path, tag)

    return {
        "storage_provider": "artifact_only",
        "storage_path": str(file_path.name),
        "storage_url": "",
    }
