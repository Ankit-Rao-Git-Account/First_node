const titleInput = document.getElementById("title");
const modelInput = document.getElementById("model");
const projectTypeInput = document.getElementById("project-type");
const projectCurrentStatusInput = document.getElementById("project-current-status");
const textInput = document.getElementById("text-input");
const fileInput = document.getElementById("file-input");
const summaryEl = document.getElementById("summary");
const savedListEl = document.getElementById("saved-list");
const requirementsEl = document.getElementById("requirements");
const coverageSummaryEl = document.getElementById("coverage-summary");
const selectedFileEl = document.getElementById("selected-file");
const downloadXlsxEl = document.getElementById("download-xlsx");
const downloadFeatureXlsxEl = document.getElementById("download-xlsx-feature");
const openEstimationEl = document.getElementById("open-estimation");
const configureTechEl = document.getElementById("configure-tech");
const statusPillEl = document.getElementById("status-pill");
const stageSummaryEl = document.getElementById("stage-summary");
const debugTraceEl = document.getElementById("debug-trace");
const reviewCardEl = document.getElementById("review-card");
const reviewTitleEl = document.getElementById("review-title");
const reviewDescriptionEl = document.getElementById("review-description");
const reviewBodyEl = document.getElementById("review-body");
const submitReviewEl = document.getElementById("submit-review");
const exportQuestionnaireEl = document.getElementById("export-questionnaire");

// Unified layout elements (served at "/").
const stepperEl = document.getElementById("stepper");
const progressFillEl = document.getElementById("progress-fill");
const progressLabelEl = document.getElementById("progress-label");
const coverageGridEl = document.getElementById("coverage-grid");
const resultGridEl = document.getElementById("result-grid");
const bottomRequirementsPanelEl = document.getElementById("bottom-requirements");
const bottomAnalysesPanelEl = document.getElementById("bottom-analyses");
const tabRequirementsEl = document.getElementById("tab-requirements");
const tabAnalysesEl = document.getElementById("tab-analyses");
const reviewSectionEl = document.getElementById("review-section");
const reviewContentEl = document.getElementById("review-content");
const reviewHeaderEl = document.getElementById("review-header");
const reviewToggleEl = document.getElementById("review-toggle");

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

let currentProjectId = null;
let currentAnalysis = null;
let currentPendingReview = null;
let isSubmittingReview = false;
let currentDiscoveryQuestions = [];

function clearPendingReviewUi(message = "Submitted. Continuing the workflow...") {
  if (reviewSectionEl) {
    reviewSectionEl.classList.add("hidden");
  }
  if (reviewBodyEl) {
    reviewBodyEl.innerHTML = "";
  }
  if (reviewDescriptionEl) {
    reviewDescriptionEl.textContent = message;
  }
  if (exportQuestionnaireEl) {
    exportQuestionnaireEl.classList.add("hidden");
  }
  currentDiscoveryQuestions = [];
  if (requirementsEl) {
    requirementsEl.classList.remove("empty");
    requirementsEl.classList.add("muted");
    requirementsEl.textContent = message;
  }
}

function defaultDiscoveryOptions(question = "") {
  const text = String(question || "").toLowerCase();
  if (text.includes("budget") || text.includes("timeline") || text.includes("team") || text.includes("delivery")) {
    return [
      "MVP-first delivery with phased scope",
      "Mid-scale delivery with balanced scope and timeline",
      "Enterprise delivery with full governance",
      "Other / unsure",
    ];
  }
  if (text.includes("integration") || text.includes("api") || text.includes("third-party") || text.includes("system")) {
    return [
      "Standard REST/API integrations for MVP",
      "File import/export or batch sync for MVP",
      "Real-time bi-directional integrations",
      "Other / unsure",
    ];
  }
  if (text.includes("data") || text.includes("migration") || text.includes("legacy") || text.includes("volume")) {
    return [
      "No migration; start with clean MVP data",
      "Import spreadsheets/files with validation",
      "Migrate from existing systems with cleanup",
      "Other / unsure",
    ];
  }
  if (text.includes("security") || text.includes("compliance") || text.includes("audit") || text.includes("role")) {
    return [
      "Standard RBAC, audit logs, and secure APIs",
      "Advanced compliance controls and data residency",
      "Enterprise SSO, approvals, and detailed auditability",
      "Other / unsure",
    ];
  }
  return [
    "Assume standard common-case requirements for MVP",
    "Client will provide exact details during delivery kickoff",
    "Treat as out of scope for MVP / phase 2",
    "Other / unsure",
  ];
}

const WORKFLOW_STAGES = [
  { key: "queued", label: "Queued", description: "The job has been created and is waiting for the worker." },
  { key: "triage_pending", label: "Triage", description: "The input is being evaluated for ambiguity and completeness." },
  { key: "awaiting_discovery_answers", label: "Discovery Review", description: "The system needs your answers to targeted scoping questions." },
  { key: "awaiting_requirements_approval", label: "Requirements Approval", description: "Review the extracted requirements and user stories before estimation." },
  { key: "awaiting_tech_stack", label: "Tech Stack Selection", description: "Select the technologies and team proficiency so estimation matches your stack." },
  { key: "architecture_defined", label: "Architecture", description: "The tech foundation is being selected." },
  { key: "completed", label: "Estimation Complete", description: "The scope, estimates, and exports are ready." }
];

