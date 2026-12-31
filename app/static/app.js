/* Hiring Bhaiya Job Engine — Vanilla JS Dashboard Controller */

const PASSCODE_STORAGE_KEY = "hb_dashboard_passcode";
const POLL_INTERVAL_MS = 1500;
const MAX_TRANSIENT_POLL_RETRIES = 6;

let currentSettings = null;
let passcodeRequired = false;
let activePollTimer = null;
let activePollingRunId = null;
let transientPollErrors = 0;
let latestInterruptedRun = null;

class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function showToast(message) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = message;
  el.style.display = "block";
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => {
    el.style.display = "none";
  }, 3500);
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

function getStoredPasscode() {
  try {
    return sessionStorage.getItem(PASSCODE_STORAGE_KEY) || "";
  } catch (_err) {
    return "";
  }
}

function setStoredPasscode(code) {
  try {
    if (code) {
      sessionStorage.setItem(PASSCODE_STORAGE_KEY, code);
    } else {
      sessionStorage.removeItem(PASSCODE_STORAGE_KEY);
    }
  } catch (_err) {
    // Ignore storage restriction errors; HttpOnly cookie remains primary
  }
}

function showAuthBar(errorMessage = "") {
  const bar = document.getElementById("auth-unlock-bar");
  const errEl = document.getElementById("auth-error-msg");
  const lockBtn = document.getElementById("btn-auth-lock");
  if (bar) bar.style.display = "block";
  if (lockBtn) lockBtn.style.display = "none";
  if (errEl) {
    if (errorMessage) {
      errEl.textContent = errorMessage;
      errEl.style.display = "block";
    } else {
      errEl.textContent = "";
      errEl.style.display = "none";
    }
  }
}

function hideAuthBar(showLockButton = false) {
  const bar = document.getElementById("auth-unlock-bar");
  const errEl = document.getElementById("auth-error-msg");
  const lockBtn = document.getElementById("btn-auth-lock");
  if (bar) bar.style.display = "none";
  if (errEl) {
    errEl.textContent = "";
    errEl.style.display = "none";
  }
  if (lockBtn) {
    lockBtn.style.display = showLockButton ? "inline-flex" : "none";
  }
}

async function api(url, options = {}) {
  const { skipAuthPrompt = false, headers: customHeaders = {}, ...fetchOptions } = options;
  const headers = { "Content-Type": "application/json", ...customHeaders };
  const storedPasscode = getStoredPasscode();
  if (storedPasscode && !headers["X-Dashboard-Passcode"]) {
    headers["X-Dashboard-Passcode"] = storedPasscode;
  }

  let res;
  try {
    res = await fetch(url, {
      credentials: "same-origin",
      ...fetchOptions,
      headers,
    });
  } catch (_networkErr) {
    throw new ApiError("Network error while reaching the cloud dashboard.", 0);
  }

  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !skipAuthPrompt) {
    setStoredPasscode("");
    stopRunPolling();
    setRunButtonState(false);
    showAuthBar(data.detail || "Passcode required or session expired. Enter your passcode to continue.");
  }
  if (!res.ok) {
    throw new ApiError(data.detail || data.message || `Request failed (${res.status})`, res.status);
  }
  return data;
}

// Navigation
function switchTab(tabName) {
  document.querySelectorAll(".nav button").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "jobs") loadJobs().catch((err) => showToast(err.message));
  if (tabName === "content") loadDrafts().catch((err) => showToast(err.message));
  if (tabName === "analytics") loadAnalytics().catch((err) => showToast(err.message));
  if (tabName === "settings") loadSettings().catch((err) => showToast(err.message));
  if (tabName === "history") loadRuns().catch((err) => showToast(err.message));
}

document.querySelectorAll(".nav button").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

