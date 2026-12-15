const DATA_URL = "./data/dashboard.json";
const WHOP_STORAGE_KEY = "tjr_whop_submitted_ids";
const REPO_STORAGE_KEY = "tjr_gh_repo";
const TOKEN_STORAGE_KEY = "tjr_gh_token";
const POLL_INTERVAL_SEC = 15;

let dashboardData = null;
let autoPoll = true;
let countdown = POLL_INTERVAL_SEC;

const STAGE_LABELS = [
  ["discovery", "1. Source Discovery"],
  ["download", "2. Video Download"],
  ["scoring", "3. Best Clip Scoring"],
  ["compliance", "4. #TJR Compliance"],
  ["editing", "5. 9:16 Video Edit"],
  ["storage", "6. MEGA Cloud Save"],
  ["youtube_upload", "7. YouTube Upload"],
];

function detectRepoFromUrl() {
  const saved = localStorage.getItem(REPO_STORAGE_KEY);
  if (saved) return saved;
  const host = window.location.hostname;
  const parts = window.location.pathname.split("/").filter(Boolean);
  if (host.endsWith(".github.io")) {
    const owner = host.replace(".github.io", "");
    const repo = parts[0] || `${owner}.github.io`;
    return `${owner}/${repo}`;
  }
  return "";
}

function getRepo() {
  return (localStorage.getItem(REPO_STORAGE_KEY) || detectRepoFromUrl()).trim();
}

function getToken() {
  return (localStorage.getItem(TOKEN_STORAGE_KEY) || "").trim();
}

function getWhopSubmittedSet() {
  try {
    return new Set(JSON.parse(localStorage.getItem(WHOP_STORAGE_KEY) || "[]"));
  } catch {
    return new Set();
  }
}

function toggleWhopSubmitted(clipId) {
  const set = getWhopSubmittedSet();
  if (set.has(clipId)) set.delete(clipId);
  else set.add(clipId);
  localStorage.setItem(WHOP_STORAGE_KEY, JSON.stringify([...set]));
  renderClips();
  renderWhopAlert();
}

function fmtNumber(n) {
  return Number(n || 0).toLocaleString();
}

function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}