function normalizeWorkflowStatus(status, message = "", pendingReviewType = "") {
  const explicit = (pendingReviewType || "").toLowerCase();
  const normalized = (status || "").toLowerCase();
  const detail = `${message} ${pendingReviewType}`.toLowerCase();

  if (WORKFLOW_STAGES.some((item) => item.key === status)) {
    return status;
  }
  if (normalized === "running" || normalized === "processing") {
    return "triage_pending";
  }
  if (normalized === "discovery_answered") {
    return "awaiting_discovery_answers";
  }
  if (normalized === "requirements_approved") {
    return "awaiting_requirements_approval";
  }
  if (normalized === "tech_stack_selected") {
    return "awaiting_tech_stack";
  }
  if (explicit === "discovery") {
    return "awaiting_discovery_answers";
  }
  if (explicit === "requirements") {
    return "awaiting_requirements_approval";
  }
  if (explicit === "tech_stack") {
    return "awaiting_tech_stack";
  }
  if (normalized === "awaiting_review" && detail.includes("discovery")) {
    return "awaiting_discovery_answers";
  }
  if (normalized === "awaiting_review") {
    return "awaiting_requirements_approval";
  }
  return status || "queued";
}

function slugifyFilename(value) {
  return String(value || "questionnaire")
    .replace(/\.[a-z0-9]+$/i, "")
    .replace(/[^a-z0-9-_]+/gi, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 80) || "questionnaire";
}

