# TJR Clipping Control Panel & Automation Pipeline

Automated clipping workflow built for the **TJR Reach Clipping Campaign** ([reachclipping.com/TJR](https://reachclipping.com/TJR)) to fetch TJR's YouTube videos, extract the best viral clips, edit `9:16` Shorts with burned-in captions, save them to **MEGA Cloud (`/TJR-Clips`)**, and track everything live on a **GitHub Pages Control Panel Dashboard**.

---

## 1. Security First (Important!)

- **NEVER put your MEGA email/password inside code, `config/campaign.json`, or `docs/`.**
- Always store credentials exclusively in **GitHub → Settings → Secrets and variables → Actions**:
  - `MEGA_EMAIL`
  - `MEGA_PASSWORD`
- Make sure **2FA is disabled** on your clipping MEGA account (or use a dedicated MEGA account) so `rclone` on GitHub Actions can log in non-interactively.

---

## 2. Live GitHub Pages Control Panel Features

- **15-Second Real-Time Auto-Sync:** Automatically polls both `docs/data/dashboard.json` and the **GitHub Actions REST API** (`/actions/runs` + `/jobs`) every 15 seconds.
- **7-Stage Progress Tracker ("कहाँ तक क्या पहुंचा"):**
  1. `Source Discovery` (`@TJRTrades` / `@TRichesTrades`)
  2. `Video Download` (`yt-dlp` + English captions / `faster-whisper`)
  3. `Best Clip Scoring` (YouTube Heatmap + Audio Energy + Hook Density + optional Gemini AI)
  4. `#TJR Compliance` (`#TJR`, `18–55s`, English check, no hate-farming keywords)
  5. `9:16 Video Edit` (FFmpeg `1080x1920`, zero watermarks)
  6. `MEGA Cloud Save` (`rclone` upload to `/TJR-Clips` + direct download link)
  7. `YouTube Upload` *(Paused — Phase 2)*
- **Live Job Steps & Trigger Control:** See which GitHub Actions step is currently running (`in_progress`), completed, or failed. Optionally paste a GitHub token in **⚙ Repo Settings** (stored only in your browser `localStorage`) to monitor private repos or click **▶ Run Pipeline** directly from the dashboard.

---

## 3. Setup Steps to Go Live

1. Push `tjr-clipping-automation` to your GitHub repository (`main` branch).
2. Enable **GitHub Pages**: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. Enable Actions write permissions: **Settings → Actions → General → Workflow permissions → Read and write permissions**.
4. Add MEGA credentials in **Settings → Secrets and variables → Actions**:
   - `MEGA_EMAIL` = your MEGA email
   - `MEGA_PASSWORD` = your MEGA password
5. Go to **Actions → TJR Clipping Pipeline → Run workflow** to start your first run!
6. Open your GitHub Pages URL (`https://<your-username>.github.io/<repo-name>/`) to watch the live Control Panel.

---

## 4. Phase 2 Later (YouTube Auto-Upload)

When ready to auto-upload Shorts to your TJR branch YouTube channel:
1. Run `python scripts/generate_youtube_token.py` locally with your Google Cloud Desktop `client_secret.json`.
2. Add `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` to GitHub Secrets.
3. Set `"enabled": true` under `youtube_upload` in `config/campaign.json`.