// Auth Unlock / Lock
document.getElementById("auth-unlock-form").addEventListener("submit", async (evt) => {
  evt.preventDefault();
  const input = document.getElementById("auth-passcode-input");
  const unlockBtn = document.getElementById("btn-auth-unlock");
  const errEl = document.getElementById("auth-error-msg");
  const passcode = input.value;
  if (!passcode) {
    showAuthBar("Please enter your dashboard passcode.");
    return;
  }

  unlockBtn.disabled = true;
  unlockBtn.textContent = "Unlocking...";
  if (errEl) errEl.style.display = "none";

  try {
    const res = await api("/api/auth/verify", {
      method: "POST",
      body: JSON.stringify({ passcode }),
      skipAuthPrompt: true,
    });
    passcodeRequired = Boolean(res.passcode_required);
    setStoredPasscode(passcode);
    input.value = "";
    hideAuthBar(passcodeRequired);
    showToast("Dashboard unlocked.");
    await loadDashboardData();
  } catch (err) {
    showAuthBar(err.message || "Invalid dashboard passcode.");
  } finally {
    unlockBtn.disabled = false;
    unlockBtn.textContent = "Unlock Dashboard";
  }
});

document.getElementById("btn-auth-lock").addEventListener("click", async () => {
  stopRunPolling();
  setRunButtonState(false);
  setStoredPasscode("");
  hideInterruptedBanner();
  try {
    await api("/api/auth/logout", { method: "POST", skipAuthPrompt: true });
  } catch (_err) {
    // Ignore logout errors when locking locally
  }
  showAuthBar("Dashboard locked. Enter your passcode to unlock.");
  showToast("Dashboard locked.");
});

// Load initial settings & populate Daily Run filters
async function loadSettings() {
  const s = await api("/api/settings");
  currentSettings = s;

  document.getElementById("pill-ai").textContent = `AI: ${s.ai.preferred_provider} (${s.ai.requests_used_today}/${s.ai.daily_budget})`;
  document.getElementById("pill-linkedin").textContent =
    s.linkedin.mode === "official_api" ? "LinkedIn: Official API" : "LinkedIn: Manual Mode";

  // Run filters checkboxes (only populate once)
  const catWrap = document.getElementById("run-categories");
  if (!catWrap.dataset.loaded) {
    catWrap.innerHTML = s.all_categories
      .map((c) => `<label class="checkbox-item"><input type="checkbox" value="${escapeHtml(c)}" /> ${escapeHtml(c)}</label>`)
      .join("");
    catWrap.dataset.loaded = "1";
  }
  const locWrap = document.getElementById("run-locations");
  if (!locWrap.dataset.loaded) {
    locWrap.innerHTML = s.all_locations
      .map((l) => `<label class="checkbox-item"><input type="checkbox" value="${escapeHtml(l)}" /> ${escapeHtml(l)}</label>`)
      .join("");
    locWrap.dataset.loaded = "1";
  }

  // Settings tab values
  document.getElementById("set-ai-provider").value = s.ai.preferred_provider;
  document.getElementById("set-ai-budget").value = s.ai.daily_budget;
  document.getElementById("mask-gemini").textContent = s.ai_keys_masked.gemini ? `(saved: ${s.ai_keys_masked.gemini})` : "(not set)";
  document.getElementById("mask-openrouter").textContent = s.ai_keys_masked.openrouter ? `(saved: ${s.ai_keys_masked.openrouter})` : "(not set)";
  document.getElementById("ai-health-box").textContent =
    `Budget remaining today: ${s.ai.budget_remaining} | Gemini: ${s.ai.providers.gemini.status} | OpenRouter: ${s.ai.providers.openrouter.status}`;

  document.getElementById("linkedin-notice").textContent = s.linkedin.message;
  document.getElementById("set-linkedin-enabled").checked = s.linkedin.enabled;
  document.getElementById("set-linkedin-urn").value = s.linkedin.organization_urn || "";

  // Sources table
  const tbody = document.getElementById("sources-tbody");
  tbody.innerHTML = s.sources
    .map(
      (src) => `
      <tr>
        <td><strong>${escapeHtml(src.name)}</strong><br/><span class="muted">${escapeHtml(src.notes)}</span></td>
        <td>${escapeHtml(src.source_type)}</td>
        <td><code>${escapeHtml(src.board_identifier)}</code></td>
        <td>${escapeHtml(src.last_status || "never")}</td>
        <td><input type="checkbox" ${src.enabled ? "checked" : ""} onchange="toggleSource(${src.id}, this.checked)" /></td>
      </tr>`
    )
    .join("");
}