async function exportDiscoveryQuestionnaire() {
  const questions = currentDiscoveryQuestions || [];
  if (!questions.length) {
    setStatus("error", "No questions to export");
    return;
  }
  if (!currentProjectId) {
    setStatus("error", "Create or load a project before exporting the questionnaire");
    return;
  }

  const projectTitle = currentAnalysis?.input?.title || titleInput?.value || `Project ${currentProjectId || ""}`;
  const exportQuestions = questions.map((item) => {
    const options = (item.options || []).length ? (item.options || []).slice(0, 4) : defaultDiscoveryOptions(item.question || "");
    const recommendedOption = item.recommended_option || item.recommendedOption || options[0] || "";
    const recommendedAnswer = item.recommended_answer || item.recommendedAnswer || recommendedOption || "";
    return {
      question: item.question || "",
      category: item.category || "",
      rationale: item.rationale || "",
      options,
      recommended_option: recommendedOption,
      recommended_answer: recommendedAnswer
    };
  });

  try {
    setStatus("loading", "Exporting questionnaire DOCX...");
    const response = await fetch(`/api/projects/${currentProjectId}/questionnaire.docx`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: projectTitle,
        questions: exportQuestions
      })
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${slugifyFilename(projectTitle)}.discovery-questionnaire.docx`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setStatus("done", "Questionnaire DOCX exported");
  } catch (error) {
    setStatus("error", `Questionnaire export failed: ${error.message}`);
  }
}

function workflowStageIndex(status) {
  return WORKFLOW_STAGES.findIndex((item) => item.key === status);
}

function renderUnifiedStepper(status, message = "", progressPercent = null) {
  if (!stepperEl) return;

  const normalizedStatus = status || "queued";
  const activeIndex = workflowStageIndex(normalizedStatus);
  const activeStage = WORKFLOW_STAGES.find((item) => item.key === normalizedStatus) || WORKFLOW_STAGES[0];

  if (progressFillEl && typeof progressPercent === "number") {
    const pct = Math.max(0, Math.min(100, progressPercent));
    progressFillEl.style.width = `${pct}%`;
    if (progressLabelEl) {
      progressLabelEl.textContent = `${activeStage.label} · ${pct}%`;
    }
  } else if (progressLabelEl) {
    progressLabelEl.textContent = activeStage.label;
  }

  stepperEl.innerHTML = WORKFLOW_STAGES.map((item, index) => {
    let className = "step";
    if (item.key === normalizedStatus) {
      className += " active";
    } else if (activeIndex !== -1 && index < activeIndex) {
      className += " done";
    }

    // Only show description for the active step.
    const desc = item.key === normalizedStatus
      ? (message ? `${item.description} ${message}` : item.description)
      : "";

    return `
      <div class="${className}">
        <div class="step-dot"></div>
        <div class="step-content">
          <div class="step-label">${escapeHtml(item.label)}</div>
          ${desc ? `<div class="step-desc">${escapeHtml(desc)}</div>` : ""}
        </div>
      </div>
    `;
  }).join("");
}

function renderStageSummary(status, message = "") {
  // Unified layout: render compact stepper instead of legacy stage card.
  if (stepperEl && !stageSummaryEl) {
    renderUnifiedStepper(status, message);
    return;
  }
  if (!stageSummaryEl) return;
  const normalizedStatus = status || "queued";
  const activeIndex = workflowStageIndex(normalizedStatus);

  stageSummaryEl.classList.remove("empty");
  stageSummaryEl.innerHTML = WORKFLOW_STAGES.map((item, index) => {
    let className = "stage-item";
    if (item.key === normalizedStatus) {
      className += normalizedStatus.includes("awaiting") ? " waiting" : " active";
    } else if (activeIndex !== -1 && index < activeIndex) {
      className += " done";
    }

    const meta = item.key === normalizedStatus && message ? `${item.description} ${message}` : item.description;
    return `
      <div class="${className}">
        <span class="stage-dot"></span>
        <div>
          <strong>${item.label}</strong>
          <div class="stage-meta">${meta}</div>
        </div>
      </div>
    `;
  }).join("");
}

function requestConfig() {
  const projectType = projectTypeInput ? projectTypeInput.value || "" : "";
  const projectCurrentStatus = projectCurrentStatusInput ? projectCurrentStatusInput.value || "" : "";
  if (!projectType) {
    throw new Error("Select project type before submitting.");
  }
  if (!projectCurrentStatus) {
    throw new Error("Select current project status before submitting.");
  }

  return {
    title: titleInput.value || "inline-input.txt",
    llm_provider: "openai",
    llm_model: modelInput.value || null,
    project_type: projectType,
    project_current_status: projectCurrentStatus,
    debug_trace: Boolean(debugTraceEl && debugTraceEl.checked)
  };
}

function setStatus(state, text) {
  if (!statusPillEl) return;
  statusPillEl.className = `status-pill ${state}`;
  statusPillEl.textContent = text;
}

function setDownloadLinks(projectId) {
  const disabled = !projectId;
  if (projectId) {
    currentProjectId = projectId;
    localStorage.setItem("currentProjectId", String(projectId));
  }
  if (downloadXlsxEl) {
    downloadXlsxEl.href = projectId ? `/api/projects/${projectId}/estimate.xlsx` : "#";
    downloadXlsxEl.classList.toggle("disabled", disabled);
    downloadXlsxEl.setAttribute("aria-disabled", disabled ? "true" : "false");
  }
  if (downloadFeatureXlsxEl) {
    downloadFeatureXlsxEl.href = projectId ? `/api/projects/${projectId}/estimate.feature-listing.xlsx` : "#";
    downloadFeatureXlsxEl.classList.toggle("disabled", disabled);
    downloadFeatureXlsxEl.setAttribute("aria-disabled", disabled ? "true" : "false");
  }
  if (openEstimationEl) {
    openEstimationEl.href = projectId ? `/estimation?projectId=${projectId}` : "#";
    openEstimationEl.classList.toggle("disabled", disabled);
    openEstimationEl.setAttribute("aria-disabled", disabled ? "true" : "false");
  }
  if (configureTechEl) {
    configureTechEl.href = projectId ? `/estimation?projectId=${projectId}&tech=1` : "#";
    configureTechEl.classList.toggle("disabled", disabled);
    configureTechEl.setAttribute("aria-disabled", disabled ? "true" : "false");
  }
}

function formatCount(value) {
  return typeof value === "number" ? value.toLocaleString() : "n/a";
}

function updateSelectedFile() {
  if (!fileInput || !selectedFileEl) return;
  const files = Array.from(fileInput.files || []);
  if (!files.length) {
    selectedFileEl.className = "selected-file empty";
    selectedFileEl.textContent = "No file selected.";
    return;
  }

  selectedFileEl.className = "selected-file";
  if (files.length === 1) {
    const file = files[0];
    selectedFileEl.innerHTML = `
      <strong>${file.name}</strong><br>
      ${(file.size / 1024).toFixed(1)} KB | ${file.type || "unknown MIME type"}
    `;
    return;
  }

  const totalSize = files.reduce((sum, file) => sum + file.size, 0);
  selectedFileEl.innerHTML = `
    <strong>${files.length} files selected</strong><br>
    ${(totalSize / 1024).toFixed(1)} KB total<br>
    ${files.slice(0, 4).map((file) => escapeHtml(file.name)).join(", ")}${files.length > 4 ? "..." : ""}
  `;
}

function renderCoverage(data) {
  // Unified layout: render compact info grid.
  if (coverageGridEl) {
    const input = data.input || {};
    const raw = input.raw || "";
    const lines = Array.isArray(input.lines) ? input.lines : [];
    const words = raw.trim() ? raw.trim().split(/\s+/).length : 0;
    const requirementsCount = (data.requirements || []).length;
    const modulesCount = Array.isArray(data.moduleEstimates) ? data.moduleEstimates.length : 0;

    const items = [
      ["Source", input.sourceType || "n/a"],
      ["Lines", formatCount(lines.length)],
      ["Words", formatCount(words)],
      ["Requirements", formatCount(requirementsCount)],
      ["Modules", formatCount(modulesCount)],
      ["Workflow", data.workflowStatus || "n/a"],
    ];

    coverageGridEl.innerHTML = items.map(([label, value]) => `
      <div class="info-item">
        <div class="info-label">${escapeHtml(label)}</div>
        <div class="info-value">${escapeHtml(value)}</div>
      </div>
    `).join("");
    return;
  }
  if (!coverageSummaryEl) return;
  const input = data.input || {};
  const raw = input.raw || "";
  const lines = Array.isArray(input.lines) ? input.lines : [];
  const chars = raw.length;
  const words = raw.trim() ? raw.trim().split(/\s+/).length : 0;

  coverageSummaryEl.classList.remove("empty");
  coverageSummaryEl.innerHTML = `
    <dl class="coverage-grid">
      <dt>Title</dt><dd>${input.title || "n/a"}</dd>
      <dt>Source Type</dt><dd>${input.sourceType || "n/a"}</dd>
      <dt>Source</dt><dd>${input.source || "n/a"}</dd>
      <dt>Extracted Lines</dt><dd>${formatCount(lines.length)}</dd>
      <dt>Word Count</dt><dd>${formatCount(words)}</dd>
      <dt>Character Count</dt><dd>${formatCount(chars)}</dd>
      <dt>Requirements Produced</dt><dd>${formatCount((data.requirements || []).length)}</dd>
    </dl>
  `;
}

function renderAnalysis(data, projectId = null) {
  currentAnalysis = data;
  currentPendingReview = null;
  currentDiscoveryQuestions = [];
  if (exportQuestionnaireEl) {
    exportQuestionnaireEl.classList.add("hidden");
  }
  if (reviewCardEl) {
    reviewCardEl.classList.add("hidden");
  }
  if (reviewSectionEl) {
    reviewSectionEl.classList.add("hidden");
  }
  const normalizedStage = normalizeWorkflowStatus(data.workflowStatus || "completed");
  renderStageSummary(normalizedStage);
  if (stepperEl) {
    renderUnifiedStepper(normalizedStage, "", 100);
  }
  const summary = data.scopeSummary || {};
  const llmNotes = data.llmNotes || {};
  if (summaryEl) {
    summaryEl.classList.remove("empty");
    summaryEl.innerHTML = `
      <dl>
        <dt>Project ID</dt><dd>${projectId ?? currentProjectId ?? "n/a"}</dd>
        <dt>Provider</dt><dd>${data.analysisProvider || "openai"}</dd>
        <dt>Model</dt><dd>${llmNotes.model || "n/a"}</dd>
        <dt>Confidence</dt><dd>${summary.confidenceScore ?? "n/a"}</dd>
        <dt>Hours</dt><dd>${summary.totalEstimatedHours ?? "n/a"}</dd>
        <dt>Duration</dt><dd>${summary.projectedDurationWeeks ?? "n/a"} weeks</dd>
        <dt>Workflow</dt><dd>${data.workflowStatus || "completed"}</dd>
        <dt>Error</dt><dd>${llmNotes.error || "none"}</dd>
      </dl>
    `;
  }

  renderCoverage(data);
  setDownloadLinks(projectId || currentProjectId);

  const requirements = data.requirements || [];
  if (requirementsEl) {
    requirementsEl.classList.remove("empty");
    requirementsEl.classList.remove("muted");
    requirementsEl.innerHTML = requirements.length
      ? requirements.map((item) => `
          <div style="padding:10px 0; border-bottom:0.5px solid rgba(30, 64, 175, 0.08)">
            <div style="font-size:11px; color:#64748b; margin-bottom:6px;">
              ${escapeHtml(item.id || "")} | ${escapeHtml(item.type || "")} | ${escapeHtml(item.module || "")}
            </div>
            <div>${escapeHtml(item.statement || "")}</div>
          </div>
        `).join("")
      : "<div class=\"muted\">No requirements returned.</div>";
  }
  
  // Update count badge
  const reqCountBadge = document.getElementById('req-count');
  if (reqCountBadge) {
    reqCountBadge.textContent = requirements.length;
    reqCountBadge.classList.toggle('hidden', requirements.length === 0);
  }
}

function renderPendingReview(data, projectId = null) {
  currentAnalysis = data;
  currentPendingReview = data.pendingReviewType || null;
  currentDiscoveryQuestions = [];
  if (exportQuestionnaireEl) {
    exportQuestionnaireEl.classList.add("hidden");
  }
  if (projectId) {
    currentProjectId = projectId;
  }
  if (reviewCardEl) {
    reviewCardEl.classList.remove("hidden");
  }
  if (reviewSectionEl) {
    reviewSectionEl.classList.remove("hidden");
  }
  setDownloadLinks(null);
  const normalizedStage = normalizeWorkflowStatus(data.workflowStatus || "awaiting_review", "", data.pendingReviewType || "");
  renderStageSummary(normalizedStage);
  if (stepperEl) {
    // When paused for review we no longer have a job progress %, so show a steady mid-progress value.
    renderUnifiedStepper(normalizedStage, "", 60);
  }

  if (summaryEl) {
    summaryEl.classList.remove("empty");
    summaryEl.innerHTML = `
      <dl>
        <dt>Project ID</dt><dd>${projectId ?? currentProjectId ?? "n/a"}</dd>
        <dt>Workflow</dt><dd>${data.workflowStatus || "awaiting_review"}</dd>
        <dt>Review Type</dt><dd>${data.pendingReviewType || "n/a"}</dd>
        <dt>Status</dt><dd>${data.status || "awaiting_review"}</dd>
      </dl>
    `;
  }

  if (data.pendingReviewType === "discovery") {
    reviewTitleEl.textContent = "Answer discovery questions";
    reviewDescriptionEl.textContent = "Fill in the missing scoping details so the graph can resume with a clearer, more accurate scope.";
    const questions = data.pendingReview?.questions || [];
    currentDiscoveryQuestions = questions;
    if (exportQuestionnaireEl) {
      exportQuestionnaireEl.classList.remove("hidden");
    }
    reviewBodyEl.innerHTML = questions.map((item, index) => {
      const options = (item.options || []).length ? (item.options || []).slice(0, 4) : defaultDiscoveryOptions(item.question || "");
      const recommendedOption = item.recommended_option || item.recommendedOption || options[0] || "";
      const recommended = item.recommended_answer || item.recommendedAnswer || recommendedOption || options[0] || "";
      return `
      <div class="review-question discovery-question" data-recommended-answer="${escapeHtml(recommended)}">
        <div class="review-question-index">Q${index + 1}</div>
        <p class="review-question-text">${escapeHtml(item.question || "")}</p>
        ${recommended ? `<div class="review-recommendation">Recommended: ${escapeHtml(recommended)}</div>` : ""}
        <div class="review-options">
          ${options.map((option) => {
            const isRecommended = String(option).trim().toLowerCase() === String(recommendedOption).trim().toLowerCase();
            return `<button type="button" class="option-button${isRecommended ? " recommended" : ""}" data-option-value="${escapeHtml(option)}">${escapeHtml(option)}${isRecommended ? " (Recommended)" : ""}</button>`;
          }).join("")}
        </div>
        <input data-question-id="${escapeHtml(item.id || `q-${index}`)}" data-question-text="${escapeHtml(item.question || "")}" data-recommended-answer="${escapeHtml(recommended)}" type="text" placeholder="Your answer">
      </div>
    `;
    }).join("");
    reviewBodyEl.querySelectorAll(".option-button").forEach((button) => {
      button.addEventListener("click", () => {
        const input = button.closest(".review-question").querySelector("input[data-question-id]");
        if (input) {
          input.value = button.dataset.optionValue || "";
          input.focus();
        }
      });
    });
  } else if (data.pendingReviewType === "tech_stack") {
    reviewTitleEl.textContent = "Configure the tech stack";
    reviewDescriptionEl.textContent = "Select the technologies and proficiency so architecture and estimation reflect your stack.";

    const catalog = {
      frontend: ["React", "Next.js", "Angular", "Vue", "Svelte"],
      backend: ["Node.js", "Python/FastAPI", "Python/Django", "Java/Spring", ".NET", "Ruby on Rails"],
      database: ["PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch"],
      infrastructure: ["AWS", "Azure", "GCP", "Docker", "Kubernetes"],
      mobile: ["React Native", "Flutter", "Native iOS", "Native Android"],
      testing: ["Jest", "Cypress", "Playwright", "Selenium"],
      devops: ["GitHub Actions", "Jenkins", "GitLab CI", "CircleCI"]
    };

    const categories = [
      { key: "frontend", label: "Frontend" },
      { key: "backend", label: "Backend" },
      { key: "database", label: "Database" },
      { key: "infrastructure", label: "Infrastructure" },
      { key: "mobile", label: "Mobile" },
      { key: "testing", label: "Testing" },
      { key: "devops", label: "DevOps/CI/CD" },
    ];

    const rows = categories.map((category) => {
      const items = (catalog[category.key] || []).map((name) => `
        <div class="tech-choice-card">
          <label class="tech-choice-head">
            <input type="radio" name="tech-${escapeHtml(category.key)}" data-tech-choice data-tech-category="${escapeHtml(category.key)}" data-tech-name="${escapeHtml(name)}">
            <span class="tech-choice-name">${escapeHtml(name)}</span>
            <span class="badge">single choice</span>
          </label>
          <div class="tech-choice-controls">
            <select data-tech-proficiency data-tech-category="${escapeHtml(category.key)}" data-tech-name="${escapeHtml(name)}" disabled>
              <option value="Expert">Expert</option>
              <option value="Proficient">Proficient</option>
              <option value="Familiar" selected>Familiar</option>
              <option value="New">New</option>
            </select>
            <input data-tech-version data-tech-category="${escapeHtml(category.key)}" data-tech-name="${escapeHtml(name)}" placeholder="Version (optional)" disabled>
          </div>
        </div>
      `).join("");

      return `
        <div class="review-requirement-card tech-category-card">
          <div class="review-card-header"><span class="badge">${escapeHtml(category.label)}</span></div>
          ${items}
        </div>
      `;
    }).join("");

    reviewBodyEl.innerHTML = `
      <div class="review-requirement-card">
        <div class="review-card-header"><span class="badge">Notes</span></div>
        <textarea id="tech-stack-notes" rows="3" placeholder="Any preferences or constraints to note? (optional)"></textarea>
      </div>
      ${rows}
    `;

    reviewBodyEl.querySelectorAll("input[data-tech-choice]").forEach((checkbox) => {
      checkbox.addEventListener("change", () => {
        const category = checkbox.dataset.techCategory;
        const name = checkbox.dataset.techName;
        reviewBodyEl.querySelectorAll(`[data-tech-proficiency][data-tech-category="${category}"], [data-tech-version][data-tech-category="${category}"]`).forEach((control) => {
          control.disabled = true;
        });
        const prof = reviewBodyEl.querySelector(`select[data-tech-proficiency][data-tech-category="${category}"][data-tech-name="${name}"]`);
        const ver = reviewBodyEl.querySelector(`input[data-tech-version][data-tech-category="${category}"][data-tech-name="${name}"]`);
        if (prof) prof.disabled = false;
        if (ver) ver.disabled = false;
      });
    });
  } else {
    reviewTitleEl.textContent = "Review extracted requirements";
    reviewDescriptionEl.textContent = "Edit the requirement statements if needed, then submit to continue into architecture and estimation.";
    const requirements = data.pendingReview?.requirements || [];
    reviewBodyEl.innerHTML = requirements.map((item, index) => `
      <div class="review-requirement-card">
        <div class="review-card-header">
          <span class="badge">${escapeHtml(item.id || `REQ-${index + 1}`)}</span>
          <span class="badge">${escapeHtml(item.type || "functional")}</span>
          <span class="badge">${escapeHtml(item.module || "Core Platform")}</span>
        </div>
        <textarea data-requirement-editor rows="4">${escapeHtml(item.statement || "")}</textarea>
      </div>
    `).join("");
  }

  if (requirementsEl) {
    requirementsEl.classList.remove("empty");
    requirementsEl.classList.add("muted");
    requirementsEl.textContent = "Paused for review. Submit the answers/changes to continue.";
  }

  if (coverageGridEl) {
    const items = [
      ["Stage", data.workflowStatus || "awaiting_review"],
      ["Review", data.pendingReviewType || "n/a"],
      ["Questions", formatCount((data.pendingReview?.questions || []).length)],
      ["Draft reqs", formatCount((data.pendingReview?.requirements || []).length)],
    ];
    coverageGridEl.innerHTML = items.map(([label, value]) => `
      <div class="info-item">
        <div class="info-label">${escapeHtml(label)}</div>
        <div class="info-value">${escapeHtml(value)}</div>
      </div>
    `).join("");
  } else if (coverageSummaryEl) {
    coverageSummaryEl.classList.remove("empty");
    coverageSummaryEl.innerHTML = `
      <dl class="coverage-grid">
        <dt>Stage</dt><dd>${data.workflowStatus || "awaiting_review"}</dd>
        <dt>Pending Review</dt><dd>${data.pendingReviewType || "n/a"}</dd>
        <dt>Questions</dt><dd>${formatCount((data.pendingReview?.questions || []).length)}</dd>
        <dt>Draft Requirements</dt><dd>${formatCount((data.pendingReview?.requirements || []).length)}</dd>
      </dl>
    `;
  }
}

function renderProjects(items) {
  if (!savedListEl) return;
  savedListEl.classList.remove("empty");
  savedListEl.innerHTML = items.length
    ? items.map((item) => `
        <div class="list-item">
          <div>
            <span class="badge">#${item.id}</span>
            <span class="badge">${item.status}</span>
            <span class="badge">${item.workflow_status || "n/a"}</span>
          </div>
          <div><strong>${item.name}</strong></div>
          <div>${item.source_type || "n/a"} | ${item.llm_provider || "openai"}</div>
          <div class="actions">
            <button data-project-id="${item.id}" class="button load-project">Load</button>
            <a class="button-link" href="/api/projects/${item.id}/estimate.xlsx">XLSX</a>
            <a class="button-link" href="/estimation?projectId=${item.id}">Estimation</a>
          </div>
        </div>
      `).join("")
    : "No saved analyses yet.";

  document.querySelectorAll(".load-project").forEach((button) => {
    button.addEventListener("click", () => run(() => loadProjectResult(button.dataset.projectId)));
  });
  
  // Update count badge
  const countBadge = document.getElementById('projects-count');
  if (countBadge) {
    countBadge.textContent = items.length;
    countBadge.classList.toggle('hidden', items.length === 0);
  }
}

async function apiJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    throw new Error(await response.text());
  }
  return response.json();
}

async function createProject(name, config) {
  return apiJson("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      llm_provider: config.llm_provider,
      llm_model: config.llm_model
    })
  });
}

async function uploadProjectFiles(projectId, files) {
  const form = new FormData();
  Array.from(files || []).forEach((file) => {
    form.append("files", file);
  });
  return apiJson(`/api/projects/${projectId}/files`, {
    method: "POST",
    body: form
  });
}

async function startProjectProcessing(projectId, config) {
  return apiJson(`/api/projects/${projectId}/process`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      llm_provider: config.llm_provider,
      llm_model: config.llm_model,
      project_type: config.project_type,
      project_current_status: config.project_current_status,
      debug_trace: config.debug_trace
    })
  });
}

async function pollJob(jobId) {
  while (true) {
    const job = await apiJson(`/api/jobs/${jobId}`);
    const progress = job.progress_percent ?? 0;
    setStatus("loading", `${job.status} ${progress}%`);
    const normalizedStage = normalizeWorkflowStatus(job.workflow_stage || job.status, job.message || "");
    if (stepperEl) {
      renderUnifiedStepper(normalizedStage, job.message || "", progress);
    } else {
      renderStageSummary(normalizedStage, job.message || "");
    }

    if (job.status === "completed") {
      return job;
    }
    if (job.status === "awaiting_review") {
      return job;
    }
    if (job.status === "failed") {
      throw new Error(job.message || "The background job failed.");
    }

    await new Promise((resolve) => setTimeout(resolve, 1200));
  }
}

async function loadProjectResult(projectId) {
  const data = await apiJson(`/api/projects/${projectId}/results`);
  if (data.pendingReviewType) {
    renderPendingReview(data, Number(projectId));
    setStatus("loading", `Awaiting ${data.pendingReviewType} review`);
    return;
  }
  renderAnalysis(data, Number(projectId));
  setStatus("done", `Loaded project #${projectId}`);
}

