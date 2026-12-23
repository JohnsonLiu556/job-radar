// Job Radar SPA

const state = {
  jobs: [],
  companies: [],
  activeResume: null,
  currentTailorId: null,
  currentTailorReport: null,
  modalJob: null,
  hasResume: false,
  llmConfigured: false,
};

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str == null ? "" : String(str);
  return div.innerHTML;
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "var(--red)" : "var(--primary)";
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
}

function formatTimeAgo(iso) {
  if (!iso) return "Never";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const mins = Math.floor((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

async function api(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return res.json();
  return res;
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

function switchTab(name) {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${name}`));
  if (name === "settings") loadCompanies();
  if (name === "tailor") loadTailorHistory();
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

// ---------------------------------------------------------------------------
// Stats & Scrape
// ---------------------------------------------------------------------------

async function loadStats() {
  try {
    const s = await api("/api/stats");
    const entryEl = document.getElementById("stat-entry-jobs");
    if (entryEl) entryEl.textContent = s.entry_level_jobs ?? 0;
    document.getElementById("stat-jobs").textContent = s.active_jobs;
    document.getElementById("stat-companies").textContent = `${s.companies_enabled}/${s.companies_total}`;
    document.getElementById("stat-last-scraped").textContent = s.last_scraped_at
      ? `Updated ${formatTimeAgo(s.last_scraped_at)}`
      : "Never scraped";
    document.getElementById("badge-top-matches").textContent = s.top_matches;
    document.getElementById("meta-saved").textContent = s.saved_count;
    document.getElementById("meta-applied").textContent = s.applied_count;

    const rPill = document.getElementById("stat-resume-pill");
    if (s.active_resume) {
      rPill.innerHTML = `Resume ATS: <strong>${s.active_resume.ats_readiness_score}</strong>/100`;
    } else {
      rPill.textContent = "No resume uploaded";
    }

    updateAutoScrapeUI(!!s.auto_scrape_enabled, s.scrape_interval_minutes || 15, s.next_scrape_at, !!s.is_scraping);

    state.llmConfigured = !!s.llm_configured;
    document.getElementById("btn-llm-rerank").classList.toggle("hidden", !state.llmConfigured);
  } catch (e) {
    console.error("loadStats error:", e);
  }
}

function updateAutoScrapeUI(enabled, intervalMins, nextRunIso, isScraping = false) {
  const cb = document.getElementById("toggle-auto-scrape");
  const lbl = document.getElementById("auto-scrape-label");
  const wrap = document.getElementById("auto-scrape-wrap");
  if (!cb || !lbl || !wrap) return;
  cb.checked = enabled;
  wrap.classList.toggle("off", !enabled);
  if (isScraping) {
    lbl.textContent = "Scraping...";
  } else if (enabled) {
    lbl.textContent = `Auto ${intervalMins}m: ON`;
  } else {
    lbl.textContent = "Auto: OFF";
  }
  if (enabled && nextRunIso) {
    const dt = new Date(nextRunIso);
    wrap.title = `Auto-scraping every ${intervalMins} min · Next run: ${dt.toLocaleTimeString()}`;
  } else {
    wrap.title = enabled ? `Auto-scraping every ${intervalMins} min` : "Auto-scraping paused — toggle ON to resume";
  }
}

document.getElementById("toggle-auto-scrape").addEventListener("change", async (e) => {
  const enabled = e.target.checked;
  try {
    const res = await api("/api/auto-scrape", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    updateAutoScrapeUI(res.auto_scrape_enabled, res.scrape_interval_minutes, res.next_scrape_at);
    showToast(
      enabled
        ? `Auto-scrape ON (every ${res.scrape_interval_minutes} min)`
        : "Auto-scrape paused (OFF)"
    );
  } catch (err) {
    e.target.checked = !enabled;
    showToast(err.message, true);
  }
});

document.getElementById("btn-scrape-now").addEventListener("click", async () => {
  const btn = document.getElementById("btn-scrape-now");
  const label = btn.querySelector(".btn-label");
  btn.disabled = true;
  label.textContent = "Scraping...";
  try {
    const res = await api("/api/scrape", { method: "POST" });
    const discordNote = res.discord_notified > 0 ? ` · ${res.discord_notified} sent to Discord` : "";
    showToast(
      `Scraped ${res.companies_ok}/${res.companies_scraped} sources · +${res.jobs_added} new, ${res.jobs_updated} updated${discordNote}`
    );
    await Promise.all([loadStats(), loadJobs(), loadCompanies()]);
  } catch (e) {
    showToast(e.message, true);
  } finally {
    btn.disabled = false;
    label.textContent = "Scrape Now";
  }
});

// ---------------------------------------------------------------------------
// Jobs Feed
// ---------------------------------------------------------------------------

async function loadJobs() {
  const q = document.getElementById("filter-q").value.trim();
  const experience_level = document.getElementById("filter-exp").value;
  const industry = document.getElementById("filter-industry").value;
  const funding_stage = document.getElementById("filter-stage").value;
  const role_category = document.getElementById("filter-category").value;
  const max_age_days = document.getElementById("filter-age").value;
  const status = document.getElementById("filter-status").value;
  const sort = document.getElementById("filter-sort").value;
  const us_only = document.getElementById("filter-us-only").checked;
  const remote_only = document.getElementById("filter-remote").checked;
  const min_score = document.getElementById("filter-min-score").value;

  const params = new URLSearchParams({ experience_level, industry, funding_stage, role_category, max_age_days, status, sort, min_score, us_only: us_only ? "true" : "false" });
  if (q) params.set("q", q);
  if (remote_only) params.set("remote_only", "true");

  try {
    const data = await api(`/api/jobs?${params.toString()}`);
    state.jobs = data.jobs || [];
    state.hasResume = !!data.has_resume;
    document.getElementById("no-resume-banner").classList.toggle("hidden", state.hasResume);
    document.getElementById("feed-count").textContent = `Showing ${state.jobs.length} job${state.jobs.length === 1 ? "" : "s"}`;
    renderJobs();
  } catch (e) {
    showToast(e.message, true);
  }
}

function scoreClass(score) {
  if (score == null) return "score-low";
  if (score >= 70) return "score-high";
  if (score >= 48) return "score-mid";
  return "score-low";
}

function renderJobs() {
  const el = document.getElementById("jobs-list");
  if (!state.jobs.length) {
    el.innerHTML = `<div class="card empty-state">
      <p class="empty-title">No matching jobs yet</p>
      <p class="muted">Click <strong>Scrape Now</strong> to fetch live PM, Program, and Analyst roles from your tracked companies, or loosen your filters.</p>
    </div>`;
    return;
  }

  el.innerHTML = state.jobs
    .map((j) => {
      const scoreText = j.match_score != null ? `${Math.round(j.match_score)}%` : "—";
      const sCls = scoreClass(j.match_score);
      const matched = (j.matched_skills || [])
        .slice(0, 5)
        .map((s) => `<span class="chip chip-match">✓ ${esc(s)}</span>`)
        .join("");
      const missing = (j.missing_skills || [])
        .slice(0, 4)
        .map((s) => `<span class="chip chip-miss">+ ${esc(s)}</span>`)
        .join("");
      const remoteTag = j.remote_type === "remote" ? `<span class="tag tag-remote">Remote</span>` : "";
      const expTag = (() => {
        if (j.experience_level === "new_grad") return `<span class="tag tag-exp-newgrad">New Grad / Entry</span>`;
        if (j.experience_level === "intern") return `<span class="tag tag-exp-intern">Intern</span>`;
        if (j.experience_level === "entry_unspecified") return `<span class="tag tag-exp-entry">0 yrs / Entry</span>`;
        if (j.required_years >= 1) return `<span class="tag tag-exp-senior">${j.required_years}+ yrs</span>`;
        return `<span class="tag tag-exp-senior">Mid / Senior</span>`;
      })();
      const posted = j.posted_at ? formatTimeAgo(j.posted_at) : formatTimeAgo(j.first_seen_at);
      const statusTag =
        j.status && j.status !== "new"
          ? `<span class="tag" style="color:var(--purple);border-color:rgba(167,139,250,0.4)">${esc(j.status.toUpperCase())}</span>`
          : "";

      return `<article class="job-card">
        <div class="match-badge ${sCls}">
          <span>${scoreText}</span>
          <small>match</small>
        </div>
        <div>
          <h3 class="job-title">${esc(j.title)}</h3>
          <div class="job-sub">
            <strong>${esc(j.company_name)}</strong>
            ${j.industry ? `<span class="tag">${esc(j.industry)}</span>` : ""}
            ${j.funding_stage && j.funding_stage !== "Growth / Public" ? `<span class="tag" style="color:var(--purple);border-color:rgba(167,139,250,0.4)">${esc(j.funding_stage)}</span>` : ""}
            <span>· ${esc(j.location || "Location unlisted")}</span>
            <span class="tag tag-cat">${esc(j.role_category)}</span>
            ${expTag}
            ${remoteTag}
            ${statusTag}
            <span class="muted small">· ${esc(posted)}</span>
          </div>
          ${j.reasoning ? `<p class="job-reason">${esc(j.reasoning)}</p>` : ""}
          <div class="chips">${matched}${missing}</div>
        </div>
        <div class="job-actions">
          <button class="btn btn-primary btn-sm" onclick="openTailorForJob(${j.id})">Tailor Resume</button>
          <button class="btn btn-ghost btn-sm" onclick="openJdModal(${j.id})">View JD</button>
          <a class="btn btn-ghost btn-sm" href="${esc(j.url)}" target="_blank" rel="noopener noreferrer">Apply ↗</a>
          <div style="display:flex;gap:4px;">
            <button class="btn btn-ghost btn-sm" style="flex:1" onclick="setJobStatus(${j.id}, '${j.status === "saved" ? "new" : "saved"}')">${j.status === "saved" ? "Saved" : "Save"}</button>
            <button class="btn btn-ghost btn-sm" style="flex:1" onclick="setJobStatus(${j.id}, 'applied')">Applied</button>
          </div>
          ${j.status !== "dismissed" ? `<button class="btn btn-ghost btn-sm" style="color:var(--text-muted)" onclick="setJobStatus(${j.id}, 'dismissed')">Dismiss</button>` : ""}
        </div>
      </article>`;
    })
    .join("");
}

async function setJobStatus(jobId, status) {
  try {
    await api(`/api/jobs/${jobId}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    showToast(`Marked as ${status}`);
    await Promise.all([loadJobs(), loadStats()]);
  } catch (e) {
    showToast(e.message, true);
  }
}

document.getElementById("btn-llm-rerank").addEventListener("click", async () => {
  const btn = document.getElementById("btn-llm-rerank");
  btn.disabled = true;
  btn.textContent = "Reranking...";
  try {
    const res = await api("/api/jobs/rerank?top_n=15", { method: "POST" });
    showToast(`AI reranked top ${res.reranked} jobs`);
    await loadJobs();
  } catch (e) {
    showToast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "AI Rerank Top 15";
  }
});

let filterTimer;
["filter-q", "filter-exp", "filter-industry", "filter-stage", "filter-category", "filter-age", "filter-status", "filter-sort", "filter-us-only", "filter-remote"].forEach((id) => {
  document.getElementById(id).addEventListener("input", () => {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(loadJobs, 180);
  });
});
document.getElementById("filter-min-score").addEventListener("input", (e) => {
  document.getElementById("filter-min-score-val").textContent = e.target.value;
  clearTimeout(filterTimer);
  filterTimer = setTimeout(loadJobs, 150);
});

// Modal
function openJdModal(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  if (!job) return;
  state.modalJob = job;
  document.getElementById("modal-job-title").textContent = job.title;
  document.getElementById("modal-job-meta").textContent = `${job.company_name} · ${job.location || "Location unlisted"} · ${job.role_category}`;
  document.getElementById("modal-job-body").textContent = job.description_text || "No description text captured for this listing.";
  document.getElementById("modal-btn-apply").href = job.url;
  document.getElementById("modal-btn-tailor").onclick = () => {
    closeJdModal();
    openTailorForJob(job.id);
  };
  document.getElementById("jd-modal").classList.remove("hidden");
}
function closeJdModal() {
  document.getElementById("jd-modal").classList.add("hidden");
}

// ---------------------------------------------------------------------------
// Resume & ATS Audit
// ---------------------------------------------------------------------------

async function loadResume() {
  try {
    const data = await api("/api/resume");
    state.activeResume = data.resume;
    renderResume();
  } catch (e) {
    console.error("loadResume error:", e);
  }
}

function renderResume() {
  const r = state.activeResume;
  if (!r) return;
  const audit = r.ats_audit || {};
  const parsed = r.parsed || {};
  const score = audit.ats_readiness_score || 0;

  document.getElementById("resume-filename-label").textContent = `Active: ${r.filename} · uploaded ${formatTimeAgo(r.uploaded_at)}`;
  document.getElementById("ats-score-value").textContent = score;
  const ring = document.getElementById("ats-score-ring");
  ring.style.borderColor = score >= 80 ? "var(--green)" : score >= 60 ? "var(--amber)" : "var(--red)";
  ring.style.color = score >= 80 ? "var(--green)" : score >= 60 ? "var(--amber)" : "var(--red)";

  document.getElementById("resume-mini-stats").innerHTML = `
    <span class="tag">${audit.word_count || 0} words</span>
    <span class="tag">${(parsed.skills || []).length} skills found</span>
    <span class="tag">${audit.bullet_count || 0} bullets</span>
    <span class="tag">${Math.round((audit.quantified_ratio || 0) * 100)}% quantified</span>
    ${parsed.years_of_experience ? `<span class="tag">~${parsed.years_of_experience} yrs exp</span>` : ""}
  `;

  document.getElementById("ats-checks-list").innerHTML = (audit.checks || [])
    .map((c) => {
      const icon = c.status === "pass" ? "✓" : c.status === "warn" ? "!" : "✕";
      return `<div class="check-item check-${esc(c.status)}">
        <span class="check-icon">${icon}</span>
        <div><strong>${esc(c.label)}</strong><div class="muted small">${esc(c.detail)}</div></div>
      </div>`;
    })
    .join("");

  document.getElementById("resume-parsed-section").style.display = "grid";
  document.getElementById("resume-skills-chips").innerHTML = (parsed.skills || [])
    .map((s) => `<span class="chip chip-match">${esc(s)}</span>`)
    .join("") || `<span class="muted">No taxonomy skills detected yet.</span>`;

  const bullets = parsed.experience_bullets || [];
  document.getElementById("bullet-count-label").textContent = bullets.length;
  document.getElementById("resume-bullets-list").innerHTML = bullets
    .map((b) => `<li>${esc(b)}</li>`)
    .join("") || `<li class="muted">No bullet lines extracted. Start experience lines with "- " or "• ".</li>`;

  loadSuggestions();
}

async function loadSuggestions() {
  const card = document.getElementById("resume-suggestions-card");
  const grid = document.getElementById("suggestions-grid");
  if (!card || !grid) return;
  try {
    const data = await api("/api/resume/suggestions");
    const list = data.suggestions || [];
    if (!list.length) {
      card.style.display = "none";
      return;
    }
    card.style.display = "block";
    window.__roleSuggestions = list;
    grid.innerHTML = list
      .map((s, i) => `
        <div class="suggestion-card">
          <div class="suggestion-head">
            <h4>${esc(s.role_title)}</h4>
            <span class="suggestion-fit">${s.fit_score}% fit</span>
          </div>
          <p class="small" style="margin:0;color:#cbd5e1;">${esc(s.why_you_qualify)}</p>
          <div class="chips">${(s.missing_keywords || []).map((k) => `<span class="tag">${esc(k)}</span>`).join("")}</div>
          <div class="muted small">Hiring companies: ${esc((s.example_companies || []).join(", "))}</div>
          <div style="margin-top:auto;">
            <button class="btn btn-primary btn-sm" onclick="addSuggestionKeywords(${i})">+ Add to Radar Keywords</button>
          </div>
        </div>
      `)
      .join("");
  } catch (e) {
    console.error("loadSuggestions error:", e);
  }
}

async function addSuggestionKeywords(idx) {
  const s = (window.__roleSuggestions || [])[idx];
  if (!s) return;
  try {
    const res = await api("/api/settings/keywords/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keywords: s.missing_keywords || s.search_keywords }),
    });
    showToast(`Added ${res.added.length} keyword(s) for ${s.role_title}. Click "Scrape Now" to fetch matching jobs!`);
    await Promise.all([loadSettings(), loadSuggestions()]);
  } catch (e) {
    showToast(e.message, true);
  }
}

async function uploadResumeFile(file) {
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  try {
    showToast(`Parsing ${file.name}...`);
    const res = await api("/api/resume/upload", { method: "POST", body: fd });
    state.activeResume = res;
    renderResume();
    showToast(`Resume audited (ATS ${res.ats_audit.ats_readiness_score}/100) · Scored ${res.jobs_rescored} jobs`);
    await Promise.all([loadStats(), loadJobs()]);
  } catch (e) {
    showToast(e.message, true);
  }
}

const dropzone = document.getElementById("dropzone");
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files.length) uploadResumeFile(e.dataTransfer.files[0]);
});
document.getElementById("resume-file-input").addEventListener("change", (e) => {
  if (e.target.files.length) uploadResumeFile(e.target.files[0]);
});