function fmtSeconds(sec) {
  const s = Math.round(Number(sec || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, "0")}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderStages(liveRun) {
  const grid = document.getElementById("stagesGrid");
  const stages = dashboardData?.pipeline_stages || {};
  const isLiveRunning = liveRun && (liveRun.status === "in_progress" || liveRun.status === "queued");

  document.getElementById("stageSubtitle").textContent = isLiveRunning
    ? `LIVE NOW: GitHub Actions run #${liveRun.run_number} is ${liveRun.status}...`
    : "Phase 1 active: Download → Best Clip → 9:16 Edit → MEGA Storage (YouTube Upload paused)";

  grid.innerHTML = STAGE_LABELS.map(([key, label]) => {
    const info = stages[key] || { status: "idle", detail: "Waiting" };
    let status = info.status || "idle";
    let detail = info.detail || "";
    if (isLiveRunning && key !== "youtube_upload" && status === "idle") {
      status = "running";
      detail = "Workflow currently active on GitHub Actions...";
    }
    return `
      <div class="stage-card ${escapeHtml(status)}">
        <div class="stage-top">
          <span class="stage-name">${escapeHtml(label)}</span>
          <span class="badge ${escapeHtml(status)}">${escapeHtml(status)}</span>
        </div>
        <div class="stage-detail">${escapeHtml(detail)}</div>
      </div>
    `;
  }).join("");
}

function renderSummary() {
  const s = dashboardData.summary || {};
  const c = dashboardData.campaign || {};

  const storedCount = s.total_stored ?? s.total_uploaded ?? 0;
  document.getElementById("kpiStored").textContent = fmtNumber(storedCount);
  document.getElementById("kpiUploadedSub").textContent = `${fmtNumber(s.total_uploaded)} uploaded to YouTube • ${fmtNumber(s.total_dry_run)} dry-run`;
  document.getElementById("kpiTotalClips").textContent = fmtNumber(s.total_clips_generated);
  document.getElementById("kpiRejectedSub").textContent = `${fmtNumber(s.total_rejected)} rejected by compliance`;
  document.getElementById("kpiViews").textContent = fmtNumber(s.total_views);
  document.getElementById("kpiMvr").textContent = fmtNumber(s.mvr_eligible_count);
  document.getElementById("kpiEarnings").textContent = `$${Number(s.estimated_earnings_usd || 0).toFixed(2)}`;
  document.getElementById("kpiCpm").textContent = `CPM: $${Number(c.cpm_rate_usd || 0.5).toFixed(2)} / 1K (${fmtNumber(c.min_view_requirement || 5000)} MVR)`;
  document.getElementById("kpiLastStatus").textContent = s.last_run_status || "never_run";
  document.getElementById("kpiLastTime").textContent = s.last_run_at ? fmtTime(s.last_run_at) : "Waiting for first workflow run";
  document.getElementById("generatedAt").textContent = `Feed synced: ${fmtTime(dashboardData.generated_at)}`;
}

function renderWhopAlert() {
  const banner = document.getElementById("whopAlert");
  const clips = dashboardData.clips || [];
  const submitted = getWhopSubmittedSet();
  const pendingWhop = clips.filter(
    (c) => c.status === "uploaded" && c.youtube_url && !c.whop_submitted && !submitted.has(c.clip_id)
  );

  if (pendingWhop.length === 0) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }

  const latest = pendingWhop[0];
  banner.classList.remove("hidden");
  banner.innerHTML = `
    <strong>Whop 30-Minute Submission Reminder:</strong>
    ${pendingWhop.length} uploaded Short(s) not marked as submitted on Whop Content Rewards yet.
    Latest: <a href="${escapeHtml(latest.youtube_url)}" target="_blank" rel="noopener noreferrer" style="color:#fff;text-decoration:underline;">${escapeHtml(latest.title)}</a>
  `;
}

