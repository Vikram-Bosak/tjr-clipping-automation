const DATA_URL = "./data/dashboard.json";
const WORKFLOW_FILE = "clipping-pipeline.yml";
const REPO_KEY = "tjr_gh_repo";
const BRANCH_KEY = "tjr_gh_branch";
const TOKEN_KEY = "tjr_gh_token";
const WHOP_KEY = "tjr_whop_submitted_ids";
const POLL_INTERVAL_SEC = 15;

let dashboardData = null;
let autoPoll = true;
let countdown = POLL_INTERVAL_SEC;
let activePollTimer = null;

const STAGE_LABELS = [
  ["discovery", "1. RSS Discovery"],
  ["download", "2. Download"],
  ["scoring", "3. Best Clip"],
  ["compliance", "4. #TJR Rules"],
  ["editing", "5. 9:16 Edit"],
  ["storage", "6. MEGA + Player"],
  ["youtube_upload", "7. YT Upload"],
];

const els = {
  pollStatus: document.getElementById("pollStatus"),
  btnTogglePoll: document.getElementById("btnTogglePoll"),
  btnToggleSetup: document.getElementById("btnToggleSetup"),
  connBadge: document.getElementById("connBadge"),
  setupPanel: document.getElementById("setupPanel"),
  ghRepo: document.getElementById("ghRepo"),
  ghBranch: document.getElementById("ghBranch"),
  ghToken: document.getElementById("ghToken"),
  btnVerifyGh: document.getElementById("btnVerifyGh"),
  btnClearToken: document.getElementById("btnClearToken"),
  ghCheckMsg: document.getElementById("ghCheckMsg"),
  stagesGrid: document.getElementById("stagesGrid"),
  stageSubtitle: document.getElementById("stageSubtitle"),
  manualVideoUrl: document.getElementById("manualVideoUrl"),
  maxUploadsIn: document.getElementById("maxUploadsIn"),
  dryRunChk: document.getElementById("dryRunChk"),
  btnGenerate: document.getElementById("btnGenerate"),
  activeRunBox: document.getElementById("activeRunBox"),
  runsHistory: document.getElementById("runsHistory"),
  channelCards: document.getElementById("channelCards"),
  discoveredList: document.getElementById("discoveredList"),
  clipsList: document.getElementById("clipsList"),
  outputVideoPlayer: document.getElementById("outputVideoPlayer"),
  playerMeta: document.getElementById("playerMeta"),
  playerActions: document.getElementById("playerActions"),
};

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function guessRepo() {
  const host = window.location.hostname;
  const parts = window.location.pathname.split("/").filter(Boolean);
  if (host.endsWith(".github.io") && parts.length >= 1) {
    return `${host.replace(".github.io", "")}/${parts[0]}`;
  }
  return "Vikram-Bosak/tjr-clipping-automation";
}

function getRepo() {
  return (els.ghRepo.value || localStorage.getItem(REPO_KEY) || guessRepo()).trim();
}
function getBranch() {
  return (els.ghBranch.value || localStorage.getItem(BRANCH_KEY) || "main").trim();
}
function getToken() {
  return (els.ghToken.value || localStorage.getItem(TOKEN_KEY) || "").trim();
}

function getGhHeaders() {
  const headers = { Accept: "application/vnd.github+json" };
  const tok = getToken();
  if (tok) headers.Authorization = `Bearer ${tok}`;
  return headers;
}