document.getElementById("btn-save-pasted-resume").addEventListener("click", async () => {
  const text = document.getElementById("resume-paste").value.trim();
  if (text.length < 30) return showToast("Please paste at least 30 characters.", true);
  try {
    const res = await api("/api/resume/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: "pasted_resume.txt", text }),
    });
    state.activeResume = res;
    renderResume();
    showToast(`Resume audited (ATS ${res.ats_audit.ats_readiness_score}/100) · Scored ${res.jobs_rescored} jobs`);
    await Promise.all([loadStats(), loadJobs()]);
  } catch (e) {
    showToast(e.message, true);
  }
});

// ---------------------------------------------------------------------------
// ATS Tailor Studio
// ---------------------------------------------------------------------------

async function openTailorForJob(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  switchTab("tailor");
  if (!job) return;
  document.getElementById("tailor-title").value = job.title;
  document.getElementById("tailor-company").value = job.company_name;
  document.getElementById("tailor-jd").value = job.description_text || "";
  await runTailor({ job_id: job.id });
}

document.getElementById("btn-run-tailor").addEventListener("click", async () => {
  const custom_jd_title = document.getElementById("tailor-title").value.trim() || "Target Role";
  const company_name = document.getElementById("tailor-company").value.trim();
  const custom_jd_text = document.getElementById("tailor-jd").value.trim();
  if (custom_jd_text.length < 25) return showToast("Paste a job description (at least 25 characters).", true);
  await runTailor({ custom_jd_title, custom_jd_text, company_name });
});