function renderClips() {
  const listEl = document.getElementById("clipsList");
  const query = document.getElementById("searchInput").value.trim().toLowerCase();
  const filter = document.getElementById("statusFilter").value;
  const mvr = Number(dashboardData.campaign?.min_view_requirement || 5000);
  const submitted = getWhopSubmittedSet();

  let clips = dashboardData.clips || [];
  clips = clips.filter((clip) => {
    if (filter === "mvr") {
      if (Number(clip.views || 0) < mvr) return false;
    } else if (filter !== "all" && clip.status !== filter) {
      return false;
    }
    if (!query) return true;
    return (
      (clip.title || "").toLowerCase().includes(query) ||
      (clip.source_channel || "").toLowerCase().includes(query) ||
      (clip.source_title || "").toLowerCase().includes(query)
    );
  });

  if (clips.length === 0) {
    listEl.innerHTML = `<div class="empty-state">No clips match the current filter. Click <strong>▶ Run Pipeline</strong> (or trigger <strong>TJR Clipping Pipeline</strong> in GitHub Actions) to extract your first Shorts.</div>`;
    return;
  }

  listEl.innerHTML = clips
    .map((clip) => {
      const views = Number(clip.views || 0);
      const pct = Math.min(100, Math.round((views / mvr) * 100));
      const isSubmitted = Boolean(clip.whop_submitted) || submitted.has(clip.clip_id);
      const statusBadge = `<span class="badge ${escapeHtml(clip.status)}">${escapeHtml(clip.status)}</span>`;
      const mvrBadge = views >= mvr ? `<span class="badge mvr">MVR 5K+</span>` : "";
      const notesHtml =
        clip.compliance_notes && clip.compliance_notes.length
          ? `<div class="run-msg" style="color:#fca5a5;margin-top:6px;">Compliance: ${escapeHtml(clip.compliance_notes.join("; "))}</div>`
          : "";

      const storageBtn = clip.storage_url
        ? `<a class="btn btn-primary btn-sm" href="${escapeHtml(clip.storage_url)}" target="_blank" rel="noopener noreferrer">Download Clip (${escapeHtml(clip.storage_provider || "vault")}) ↗</a>`
        : "";

      const ytBtn = clip.youtube_url
        ? `<a class="btn btn-primary btn-sm" href="${escapeHtml(clip.youtube_url)}" target="_blank" rel="noopener noreferrer">Watch Short ↗</a>
           <button class="btn btn-secondary btn-sm copy-btn" data-url="${escapeHtml(clip.youtube_url)}" type="button">Copy URL</button>
           <button class="btn btn-secondary btn-sm whop-btn" data-id="${escapeHtml(clip.clip_id)}" type="button">${isSubmitted ? "✓ Submitted on Whop" : "Mark Whop Submitted"}</button>`
        : "";

      return `
        <article class="clip-card">
          <div class="clip-top">
            <div>
              <div class="clip-title">${escapeHtml(clip.title)}</div>
              <div class="clip-meta">
                <span>Source: <strong>${escapeHtml(clip.source_channel)}</strong></span>
                <span>Segment: ${fmtSeconds(clip.start_sec)}–${fmtSeconds(clip.end_sec)} (${Math.round(clip.duration_sec)}s)</span>
                <span>Viral Score: <strong>${Number(clip.viral_score || 0).toFixed(1)}</strong>/100</span>
                ${clip.storage_provider ? `<span>Storage: <strong>${escapeHtml(clip.storage_provider)}</strong></span>` : ""}
              </div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${statusBadge}
              ${mvrBadge}
            </div>
          </div>

          ${notesHtml}

          <div class="progress-row">
            <div class="progress-label">
              <span>Views: <strong>${fmtNumber(views)}</strong> / ${fmtNumber(mvr)} MVR (${pct}%) • Likes: ${fmtNumber(clip.likes)}</span>
              <span>Est. $${Number(clip.estimated_earnings_usd || 0).toFixed(2)}</span>
            </div>
            <div class="progress-track">
              <div class="progress-fill" style="width:${pct}%"></div>
            </div>
          </div>

          <div class="clip-actions">
            ${storageBtn}
            ${ytBtn}
            <a class="btn btn-secondary btn-sm" href="${escapeHtml(clip.source_url)}" target="_blank" rel="noopener noreferrer">Source Video ↗</a>
          </div>
        </article>
      `;
    })
    .join("");

  listEl.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(btn.dataset.url);
      btn.textContent = "Copied!";
      setTimeout(() => (btn.textContent = "Copy URL"), 1500);
    });
  });

  listEl.querySelectorAll(".whop-btn").forEach((btn) => {
    btn.addEventListener("click", () => toggleWhopSubmitted(btn.dataset.id));
  });
}

function renderRuns() {
  const runsEl = document.getElementById("runsList");
  const runs = dashboardData.runs || [];

  if (runs.length === 0) {
    runsEl.innerHTML = `<div class="empty-state">No workflow runs recorded yet.</div>`;
    return;
  }

  runsEl.innerHTML = runs
    .map((run) => {
      const badgeClass = run.status === "failed" ? "failed" : run.dry_run ? "dry_run" : "uploaded";
      const eventsHtml = (run.events || [])
        .map((e) => `<div>[${escapeHtml(e.level)}] <strong>${escapeHtml(e.step)}</strong>: ${escapeHtml(e.detail)}</div>`)
        .join("");
      return `
        <div class="run-item">
          <div class="run-head">
            <strong>${escapeHtml(run.mode || "auto").toUpperCase()} RUN</strong>
            <span class="badge ${badgeClass}">${escapeHtml(run.status)}</span>
          </div>
          <div class="run-msg">${escapeHtml(run.message)}</div>
          <div class="run-msg" style="margin-top:4px;">${fmtTime(run.finished_at)}</div>
          ${eventsHtml ? `<details class="run-events"><summary>View step logs (${run.events.length})</summary>${eventsHtml}</details>` : ""}
        </div>
      `;
    })
    .join("");
}