function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function fmtSeconds(sec) {
  const s = Math.round(Number(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function getWhopSet() {
  try {
    return new Set(JSON.parse(localStorage.getItem(WHOP_KEY) || "[]"));
  } catch {
    return new Set();
  }
}

function renderStages(liveRun) {
  const stages = dashboardData?.pipeline_stages || {};
  const isLive = liveRun && (liveRun.status === "in_progress" || liveRun.status === "queued");
  els.stageSubtitle.textContent = isLive
    ? `LIVE NOW: GitHub Cloud Machine Run #${liveRun.run_number} is ${liveRun.status}...`
    : "Phase 1 active: RSS Discovery → Download → Best Clip → 9:16 Edit → MEGA Cloud + Player (YouTube Upload paused)";

  els.stagesGrid.innerHTML = STAGE_LABELS.map(([key, label]) => {
    const info = stages[key] || { status: "idle", detail: "Waiting" };
    let st = info.status || "idle";
    let detail = info.detail || "";
    if (isLive && key !== "youtube_upload" && st === "idle") {
      st = "running";
      detail = "Cloud runner active...";
    }
    return `
      <div class="stage-card ${esc(st)}">
        <div class="stage-top">
          <span class="stage-name">${esc(label)}</span>
          <span class="badge ${esc(st)}">${esc(st)}</span>
        </div>
        <div class="stage-detail">${esc(detail)}</div>
      </div>
    `;
  }).join("");
}

function renderSummary() {
  const s = dashboardData.summary || {};
  const c = dashboardData.campaign || {};
  document.getElementById("kpiStored").textContent = Number(s.total_stored ?? s.total_uploaded ?? 0).toLocaleString();
  document.getElementById("kpiUploadedSub").textContent = `${s.total_uploaded || 0} YT uploaded • ${s.total_dry_run || 0} dry-run`;
  document.getElementById("kpiDiscovered").textContent = Number(s.total_discovered || 0).toLocaleString();
  document.getElementById("kpiTotalClips").textContent = Number(s.total_clips_generated || 0).toLocaleString();
  document.getElementById("kpiRejectedSub").textContent = `${s.total_rejected || 0} rejected by #TJR compliance`;
  document.getElementById("kpiMvr").textContent = Number(s.mvr_eligible_count || 0).toLocaleString();
  document.getElementById("kpiEarnings").textContent = `Est. $${Number(s.estimated_earnings_usd || 0).toFixed(2)} ($${Number(c.cpm_rate_usd || 0.5).toFixed(2)}/1K)`;
  document.getElementById("kpiLastStatus").textContent = s.last_run_status || "never_run";
  document.getElementById("kpiLastTime").textContent = s.last_run_at ? fmtTime(s.last_run_at) : "Waiting for first run";
  document.getElementById("generatedAt").textContent = `Feed synced: ${fmtTime(dashboardData.generated_at)}`;
}

function renderChannelsAndDiscovered() {
  const channels = dashboardData.channels || [];
  const sources = dashboardData.sources || [];
  const items = channels.length ? channels : sources;

  els.channelCards.innerHTML = items
    .map((ch) => `
      <div class="channel-card">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>${esc(ch.name || ch.handle)}</strong>
          <span class="badge done">${esc(ch.handle || "TJR")}</span>
        </div>
        <div class="disc-meta" style="margin-top:4px;">${esc(ch.subscribers || "TJR Official")} • ${ch.recent_count || 0} recent RSS videos</div>
        ${ch.error ? `<div class="disc-meta" style="color:#fca5a5;">${esc(ch.error)}</div>` : ""}
      </div>
    `)
    .join("");

  const videos = dashboardData.discovered_videos || [];
  if (!videos.length) {
    els.discoveredList.innerHTML = `<div class="empty-state">First pipeline run will index all latest @TJRTrades &amp; @TRichesTrades videos here with USA EST / India IST times.</div>`;
    return;
  }

  els.discoveredList.innerHTML = videos
    .slice(0, 12)
    .map((v) => `
      <div class="disc-row">
        <div style="min-width:0;">
          <div class="disc-title">${esc(v.title)}</div>
          <div class="disc-meta">
            <strong>${esc(v.channel_handle || v.channel_name)}</strong> • 🇺🇸 ${esc(v.usa_date)} ${esc(v.usa_time)} • 🇮🇳 ${esc(v.ist_time)}
          </div>
        </div>
        <div class="row-actions" style="flex-shrink:0;">
          <a class="btn btn-secondary btn-sm" href="${esc(v.url)}" target="_blank" rel="noopener">Watch ↗</a>
          <button class="btn btn-primary btn-sm clip-this-btn" data-url="${esc(v.url)}" type="button">✂️ Clip This</button>
        </div>
      </div>
    `)
    .join("");

  els.discoveredList.querySelectorAll(".clip-this-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.manualVideoUrl.value = btn.dataset.url;
      els.manualVideoUrl.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  });
}

async function resolvePlayableUrl(previewPath, fallbackUrl) {
  const candidates = [];
  if (previewPath) candidates.push(previewPath);
  candidates.push("previews/latest.mp4");
  for (const rel of candidates) {
    try {
      const r = await fetch(`${rel}?_=${Date.now()}`, { method: "HEAD", cache: "no-store" });
      if (r.ok) return `${rel}?v=${Date.now()}`;
    } catch {}
  }
  return fallbackUrl || "";
}

async function loadIntoPlayer(previewPath, fallbackUrl, titleText, megaUrl) {
  const src = await resolvePlayableUrl(previewPath, fallbackUrl);
  if (!src) {
    els.playerMeta.textContent = "अभी इस clip का playable MP4 preview publish नहीं हुआ है।";
    return;
  }
  if (els.outputVideoPlayer.src !== src) {
    els.outputVideoPlayer.src = src;
    els.outputVideoPlayer.load();
  }
  els.playerMeta.textContent = titleText || "TJR 9:16 Short";
  els.playerActions.innerHTML = `
    <a class="btn btn-primary btn-sm" href="${esc(src)}" download target="_blank" rel="noopener">⬇️ Download MP4</a>
    ${megaUrl ? `<a class="btn btn-secondary btn-sm" href="${esc(megaUrl)}" target="_blank" rel="noopener">☁️ Open in MEGA ↗</a>` : ""}
  `;
}

function renderClips() {
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const filter = document.getElementById("statusFilter").value;
  const mvr = Number(dashboardData.campaign?.min_view_requirement || 5000);
  const whopSet = getWhopSet();

  const clips = (dashboardData.clips || []).filter((c) => {
    if (filter === "mvr" && Number(c.views || 0) < mvr) return false;
    else if (filter !== "all" && filter !== "mvr" && c.status !== filter) return false;
    if (!q) return true;
    return (c.title || "").toLowerCase().includes(q) || (c.source_channel || "").toLowerCase().includes(q);
  });

  if (!clips.length) {
    els.clipsList.innerHTML = `<div class="empty-state">No clips yet. Click <strong>🚀 Start Cloud Machine &amp; Auto-Edit</strong> above to create your first TJR Short!</div>`;
    return;
  }

  // Auto-load newest playable clip once if player is empty
  const firstPlayable = clips.find((c) => c.status === "stored" || c.status === "uploaded");
  if (firstPlayable && !els.outputVideoPlayer.src) {
    loadIntoPlayer(firstPlayable.preview_path, firstPlayable.storage_url, firstPlayable.title, firstPlayable.storage_url);
  }

  els.clipsList.innerHTML = clips
    .map((clip) => {
      const megaBtn = clip.storage_url
        ? `<a class="btn btn-secondary btn-sm" href="${esc(clip.storage_url)}" target="_blank" rel="noopener">☁️ MEGA / Vault ↗</a>`
        : "";
      const playBtn =
        clip.status === "stored" || clip.status === "uploaded"
          ? `<button class="btn btn-primary btn-sm play-clip-btn" data-preview="${esc(clip.preview_path || "")}" data-fallback="${esc(clip.storage_url || "")}" data-title="${esc(clip.title)}" data-mega="${esc(clip.storage_url || "")}" type="button">▶ Play</button>`
          : "";
      const notesHtml =
        clip.compliance_notes?.length
          ? `<div class="disc-meta" style="color:#fca5a5;margin-top:5px;">Compliance: ${esc(clip.compliance_notes.join("; "))}</div>`
          : "";

      return `
        <article class="clip-card">
          <div class="clip-top">
            <div>
              <div class="clip-title">${esc(clip.title)}</div>
              <div class="clip-meta">
                <span>Source: <strong>${esc(clip.source_channel)}</strong></span>
                <span>Segment: ${fmtSeconds(clip.start_sec)}–${fmtSeconds(clip.end_sec)} (${Math.round(clip.duration_sec)}s)</span>
                <span>Score: <strong>${Number(clip.viral_score || 0).toFixed(1)}</strong>/100</span>
                ${clip.storage_provider ? `<span>Storage: <strong>${esc(clip.storage_provider)}</strong></span>` : ""}
              </div>
            </div>
            <span class="badge ${esc(clip.status)}">${esc(clip.status)}</span>
          </div>
          ${notesHtml}
          <div class="clip-actions">
            ${playBtn}
            ${megaBtn}
            <a class="btn btn-secondary btn-sm" href="${esc(clip.source_url)}" target="_blank" rel="noopener">Source ↗</a>
          </div>
        </article>
      `;
    })
    .join("");

  els.clipsList.querySelectorAll(".play-clip-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await loadIntoPlayer(btn.dataset.preview, btn.dataset.fallback, btn.dataset.title, btn.dataset.mega);
      els.outputVideoPlayer.play().catch(() => {});
    });
  });
}