async function runTailor(payload) {
  const btn = document.getElementById("btn-run-tailor");
  btn.disabled = true;
  btn.textContent = "Analyzing...";
  try {
    const res = await api("/api/tailor", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.currentTailorId = res.id;
    state.currentTailorReport = res.report;
    renderTailorReport(res.report);
    loadTailorHistory();
    showToast(`Tailoring complete (${res.report.mode === "llm" ? "AI mode" : "built-in engine"})`);
  } catch (e) {
    showToast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Analyze & Generate Suggestions";
  }
}

function renderTailorReport(rep) {
  document.getElementById("tailor-empty").classList.add("hidden");
  document.getElementById("tailor-results").classList.remove("hidden");

  document.getElementById("tr-title").textContent = rep.target_title || "Target Role";
  document.getElementById("tr-subtitle").textContent = `${rep.company_name || "Custom JD"} · Mode: ${rep.mode === "llm" ? "LLM Enhanced" : "Deterministic ATS Engine"}${rep.required_years ? ` · ${rep.required_years}+ yrs requested` : ""}`;
  document.getElementById("tr-score-now").textContent = `${rep.current_keyword_score}%`;
  document.getElementById("tr-score-proj").textContent = `${rep.projected_keyword_score}%`;

  document.getElementById("tr-exact").innerHTML = (rep.exact_matches || [])
    .map((s) => `<span class="chip chip-match">✓ ${esc(s)}</span>`)
    .join("") || `<span class="muted small">None detected</span>`;

  document.getElementById("tr-wording").innerHTML = (rep.wording_gaps || [])
    .map((w) => `<div class="wording-item"><strong>${esc(w.jd_term)}</strong><div class="muted small">${esc(w.suggestion)}</div></div>`)
    .join("") || `<span class="muted small">No wording gaps found.</span>`;

  document.getElementById("tr-true-gaps").innerHTML = (rep.true_gap_questions || [])
    .map((q) => `<li>${esc(q)}</li>`)
    .join("") || `<li class="muted">No major skill gaps detected!</li>`;

  document.getElementById("tr-summary-edit").value = rep.tailored_summary || "";

  document.getElementById("tr-bullets").innerHTML = (rep.bullet_rewrites || [])
    .map((b, i) => `
      <div class="rewrite-card" data-idx="${i}">
        <div class="rewrite-meta">
          <label class="toggle-row">
            <input type="checkbox" class="rewrite-accept" checked />
            <strong>Accept rewrite #${i + 1}</strong>
          </label>
          <span class="muted">${esc(b.rationale || "")}</span>
        </div>
        <div class="rewrite-cols">
          <div class="rewrite-orig"><small class="muted">ORIGINAL</small><div style="margin-top:4px">${esc(b.original)}</div></div>
          <div>
            <textarea class="rewrite-suggested" rows="3">${esc(b.suggested)}</textarea>
          </div>
        </div>
      </div>
    `)
    .join("") || `<p class="muted">No experience bullets found on your resume to rewrite.</p>`;
}

document.getElementById("btn-export-docx").addEventListener("click", async () => {
  if (!state.currentTailorId || !state.currentTailorReport) return;
  const accepted_summary = document.getElementById("tr-summary-edit").value.trim();
  const accepted_bullets = [];
  document.querySelectorAll(".rewrite-card").forEach((card) => {
    const idx = Number(card.dataset.idx);
    const checked = card.querySelector(".rewrite-accept").checked;
    const orig = (state.currentTailorReport.bullet_rewrites[idx] || {}).original || "";
    const suggested = card.querySelector(".rewrite-suggested").value.trim();
    if (checked && orig && suggested) {
      accepted_bullets.push({ original: orig, suggested });
    }
  });
  try {
    const resp = await api(`/api/tailor/${state.currentTailorId}/export-docx`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ accepted_summary, accepted_bullets }),
    });
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `Resume_Tailored_${state.currentTailorId}.docx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("Downloaded ATS-friendly .docx");
  } catch (e) {
    showToast(e.message, true);
  }
});

async function loadTailorHistory() {
  try {
    const list = await api("/api/tailor/history");
    window.__tailorHistory = list;
    document.getElementById("tailor-history-list").innerHTML = list
      .map(
        (h, i) => `<div class="history-item" onclick="openHistoryReport(${i})">
          <div><strong>${esc(h.target_title)}</strong><div class="muted small">${esc(h.company_name || "Custom JD")}</div></div>
          <span class="tag">${h.current_keyword_score}% → ${h.projected_keyword_score}%</span>
        </div>`
      )
      .join("") || `<p class="muted small">No reports yet.</p>`;
  } catch (_) {}
}

function openHistoryReport(idx) {
  const item = (window.__tailorHistory || [])[idx];
  if (!item) return;
  state.currentTailorId = item.id;
  state.currentTailorReport = item.report;
  renderTailorReport(item.report);
}

function copyTextById(id) {
  const el = document.getElementById(id);
  navigator.clipboard.writeText(el.value || el.textContent || "");
  showToast("Copied to clipboard");
}

// ---------------------------------------------------------------------------
// Sources & Settings
// ---------------------------------------------------------------------------

async function loadCompanies() {
  try {
    state.companies = await api("/api/companies");
    document.getElementById("sources-count").textContent = state.companies.length;
    document.getElementById("companies-tbody").innerHTML = state.companies
      .map((c) => {
        const stCls = c.last_status === "ok" ? "status-ok" : c.last_status === "error" ? "status-err" : "muted";
        const stTitle = c.last_error ? `title="${esc(c.last_error)}"` : "";
        return `<tr>
          <td><strong>${esc(c.name)}</strong></td>
          <td><span class="tag">${esc(c.industry || "Tech")}</span></td>
          <td><span class="tag">${esc(c.ats_type)}</span> <span class="muted small">${esc(c.slug_or_url.slice(0, 28))}</span></td>
          <td>${c.job_count}</td>
          <td class="${stCls}" ${stTitle}>${esc(c.last_status || "pending")}</td>
          <td style="white-space:nowrap;">
            <button class="btn btn-ghost btn-sm" onclick="toggleCompany(${c.id}, ${c.enabled ? "false" : "true"})">${c.enabled ? "Pause" : "Enable"}</button>
            <button class="btn btn-danger btn-sm" onclick="deleteCompany(${c.id})">✕</button>
          </td>
        </tr>`;
      })
      .join("");
  } catch (e) {
    console.error("loadCompanies error:", e);
  }
}

document.getElementById("vc-preset").addEventListener("change", (e) => {
  const customInput = document.getElementById("vc-custom-url");
  customInput.style.display = e.target.value === "custom" ? "block" : "none";
});

document.getElementById("form-vc-import").addEventListener("submit", async (e) => {
  e.preventDefault();
  const preset = document.getElementById("vc-preset").value;
  let vc_url = "";
  let vc_name = "";
  if (preset === "custom") {
    vc_url = document.getElementById("vc-custom-url").value.trim();
    if (!vc_url) return showToast("Enter a VC portfolio job board URL.", true);
  } else {
    const parts = preset.split("|");
    vc_url = parts[0];
    vc_name = parts[1] || "";
  }
  const btn = document.getElementById("btn-vc-import");
  btn.disabled = true;
  btn.textContent = "Importing & Scraping...";
  try {
    const res = await api("/api/vc/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ vc_url, vc_name, max_companies: 25, scrape_after: true }),
    });
    const jobsMsg = res.scrape ? ` · +${res.scrape.jobs_added} new jobs` : "";
    showToast(`${res.vc_name}: added ${res.added} startups (${res.skipped_existing} already tracked)${jobsMsg}`);
    await Promise.all([loadCompanies(), loadStats(), loadJobs()]);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Import Startups & Scrape";
  }
});

document.getElementById("form-add-company").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("comp-name").value.trim() || null;
  const url_or_slug = document.getElementById("comp-url").value.trim();
  const ats_type = document.getElementById("comp-ats").value || null;
  const industry = document.getElementById("comp-industry").value || "Other";
  try {
    const added = await api("/api/companies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, url_or_slug, ats_type, industry }),
    });
    document.getElementById("comp-name").value = "";
    document.getElementById("comp-url").value = "";
    showToast(`Added ${added.name} (${added.ats_type})`);
    await Promise.all([loadCompanies(), loadStats()]);
  } catch (err) {
    showToast(err.message, true);
  }
});

async function toggleCompany(id, enabled) {
  await api(`/api/companies/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  await Promise.all([loadCompanies(), loadStats()]);
}