async function fetchLiveGitHubActions() {
  const box = document.getElementById("liveActionsBox");
  const syncLabel = document.getElementById("ghSyncTime");
  const repoBadge = document.getElementById("repoBadge");
  const repo = getRepo();
  const token = getToken();

  repoBadge.textContent = repo ? `Repo: ${repo}` : "Repo: click ⚙ Repo Settings";
  if (!repo) {
    syncLabel.textContent = "Set owner/repo in ⚙ Repo Settings for live GitHub Actions feed.";
    box.innerHTML = `<div class="empty-state">Open <strong>⚙ Repo Settings</strong> above and enter <code>owner/repo</code> to stream live GitHub Actions status.</div>`;
    return null;
  }

  const headers = { Accept: "application/vnd.github+json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  try {
    const resp = await fetch(`https://api.github.com/repos/${repo}/actions/runs?per_page=6`, { headers });
    if (!resp.ok) {
      throw new Error(
        resp.status === 404 || resp.status === 401
          ? "Repo private or not found. Add a GitHub token in ⚙ Repo Settings."
          : `GitHub API HTTP ${resp.status}`
      );
    }
    const data = await resp.json();
    const runs = data.workflow_runs || [];
    syncLabel.textContent = `Live GitHub API checked: ${new Date().toLocaleTimeString()}`;

    if (runs.length === 0) {
      box.innerHTML = `<div class="empty-state">No GitHub Actions runs yet in <code>${escapeHtml(repo)}</code>.</div>`;
      return null;
    }

    const latest = runs[0];
    let stepsHtml = "";
    try {
      const jobsResp = await fetch(latest.jobs_url, { headers });
      if (jobsResp.ok) {
        const jobsData = await jobsResp.json();
        const firstJob = (jobsData.jobs || [])[0];
        if (firstJob && firstJob.steps) {
          stepsHtml = firstJob.steps
            .map((st) => {
              const stClass = st.conclusion || st.status || "pending";
              return `<div class="step-row"><span>${escapeHtml(st.number)}. ${escapeHtml(st.name)}</span><span class="badge ${escapeHtml(stClass)}">${escapeHtml(st.conclusion || st.status)}</span></div>`;
            })
            .join("");
        }
      }
    } catch {
      // Ignore step-level fetch error if rate limited
    }

    box.innerHTML = runs
      .map((r, idx) => {
        const cls = r.conclusion || r.status || "pending";
        return `
          <div class="run-item">
            <div class="run-head">
              <strong>#${r.run_number} ${escapeHtml(r.name)}</strong>
              <span class="badge ${escapeHtml(cls)}">${escapeHtml(r.conclusion || r.status)}</span>
            </div>
            <div class="run-msg">${escapeHtml(r.event)} • ${fmtTime(r.updated_at)}</div>
            <div style="margin-top:6px;">
              <a class="btn btn-secondary btn-sm" href="${escapeHtml(r.html_url)}" target="_blank" rel="noopener noreferrer">Open Logs ↗</a>
            </div>
            ${idx === 0 && stepsHtml ? `<details class="run-events" open><summary>Live job steps</summary>${stepsHtml}</details>` : ""}
          </div>
        `;
      })
      .join("");

    return latest;
  } catch (err) {
    syncLabel.textContent = "GitHub Actions sync notice";
    box.innerHTML = `<div class="empty-state">${escapeHtml(err.message)}</div>`;
    return null;
  }
}