async function saveSettings() {
  try {
    const payload = {
      default_ai_provider: document.getElementById("set-ai-provider").value,
      ai_daily_request_budget: parseInt(document.getElementById("set-ai-budget").value || "30", 10),
      gemini_api_key: document.getElementById("set-gemini-key").value,
      openrouter_api_key: document.getElementById("set-openrouter-key").value,
      linkedin_enabled: document.getElementById("set-linkedin-enabled").checked,
      linkedin_organization_urn: document.getElementById("set-linkedin-urn").value,
    };
    await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    document.getElementById("set-gemini-key").value = "";
    document.getElementById("set-openrouter-key").value = "";
    showToast("Settings saved securely.");
    await loadSettings();
  } catch (err) {
    showToast(err.message);
  }
}

async function toggleSource(id, enabled) {
  try {
    await api(`/api/sources/${id}`, { method: "PATCH", body: JSON.stringify({ enabled }) });
    showToast(enabled ? "Source enabled." : "Source disabled.");
  } catch (err) {
    showToast(err.message);
    loadSettings().catch(() => {});
  }
}

async function addSource() {
  const name = document.getElementById("new-src-name").value.trim();
  const source_type = document.getElementById("new-src-type").value;
  const board_identifier = document.getElementById("new-src-bid").value.trim();
  if (!name || !board_identifier) {
    showToast("Enter both a source name and board token/URL.");
    return;
  }
  try {
    await api("/api/sources", {
      method: "POST",
      body: JSON.stringify({ name, source_type, board_identifier, employer_name: name, enabled: true }),
    });
    document.getElementById("new-src-name").value = "";
    document.getElementById("new-src-bid").value = "";
    showToast("Job source added.");
    await loadSettings();
  } catch (err) {
    showToast(err.message);
  }
}

async function connectLinkedIn() {
  try {
    const res = await api("/api/linkedin/connect");
    window.open(res.authorize_url, "_blank", "noopener");
  } catch (err) {
    showToast(err.message);
  }
}

// Run State Helpers & Live Polling
function setRunButtonState(isRunning) {
  const btn = document.getElementById("btn-run-hunt");
  if (!btn) return;
  btn.disabled = isRunning;
  btn.textContent = isRunning ? "Running in cloud..." : "Run Daily Job Hunt";
}

function stopRunPolling() {
  if (activePollTimer !== null) {
    clearTimeout(activePollTimer);
    activePollTimer = null;
  }
  activePollingRunId = null;
  transientPollErrors = 0;
}

function formatStageLabel(stageKey) {
  const labels = {
    discover: "1. Discover",
    verify_dedup: "2. Verify & Dedup",
    generate_drafts: "3. Generate Drafts",
  };
  return labels[stageKey] || stageKey.replace(/_/g, " ");
}

function showInterruptedBanner(run) {
  latestInterruptedRun = run;
  const banner = document.getElementById("interrupted-run-banner");
  const meta = document.getElementById("interrupted-run-meta");
  if (!banner || !meta) return;
  meta.textContent =
    `Run ${run.run_id} (started ${run.started_at}) stopped at stage "${formatStageLabel(run.current_stage || "discover")}" ` +
    `with Discovered: ${run.records_discovered || 0}, Verified: ${run.records_verified || 0}, Drafts: ${run.records_drafts_created || 0}.`;
  banner.style.display = "flex";
}

function hideInterruptedBanner() {
  latestInterruptedRun = null;
  const banner = document.getElementById("interrupted-run-banner");
  if (banner) banner.style.display = "none";
}

