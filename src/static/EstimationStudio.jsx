const { useEffect, useMemo, useState } = React;

function getProjectId() {
  const params = new URLSearchParams(window.location.search);
  return params.get("projectId") || localStorage.getItem("currentProjectId") || "";
}

function shouldOpenTechStackOnLoad() {
  const params = new URLSearchParams(window.location.search);
  return params.get("tech") === "1" || params.get("configureTech") === "1";
}

function normalizeComplexity(value) {
  const text = String(value || "Medium").trim().toLowerCase();
  if (text === "l" || text === "low") return "Low";
  if (text === "h" || text === "hard" || text === "high") return "Hard";
  return "Medium";
}

function complexityClass(value) {
  const normalized = normalizeComplexity(value);
  if (normalized === "Hard") return "tag tag-high";
  if (normalized === "Low") return "tag tag-low";
  return "tag tag-medium";
}

function EstimationStudio() {
  const [projectId] = useState(getProjectId());
  const [data, setData] = useState(null);
  const [expanded, setExpanded] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [techOpen, setTechOpen] = useState(false);
  const [techSelection, setTechSelection] = useState({});
  const [techSearch, setTechSearch] = useState("");
  const [activeTechCategory, setActiveTechCategory] = useState("frontend");
  const [techSaving, setTechSaving] = useState(false);
  const [techImpactPreview, setTechImpactPreview] = useState(null);
  const [proposalOpen, setProposalOpen] = useState(false);
  const [proposalSource, setProposalSource] = useState("current");
  const [proposalFile, setProposalFile] = useState(null);
  const [proposalIndustry, setProposalIndustry] = useState("Information Technology");
  const [proposalType, setProposalType] = useState("project_based");
  const [proposalProjectType, setProposalProjectType] = useState("mvp");
  const [proposalProjectStatus, setProposalProjectStatus] = useState("not_developed");
  const [proposalFormat, setProposalFormat] = useState("both");
  const [proposalGenerating, setProposalGenerating] = useState(false);

  useEffect(() => {
    if (!projectId) {
      setError("No project selected. Open this screen from a project run first.");
      setLoading(false);
      return;
    }

    async function loadEstimation() {
      try {
        setLoading(true);
        const response = await fetch(`/api/projects/${projectId}/estimation`);
        if (!response.ok) {
          throw new Error(await response.text());
        }
        const payload = await response.json();
        setData(payload);
        setTechSelection(payload.techStackSelection || {});
        const nextExpanded = {};
        (payload.modules || []).forEach((module, index) => {
          nextExpanded[module.id] = index === 0;
        });
        setExpanded(nextExpanded);
        if (shouldOpenTechStackOnLoad()) {
          setTechOpen(true);
        }
      } catch (err) {
        setError(err.message || "Failed to load estimation.");
      } finally {
        setLoading(false);
      }
    }

    loadEstimation();
  }, [projectId]);

  const totals = useMemo(() => data?.totals || { modules: 0, features: 0, storyPoints: 0, hours: 0, estimatedWeeks: 0 }, [data]);
  const currentTechImpact = useMemo(() => data?.techStackImpact || null, [data]);

  const TECH_CATALOG = useMemo(() => ({
    frontend: [
      { name: "React", popularity: "High", curve: "Low" },
      { name: "Next.js", popularity: "High", curve: "Medium" },
      { name: "Angular", popularity: "Medium", curve: "High" },
      { name: "Vue", popularity: "High", curve: "Low" },
      { name: "Svelte", popularity: "Medium", curve: "Medium" },
    ],
    backend: [
      { name: "Node.js", popularity: "High", curve: "Low" },
      { name: "Python/FastAPI", popularity: "High", curve: "Low" },
      { name: "Python/Django", popularity: "High", curve: "Medium" },
      { name: "Java/Spring", popularity: "High", curve: "High" },
      { name: ".NET", popularity: "High", curve: "Medium" },
      { name: "Ruby on Rails", popularity: "Medium", curve: "Medium" },
    ],
    database: [
      { name: "PostgreSQL", popularity: "High", curve: "Low" },
      { name: "MySQL", popularity: "High", curve: "Low" },
      { name: "MongoDB", popularity: "High", curve: "Medium" },
      { name: "Redis", popularity: "High", curve: "Low" },
      { name: "Elasticsearch", popularity: "Medium", curve: "High" },
    ],
    infrastructure: [
      { name: "AWS", popularity: "High", curve: "Medium" },
      { name: "Azure", popularity: "High", curve: "Medium" },
      { name: "GCP", popularity: "Medium", curve: "Medium" },
      { name: "Docker", popularity: "High", curve: "Low" },
      { name: "Kubernetes", popularity: "High", curve: "High" },
    ],
    mobile: [
      { name: "React Native", popularity: "High", curve: "Medium" },
      { name: "Flutter", popularity: "High", curve: "Medium" },
      { name: "Native iOS", popularity: "Medium", curve: "High" },
      { name: "Native Android", popularity: "Medium", curve: "High" },
    ],
    testing: [
      { name: "Jest", popularity: "High", curve: "Low" },
      { name: "Cypress", popularity: "High", curve: "Medium" },
      { name: "Playwright", popularity: "High", curve: "Medium" },
      { name: "Selenium", popularity: "Medium", curve: "High" },
    ],
    devops: [
      { name: "GitHub Actions", popularity: "High", curve: "Low" },
      { name: "Jenkins", popularity: "Medium", curve: "High" },
      { name: "GitLab CI", popularity: "High", curve: "Medium" },
      { name: "CircleCI", popularity: "Medium", curve: "Medium" },
    ],
  }), []);

  const TECH_TABS = useMemo(() => ([
    { key: "frontend", label: "Frontend" },
    { key: "backend", label: "Backend" },
    { key: "database", label: "Database" },
    { key: "infrastructure", label: "Infrastructure" },
    { key: "mobile", label: "Mobile" },
    { key: "testing", label: "Testing" },
    { key: "devops", label: "DevOps/CI/CD" },
  ]), []);

  function isTechSelected(category, techName) {
    return (techSelection?.[category] || []).some((item) => item.name === techName);
  }

  function toggleTech(category, tech) {
    setTechSelection((prev) => {
      const current = prev?.[category] || [];
      const exists = current.find((item) => item.name === tech.name);
      const next = exists
        ? current.filter((item) => item.name !== tech.name)
        : [...current, { name: tech.name, version: "", proficiency: "Familiar" }];
      return { ...(prev || {}), [category]: next };
    });
  }

  function updateTechField(category, techName, field, value) {
    setTechSelection((prev) => {
      const current = prev?.[category] || [];
      const next = current.map((item) => item.name === techName ? { ...item, [field]: value } : item);
      return { ...(prev || {}), [category]: next };
    });
  }

  function computeRoleMultipliers(selection) {
    const prof = (value) => {
      const t = String(value || "").toLowerCase();
      if (t === "expert") return 1.0;
      if (t === "proficient") return 1.05;
      if (t === "new") return 1.3;
      return 1.15;
    };
    const weights = (category) => {
      if (category === "frontend") return { FE: 0.8, BE: 0.1, QA: 0.1 };
      if (category === "backend") return { BE: 0.8, FE: 0.05, QA: 0.15 };
      if (category === "database") return { BE: 0.75, QA: 0.25 };
      if (category === "infrastructure") return { BE: 0.45, QA: 0.35, PM: 0.2 };
      if (category === "mobile") return { FE: 0.85, BE: 0.1, QA: 0.05 };
      if (category === "testing") return { QA: 0.85, FE: 0.05, BE: 0.1 };
      if (category === "devops") return { BE: 0.4, QA: 0.4, PM: 0.2 };
      return { BE: 0.5, FE: 0.2, QA: 0.2, PM: 0.1 };
    };
    const multipliers = { FE: 1.0, BE: 1.0, AI: 1.0, QA: 1.0, PM: 1.0 };
    Object.entries(selection || {}).forEach(([category, items]) => {
      if (!Array.isArray(items) || items.length === 0) return;
      const m = items.map((item) => prof(item.proficiency));
      const avg = m.reduce((a, b) => a + b, 0) / m.length;
      const w = weights(category);
      Object.keys(w).forEach((role) => {
        multipliers[role] = (multipliers[role] * (1 - w[role])) + (multipliers[role] * avg * w[role]);
      });
    });
    Object.keys(multipliers).forEach((k) => {
      multipliers[k] = Math.max(0.85, Math.min(1.6, multipliers[k]));
    });
    return multipliers;
  }

  useEffect(() => {
    if (!techOpen) return;
    const multipliers = computeRoleMultipliers(techSelection || {});
    const before = Number(totals.hours || 0);
    const blended = (0.3 * multipliers.FE) + (0.6 * multipliers.BE) + (0.1 * multipliers.QA);
    const after = before ? Math.round(before * blended) : 0;
    const delta = after - before;
    const pct = before ? ((delta / before) * 100) : 0;
    setTechImpactPreview({
      roleMultipliers: multipliers,
      beforeHours: before,
      afterHours: after,
      deltaHours: delta,
      deltaPercent: Number(pct.toFixed(1)),
    });
  }, [techOpen, techSelection, totals.hours]);

  function toggleModule(moduleId) {
    setExpanded((prev) => ({ ...prev, [moduleId]: !prev[moduleId] }));
  }

  function updateProjectName(value) {
    setData((prev) => ({ ...prev, projectName: value }));
  }

  function updateModule(moduleId, updater) {
    setData((prev) => ({
      ...prev,
      modules: (prev.modules || []).map((module) =>
        module.id === moduleId ? updater(module) : module
      ),
    }));
  }

  function updateFeature(moduleId, featureId, field, value) {
    updateModule(moduleId, (module) => ({
      ...module,
      features: (module.features || []).map((feature) =>
        feature.id === featureId ? { ...feature, [field]: value } : feature
      ),
    }));
  }

  function updateSubtask(moduleId, featureId, subtaskIndex, field, value) {
    updateModule(moduleId, (module) => ({
      ...module,
      features: (module.features || []).map((feature) => {
        if (feature.id !== featureId) return feature;
        const nextSubtasks = [...(feature.subtasks || [])];
        nextSubtasks[subtaskIndex] = { ...nextSubtasks[subtaskIndex], [field]: value };
        const nextHours = nextSubtasks.reduce(
          (sum, item) =>
            sum +
            Number(item.fe || 0) +
            Number(item.be || 0) +
            Number(item.ai || 0) +
            Number(item.qa || 0) +
            Number(item.pm || 0),
          0
        );
        return {
          ...feature,
          subtasks: nextSubtasks,
          hours: nextHours,
          storyPoints: nextHours ? Math.max(1, Math.round(nextHours / 6)) : 0,
        };
      }),
    }));
  }

  async function saveEstimation() {
    if (!projectId || !data) return;
    try {
      setSaving(true);
      setNotice("");
      const response = await fetch(`/api/projects/${projectId}/estimation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectName: data.projectName,
          phases: data.phases || [],
          modules: data.modules || [],
        }),
      });
      if (!response.ok) {
        throw new Error(await response.text());
      }
      const payload = await response.json();
      setData(payload.estimation);
      setNotice("Saved to backend.");
    } catch (err) {
      setNotice(err.message || "Save failed.");
    } finally {
      setSaving(false);
    }
  }

  async function saveTechStack() {
    if (!projectId) return;
    try {
      setTechSaving(true);
      setNotice("");
      const response = await fetch(`/api/projects/${projectId}/tech-stack`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ selections: techSelection || {} }),
      });
      if (!response.ok) {
        throw new Error(await response.text());
      }
      const payload = await response.json();
      setData(payload.estimation);
      setTechOpen(false);
      setNotice("Tech stack saved and estimate recalculated.");
    } catch (err) {
      setNotice(err.message || "Failed to save tech stack.");
    } finally {
      setTechSaving(false);
    }
  }

  function openWorkbook() {
    if (!projectId) return;
    window.location.href = `/api/projects/${projectId}/estimate.xlsx`;
  }

  function openFeatureListingWorkbook() {
    if (!projectId) return;
    window.location.href = `/api/projects/${projectId}/estimate.feature-listing.xlsx`;
  }

  function backToStudio() {
    window.location.href = "/";
  }

  async function createProposal() {
    if (!projectId) return;
    if (proposalSource === "upload" && !proposalFile) {
      setNotice("Select an XLSX file for upload source.");
      return;
    }
    try {
      setProposalGenerating(true);
      setNotice("");
      const form = new FormData();
      form.append("source", proposalSource);
      form.append("industry", proposalIndustry);
      form.append("proposal_type", proposalType);
      form.append("project_type", proposalProjectType);
      form.append("project_status", proposalProjectStatus);
      if (proposalSource === "upload" && proposalFile) {
        form.append("file", proposalFile);
      }

      const baseName = `${(data?.projectName || "project").replace(/[^a-z0-9-_]+/gi, "_")}.proposal`;
      const targets = proposalFormat === "both"
        ? [
            { ext: "docx", mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" },
            { ext: "pdf", mime: "application/pdf" },
          ]
        : [{ ext: proposalFormat, mime: "application/octet-stream" }];

      for (const target of targets) {
        const response = await fetch(`/api/projects/${projectId}/proposal.${target.ext}`, {
          method: "POST",
          body: form,
        });
        if (!response.ok) {
          throw new Error(await response.text());
        }
        const blob = await response.blob();
        const link = document.createElement("a");
        const url = URL.createObjectURL(blob);
        link.href = url;
        link.download = `${baseName}.${target.ext}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
      }

      setProposalOpen(false);
      setNotice(`Proposal generated (${proposalFormat === "both" ? "DOCX + PDF" : proposalFormat.toUpperCase()}).`);
    } catch (err) {
      setNotice(err.message || "Failed to generate proposal.");
    } finally {
      setProposalGenerating(false);
    }
  }

  if (loading) {
    return (
      <div className="loading-wrap">
        <div>
          <div className="spinner" />
          <div>Loading estimation studio...</div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="estimation-page">
        <div className="state-card">
          <h2>Estimation Studio</h2>
          <p>{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="estimation-page">
      <section className="hero">
        <div className="hero-top">
          <div>
            <div className="eyebrow">React Estimation Studio</div>
            <h1>{data.projectName}</h1>
            <div style={{ marginTop: "14px" }}>
              <input
                value={data.projectName || ""}
                onChange={(event) => updateProjectName(event.target.value)}
                style={{
                  width: "100%",
                  maxWidth: "540px",
                  background: "rgba(255,255,255,0.12)",
                  color: "#fff",
                  border: "1px solid rgba(255,255,255,0.24)",
                  borderRadius: "12px",
                  padding: "12px 14px",
                  font: "inherit",
                }}
              />
            </div>
            <p>
              This screen turns the estimate into a planning-friendly view: phases first, simple feature names,
              short sub-tasks, and clean FE / BE / AI / QA / PM effort splits.
            </p>
          </div>
          <div className="hero-actions">
            <button className="btn btn-primary" onClick={openWorkbook}>Download XLSX</button>
            <button className="btn btn-secondary" onClick={openFeatureListingWorkbook}>Feature Listing XLSX</button>
            <button className="btn btn-secondary" onClick={() => setProposalOpen(true)}>Create Proposal</button>
            <button className="btn btn-secondary" onClick={() => setTechOpen(true)}>Configure Tech Stack</button>
            <button className="btn btn-secondary" onClick={saveEstimation}>{saving ? "Saving..." : "Save changes"}</button>
            <button className="btn btn-secondary" onClick={backToStudio}>Back to Studio</button>
          </div>
        </div>
        {notice ? <p style={{ marginTop: "14px", color: "rgba(255,255,255,0.92)" }}>{notice}</p> : null}
        {currentTechImpact ? (
          <p style={{ marginTop: "10px", color: "rgba(255,255,255,0.84)" }}>
            Tech stack impact: {currentTechImpact.deltaHours > 0 ? "+" : ""}{currentTechImpact.deltaHours || 0}h ({currentTechImpact.deltaPercent || 0}%)
          </p>
        ) : null}

        <div className="summary-grid">
          <div className="summary-card">
            <span>Total Modules</span>
            <strong>{totals.modules}</strong>
          </div>
          <div className="summary-card">
            <span>Total Features</span>
            <strong>{totals.features}</strong>
          </div>
          <div className="summary-card">
            <span>Story Points</span>
            <strong>{totals.storyPoints}</strong>
          </div>
          <div className="summary-card">
            <span>Total Hours</span>
            <strong>{totals.hours}</strong>
          </div>
        </div>
      </section>

      <div className="workspace">
        <section className="toolbar">
          <div>
            <h2>Planning view</h2>
            <p>Each module is separated, each feature is short, and the sub-tasks are explained individually.</p>
          </div>
          <div className="hero-actions">
            <button className="btn btn-ghost" onClick={() => window.location.reload()}>Refresh</button>
            <button className="btn btn-ghost" onClick={openWorkbook}>Export workbook</button>
          </div>
        </section>

        <section className="phase-strip">
          <h3>Delivery phases</h3>
          <div className="phase-list">
            {(data.phases || []).map((phase) => (
              <div className="phase-pill" key={phase.name}>
                <strong>{phase.name}</strong>
                <span>{(phase.modules || []).join(", ") || "Planned feature delivery"}</span>
              </div>
            ))}
          </div>
        </section>

        {(data.modules || []).map((module) => (
          <section className="module-card" key={module.id}>
            <div className="module-header">
              <div className="module-title">
                <button className="module-toggle" onClick={() => toggleModule(module.id)}>
                  {expanded[module.id] ? "−" : "+"}
                </button>
                <div>
                  <input
                    value={module.name}
                    onChange={(event) => updateModule(module.id, (current) => ({ ...current, name: event.target.value }))}
                    style={{
                      font: "inherit",
                      fontSize: "20px",
                      fontWeight: 800,
                      color: "#fff",
                      background: "transparent",
                      border: "0",
                      borderBottom: "1px solid rgba(255,255,255,0.18)",
                      padding: "0 0 4px",
                      width: "100%",
                    }}
                  />
                  <div className="module-meta">
                    {module.phase || "PHASE 1 - MVP"} | {(module.features || []).length} features
                  </div>
                </div>
              </div>
              <div className="effort-grid">
                <div className="effort-chip">
                  {module.features?.reduce((sum, feature) => sum + (feature.hours || 0), 0) || 0}h
                </div>
                <div className="effort-chip">
                  {module.features?.reduce((sum, feature) => sum + (feature.storyPoints || 0), 0) || 0} SP
                </div>
              </div>
            </div>

            {expanded[module.id] && (
              <div className="module-body">
                <table className="module-table">
                  <thead>
                    <tr>
                      <th>Feature</th>
                      <th>Sub-tasks</th>
                      <th>Complexity</th>
                      <th>Effort Split</th>
                      <th>Dependencies</th>
                      <th>Risk</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(module.features || []).map((feature) => (
                      <tr key={feature.id}>
                        <td>
                          <input
                            className="editor-input"
                            value={feature.feature}
                            onChange={(event) => updateFeature(module.id, feature.id, "feature", event.target.value)}
                          />
                          <div style={{ color: "var(--muted)", fontSize: "13px", marginTop: "6px" }}>
                            {feature.hours}h | {feature.storyPoints} SP
                          </div>
                        </td>
                        <td>
                          <ul className="subtask-list">
                            {(feature.subtasks || []).map((subtask, index) => (
                              <li key={`${feature.id}-${index}`}>
                                <input
                                  className="editor-input"
                                  value={subtask.description}
                                  onChange={(event) => updateSubtask(module.id, feature.id, index, "description", event.target.value)}
                                />
                              </li>
                            ))}
                          </ul>
                        </td>
                        <td>
                          <select
                            value={normalizeComplexity(feature.complexity)}
                            onChange={(event) => updateFeature(module.id, feature.id, "complexity", normalizeComplexity(event.target.value))}
                            className={complexityClass(feature.complexity)}
                            style={{ border: "0", font: "inherit" }}
                          >
                            <option value="Low">Low</option>
                            <option value="Medium">Medium</option>
                            <option value="Hard">Hard</option>
                          </select>
                        </td>
                        <td>
                          <div className="effort-grid">
                            <span className="effort-chip">FE {feature.subtasks?.reduce((sum, item) => sum + (item.fe || 0), 0) || 0}</span>
                            <span className="effort-chip">BE {feature.subtasks?.reduce((sum, item) => sum + (item.be || 0), 0) || 0}</span>
                            <span className="effort-chip">AI {feature.subtasks?.reduce((sum, item) => sum + (item.ai || 0), 0) || 0}</span>
                            <span className="effort-chip">QA {feature.subtasks?.reduce((sum, item) => sum + (item.qa || 0), 0) || 0}</span>
                            <span className="effort-chip">PM {feature.subtasks?.reduce((sum, item) => sum + (item.pm || 0), 0) || 0}</span>
                            <div style={{ width: "100%", display: "grid", gap: "6px", marginTop: "8px" }}>
                              {(feature.subtasks || []).map((subtask, index) => (
                                <div key={`${feature.id}-effort-${index}`} style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                                  <input
                                    className="editor-number"
                                    type="number"
                                    value={subtask.fe || 0}
                                    onChange={(event) => updateSubtask(module.id, feature.id, index, "fe", Number(event.target.value) || 0)}
                                  />
                                  <input
                                    className="editor-number"
                                    type="number"
                                    value={subtask.be || 0}
                                    onChange={(event) => updateSubtask(module.id, feature.id, index, "be", Number(event.target.value) || 0)}
                                  />
                                  <input
                                    className="editor-number"
                                    type="number"
                                    value={subtask.ai || 0}
                                    onChange={(event) => updateSubtask(module.id, feature.id, index, "ai", Number(event.target.value) || 0)}
                                  />
                                  <input
                                    className="editor-number"
                                    type="number"
                                    value={subtask.qa || 0}
                                    onChange={(event) => updateSubtask(module.id, feature.id, index, "qa", Number(event.target.value) || 0)}
                                  />
                                  <input
                                    className="editor-number"
                                    type="number"
                                    value={subtask.pm || 0}
                                    onChange={(event) => updateSubtask(module.id, feature.id, index, "pm", Number(event.target.value) || 0)}
                                  />
                                </div>
                              ))}
                            </div>
                          </div>
                        </td>
                        <td>
                          <input
                            className="editor-input"
                            value={feature.dependencies || ""}
                            placeholder="None"
                            onChange={(event) => updateFeature(module.id, feature.id, "dependencies", event.target.value)}
                          />
                        </td>
                        <td>
                          <input
                            className="editor-input"
                            value={feature.risk || "Low"}
                            onChange={(event) => updateFeature(module.id, feature.id, "risk", event.target.value)}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ))}
      </div>

      {techOpen ? (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal">
            <div className="modal-head">
              <div>
                <div className="modal-kicker">Tech Stack</div>
                <h2>Configure tech stack and proficiency</h2>
                <p>Pick technologies by category. We use your proficiency to adjust the estimate and explain why it changed.</p>
              </div>
              <button className="modal-close" onClick={() => setTechOpen(false)} aria-label="Close">×</button>
            </div>

            <div className="modal-toolbar">
              <input
                className="modal-search"
                placeholder="Search technologies..."
                value={techSearch}
                onChange={(e) => setTechSearch(e.target.value)}
              />
              <div className="tabs">
                {TECH_TABS.map((tab) => (
                  <button
                    key={tab.key}
                    className={`tab ${activeTechCategory === tab.key ? "active" : ""}`}
                    onClick={() => setActiveTechCategory(tab.key)}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="tech-grid">
              {(TECH_CATALOG[activeTechCategory] || [])
                .filter((t) => !techSearch || t.name.toLowerCase().includes(techSearch.toLowerCase()))
                .map((tech) => {
                  const selected = isTechSelected(activeTechCategory, tech.name);
                  const chosen = (techSelection?.[activeTechCategory] || []).find((i) => i.name === tech.name) || {};
                  return (
                    <div key={tech.name} className={`tech-card ${selected ? "selected" : ""}`} onClick={() => toggleTech(activeTechCategory, tech)}>
                      <div className="tech-card-top">
                        <div className="tech-icon">{tech.name.slice(0, 2).toUpperCase()}</div>
                        <div className="tech-meta">
                          <strong>{tech.name}</strong>
                          <div className="tech-tags">
                            <span className={`tag tag-${tech.popularity.toLowerCase()}`}>Popularity: {tech.popularity}</span>
                            <span className={`tag tag-${tech.curve.toLowerCase()}`}>Learning: {tech.curve}</span>
                          </div>
                        </div>
                        {selected ? <div className="check">✓</div> : null}
                      </div>

                      {selected ? (
                        <div className="tech-controls" onClick={(e) => e.stopPropagation()}>
                          <label>
                            <span>Version</span>
                            <input
                              value={chosen.version || ""}
                              placeholder="Optional"
                              onChange={(e) => updateTechField(activeTechCategory, tech.name, "version", e.target.value)}
                            />
                          </label>
                          <label>
                            <span>Proficiency</span>
                            <select
                              value={chosen.proficiency || "Familiar"}
                              onChange={(e) => updateTechField(activeTechCategory, tech.name, "proficiency", e.target.value)}
                            >
                              <option>Expert</option>
                              <option>Proficient</option>
                              <option>Familiar</option>
                              <option>New</option>
                            </select>
                          </label>
                        </div>
                      ) : null}
                    </div>
                  );
                })}
            </div>

            <div className="modal-foot">
              <div className="impact">
                <strong>Impact summary</strong>
                {techImpactPreview ? (
                  <div className="impact-grid">
                    <div><span>Before</span><strong>{techImpactPreview.beforeHours}h</strong></div>
                    <div><span>After</span><strong>{techImpactPreview.afterHours}h</strong></div>
                    <div><span>Delta</span><strong>{techImpactPreview.deltaHours > 0 ? "+" : ""}{techImpactPreview.deltaHours}h</strong></div>
                    <div><span>Percent</span><strong>{techImpactPreview.deltaPercent}%</strong></div>
                  </div>
                ) : <div className="impact-muted">Select technologies to see estimate impact.</div>}
              </div>
              <div className="modal-actions">
                <button className="btn btn-ghost" onClick={() => setTechOpen(false)}>Cancel</button>
                <button className="btn btn-primary" onClick={saveTechStack} disabled={techSaving}>
                  {techSaving ? "Saving..." : "Confirm & Recalculate"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {proposalOpen ? (
        <div className="modal-backdrop" role="dialog" aria-modal="true">
          <div className="modal">
            <div className="modal-head">
              <div>
                <div className="modal-kicker">Proposal Builder</div>
                <h2>Create proposal document</h2>
                <p>Use your current estimate workbook or upload another XLSX, then generate a proposal draft.</p>
              </div>
              <button className="modal-close" onClick={() => setProposalOpen(false)} aria-label="Close">X</button>
            </div>

            <div className="modal-body" style={{ display: "grid", gap: "14px" }}>
              <div style={{ display: "grid", gap: "8px" }}>
                <label style={{ fontWeight: 700, fontSize: "13px" }}>Workbook source</label>
                <div style={{ display: "flex", gap: "12px", flexWrap: "wrap" }}>
                  <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                    <input
                      type="radio"
                      name="proposal-source"
                      checked={proposalSource === "current"}
                      onChange={() => setProposalSource("current")}
                    />
                    Use current project XLSX
                  </label>
                  <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                    <input
                      type="radio"
                      name="proposal-source"
                      checked={proposalSource === "upload"}
                      onChange={() => setProposalSource("upload")}
                    />
                    Upload XLSX
                  </label>
                </div>
              </div>

              {proposalSource === "upload" ? (
                <div style={{ display: "grid", gap: "8px" }}>
                  <label style={{ fontWeight: 700, fontSize: "13px" }}>Upload workbook (.xlsx)</label>
                  <input type="file" accept=".xlsx" onChange={(e) => setProposalFile(e.target.files?.[0] || null)} />
                </div>
              ) : null}

              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "12px" }}>
                <label style={{ display: "grid", gap: "6px", fontSize: "13px" }}>
                  <span style={{ fontWeight: 700 }}>Industry</span>
                  <select value={proposalIndustry} onChange={(e) => setProposalIndustry(e.target.value)}>
                    <option>Information Technology</option>
                    <option>Manufacturing</option>
                    <option>Retail & Ecommerce</option>
                    <option>Healthcare</option>
                    <option>Education</option>
                    <option>Banking & Financial Services</option>
                    <option>Insurance</option>
                    <option>Logistics & Supply Chain</option>
                    <option>Real Estate</option>
                    <option>Construction</option>
                    <option>Hospitality & Travel</option>
                    <option>Media & Entertainment</option>
                    <option>Energy & Utilities</option>
                    <option>Telecommunications</option>
                    <option>Government & Public Sector</option>
                    <option>Agriculture</option>
                    <option>Pharmaceutical</option>
                    <option>Textiles</option>
                    <option>Other</option>
                  </select>
                </label>
                <label style={{ display: "grid", gap: "6px", fontSize: "13px" }}>
                  <span style={{ fontWeight: 700 }}>Proposal type</span>
                  <select value={proposalType} onChange={(e) => setProposalType(e.target.value)}>
                    <option value="project_based">Project based</option>
                    <option value="contract_based">Contract based</option>
                  </select>
                </label>
                <label style={{ display: "grid", gap: "6px", fontSize: "13px" }}>
                  <span style={{ fontWeight: 700 }}>Output format</span>
                  <select value={proposalFormat} onChange={(e) => setProposalFormat(e.target.value)}>
                    <option value="both">Both (DOCX + PDF)</option>
                    <option value="docx">DOCX</option>
                    <option value="pdf">PDF</option>
                    <option value="html">HTML</option>
                    <option value="md">Markdown (.md)</option>
                  </select>
                </label>
                <label style={{ display: "grid", gap: "6px", fontSize: "13px" }}>
                  <span style={{ fontWeight: 700 }}>Project type</span>
                  <select value={proposalProjectType} onChange={(e) => setProposalProjectType(e.target.value)}>
                    <option value="enterprise">Enterprise</option>
                    <option value="mvp">MVP</option>
                    <option value="mid_scale">Mid-scale</option>
                    <option value="startup">Startup / pilot</option>
                    <option value="internal_tool">Internal tool</option>
                    <option value="other">Other / unsure</option>
                  </select>
                </label>
                <label style={{ display: "grid", gap: "6px", fontSize: "13px" }}>
                  <span style={{ fontWeight: 700 }}>Project status</span>
                  <select value={proposalProjectStatus} onChange={(e) => setProposalProjectStatus(e.target.value)}>
                    <option value="not_developed">Not developed / greenfield</option>
                    <option value="partial_fe">Partially developed - frontend exists</option>
                    <option value="partial_be">Partially developed - backend exists</option>
                    <option value="partial_full_stack">Partially developed - FE + BE exist</option>
                    <option value="code_improvement">Code improvement / refactor</option>
                    <option value="other">Other / unsure</option>
                  </select>
                </label>
              </div>
            </div>

            <div className="modal-foot">
              <div className="modal-actions">
                <button className="btn btn-ghost" onClick={() => setProposalOpen(false)}>Cancel</button>
                <button className="btn btn-primary" onClick={createProposal} disabled={proposalGenerating}>
                  {proposalGenerating ? "Generating..." : "Generate Proposal"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

const root = ReactDOM.createRoot(document.getElementById("estimation-root"));
root.render(<EstimationStudio />);