async function triggerPipelineNow() {
  const repo = getRepo();
  const token = getToken();
  if (!repo || !token) {
    if (repo) {
      window.open(`https://github.com/${repo}/actions/workflows/clipping-pipeline.yml`, "_blank", "noopener");
    } else {
      document.getElementById("settingsDrawer").classList.remove("hidden");
    }
    return;
  }

  const btn = document.getElementById("triggerRunBtn");
  btn.textContent = "Triggering...";
  btn.disabled = true;
  try {
    let defaultBranch = "main";
    try {
      const repoResp = await fetch(`https://api.github.com/repos/${repo}`, {
        headers: { Accept: "application/vnd.github+json", Authorization: `Bearer ${token}` },
      });
      if (repoResp.ok) {
        const repoInfo = await repoResp.json();
        if (repoInfo.default_branch) defaultBranch = repoInfo.default_branch;
      }
    } catch {
      // fallback to main
    }
    const resp = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/clipping-pipeline.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Accept: "application/vnd.github+json",
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ ref: defaultBranch }),
      }
    );
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    btn.textContent = "✓ Triggered!";
    setTimeout(() => loadDashboard(), 2500);
  } catch (err) {
    alert(`Could not trigger workflow: ${err.message}`);
  } finally {
    setTimeout(() => {
      btn.textContent = "▶ Run Pipeline";
      btn.disabled = false;
    }, 2000);
  }
}

async function loadDashboard() {
  try {
    const resp = await fetch(`${DATA_URL}?t=${Date.now()}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    dashboardData = await resp.json();
    renderSummary();
    renderWhopAlert();
    renderClips();
    renderRuns();
  } catch (err) {
    document.getElementById("clipsList").innerHTML = `<div class="empty-state">Failed to load dashboard feed: ${escapeHtml(err.message)}</div>`;
  }

  const liveRun = await fetchLiveGitHubActions();
  if (dashboardData) renderStages(liveRun);
  countdown = POLL_INTERVAL_SEC;
}

// Settings modal & live polling controls
document.getElementById("settingsBtn").addEventListener("click", () => {
  document.getElementById("repoInput").value = getRepo();
  document.getElementById("tokenInput").value = getToken();
  document.getElementById("settingsDrawer").classList.toggle("hidden");
});
document.getElementById("closeSettingsBtn").addEventListener("click", () => {
  document.getElementById("settingsDrawer").classList.add("hidden");
});
document.getElementById("saveSettingsBtn").addEventListener("click", () => {
  const repoVal = document.getElementById("repoInput").value.trim();
  const tokVal = document.getElementById("tokenInput").value.trim();
  if (repoVal) localStorage.setItem(REPO_STORAGE_KEY, repoVal);
  else localStorage.removeItem(REPO_STORAGE_KEY);
  if (tokVal) localStorage.setItem(TOKEN_STORAGE_KEY, tokVal);
  document.getElementById("settingsDrawer").classList.add("hidden");
  loadDashboard();
});
document.getElementById("clearSettingsBtn").addEventListener("click", () => {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  document.getElementById("tokenInput").value = "";
  loadDashboard();
});

document.getElementById("togglePollBtn").addEventListener("click", () => {
  autoPoll = !autoPoll;
  document.getElementById("togglePollBtn").textContent = autoPoll ? "Pause Live" : "Resume Live";
  document.getElementById("liveDot").classList.toggle("paused", !autoPoll);
  document.getElementById("pollStatus").textContent = autoPoll ? `Auto-sync: ${countdown}s` : "Auto-sync: paused";
});

document.getElementById("triggerRunBtn").addEventListener("click", triggerPipelineNow);
document.getElementById("searchInput").addEventListener("input", () => dashboardData && renderClips());
document.getElementById("statusFilter").addEventListener("change", () => dashboardData && renderClips());
document.getElementById("refreshBtn").addEventListener("click", () => loadDashboard());

setInterval(() => {
  if (!autoPoll) return;
  countdown -= 1;
  if (countdown <= 0) {
    loadDashboard();
  } else {
    document.getElementById("pollStatus").textContent = `Auto-sync: ${countdown}s`;
  }
}, 1000);

loadDashboard();