async function deleteCompany(id) {
  await api(`/api/companies/${id}`, { method: "DELETE" });
  showToast("Removed source");
  await Promise.all([loadCompanies(), loadStats(), loadJobs()]);
}

async function loadSettings() {
  try {
    const s = await api("/api/settings");
    document.getElementById("set-interval").value = s.scrape_interval_minutes;
    document.getElementById("set-max-age").value = s.max_job_age_days ?? 2;
    document.getElementById("filter-age").value = String(s.max_job_age_days ?? 2);
    document.getElementById("set-max-years").value = s.max_required_years ?? 0;
    document.getElementById("set-default-exp").value = s.default_experience_filter || "entry";
    document.getElementById("filter-exp").value = s.default_experience_filter || "entry";
    const usOnly = s.us_only !== false;
    document.getElementById("set-us-only").checked = usOnly;
    document.getElementById("filter-us-only").checked = usOnly;
    document.getElementById("set-filter-roles").checked = !!s.filter_to_target_roles;
    document.getElementById("set-keywords").value = (s.role_keywords || []).join("\n");
    document.getElementById("set-excluded-keywords").value = (s.excluded_keywords || []).join("\n");
    document.getElementById("set-discord-min-score").value = s.discord_min_score ?? 0;
    document.getElementById("set-discord-status").textContent = s.has_discord_webhook
      ? `Stored webhook: ${s.discord_webhook_masked}`
      : "No webhook configured. Discord: Server Settings → Integrations → Webhooks → New Webhook → Copy Webhook URL.";
    document.getElementById("set-jsearch-interval").value = s.jsearch_interval_hours ?? 12;
    document.getElementById("set-jsearch-queries").value = (s.jsearch_queries || []).join("\n");
    document.getElementById("set-jsearch-status").textContent = s.has_jsearch_api_key
      ? `Stored key: ${s.jsearch_api_key_masked}`
      : "No JSearch key stored. Free tier (~200 req/mo) searches LinkedIn, Indeed, Glassdoor & company sites via Google for Jobs.";
    document.getElementById("set-llm-provider").value = s.llm_provider || "none";
    document.getElementById("set-llm-model").value = s.llm_model || "";
    document.getElementById("set-llm-key-status").textContent = s.has_llm_api_key
      ? `Stored key: ${s.llm_api_key_masked}`
      : "No API key stored (using built-in deterministic engine)";
  } catch (_) {}
}