function renderRunResult(run) {
  const resultBox = document.getElementById("run-result");
  const titleEl = document.getElementById("run-summary-title");
  const statusBadge = document.getElementById("run-status-badge");
  const summaryEl = document.getElementById("run-summary-text");
  const stagesEl = document.getElementById("run-stages");
  const errEl = document.getElementById("run-errors");

  resultBox.style.display = "block";
  const status = run.status || "pending";
  titleEl.textContent = `Run ${run.run_id}`;
  statusBadge.className = `badge badge-${escapeHtml(status)}`;
  statusBadge.innerHTML =
    status === "running"
      ? `<span class="live-dot"></span>Running`
      : escapeHtml(status.replace(/_/g, " "));

  summaryEl.textContent =
    run.summary ||
    (status === "running"
      ? `Running in cloud — current stage: ${formatStageLabel(run.current_stage || "discover")}...`
      : "");

  document.getElementById("run-cnt-discovered").textContent = run.records_discovered ?? 0;
  document.getElementById("run-cnt-verified").textContent = run.records_verified ?? 0;
  document.getElementById("run-cnt-duplicates").textContent = run.records_duplicates ?? 0;
  document.getElementById("run-cnt-drafts").textContent = run.records_drafts_created ?? 0;

  const stagesObj = run.stages || {};
  const orderedKeys = ["discover", "verify_dedup", "generate_drafts"];
  const allKeys = [...orderedKeys, ...Object.keys(stagesObj).filter((k) => !orderedKeys.includes(k))];
  stagesEl.innerHTML = allKeys
    .filter((k) => Object.prototype.hasOwnProperty.call(stagesObj, k))
    .map((k) => {
      const val = stagesObj[k] || "pending";
      return `<span class="badge badge-${escapeHtml(val)}">${escapeHtml(formatStageLabel(k))}: ${escapeHtml(val.replace(/_/g, " "))}</span>`;
    })
    .join("");

  if (run.errors && run.errors.length) {
    errEl.style.display = "block";
    errEl.textContent = run.errors.join(" | ");
  } else {
    errEl.style.display = "none";
  }
}

async function handleTerminalRun(run) {
  stopRunPolling();
  setRunButtonState(false);
  renderRunResult(run);

  const statusLabel = document.getElementById("run-status-label");
  if (statusLabel) {
    statusLabel.textContent = `Finished (${run.status}).`;
  }

  if (run.status === "completed") {
    hideInterruptedBanner();
    showToast("Daily Job Hunt completed!");
  } else if (run.status === "partial") {
    hideInterruptedBanner();
    showToast("Daily Job Hunt completed with partial warnings.");
  } else if (run.status === "interrupted") {
    showInterruptedBanner(run);
    showToast("Run interrupted — you can resume safely.");
  } else {
    showToast(`Run ${run.status}. Check errors in the run panel.`);
  }

  await Promise.allSettled([
    loadAnalytics(),
    loadJobs(),
    loadDrafts(),
    loadRuns(),
    loadSettings(),
  ]);
}

function startRunPolling(runId) {
  stopRunPolling();
  activePollingRunId = runId;
  transientPollErrors = 0;
  activePollTimer = setTimeout(() => pollRunStatus(runId), POLL_INTERVAL_MS);
}