async function refreshProjects() {
  renderProjects(await apiJson("/api/projects"));
}

async function runProjectFlow(files, explicitTitle = null) {
  const fileList = Array.from(files || []);
  if (!fileList.length) {
    throw new Error("Choose at least one file before analyzing.");
  }
  const config = requestConfig();
  const title = explicitTitle || (fileList.length === 1 ? fileList[0].name : `${fileList[0].name} + ${fileList.length - 1} more`) || config.title;
  const project = await createProject(title, config);
  currentProjectId = project.id;
  setStatus("loading", `Uploading ${fileList.length} file${fileList.length === 1 ? "" : "s"}`);
  await uploadProjectFiles(project.id, fileList);
  setStatus("loading", "Queueing job");
  const job = await startProjectProcessing(project.id, config);
  await pollJob(job.job_id);
  await loadProjectResult(project.id);
  await refreshProjects();
}

async function analyzeText() {
  const content = textInput.value.trim();
  if (!content) {
    throw new Error("Enter text before starting analysis.");
  }

  const config = requestConfig();
  const file = new File([content], config.title || "inline-input.txt", { type: "text/plain" });
  await runProjectFlow([file], config.title || "inline-input.txt");
}

async function analyzeFile() {
  const files = Array.from(fileInput.files || []);
  if (!files.length) {
    throw new Error("Choose at least one file before analyzing.");
  }
  const title = files.length === 1 ? files[0].name : `${files[0].name} + ${files.length - 1} more`;
  await runProjectFlow(files, title);
}