document.getElementById("form-settings").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    scrape_interval_minutes: Number(document.getElementById("set-interval").value) || 30,
    max_job_age_days: Number(document.getElementById("set-max-age").value),
    max_required_years: Number(document.getElementById("set-max-years").value) || 0,
    default_experience_filter: document.getElementById("set-default-exp").value,
    us_only: document.getElementById("set-us-only").checked,
    discord_min_score: Number(document.getElementById("set-discord-min-score").value) || 0,
    jsearch_interval_hours: Number(document.getElementById("set-jsearch-interval").value) || 12,
    jsearch_queries: document.getElementById("set-jsearch-queries").value.split("\n").map((s) => s.trim()).filter(Boolean),
    filter_to_target_roles: document.getElementById("set-filter-roles").checked,
    role_keywords: document.getElementById("set-keywords").value.split("\n").map((s) => s.trim()).filter(Boolean),
    excluded_keywords: document.getElementById("set-excluded-keywords").value.split("\n").map((s) => s.trim()).filter(Boolean),
    llm_provider: document.getElementById("set-llm-provider").value,
    llm_model: document.getElementById("set-llm-model").value.trim(),
  };
  const discordInput = document.getElementById("set-discord-webhook").value.trim();
  if (discordInput) payload.discord_webhook_url = discordInput;
  const jsearchInput = document.getElementById("set-jsearch-key").value.trim();
  if (jsearchInput) payload.jsearch_api_key = jsearchInput;
  const keyInput = document.getElementById("set-llm-key").value.trim();
  if (keyInput) payload.llm_api_key = keyInput;
  try {
    await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    document.getElementById("set-discord-webhook").value = "";
    document.getElementById("set-jsearch-key").value = "";
    document.getElementById("set-llm-key").value = "";
    showToast("Settings saved");
    await Promise.all([loadSettings(), loadStats(), loadJobs()]);
  } catch (err) {
    showToast(err.message, true);
  }
});