async function pollRunStatus(runId) {
  if (activePollingRunId !== runId) return;
  const statusLabel = document.getElementById("run-status-label");

  try {
    const run = await api(`/api/runs/${encodeURIComponent(runId)}`);
    if (activePollingRunId !== runId) return;

    transientPollErrors = 0;
    renderRunResult(run);

    if (run.status === "running") {
      if (statusLabel) {
        statusLabel.textContent = `Running in cloud... (${formatStageLabel(run.current_stage || "discover")})`;
      }
      activePollTimer = setTimeout(() => pollRunStatus(runId), POLL_INTERVAL_MS);
    } else {
      await handleTerminalRun(run);
    }
  } catch (err) {
    if (activePollingRunId !== runId) return;
    const isTransient = err.status === 0 || err.status >= 500 || err.status === 429;
    if (isTransient && transientPollErrors < MAX_TRANSIENT_POLL_RETRIES) {
      transientPollErrors += 1;
      const backoffMs = Math.min(15000, Math.round(POLL_INTERVAL_MS * Math.pow(1.6, transientPollErrors)));
      if (statusLabel) {
        statusLabel.textContent = `Temporary connection hiccup — retrying (${transientPollErrors}/${MAX_TRANSIENT_POLL_RETRIES})...`;
      }
      activePollTimer = setTimeout(() => pollRunStatus(runId), backoffMs);
      return;
    }

    stopRunPolling();
    setRunButtonState(false);
    if (statusLabel) {
      statusLabel.textContent = err.status === 401 ? "Locked — unlock dashboard to resume polling." : `Error: ${err.message}`;
    }
    showToast(err.message);
  }
}

async function checkActiveAndInterruptedRuns() {
  try {
    const data = await api("/api/runs/active");
    const statusLabel = document.getElementById("run-status-label");
    if (data.active && data.active.status === "running") {
      hideInterruptedBanner();
      setRunButtonState(true);
      renderRunResult(data.active);
      if (statusLabel) {
        statusLabel.textContent = `Attached to active cloud run (${data.active.run_id})...`;
      }
      startRunPolling(data.active.run_id);
      return;
    }

    setRunButtonState(false);
    if (data.latest_interrupted) {
      showInterruptedBanner(data.latest_interrupted);
    } else {
      hideInterruptedBanner();
    }
  } catch (_err) {
    // Non-fatal on boot (e.g., 401 handled by api())
  }
}

async function attachToRun(runId) {
  switchTab("daily-run");
  setRunButtonState(true);
  const statusLabel = document.getElementById("run-status-label");
  if (statusLabel) statusLabel.textContent = `Attached to active cloud run (${runId})...`;
  try {
    const run = await api(`/api/runs/${encodeURIComponent(runId)}`);
    renderRunResult(run);
    if (run.status === "running") {
      startRunPolling(run.run_id);
    } else {
      await handleTerminalRun(run);
    }
  } catch (err) {
    setRunButtonState(false);
    showToast(err.message);
  }
}

async function resumeRun(runId) {
  switchTab("daily-run");
  const statusLabel = document.getElementById("run-status-label");
  setRunButtonState(true);
  if (statusLabel) statusLabel.textContent = `Resuming ${runId} in cloud...`;

  try {
    const res = await api(`/api/runs/${encodeURIComponent(runId)}/resume`, { method: "POST" });
    const run = res.run || res;
    hideInterruptedBanner();
    renderRunResult(run);
    showToast(`Resuming run ${run.run_id} safely...`);
    if (run.status === "running") {
      startRunPolling(run.run_id);
    } else {
      await handleTerminalRun(run);
    }
  } catch (err) {
    if (!activePollingRunId) {
      setRunButtonState(false);
    }
    if (statusLabel) statusLabel.textContent = `Error: ${err.message}`;
    showToast(err.message);
  }
}

document.getElementById("btn-resume-latest").addEventListener("click", () => {
  if (latestInterruptedRun && latestInterruptedRun.run_id) {
    resumeRun(latestInterruptedRun.run_id);
  }
});