async function loadSample() {
  const config = requestConfig();
  const response = await apiJson("/api/projects/sample", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      llm_provider: config.llm_provider,
      llm_model: config.llm_model,
      project_type: config.project_type,
      project_current_status: config.project_current_status,
      debug_trace: config.debug_trace
    })
  });
  currentProjectId = response.project_id;
  await pollJob(response.job_id);
  await loadProjectResult(response.project_id);
  await refreshProjects();
}

async function submitReview() {
  if (isSubmittingReview) return;
  isSubmittingReview = true;
  if (submitReviewEl) submitReviewEl.disabled = true;
  try {
    if (!currentProjectId || !currentPendingReview) {
      throw new Error("No pending review is loaded.");
    }

    if (currentPendingReview === "discovery") {
      const answers = Array.from(reviewBodyEl.querySelectorAll("input[data-question-id]")).map((input) => ({
        id: input.dataset.questionId,
        question: input.dataset.questionText,
        answer: input.value.trim() || input.dataset.recommendedAnswer || "",
        assumed: !input.value.trim() && Boolean(input.dataset.recommendedAnswer)
      })).filter((item) => item.answer);

      clearPendingReviewUi("Discovery submitted. Continuing extraction...");
      const response = await apiJson(`/api/projects/${currentProjectId}/review/discovery`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ answers })
      });
      await pollJob(response.job_id);
      await loadProjectResult(currentProjectId);
      await refreshProjects();
      return;
    }

    if (currentPendingReview === "tech_stack") {
      const selections = {};
      const checked = Array.from(reviewBodyEl.querySelectorAll("input[data-tech-choice]:checked"));
      checked.forEach((checkbox) => {
        const category = checkbox.dataset.techCategory;
        const name = checkbox.dataset.techName;
        if (!category || !name) return;
        const prof = reviewBodyEl.querySelector(`select[data-tech-proficiency][data-tech-category="${category}"][data-tech-name="${name}"]`);
        const ver = reviewBodyEl.querySelector(`input[data-tech-version][data-tech-category="${category}"][data-tech-name="${name}"]`);
        const proficiency = prof ? prof.value : "Familiar";
        const version = ver ? ver.value.trim() : "";
        selections[category] = selections[category] || [];
        selections[category].push({ name, proficiency, version });
      });

      if (!Object.keys(selections).length) {
        throw new Error("Select at least one technology before submitting.");
      }

      const notes = (document.getElementById("tech-stack-notes")?.value || "").trim();
      clearPendingReviewUi("Tech stack submitted. Building the final estimate...");
      const response = await apiJson(`/api/projects/${currentProjectId}/review/tech-stack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selections, notes })
      });
      await pollJob(response.job_id);
      await loadProjectResult(currentProjectId);
      await refreshProjects();
      return;
    }

    const requirementEditors = Array.from(reviewBodyEl.querySelectorAll("[data-requirement-editor]"));
    const baseRequirements = currentAnalysis?.pendingReview?.requirements || [];
    const baseUserStories = currentAnalysis?.pendingReview?.userStories || [];
    const requirements = baseRequirements.map((item, index) => ({
      ...item,
      statement: requirementEditors[index]?.value?.trim() || item.statement
    }));
    const user_stories = baseUserStories.map((story, index) => ({
      ...story,
      title: requirements[index]?.statement || story.title
    }));

    clearPendingReviewUi("Requirements submitted. Preparing architecture review...");
    const response = await apiJson(`/api/projects/${currentProjectId}/review/requirements`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requirements, user_stories })
    });
    await pollJob(response.job_id);
    await loadProjectResult(currentProjectId);
    await refreshProjects();
  } finally {
    isSubmittingReview = false;
    if (submitReviewEl) submitReviewEl.disabled = false;
  }
}

async function run(action) {
  try {
    setStatus("loading", "Processing");
    await action();
  } catch (error) {
    if (summaryEl) {
      summaryEl.classList.remove("empty");
      summaryEl.innerHTML = `<strong>Analysis failed.</strong><br>${escapeHtml(error.message || String(error))}`;
    } else if (requirementsEl) {
      requirementsEl.classList.remove("empty");
      requirementsEl.classList.add("muted");
      requirementsEl.textContent = `Analysis failed: ${error.message || String(error)}`;
    }
    setStatus("error", "Needs attention");
  }
}

if (fileInput) {
  fileInput.addEventListener("change", updateSelectedFile);
}
if (document.getElementById("upload-zone") && fileInput) {
  const zone = document.getElementById("upload-zone");
  zone.addEventListener("click", () => fileInput.click());
  zone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") fileInput.click();
  });
}
const analyzeTextBtn = document.getElementById("analyze-text");
if (analyzeTextBtn) analyzeTextBtn.addEventListener("click", () => run(analyzeText));
const analyzeFileBtn = document.getElementById("analyze-file");
if (analyzeFileBtn) analyzeFileBtn.addEventListener("click", () => run(analyzeFile));
const loadSampleBtn = document.getElementById("load-sample");
if (loadSampleBtn) loadSampleBtn.addEventListener("click", () => run(loadSample));
if (submitReviewEl) {
  submitReviewEl.addEventListener("click", () => run(submitReview));
}
if (exportQuestionnaireEl) {
  exportQuestionnaireEl.addEventListener("click", exportDiscoveryQuestionnaire);
}
setDownloadLinks(null);
updateSelectedFile();
run(refreshProjects);

if (reviewHeaderEl && reviewContentEl && reviewToggleEl) {
  reviewHeaderEl.addEventListener("click", () => {
    reviewContentEl.classList.toggle("open");
    reviewToggleEl.textContent = reviewContentEl.classList.contains("open") ? "▼" : "▶";
  });
}

// Toggle card collapse/expand
function toggleCard(cardId) {
  const card = document.getElementById(cardId);
  if (card) {
    card.classList.toggle('collapsed');
  }
}


// Tech Stack Modal
function openTechModal() {
  document.getElementById('tech-modal').classList.add('active');
}

function closeTechModal() {
  document.getElementById('tech-modal').classList.remove('active');
}

function saveTechStack() {
  const frontend = document.getElementById('frontend-select').value;
  const backend = document.getElementById('backend-select').value;
  const database = document.getElementById('database-select').value;
  const cloud = document.getElementById('cloud-select')?.value || "";
  const mobile = document.getElementById('mobile-select')?.value || "";
  const devops = document.getElementById('devops-select')?.value || "";
  
  console.log('Tech Stack:', { frontend, backend, database, cloud, mobile, devops });
  alert('Tech stack configuration saved!');
  closeTechModal();
}


// Section toggle
function toggleSection(sectionId) {
  const content = document.getElementById(sectionId + '-content');
  if (!content) return;
  content.classList.toggle('open');
}

// Tab switching
function switchTab(tab) {
  const isAnalyses = tab === "analyses";
  if (tabRequirementsEl) {
    tabRequirementsEl.classList.toggle("active", !isAnalyses);
    tabRequirementsEl.setAttribute("aria-selected", String(!isAnalyses));
  }
  if (tabAnalysesEl) {
    tabAnalysesEl.classList.toggle("active", isAnalyses);
    tabAnalysesEl.setAttribute("aria-selected", String(isAnalyses));
  }
  if (bottomRequirementsPanelEl) bottomRequirementsPanelEl.classList.toggle("hidden", isAnalyses);
  if (bottomAnalysesPanelEl) bottomAnalysesPanelEl.classList.toggle("hidden", !isAnalyses);
}