function parseReleaseLogs(body) {
  const m = (body || "").match(/<!-- LIVE_LOGS_START -->\s*([\s\S]*?)\s*<!-- LIVE_LOGS_END -->/);
  return m ? m[1].trim() : "";
}

function extractProgressPct(logs, steps) {
  if ((logs || "").includes("Saved to mega") || (logs || "").includes("Uploaded Short")) return 95;
  if ((logs || "").includes("Render complete")) return 85;
  if ((logs || "").includes("Rendering 1080x1920")) return 68;
  if ((logs || "").includes("Selected")) return 50;
  if ((logs || "").includes("Downloading")) return 32;
  if ((logs || "").includes("RSS scan complete")) return 20;
  const done = (steps || []).filter((s) => s.status === "completed").length;
  return Math.min(85, Math.max(8, done * 10));
}

async function fetchLiveGitHubRuns() {
  const repo = getRepo();
  const headers = getGhHeaders();
  try {
    const res = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/runs?per_page=6&_=${Date.now()}`,
      { headers, cache: "no-store" }
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const runs = data.workflow_runs || [];

    els.connBadge.className = "pill-status online";
    els.connBadge.textContent = getToken() ? `Connected: ${repo}` : `Live: ${repo}`;

    if (!runs.length) {
      els.activeRunBox.className = "run-box empty";
      els.activeRunBox.textContent = "अभी तक कोई pipeline run नहीं हुआ।";
      return null;
    }

    const latest = runs[0];
    let steps = [];
    let liveLogs = "";
    try {
      const [jobsRes, relRes] = await Promise.all([
        fetch(`https://api.github.com/repos/${repo}/actions/runs/${latest.id}/jobs?_=${Date.now()}`, { headers, cache: "no-store" }),
        fetch(`https://api.github.com/repos/${repo}/releases/tags/run-${latest.id}?_=${Date.now()}`, { headers, cache: "no-store" }),
      ]);
      if (jobsRes.ok) {
        const jd = await jobsRes.json();
        steps = jd.jobs?.[0]?.steps || [];
      }
      if (relRes.ok) {
        const rel = await relRes.json();
        liveLogs = parseReleaseLogs(rel.body);
      }
    } catch {}

    const pct = latest.status === "completed" ? 100 : extractProgressPct(liveLogs, steps);
    const stepsHtml = steps
      .map((st) => {
        const cls = st.conclusion || st.status || "pending";
        return `<div class="gh-step ${esc(st.status)}"><span>${st.number}. ${esc(st.name)}</span><span class="badge ${esc(cls)}">${esc(st.conclusion || st.status)}</span></div>`;
      })
      .join("");

    els.activeRunBox.className = "run-box";
    els.activeRunBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>#${latest.run_number} ${esc(latest.name)} (${esc(latest.conclusion || latest.status)})</strong>
        <span><strong>${pct}%</strong></span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
      ${stepsHtml ? `<div class="gh-steps">${stepsHtml}</div>` : ""}
      <div class="log-terminal" id="liveLogBox">${esc(liveLogs || (latest.status === "completed" ? "Run finished. Check GitHub Actions logs for full details." : "⏳ Waiting for live Python pipeline logs..."))}</div>
      <div class="row-actions" style="margin-top:8px;">
        <a class="btn btn-secondary btn-sm" href="${esc(latest.html_url)}" target="_blank" rel="noopener">Open GitHub Logs ↗</a>
      </div>
    `;
    const logBox = document.getElementById("liveLogBox");
    if (logBox) logBox.scrollTop = logBox.scrollHeight;

    els.runsHistory.innerHTML = runs
      .slice(1)
      .map((r) => `
        <div class="history-item">
          <div>
            <strong>#${r.run_number}</strong> · <span class="badge ${esc(r.conclusion || r.status)}">${esc(r.conclusion || r.status)}</span>
            <div class="disc-meta">${fmtTime(r.updated_at)}</div>
          </div>
          <a class="btn btn-secondary btn-sm" href="${esc(r.html_url)}" target="_blank" rel="noopener">Logs ↗</a>
        </div>
      `)
      .join("");

    return latest;
  } catch (err) {
    els.connBadge.className = "pill-status offline";
    els.connBadge.textContent = "Connect Repo/Token";
    return null;
  }
}

async function triggerCloudMachine() {
  const repo = getRepo();
  const branch = getBranch();
  const token = getToken();

  if (!token) {
    els.setupPanel.classList.remove("hidden");
    els.ghCheckMsg.textContent = "Remote run शुरू करने के लिए GitHub PAT (repo + workflow) डालकर Save करें।";
    return;
  }

  els.btnGenerate.disabled = true;
  els.btnGenerate.textContent = "⏳ Starting Cloud Machine...";
  try {
    const resp = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW_FILE}/dispatches`,
      {
        method: "POST",
        headers: { ...getGhHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: branch,
          inputs: {
            video_url: els.manualVideoUrl.value.trim(),
            dry_run: Boolean(els.dryRunChk.checked),
            max_uploads: String(els.maxUploadsIn.value || "2"),
          },
        }),
      }
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    els.btnGenerate.textContent = "✅ Started! Streaming Live Logs...";
    setTimeout(() => loadDashboard(), 2500);
  } catch (err) {
    alert(`Could not start workflow: ${err.message}`);
  } finally {
    setTimeout(() => {
      els.btnGenerate.disabled = false;
      els.btnGenerate.textContent = "🚀 Start Cloud Machine & Auto-Edit";
    }, 3000);
  }
}