// Daily Run (Non-Blocking Start + Live Polling)
document.getElementById("btn-run-hunt").addEventListener("click", async () => {
  const statusLabel = document.getElementById("run-status-label");
  setRunButtonState(true);
  statusLabel.textContent = "Starting run in cloud...";

  const categories = [...document.querySelectorAll("#run-categories input:checked")].map((i) => i.value);
  const locations = [...document.querySelectorAll("#run-locations input:checked")].map((i) => i.value);

  try {
    const res = await api("/api/runs/start", {
      method: "POST",
      body: JSON.stringify({
        categories,
        locations,
        experience: document.getElementById("run-experience").value,
        include_sample: document.getElementById("run-include-sample").checked,
        verify_links: document.getElementById("run-verify-links").checked,
        generate_drafts: document.getElementById("run-generate-drafts").checked,
        max_drafts: 5,
      }),
    });
    const run = res.run;
    hideInterruptedBanner();
    renderRunResult(run);
    if (run.status === "running") {
      statusLabel.textContent = res.already_running
        ? "Another run is already active — attached live progress..."
        : "Running in cloud...";
      if (res.already_running) {
        showToast("Attached to already-running cloud job hunt.");
      }
      startRunPolling(run.run_id);
    } else {
      await handleTerminalRun(run);
    }
  } catch (err) {
    setRunButtonState(false);
    statusLabel.textContent = `Error: ${err.message}`;
    showToast(err.message);
  }
});

async function quickGenerate(postType) {
  try {
    await api("/api/drafts/generate", { method: "POST", body: JSON.stringify({ post_type: postType }) });
    showToast(`Created ${postType.replace("_", " ")} draft in Content Studio.`);
    loadDrafts().catch(() => {});
  } catch (err) {
    showToast(err.message);
  }
}