document.getElementById("btn-run-jsearch").addEventListener("click", async () => {
  const btn = document.getElementById("btn-run-jsearch");
  btn.disabled = true;
  btn.textContent = "Searching Google for Jobs...";
  try {
    const res = await api("/api/jsearch/run", { method: "POST" });
    const discordNote = res.discord_notified > 0 ? ` · ${res.discord_notified} sent to Discord` : "";
    showToast(`JSearch ran ${res.queries_run} queries · +${res.jobs_added} new, ${res.jobs_updated} updated${discordNote}`);
    await Promise.all([loadStats(), loadJobs(), loadCompanies()]);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run JSearch Now";
  }
});

document.getElementById("btn-test-discord").addEventListener("click", async () => {
  const btn = document.getElementById("btn-test-discord");
  const webhook_url = document.getElementById("set-discord-webhook").value.trim() || null;
  btn.disabled = true;
  btn.textContent = "Sending...";
  try {
    await api("/api/discord/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ webhook_url }),
    });
    showToast("Test alert sent to Discord!");
  } catch (err) {
    showToast(err.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Send Test Alert to Discord";
  }
});

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------

(async function init() {
  await loadSettings();
  await Promise.all([loadStats(), loadResume(), loadJobs(), loadCompanies(), loadVCBoards()]);
  // Gently refresh top-bar stats and job feed every 60s so background auto-scrapes appear automatically
  setInterval(async () => {
    const cb = document.getElementById("toggle-auto-scrape");
    if (cb && cb.checked) {
      await loadStats();
      if (document.getElementById("tab-jobs").classList.contains("active")) {
        await loadJobs();
      }
    }
  }, 60000);
})();

async function loadVCBoards() {
  const sel = document.getElementById("vc-preset");
  if (!sel) return;
  try {
    const boards = await api("/api/vc/boards");
    if (!Array.isArray(boards) || !boards.length) return;
    sel.innerHTML = boards
      .map((b) => `<option value="${esc(b.url)}|${esc(b.name)}">${esc(b.name)}</option>`)
      .join("") + `<option value="custom">Custom VC Board URL...</option>`;
  } catch (_) {}
}