async function loadDashboard() {
  try {
    const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
    if (resp.ok) {
      dashboardData = await resp.json();
      renderSummary();
      renderChannelsAndDiscovered();
      renderClips();
    }
  } catch {}
  const liveRun = await fetchLiveGitHubRuns();
  if (dashboardData) renderStages(liveRun);
  countdown = liveRun && liveRun.status !== "completed" ? 4 : POLL_INTERVAL_SEC;
}

// Init settings & listeners
els.ghRepo.value = localStorage.getItem(REPO_KEY) || guessRepo();
els.ghBranch.value = localStorage.getItem(BRANCH_KEY) || "main";
els.ghToken.value = localStorage.getItem(TOKEN_KEY) || "";

els.btnToggleSetup.addEventListener("click", () => els.setupPanel.classList.toggle("hidden"));
els.btnVerifyGh.addEventListener("click", () => {
  localStorage.setItem(REPO_KEY, els.ghRepo.value.trim() || guessRepo());
  localStorage.setItem(BRANCH_KEY, els.ghBranch.value.trim() || "main");
  localStorage.setItem(TOKEN_KEY, els.ghToken.value.trim());
  els.setupPanel.classList.add("hidden");
  loadDashboard();
});
els.btnClearToken.addEventListener("click", () => {
  localStorage.removeItem(TOKEN_KEY);
  els.ghToken.value = "";
  loadDashboard();
});

els.btnTogglePoll.addEventListener("click", () => {
  autoPoll = !autoPoll;
  els.btnTogglePoll.textContent = autoPoll ? "Pause" : "Resume";
  els.pollStatus.textContent = autoPoll ? `Live: ${countdown}s` : "Live: paused";
});

els.btnGenerate.addEventListener("click", triggerCloudMachine);
document.getElementById("refreshBtn").addEventListener("click", loadDashboard);
document.getElementById("btnRefreshRuns").addEventListener("click", loadDashboard);
document.getElementById("searchInput").addEventListener("input", () => dashboardData && renderClips());
document.getElementById("statusFilter").addEventListener("change", () => dashboardData && renderClips());

setInterval(() => {
  if (!autoPoll) return;
  countdown -= 1;
  if (countdown <= 0) loadDashboard();
  else els.pollStatus.textContent = `Live: ${countdown}s`;
}, 1000);

loadDashboard();