// Job Library
async function loadJobs() {
  const q = document.getElementById("job-search").value.trim();
  const vs = document.getElementById("job-filter-verification").value;
  const ls = document.getElementById("job-filter-listing").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (vs) params.set("verification_status", vs);
  if (ls) params.set("listing_status", ls);
  const jobs = await api(`/api/jobs?${params.toString()}`);

  const tbody = document.getElementById("jobs-tbody");
  if (!jobs.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No matching jobs found.</td></tr>`;
    return;
  }
  tbody.innerHTML = jobs
    .map(
      (j) => `
      <tr>
        <td>
          <strong>${escapeHtml(j.title)}</strong><br/>
          <span class="muted">${escapeHtml(j.employer_name)} &bull; ${escapeHtml(j.experience_requirement)}</span><br/>
          <a href="${escapeHtml(j.original_url)}" target="_blank" rel="noopener" style="font-size:12px;">Original link &#8599;</a>
        </td>
        <td>${escapeHtml(j.location)}<br/><span class="muted">${escapeHtml(j.work_arrangement)}</span></td>
        <td>${escapeHtml(j.category)}</td>
        <td>${escapeHtml(j.source_name)}</td>
        <td>
          <span class="badge badge-${escapeHtml(j.verification_status)}">${escapeHtml(j.verification_status.replace("_", " "))}</span><br/>
          <span class="muted">${escapeHtml(j.listing_status)} &bull; link: ${escapeHtml(j.link_status)}</span>
        </td>
        <td>
          <button class="btn btn-sm btn-primary" onclick="createJobDraft(${j.id})">Create Draft</button>
        </td>
      </tr>`
    )
    .join("");
}

async function createJobDraft(jobId) {
  try {
    await api("/api/drafts/generate", { method: "POST", body: JSON.stringify({ post_type: "job_post", job_id: jobId }) });
    showToast("Draft created in Content Studio!");
  } catch (err) {
    showToast(err.message);
  }
}

// Content Studio
async function loadDrafts() {
  const filter = document.getElementById("draft-filter").value;
  const drafts = await api(`/api/drafts${filter ? `?approval_status=${encodeURIComponent(filter)}` : ""}`);
  const wrap = document.getElementById("drafts-container");
  if (!drafts.length) {
    wrap.innerHTML = `<p class="muted">No drafts in this view yet.</p>`;
    return;
  }
  wrap.innerHTML = drafts
    .map((d) => {
      const isPublished = d.publish_status === "manual_published" || d.publish_status === "api_published";
      const canMarkManual = d.approval_status === "approved" && !isPublished;
      const downloadBtn = d.graphic_path
        ? `<a class="btn btn-sm" href="${escapeHtml(d.graphic_path)}" download>Download Card</a>`
        : "";
      const manualTitle = isPublished
        ? "Already published"
        : d.approval_status !== "approved"
          ? "Click Approve first before marking as manually published"
          : "Record that you manually posted this approved draft on LinkedIn";
      return `
      <div class="draft-card" id="draft-${d.id}">
        <div class="draft-layout">
          <div>
            ${d.graphic_path ? `<img class="draft-img" src="${escapeHtml(d.graphic_path)}" alt="Post graphic" />` : `<div class="muted">No graphic</div>`}
            <div style="margin-top:8px; font-size:12px;" class="muted">
              Source: <strong>${escapeHtml(d.source_name || "N/A")}</strong><br/>
              Verification: <span class="badge badge-${escapeHtml(d.verification_status)}">${escapeHtml(d.verification_status.replace("_", " "))}</span><br/>
              AI: ${escapeHtml(d.ai_provider)}
            </div>
          </div>
          <div>
            <div class="btn-row" style="justify-content:space-between; margin-bottom:8px;">
              <div>
                <span class="badge badge-${escapeHtml(d.approval_status)}">${escapeHtml(d.approval_status.replace("_", " "))}</span>
                <span class="badge badge-${escapeHtml(d.publish_status)}">${escapeHtml(d.publish_status.replace("_", " "))}</span>
              </div>
              <span class="muted">${escapeHtml(d.post_type.replace("_", " "))}</span>
            </div>
            <label>Headline</label>
            <input type="text" id="headline-${d.id}" value="${escapeHtml(d.headline)}" style="margin-bottom:8px;" />
            <label>Caption</label>
            <textarea id="caption-${d.id}" style="margin-bottom:8px;">${escapeHtml(d.caption)}</textarea>
            <label>Hashtags</label>
            <input type="text" id="hashtags-${d.id}" value="${escapeHtml(d.hashtags)}" style="margin-bottom:10px;" />
            <div class="btn-row">
              <button class="btn btn-sm btn-success" onclick="updateDraft(${d.id}, 'approved')">Approve</button>
              <button class="btn btn-sm" onclick="updateDraft(${d.id}, 'draft')">Save Draft</button>
              <button class="btn btn-sm btn-danger" onclick="updateDraft(${d.id}, 'rejected')">Reject</button>
              <button class="btn btn-sm" onclick="regenerateDraft(${d.id})">Regenerate</button>
              <button class="btn btn-sm" onclick="copyCaption(${d.id})">Copy Post</button>
              ${downloadBtn}
              <button class="btn btn-sm btn-yellow" onclick="markManualPublished(${d.id})" ${canMarkManual ? "" : "disabled"} title="${escapeHtml(manualTitle)}">${isPublished ? "Published" : "Mark Manually Published"}</button>
            </div>
          </div>
        </div>
      </div>`;
    })
    .join("");
}

async function updateDraft(id, approvalStatus) {
  try {
    await api(`/api/drafts/${id}`, {
      method: "PATCH",
      body: JSON.stringify({
        headline: document.getElementById(`headline-${id}`).value,
        caption: document.getElementById(`caption-${id}`).value,
        hashtags: document.getElementById(`hashtags-${id}`).value,
        approval_status: approvalStatus,
      }),
    });
    showToast(`Draft updated to ${approvalStatus}.`);
    loadDrafts().catch(() => {});
    loadAnalytics().catch(() => {});
  } catch (err) {
    showToast(err.message);
  }
}

async function regenerateDraft(id) {
  try {
    await api(`/api/drafts/${id}/regenerate`, { method: "POST" });
    showToast("Draft regenerated.");
    loadDrafts().catch(() => {});
  } catch (err) {
    showToast(err.message);
  }
}

function copyCaption(id) {
  const text = `${document.getElementById(`caption-${id}`).value}\n\n${document.getElementById(`hashtags-${id}`).value}`;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(
      () => showToast("Post copied to clipboard!"),
      () => showToast("Copy failed — please select and copy manually.")
    );
  } else {
    showToast("Clipboard API unavailable — please copy text manually.");
  }
}

async function markManualPublished(id) {
  try {
    await api(`/api/drafts/${id}/mark-manual-published`, {
      method: "POST",
      body: JSON.stringify({ note: "Posted manually via Hiring Bhaiya LinkedIn profile/page." }),
    });
    showToast("Marked as manually published!");
    loadDrafts().catch(() => {});
    loadAnalytics().catch(() => {});
  } catch (err) {
    showToast(err.message);
  }
}

// Analytics
async function loadAnalytics() {
  const a = await api("/api/analytics");
  document.getElementById("stat-discovered").textContent = a.jobs_discovered;
  document.getElementById("stat-verified").textContent = a.jobs_verified;
  document.getElementById("stat-drafts").textContent = a.drafts_created;
  document.getElementById("stat-approved").textContent = a.posts_approved;
  document.getElementById("stat-published").textContent = a.posts_published;
  document.getElementById("stat-impressions").textContent = a.engagement.impressions;
  document.getElementById("stat-likes").textContent = a.engagement.likes;
  document.getElementById("stat-comments").textContent = a.engagement.comments;
}

// Run History
async function loadRuns() {
  const runs = await api("/api/runs");
  const tbody = document.getElementById("runs-tbody");
  if (!runs.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">No runs recorded yet.</td></tr>`;
    return;
  }
  const resumableStatuses = new Set(["interrupted", "failed", "partial"]);
  tbody.innerHTML = runs
    .map((r) => {
      let actionsHtml = "";
      if (r.status === "running") {
        actionsHtml = `<button class="btn btn-sm btn-primary" onclick="attachToRun('${escapeHtml(r.run_id)}')">View Live</button>`;
      } else if (resumableStatuses.has(r.status)) {
        actionsHtml = `
          <div class="btn-row">
            <button class="btn btn-sm btn-yellow" onclick="resumeRun('${escapeHtml(r.run_id)}')">Resume</button>
            <button class="btn btn-sm" onclick="retryRun('${escapeHtml(r.run_id)}')">Retry</button>
          </div>`;
      } else {
        actionsHtml = `<button class="btn btn-sm" onclick="retryRun('${escapeHtml(r.run_id)}')">Retry</button>`;
      }
      return `
      <tr>
        <td><code>${escapeHtml(r.run_id)}</code></td>
        <td>${escapeHtml(r.started_at)}</td>
        <td><span class="badge badge-${escapeHtml(r.status)}">${escapeHtml(r.status)}</span></td>
        <td>Disc: ${r.records_discovered} | Ver: ${r.records_verified} | Dup: ${r.records_duplicates} | Drafts: ${r.records_drafts_created}</td>
        <td>${escapeHtml(r.summary || "")}</td>
        <td>${actionsHtml}</td>
      </tr>`;
    })
    .join("");
}

async function retryRun(runId) {
  try {
    await api(`/api/runs/${encodeURIComponent(runId)}/retry`, { method: "POST" });
    showToast(`Retried ${runId} safely.`);
    await Promise.allSettled([loadRuns(), loadAnalytics(), loadJobs(), loadDrafts()]);
  } catch (err) {
    showToast(err.message);
  }
}

async function loadDashboardData() {
  await Promise.allSettled([
    loadSettings(),
    loadAnalytics(),
    checkActiveAndInterruptedRuns(),
  ]);
}

async function bootDashboard() {
  try {
    const auth = await api("/api/auth/status", { skipAuthPrompt: true });
    passcodeRequired = Boolean(auth.passcode_required);
    if (auth.passcode_required && !auth.authenticated) {
      showAuthBar("");
      return;
    }
    hideAuthBar(passcodeRequired);
    await loadDashboardData();
  } catch (_err) {
    // Fallback: attempt standard data load if auth check fails transiently
    await loadDashboardData();
  }
}

bootDashboard();
