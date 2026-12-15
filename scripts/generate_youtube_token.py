"""One-time helper to generate a YouTube OAuth2 refresh token for GitHub Secrets."""

from __future__ import annotations

import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def main() -> None:
    secret_file = Path("client_secret.json")
    if not secret_file.exists():
        raise SystemExit(
            "Place your Google Cloud OAuth Desktop `client_secret.json` in the project root first."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(secret_file), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")

    raw = json.loads(secret_file.read_text(encoding="utf-8"))
    client_info = raw.get("installed") or raw.get("web") or {}

    print("\n=== Add these 3 secrets in GitHub -> Settings -> Secrets -> Actions ===")
    print(f"YOUTUBE_CLIENT_ID     = {client_info.get('client_id', '')}")
    print(f"YOUTUBE_CLIENT_SECRET = {client_info.get('client_secret', '')}")
    print(f"YOUTUBE_REFRESH_TOKEN = {creds.refresh_token}")


if __name__ == "__main__":
    main()
