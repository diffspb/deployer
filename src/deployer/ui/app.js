(() => {
  const root = document.getElementById("deployer-root");

  const state = {
    environments: [],
    projects: [],
    environmentResources: {},
    projectDetails: {},
    jobs: [],
    webhookEvents: [],
    version: null,
    route: parseRoute(),
    openEnvironments: JSON.parse(localStorage.getItem("deployer-open-envs") || "{}"),
    theme: localStorage.getItem("deployer-theme") || "light",
    loading: false,
    loadError: "",
    toast: "",
    modal: null,
  };

  document.documentElement.dataset.theme = state.theme;

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function attr(value) {
    return escapeHtml(value);
  }

  function encode(value) {
    return encodeURIComponent(value);
  }

  function projectKey(environment, project) {
    return `${environment}/${project}`;
  }

  function short(value, size = 8) {
    return value ? String(value).slice(0, size) : "-";
  }

  function formatDate(value) {
    if (!value) return "-";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString();
  }

  function relative(value) {
    if (!value) return "-";
    const date = new Date(value);
    const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
    if (seconds < 60) return `${seconds}s ago`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes}m ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  }

  function statusKind(value) {
    if (["success", "healthy", "running", "ok"].includes(value)) return "ok";
    if (["failed", "unhealthy", "bad", "error"].includes(value)) return "bad";
    if (["queued", "starting", "warn"].includes(value)) return "warn";
    return "muted";
  }

  function badge(value, label = value) {
    return `<span class="chip ${statusKind(value)}">${escapeHtml(label || "-")}</span>`;
  }

  function mono(value) {
    return `<span class="mono">${escapeHtml(value || "-")}</span>`;
  }

  function routeToHash(route) {
    if (route.name === "environment") return `#/env/${encode(route.environment)}`;
    if (route.name === "project") return `#/project/${encode(route.environment)}/${encode(route.project)}/${encode(route.tab || "overview")}`;
    if (route.name === "job") return `#/jobs/${encode(route.id)}`;
    if (route.name === "jobs") return "#/jobs";
    if (route.name === "add") return route.environment ? `#/add/${encode(route.environment)}` : "#/add";
    return "#/";
  }

  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
    if (parts[0] === "env" && parts[1]) return { name: "environment", environment: parts[1] };
    if (parts[0] === "project" && parts[1] && parts[2]) {
      return { name: "project", environment: parts[1], project: parts[2], tab: parts[3] || "overview" };
    }
    if (parts[0] === "jobs" && parts[1]) return { name: "job", id: Number(parts[1]) };
    if (parts[0] === "jobs") return { name: "jobs" };
    if (parts[0] === "add") return { name: "add", environment: parts[1] || "" };
    return { name: "dashboard" };
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await response.text();
    const data = text ? JSON.parse(text) : null;
    if (!response.ok) throw new Error(data?.detail || `HTTP ${response.status}`);
    return data;
  }

  async function loadAll() {
    state.loading = true;
    render();
    try {
      const [envs, jobs, webhooks, version] = await Promise.all([
        api("/api/environments"),
        api("/api/jobs?limit=100"),
        api("/api/webhook-events?limit=50"),
        api("/api/version"),
      ]);
      state.environments = envs.environments || [];
      state.jobs = jobs.jobs || [];
      state.webhookEvents = webhooks.events || [];
      state.version = version;

      const projectLists = await Promise.all(
        state.environments.map((env) => api(`/api/environments/${encode(env.name)}/projects`)),
      );
      const resourceLists = await Promise.all(
        state.environments.map((env) => api(`/api/environments/${encode(env.name)}/resources`)),
      );
      state.projects = projectLists.flatMap((item) => item.projects || []);
      state.environmentResources = Object.fromEntries(resourceLists.map((item) => [item.environment, item.resources || []]));

      for (const env of state.environments) {
        if (state.openEnvironments[env.name] === undefined) state.openEnvironments[env.name] = true;
      }

      state.loadError = "";
      state.loading = false;
      ensureValidRoute();
      await hydrateCurrentRoute();
    } catch (error) {
      state.loading = false;
      state.loadError = error.message;
      render();
    }
  }

  async function hydrateCurrentRoute() {
    if (state.route.name === "project") {
      await loadProjectDetail(state.route.environment, state.route.project);
    }
    if (state.route.name === "job") {
      await loadJobDetail(state.route.id);
    }
    render();
  }

  async function loadProjectDetail(environment, project) {
    const key = projectKey(environment, project);
    state.projectDetails[key] = {
      ...(state.projectDetails[key] || {}),
      loading: true,
    };
    render();
    try {
      state.projectDetails[key] = await api(`/api/environments/${encode(environment)}/projects/${encode(project)}`);
    } catch (error) {
      state.projectDetails[key] = { loading: false, error: error.message };
    }
  }

  async function loadJobDetail(id) {
    const existing = state.jobs.find((job) => job.id === id);
    if (existing) existing.loading = true;
    render();
    try {
      const job = await api(`/api/jobs/${encode(id)}`);
      const index = state.jobs.findIndex((item) => item.id === id);
      if (index >= 0) state.jobs[index] = job;
      else state.jobs.unshift(job);
    } catch (error) {
      state.toast = error.message;
    }
  }

  function ensureValidRoute() {
    if (state.route.name === "environment" && !environmentByName(state.route.environment)) {
      state.route = { name: "dashboard" };
      history.replaceState(null, "", routeToHash(state.route));
    }
    if (state.route.name === "project" && !projectByName(state.route.environment, state.route.project)) {
      state.route = { name: "dashboard" };
      history.replaceState(null, "", routeToHash(state.route));
    }
  }

  function environmentByName(name) {
    return state.environments.find((env) => env.name === name) || null;
  }

  function projectsForEnvironment(environment) {
    return state.projects.filter((project) => project.environment === environment);
  }

  function projectByName(environment, name) {
    return state.projects.find((project) => project.environment === environment && project.name === name) || null;
  }

  function projectDetail(environment, project) {
    return state.projectDetails[projectKey(environment, project)] || projectByName(environment, project);
  }

  function projectJobs(environment, project) {
    return state.jobs.filter((job) => job.environment === environment && job.project === project);
  }

  function latestJob(environment, project) {
    return projectJobs(environment, project)[0] || null;
  }

  function activeJob(environment, project) {
    return projectJobs(environment, project).find((job) => ["queued", "running"].includes(job.status)) || null;
  }

  function runtimeState(project) {
    return project?.runtime_status || { state: "unknown", health: "unknown" };
  }

  function publicUrls(project) {
    if (Array.isArray(project?.public_urls) && project.public_urls.length) return project.public_urls;
    if (Array.isArray(project?.endpoints)) return project.endpoints.map((endpoint) => endpoint.public_url).filter(Boolean);
    return [];
  }

  function deployPolicy(project) {
    if (!project?.deploy_mode || project.deploy_mode === "manual") return "manual";
    return `${project.deploy_mode} · ${project.deploy_source || "-"} · ${project.deploy_pattern_type || "-"} · ${project.deploy_pattern || "-"}`;
  }

  function render() {
    root.innerHTML = `
      <div class="app">
        ${renderTopbar()}
        <div class="shell">
          ${renderRail()}
          <main class="main">${renderMain()}</main>
        </div>
        ${renderModal()}
        ${state.toast ? `<div class="toast">${escapeHtml(state.toast)}</div>` : ""}
      </div>
    `;
  }

  function renderTopbar() {
    const crumbs = renderCrumbs();
    const version = state.version
      ? `api ${state.version.backend_version} · ui ${short(state.version.frontend_version, 12)} · ${state.version.build_date || "unknown"}`
      : "version loading";
    return `
      <header class="topbar">
        <a class="brand" href="#/">
          <span class="brand-mark">→</span>
          <span class="brand-title">deployer</span>
        </a>
        <nav class="crumbs">${crumbs}</nav>
        <div class="topbar-spacer"></div>
        ${activeJobPill()}
        <button class="btn ghost" data-action="refresh">refresh</button>
        <button class="btn ghost" data-action="toggle-theme">${state.theme === "dark" ? "light" : "dark"}</button>
        <span class="version mono">${escapeHtml(version)}</span>
      </header>
    `;
  }

  function renderCrumbs() {
    const route = state.route;
    const items = [["home", "#/"]];
    if (route.name === "environment") items.push([route.environment, routeToHash(route)]);
    if (route.name === "project") {
      items.push([route.environment, routeToHash({ name: "environment", environment: route.environment })]);
      items.push([route.project, routeToHash(route)]);
      items.push([route.tab || "overview", routeToHash(route)]);
    }
    if (route.name === "jobs") items.push(["jobs", "#/jobs"]);
    if (route.name === "job") items.push(["jobs", "#/jobs"], [`#${route.id}`, routeToHash(route)]);
    if (route.name === "add") items.push(["new project", routeToHash(route)]);
    return items.map(([label, href], index) => `
      ${index > 0 ? `<span class="slash">/</span>` : ""}
      <a class="${index === items.length - 1 ? "current" : ""}" href="${attr(href)}">${escapeHtml(label)}</a>
    `).join("");
  }

  function activeJobPill() {
    const job = state.jobs.find((item) => ["queued", "running"].includes(item.status));
    if (!job) return "";
    return `<a class="live-job mono" href="#/jobs/${attr(job.id)}">${escapeHtml(job.environment)}/${escapeHtml(job.project)} · ${escapeHtml(job.action)}</a>`;
  }

  function renderRail() {
    return `
      <aside class="tree-rail">
        <div class="rail-search">
          <span class="muted mono">⌕</span>
          <input placeholder="Find project or environment" disabled>
          <span class="kbd">soon</span>
        </div>
        <div class="rail-scroll">
          <div class="rail-section">
            <span>environments</span>
            <button class="tiny-action" data-action="open-environment-modal">＋</button>
          </div>
          ${state.environments.map(renderEnvironmentTree).join("") || `<div class="empty">No environments yet.</div>`}
          <div class="rail-section top-gap">
            <span>activity</span>
            <a class="tiny-link" href="#/jobs">all</a>
          </div>
          ${renderRecentJobs()}
        </div>
      </aside>
    `;
  }

  function renderEnvironmentTree(environment) {
    const projects = projectsForEnvironment(environment.name);
    const open = state.openEnvironments[environment.name] !== false;
    const selectedEnv = state.route.name === "environment" && state.route.environment === environment.name;
    return `
      <section class="tree-group">
        <button class="env-row ${selectedEnv ? "selected" : ""}" data-action="toggle-env" data-env="${attr(environment.name)}">
          <span class="caret">${open ? "▾" : "▸"}</span>
          <span class="env-name">${escapeHtml(environment.name)}</span>
          <span class="count mono">${projects.length}</span>
        </button>
        ${open ? `
          <a class="project-row env-link" href="#/env/${attr(environment.name)}">environment settings</a>
          ${projects.map(renderProjectTreeRow).join("")}
          <button class="project-row add-row" data-action="open-add-project" data-env="${attr(environment.name)}">＋ project</button>
        ` : ""}
      </section>
    `;
  }

  function renderProjectTreeRow(project) {
    const selected = state.route.name === "project"
      && state.route.environment === project.environment
      && state.route.project === project.name;
    const runtime = runtimeState(project);
    return `
      <a class="project-row ${selected ? "selected" : ""}" href="#/project/${attr(project.environment)}/${attr(project.name)}/overview">
        <span class="dot ${statusKind(runtime.state)}"></span>
        <span class="project-name">${escapeHtml(project.name)}</span>
        <span class="project-ref mono">${escapeHtml(short(project.current_commit || project.default_ref, 6))}</span>
      </a>
    `;
  }

  function renderRecentJobs() {
    return `
      <div class="recent-jobs">
        ${state.jobs.slice(0, 8).map((job) => `
          <a class="recent-job" href="#/jobs/${attr(job.id)}">
            <span class="job-mark ${statusKind(job.status)}">${job.status === "success" ? "✓" : job.status === "failed" ? "✕" : "…"}</span>
            <span class="mono truncate">${escapeHtml(job.environment || "-")}/${escapeHtml(job.project || job.service || "-")}</span>
            <span class="muted">${escapeHtml(relative(job.created_at))}</span>
          </a>
        `).join("") || `<div class="empty">No jobs yet.</div>`}
      </div>
    `;
  }

  function renderMain() {
    if (state.loadError) return renderError(state.loadError);
    if (state.loading && !state.environments.length) return `<div class="loading">Loading deployer state…</div>`;
    if (state.route.name === "environment") return renderEnvironmentPage(state.route.environment);
    if (state.route.name === "project") return renderProjectPage(state.route.environment, state.route.project, state.route.tab || "overview");
    if (state.route.name === "jobs") return renderJobsPage();
    if (state.route.name === "job") return renderJobPage(state.route.id);
    if (state.route.name === "add") return renderAddProjectPage(state.route.environment);
    return renderDashboard();
  }

  function renderError(message) {
    return `
      <section class="page narrow">
        <div class="paper-card danger">
          <h1>Cannot load deployer</h1>
          <p>${escapeHtml(message)}</p>
          <button class="btn primary" data-action="refresh">try again</button>
        </div>
      </section>
    `;
  }

  function renderDashboard() {
    const totalProjects = state.projects.length;
    const running = state.projects.filter((project) => runtimeState(project).state === "running").length;
    const failedJobs = state.jobs.filter((job) => job.status === "failed").length;
    return `
      <section class="page">
        <div class="page-head">
          <div>
            <p class="eyebrow">workspace</p>
            <h1>Environments first, projects inside.</h1>
            <p class="lead">The UI shows the real deployer model: every project belongs to exactly one environment.</p>
          </div>
          <button class="btn primary" data-action="open-add-project">＋ add project</button>
        </div>
        <div class="stat-strip">
          ${statCard("environments", state.environments.length)}
          ${statCard("projects", totalProjects)}
          ${statCard("running", running)}
          ${statCard("failed jobs", failedJobs)}
        </div>
        <div class="grid two">
          <div class="paper-card">
            <div class="card-head">
              <h2>Environment map</h2>
            </div>
            <table class="table">
              <thead><tr><th>environment</th><th>prefix</th><th>projects</th><th>resources</th><th>policy</th></tr></thead>
              <tbody>
                ${state.environments.map((env) => `
                  <tr>
                    <td><a href="#/env/${attr(env.name)}">${escapeHtml(env.name)}</a></td>
                    <td>${mono(env.url_prefix || "-")}</td>
                    <td>${projectsForEnvironment(env.name).length}</td>
                    <td>${(state.environmentResources[env.name] || []).length}</td>
                    <td>${escapeHtml(env.deploy_mode || "manual")}</td>
                  </tr>
                `).join("") || tableEmpty(5, "No environments configured.")}
              </tbody>
            </table>
          </div>
          <div class="paper-card">
            <div class="card-head">
              <h2>Recent jobs</h2>
              <a class="btn ghost" href="#/jobs">open all</a>
            </div>
            ${renderJobList(state.jobs.slice(0, 8))}
          </div>
        </div>
      </section>
    `;
  }

  function statCard(label, value) {
    return `
      <div class="stat">
        <span class="label">${escapeHtml(label)}</span>
        <span class="value">${escapeHtml(value)}</span>
      </div>
    `;
  }

  function renderEnvironmentPage(name) {
    const env = environmentByName(name);
    if (!env) return renderError(`Unknown environment: ${name}`);
    const projects = projectsForEnvironment(name);
    const resources = state.environmentResources[name] || [];
    return `
      <section class="page">
        <div class="page-head">
          <div>
            <p class="eyebrow">environment</p>
            <h1>${escapeHtml(name)}</h1>
            <p class="lead">Prefix ${mono(env.url_prefix || "none")} · policy ${mono(env.deploy_mode || "manual")}</p>
          </div>
          <div class="actions">
            <button class="btn" data-action="open-environment-modal" data-env="${attr(name)}">edit</button>
            <button class="btn primary" data-action="open-add-project" data-env="${attr(name)}">＋ project</button>
          </div>
        </div>
        <div class="grid two">
          <div class="paper-card">
            <div class="card-head">
              <h2>Projects</h2>
              <span class="pill">${projects.length}</span>
            </div>
            <table class="table">
              <thead><tr><th>project</th><th>url</th><th>runtime</th><th>version</th><th>last job</th></tr></thead>
              <tbody>${projects.map(renderEnvironmentProjectRow).join("") || tableEmpty(5, "No projects in this environment.")}</tbody>
            </table>
          </div>
          <div class="paper-card">
            <div class="card-head">
              <h2>Resources</h2>
              <button class="btn ghost" data-action="open-resource-modal" data-env="${attr(name)}">＋ resource</button>
            </div>
            <table class="table">
              <thead><tr><th>name</th><th>type</th><th>status</th><th>config</th></tr></thead>
              <tbody>
                ${resources.map((resource) => `
                  <tr>
                    <td>${escapeHtml(resource.name)}</td>
                    <td>${mono(resource.type)}</td>
                    <td>${badge(resource.status || "unknown", resource.status || "unknown")}</td>
                    <td>${mono(Object.keys(resource.config || {}).join(", ") || "-")}</td>
                  </tr>
                `).join("") || tableEmpty(4, "No environment resources.")}
              </tbody>
            </table>
          </div>
        </div>
        <div class="paper-card">
          <div class="card-head">
            <h2>Recent activity</h2>
            <a class="btn ghost" href="#/jobs">all jobs</a>
          </div>
          ${renderJobList(state.jobs.filter((job) => job.environment === name).slice(0, 10))}
        </div>
      </section>
    `;
  }

  function renderEnvironmentProjectRow(project) {
    const urls = publicUrls(project);
    const runtime = runtimeState(project);
    const job = latestJob(project.environment, project.name);
    return `
      <tr>
        <td><a href="#/project/${attr(project.environment)}/${attr(project.name)}/overview">${escapeHtml(project.name)}</a></td>
        <td>${urls[0] ? `<a class="mono" href="${attr(urls[0])}" target="_blank" rel="noreferrer">${escapeHtml(urls[0])}</a>` : `<span class="muted">-</span>`}</td>
        <td>${badge(runtime.state || "unknown", runtime.state || "unknown")} ${badge(runtime.health || "unknown", runtime.health || "health unknown")}</td>
        <td>${mono(project.current_ref || project.current_version || project.default_ref || "-")} <span class="muted mono">${escapeHtml(short(project.current_commit))}</span></td>
        <td>${job ? `<a href="#/jobs/${attr(job.id)}">${badge(job.status, job.status)} ${escapeHtml(relative(job.created_at))}</a>` : `<span class="muted">-</span>`}</td>
      </tr>
    `;
  }

  function renderProjectPage(environment, projectName, tab) {
    const project = projectDetail(environment, projectName);
    if (!project) return renderError(`Unknown project: ${environment}/${projectName}`);
    if (project.loading) return `<div class="loading">Loading ${escapeHtml(environment)}/${escapeHtml(projectName)}…</div>`;
    if (project.error) return renderError(project.error);
    const runtime = runtimeState(project);
    const tabs = ["overview", "components", "endpoints", "env", "resources", "deploys", "webhooks", "preview"];
    return `
      <section class="page">
        <div class="page-head project-head">
          <div>
            <p class="eyebrow">project</p>
            <h1><span class="muted">${escapeHtml(environment)} /</span> ${escapeHtml(projectName)}</h1>
            <p class="lead">${mono(project.source_type)} · ${escapeHtml(project.source_url || project.source_path || "-")}</p>
          </div>
          <div class="actions">
            <button class="btn" data-action="open-logs" data-env="${attr(environment)}" data-project="${attr(projectName)}">logs</button>
            <button class="btn" data-action="runtime-action" data-runtime-action="restart" data-env="${attr(environment)}" data-project="${attr(projectName)}">restart</button>
            <button class="btn" data-action="runtime-action" data-runtime-action="check-readiness" data-env="${attr(environment)}" data-project="${attr(projectName)}">check readiness</button>
            <button class="btn" data-action="runtime-action" data-runtime-action="stop" data-env="${attr(environment)}" data-project="${attr(projectName)}">stop</button>
            <button class="btn primary" data-action="runtime-action" data-runtime-action="deploy" data-env="${attr(environment)}" data-project="${attr(projectName)}">deploy</button>
          </div>
        </div>
        <div class="stat-strip">
          ${statCard("runtime", runtime.state || "unknown")}
          ${statCard("health", runtime.health || "unknown")}
          ${statCard("ref", project.current_ref || project.default_ref || "-")}
          ${statCard("commit", short(project.current_commit))}
        </div>
        <nav class="tabs">
          ${tabs.map((item) => `<a class="tab ${tab === item ? "active" : ""}" href="#/project/${attr(environment)}/${attr(projectName)}/${attr(item)}">${item}</a>`).join("")}
        </nav>
        ${renderProjectTab(project, tab)}
      </section>
    `;
  }

  function renderProjectTab(project, tab) {
    if (tab === "components") return renderComponentsTab(project);
    if (tab === "endpoints") return renderEndpointsTab(project);
    if (tab === "env") return renderEnvTab(project);
    if (tab === "resources") return renderResourcesTab(project);
    if (tab === "deploys") return renderDeploysTab(project);
    if (tab === "webhooks") return renderWebhooksTab(project);
    if (tab === "preview") return renderPreviewTab(project);
    return renderOverviewTab(project);
  }

  function renderOverviewTab(project) {
    const urls = publicUrls(project);
    return `
      <div class="grid two">
        <div class="paper-card">
          <div class="card-head">
            <h2>Topology</h2>
            <button class="btn ghost" data-action="open-component-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">＋ component</button>
          </div>
          <div class="topology">
            ${(project.components || []).map((component) => `
              <div class="node">
                <div class="node-title">${escapeHtml(component.name)}</div>
                <div class="mono muted">${escapeHtml(component.mode)} · ${escapeHtml(component.build_context || component.compose_service || component.image || "-")}</div>
                <div class="muted">${component.port ? `:${escapeHtml(component.port)}` : "no public port"}</div>
              </div>
            `).join("") || `<div class="empty">No components configured.</div>`}
          </div>
          <div class="endpoint-row">
            ${(project.endpoints || []).map((endpoint) => `<span class="pill">${escapeHtml(endpoint.name)} → ${escapeHtml(endpoint.component)}:${escapeHtml(endpoint.port)}</span>`).join("")}
          </div>
        </div>
        <div class="paper-card">
          <div class="card-head"><h2>Deploy summary</h2></div>
          <dl class="facts">
            <dt>policy</dt><dd>${mono(deployPolicy(project))}</dd>
            <dt>candidate</dt><dd>${project.candidate_ref ? `${mono(project.candidate_ref)} ${mono(short(project.candidate_commit))}` : `<span class="muted">none</span>`}</dd>
            <dt>compose files</dt><dd>${(project.compose_files || []).map(mono).join(" ") || mono("-")}</dd>
            <dt>public urls</dt><dd>${urls.map((url) => `<a class="mono" href="${attr(url)}" target="_blank" rel="noreferrer">${escapeHtml(url)}</a>`).join("<br>") || `<span class="muted">none</span>`}</dd>
          </dl>
        </div>
      </div>
      <div class="paper-card">
        <div class="card-head">
          <h2>Recent deploys</h2>
          <a class="btn ghost" href="#/project/${attr(project.environment)}/${attr(project.name)}/deploys">all deploys</a>
        </div>
        ${renderJobList(projectJobs(project.environment, project.name).slice(0, 6))}
      </div>
    `;
  }

  function renderComponentsTab(project) {
    return `
      <div class="paper-card">
        <div class="card-head">
          <h2>Components</h2>
          <button class="btn primary" data-action="open-component-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">＋ component</button>
        </div>
        <table class="table">
          <thead><tr><th>name</th><th>mode</th><th>source</th><th>port</th><th>env</th><th></th></tr></thead>
          <tbody>
            ${(project.components || []).map((component) => `
              <tr>
                <td>${escapeHtml(component.name)}</td>
                <td>${mono(component.mode)}</td>
                <td>${escapeHtml(component.build_context || component.compose_service || component.image || "-")}</td>
                <td>${component.port ? mono(`:${component.port}`) : `<span class="muted">-</span>`}</td>
                <td>${Object.keys(component.env || {}).length}</td>
                <td class="right"><button class="btn ghost" data-action="open-component-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}" data-name="${attr(component.name)}">edit</button></td>
              </tr>
            `).join("") || tableEmpty(6, "No components configured.")}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderEndpointsTab(project) {
    return `
      <div class="paper-card">
        <div class="card-head">
          <h2>Endpoints</h2>
          <button class="btn primary" data-action="open-endpoint-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">＋ endpoint</button>
        </div>
        <table class="table">
          <thead><tr><th>name</th><th>route</th><th>component</th><th>auth</th><th>health</th><th></th></tr></thead>
          <tbody>
            ${(project.endpoints || []).map((endpoint) => `
              <tr>
                <td>${escapeHtml(endpoint.name)}</td>
                <td>${endpoint.public_url ? `<a class="mono" href="${attr(endpoint.public_url)}" target="_blank" rel="noreferrer">${escapeHtml(endpoint.public_url)}</a>` : mono(endpoint.subdomain || endpoint.host || "-")}</td>
                <td>${escapeHtml(endpoint.component)}:${escapeHtml(endpoint.port)}</td>
                <td>${badge(endpoint.auth || "none", endpoint.auth || "none")}</td>
                <td>${mono(endpoint.healthcheck_path || "-")}</td>
                <td class="right"><button class="btn ghost" data-action="open-endpoint-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}" data-name="${attr(endpoint.name)}">edit</button></td>
              </tr>
            `).join("") || tableEmpty(6, "No endpoints configured.")}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderEnvTab(project) {
    const entries = Object.entries(project.env || {});
    return `
      <div class="paper-card">
        <div class="card-head">
          <h2>Environment variables</h2>
          <button class="btn primary" data-action="open-env-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">＋ variable</button>
        </div>
        <table class="table">
          <thead><tr><th>key</th><th>value</th><th></th></tr></thead>
          <tbody>
            ${entries.map(([key, value]) => `
              <tr>
                <td>${mono(key)}</td>
                <td>${mono(value)}</td>
                <td class="right"><button class="btn ghost" data-action="open-env-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}" data-key="${attr(key)}">edit</button></td>
              </tr>
            `).join("") || tableEmpty(3, "No project env vars.")}
          </tbody>
        </table>
      </div>
    `;
  }

  function renderResourcesTab(project) {
    const bindings = project.resource_bindings || [];
    return `
      <div class="grid two">
        <div class="paper-card">
          <div class="card-head">
            <h2>Resource bindings</h2>
            <button class="btn primary" data-action="open-binding-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">＋ binding</button>
          </div>
          <table class="table">
            <thead><tr><th>name</th><th>resource</th><th>component</th><th>status</th><th>outputs</th></tr></thead>
            <tbody>
              ${bindings.map((binding) => `
                <tr>
                  <td>${escapeHtml(binding.name)}</td>
                  <td>${escapeHtml(binding.resource_name)}</td>
                  <td>${escapeHtml(binding.component || "-")}</td>
                  <td>${badge(binding.status || "unknown", binding.status || "unknown")}</td>
                  <td>${Object.keys(binding.outputs || {}).map(mono).join(" ") || `<span class="muted">-</span>`}</td>
                </tr>
              `).join("") || tableEmpty(5, "No resource bindings.")}
            </tbody>
          </table>
        </div>
        <div class="paper-card">
          <div class="card-head"><h2>Available environment resources</h2></div>
          <table class="table">
            <thead><tr><th>name</th><th>type</th><th>status</th></tr></thead>
            <tbody>
              ${(project.environment_resources || []).map((resource) => `
                <tr><td>${escapeHtml(resource.name)}</td><td>${mono(resource.type)}</td><td>${badge(resource.status || "unknown", resource.status || "unknown")}</td></tr>
              `).join("") || tableEmpty(3, "No environment resources.")}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  function renderDeploysTab(project) {
    const candidate = project.candidate_ref;
    return `
      <div class="paper-card">
        <div class="card-head">
          <h2>Deploy jobs</h2>
          <div class="actions">
            ${candidate ? `<button class="btn" data-action="runtime-action" data-runtime-action="deploy-candidate" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">deploy candidate</button>` : ""}
            <button class="btn primary" data-action="runtime-action" data-runtime-action="deploy" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">deploy</button>
          </div>
        </div>
        ${renderJobList(projectJobs(project.environment, project.name))}
      </div>
    `;
  }

  function renderWebhooksTab(project) {
    const events = state.webhookEvents.filter((event) => {
      const source = `${event.repository || ""} ${event.ref || ""}`;
      return source.includes(project.name) || source.includes(project.source_url || "");
    });
    return `
      <div class="grid two">
        <div class="paper-card">
          <div class="card-head">
            <h2>Deploy policy</h2>
            <button class="btn primary" data-action="open-policy-modal" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">edit policy</button>
          </div>
          <dl class="facts">
            <dt>mode</dt><dd>${mono(project.deploy_mode || "manual")}</dd>
            <dt>source</dt><dd>${mono(project.deploy_source || "-")}</dd>
            <dt>pattern type</dt><dd>${mono(project.deploy_pattern_type || "-")}</dd>
            <dt>pattern</dt><dd>${mono(project.deploy_pattern || "-")}</dd>
            <dt>candidate</dt><dd>${project.candidate_ref ? `${mono(project.candidate_ref)} ${mono(short(project.candidate_commit))}` : `<span class="muted">none</span>`}</dd>
          </dl>
        </div>
        <div class="paper-card">
          <div class="card-head"><h2>Webhook events</h2></div>
          ${renderWebhookEvents(events.slice(0, 10))}
        </div>
      </div>
    `;
  }

  function renderPreviewTab(project) {
    return `
      <div class="paper-card">
        <div class="card-head">
          <h2>Render preview</h2>
          <button class="btn primary" data-action="open-preview" data-env="${attr(project.environment)}" data-project="${attr(project.name)}">render preview</button>
        </div>
        <p class="muted">Preview is loaded on demand to avoid rewriting generated files while editing forms.</p>
      </div>
    `;
  }

  function renderJobsPage() {
    return `
      <section class="page">
        <div class="page-head">
          <div>
            <p class="eyebrow">activity</p>
            <h1>Jobs</h1>
            <p class="lead">Runtime operations, webhook-triggered deploys, and manual actions.</p>
          </div>
          <button class="btn" data-action="refresh">refresh</button>
        </div>
        <div class="paper-card">${renderJobList(state.jobs)}</div>
      </section>
    `;
  }

  function renderJobPage(id) {
    const job = state.jobs.find((item) => item.id === id);
    if (!job) return renderError(`Unknown job: ${id}`);
    return `
      <section class="page">
        <div class="page-head">
          <div>
            <p class="eyebrow">job</p>
            <h1>#${escapeHtml(job.id)} ${escapeHtml(job.action)}</h1>
            <p class="lead">${escapeHtml(job.environment || "-")} / ${escapeHtml(job.project || job.service || "-")} · ${badge(job.status, job.status)}</p>
          </div>
          <button class="btn" data-action="load-job" data-job="${attr(job.id)}">refresh output</button>
        </div>
        <div class="grid two job-grid">
          <div class="paper-card">
            <h2>Pipeline</h2>
            ${renderPipeline(job)}
            <dl class="facts">
              <dt>ref</dt><dd>${mono(job.ref || "-")}</dd>
              <dt>version</dt><dd>${mono(job.version || "-")}</dd>
              <dt>dry run</dt><dd>${mono(job.dry_run ? "yes" : "no")}</dd>
              <dt>created</dt><dd>${escapeHtml(formatDate(job.created_at))}</dd>
              <dt>started</dt><dd>${escapeHtml(formatDate(job.started_at))}</dd>
              <dt>finished</dt><dd>${escapeHtml(formatDate(job.finished_at))}</dd>
              ${job.error ? `<dt>error</dt><dd class="bad-text">${escapeHtml(job.error)}</dd>` : ""}
            </dl>
          </div>
          <div class="paper-card log-card">
            <div class="card-head"><h2>Output</h2>${job.log_truncated ? badge("warn", "truncated") : ""}</div>
            <pre class="log">${escapeHtml(job.log || "No output loaded yet.")}</pre>
          </div>
        </div>
      </section>
    `;
  }

  function renderPipeline(job) {
    const steps = ["queued", "source", "build", "up", "health", "done"];
    const current = job.status === "queued" ? 0 : job.status === "running" ? 3 : 5;
    return `
      <ol class="pipeline">
        ${steps.map((step, index) => `
          <li class="${index < current ? "done" : index === current && job.status === "running" ? "active" : ""} ${job.status === "failed" && index === current ? "failed" : ""}">
            <span>${index + 1}</span>${escapeHtml(step)}
          </li>
        `).join("")}
      </ol>
    `;
  }

  function renderAddProjectPage(environment) {
    return `
      <section class="page narrow">
        <div class="page-head">
          <div>
            <p class="eyebrow">wizard</p>
            <h1>Add project</h1>
            <p class="lead">Project creation is handled by a focused wizard, not by inline forms.</p>
          </div>
        </div>
        <div class="paper-card">
          ${renderWizardSteps(1)}
          <p>Open the wizard to select a source, fetch the repository, inspect project files, and then configure components/endpoints/resources from suggestions.</p>
          <button class="btn primary" data-action="open-add-project" data-env="${attr(environment || "")}">open wizard</button>
        </div>
      </section>
    `;
  }

  function renderJobList(jobs) {
    return `
      <table class="table jobs-table">
        <thead><tr><th>#</th><th>status</th><th>project</th><th>action</th><th>ref</th><th>created</th><th></th></tr></thead>
        <tbody>
          ${jobs.map((job) => `
            <tr>
              <td><a href="#/jobs/${attr(job.id)}">${mono(`#${job.id}`)}</a></td>
              <td>${badge(job.status, job.status)}</td>
              <td>${escapeHtml(job.environment || "-")} / ${escapeHtml(job.project || job.service || "-")}</td>
              <td>${escapeHtml(job.action)}</td>
              <td>${mono(job.ref || job.version || "-")}</td>
              <td>${escapeHtml(relative(job.created_at))}</td>
              <td class="right"><a class="btn ghost" href="#/jobs/${attr(job.id)}">output</a></td>
            </tr>
          `).join("") || tableEmpty(7, "No jobs yet.")}
        </tbody>
      </table>
    `;
  }

  function renderWebhookEvents(events) {
    if (!events.length) return `<div class="empty">No matching webhook events.</div>`;
    return `
      <table class="table">
        <thead><tr><th>event</th><th>ref</th><th>delivery</th><th>when</th></tr></thead>
        <tbody>
          ${events.map((event) => `
            <tr>
              <td>${escapeHtml(event.event_type || event.provider || "-")}</td>
              <td>${mono(event.ref || "-")}</td>
              <td>${mono(short(event.delivery_id, 12))}</td>
              <td>${escapeHtml(relative(event.created_at))}</td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    `;
  }

  function tableEmpty(columns, text) {
    return `<tr><td colspan="${columns}" class="empty-cell">${escapeHtml(text)}</td></tr>`;
  }

  function option(value, selected, label = value || "-") {
    return `<option value="${attr(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(label)}</option>`;
  }

  function formatEnvLines(values) {
    return Object.entries(values || {}).map(([key, value]) => `${key}=${value}`).join("\n");
  }

  function parseEnvLines(value) {
    const env = {};
    for (const rawLine of value.split("\n")) {
      const line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      const index = line.indexOf("=");
      if (index <= 0) throw new Error(`Invalid env line: ${line}`);
      env[line.slice(0, index).trim()] = line.slice(index + 1);
    }
    return env;
  }

  function optional(value) {
    const trimmed = String(value || "").trim();
    return trimmed ? trimmed : null;
  }

  function optionalNumber(value) {
    const trimmed = String(value || "").trim();
    return trimmed ? Number(trimmed) : null;
  }

  function splitList(value) {
    return String(value || "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function parseJson(value, fallback) {
    const trimmed = String(value || "").trim();
    if (!trimmed) return fallback;
    return JSON.parse(trimmed);
  }

  function defaultResourceConfig(type) {
    if (type === "postgres") {
      return {
        container: "compose-postgres-keycloak-1",
        admin_user: "postgres",
        admin_database: "postgres",
      };
    }
    if (type === "docker-volumes") return {};
    return {};
  }

  function updateAddProjectDraftFromForm(form) {
    const modal = state.modal;
    const draft = { ...(modal.draft || {}) };
    for (const element of form.elements) {
      if (!element.name) continue;
      const [group, index, field] = element.name.split(".");
      if (field) {
        draft[group][Number(index)][field] = element.value;
      } else {
        draft[element.name] = element.value;
      }
    }
    state.modal = { ...modal, draft };
  }

  function renderWizardSteps(active) {
    const steps = ["source", "inspect", "policy", "components", "endpoints", "resources", "preview"];
    return `
      <ol class="wizard-steps">
        ${steps.map((step, index) => `<li class="${index + 1 === active ? "active" : ""} ${index + 1 < active ? "done" : ""}"><span>${index + 1}</span>${escapeHtml(step)}</li>`).join("")}
      </ol>
    `;
  }

  function renderModal() {
    if (!state.modal) return "";
    if (state.modal.type === "runtime") return renderRuntimeModal(state.modal);
    if (state.modal.type === "logs") return renderLogsModal(state.modal);
    if (state.modal.type === "preview") return renderPreviewModal(state.modal);
    if (state.modal.type === "add-project") return renderAddProjectModal(state.modal);
    if (state.modal.type === "component") return renderComponentModal(state.modal);
    if (state.modal.type === "endpoint") return renderEndpointModal(state.modal);
    if (state.modal.type === "env-var") return renderEnvVarModal(state.modal);
    if (state.modal.type === "policy") return renderPolicyModal(state.modal);
    if (state.modal.type === "environment-resource") return renderEnvironmentResourceModal(state.modal);
    if (state.modal.type === "resource-binding") return renderResourceBindingModal(state.modal);
    return renderPlaceholderModal(state.modal);
  }

  function renderRuntimeModal(modal) {
    const project = projectByName(modal.environment, modal.project);
    const action = modal.runtimeAction;
    const title = action === "deploy-candidate" ? "Deploy candidate" : action;
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>${escapeHtml(title)} ${escapeHtml(modal.environment)}/${escapeHtml(modal.project)}</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          <form data-form="runtime">
            ${action === "deploy" ? `
              <label>Ref override
                <input name="ref" placeholder="${attr(project?.default_ref || "main")}" autocomplete="off">
              </label>
            ` : ""}
            ${action === "deploy-candidate" ? `<p>Candidate: ${mono(project?.candidate_ref || "-")} ${mono(short(project?.candidate_commit))}</p>` : ""}
            ${["stop", "down"].includes(action) ? `<p class="warn-text">This changes runtime state. Confirm before continuing.</p>` : ""}
            ${action === "check-readiness" ? "<p>Check configured HTTPS endpoints without recreating containers.</p>" : '<label class="check"><input type="checkbox" name="dry_run"> dry run</label>'}
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">${escapeHtml(action)}</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderLogsModal(modal) {
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal wide" data-modal>
          <div class="modal-head">
            <h2>Logs · ${escapeHtml(modal.environment)}/${escapeHtml(modal.project)}</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          <pre class="log">${escapeHtml(modal.loading ? "Loading logs…" : modal.output || "No logs.")}</pre>
        </section>
      </div>
    `;
  }

  function renderPreviewModal(modal) {
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal wide" data-modal>
          <div class="modal-head">
            <h2>Preview · ${escapeHtml(modal.environment)}/${escapeHtml(modal.project)}</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.loading ? `<div class="loading">Rendering preview…</div>` : ""}
          ${modal.error ? `<div class="paper-card danger">${escapeHtml(modal.error)}</div>` : ""}
          ${modal.preview ? `
            ${modal.preview.component_env_plan?.length ? `
              <h3>Component environment plan</h3>
              <pre class="log small">${escapeHtml(JSON.stringify(modal.preview.component_env_plan, null, 2))}</pre>
            ` : ""}
            <div class="preview-grid">
              <div>
                <h3>Env</h3>
                <pre class="log small">${escapeHtml(modal.preview.env_file_content || "")}</pre>
              </div>
              <div>
                <h3>Override</h3>
                <pre class="log small">${escapeHtml(modal.preview.override_content || JSON.stringify(modal.preview.errors || [], null, 2))}</pre>
              </div>
            </div>
          ` : ""}
        </section>
      </div>
    `;
  }

  function renderAddProjectModal(modal) {
    const environment = modal.environment || state.environments[0]?.name || "";
    const step = modal.step || 1;
    const draft = modal.draft || {};
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal wide" data-modal>
          <div class="modal-head">
            <h2>Add project wizard</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${renderWizardSteps(step)}
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="add-project-wizard">
            ${step === 1 ? renderAddProjectSourceStep(environment, draft) : ""}
            ${step === 2 ? renderAddProjectInspectStep(draft) : ""}
            ${step === 3 ? renderAddProjectPolicyStep(draft) : ""}
            ${step === 4 ? renderAddProjectComponentsStep(draft) : ""}
            ${step === 5 ? renderAddProjectEndpointsStep(draft) : ""}
            ${step === 6 ? renderAddProjectResourcesStep(draft) : ""}
            ${step === 7 ? renderAddProjectPreviewStep(draft) : ""}
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              ${step > 1 ? `<button type="button" class="btn" data-action="wizard-back">back</button>` : ""}
              ${step < 7 ? `<button type="button" class="btn primary" data-action="wizard-next">next</button>` : `<button class="btn primary" type="submit">create project</button>`}
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderAddProjectSourceStep(environment, draft) {
    return `
      <div class="wizard-layout">
        <div class="paper-card flat">
          <h3>Step 1 · Source</h3>
          <p>Select source first. Repository inspection will become the next backend step; this wizard already reserves the slot.</p>
          <label>Environment
            <select name="environment">
              ${state.environments.map((env) => `<option value="${attr(env.name)}" ${env.name === (draft.environment || environment) ? "selected" : ""}>${escapeHtml(env.name)}</option>`).join("")}
            </select>
          </label>
          <label>Project name
            <input name="name" value="${attr(draft.name || "")}" placeholder="tasktrack" required>
          </label>
          <label>Source type
            <select name="source_type">
              ${option("git", draft.source_type || "git")}
              ${option("local", draft.source_type || "git")}
            </select>
          </label>
          <label>Git URL or local path
            <input name="source" value="${attr(draft.source || "")}" placeholder="git@github.com:org/repo.git" required>
          </label>
          <label>Default ref
            <input name="default_ref" value="${attr(draft.default_ref || "")}" placeholder="main">
          </label>
          <label>Compose files
            <input name="compose_files" value="${attr(draft.compose_files || "docker-compose.yml")}" placeholder="docker-compose.yml, docker-compose.prod.yml">
          </label>
        </div>
        <div class="paper-card flat">
          <h3>Autodetect contract</h3>
          <ul class="notes">
            <li>Fetch source into managed runtime workspace.</li>
            <li>Inspect compose files, Dockerfiles, <code>.env</code> examples, ports, and manifests.</li>
            <li>Show suggestions; never silently create runtime config.</li>
            <li>Operator can accept, edit, or ignore each suggestion.</li>
          </ul>
        </div>
      </div>
    `;
  }

  function renderAddProjectInspectStep() {
    return `
      <div class="paper-card flat">
        <h3>Step 2 · Inspect</h3>
        <p class="muted">Repository inspection API is not implemented yet. Continue manually; the wizard structure will not change when autodetect lands.</p>
      </div>
    `;
  }

  function renderAddProjectPolicyStep(draft) {
    const mode = draft.deploy_mode || "manual";
    return `
      <div class="paper-card flat">
        <h3>Step 3 · Deploy policy</h3>
        <label>Mode
          <select name="deploy_mode">${option("manual", mode)}${option("webhook_auto", mode)}${option("webhook_gated", mode)}</select>
        </label>
        <label>Source
          <select name="deploy_source">${option("", draft.deploy_source || "")}${option("branch", draft.deploy_source || "")}${option("tag", draft.deploy_source || "")}</select>
        </label>
        <label>Pattern type
          <select name="deploy_pattern_type">${option("", draft.deploy_pattern_type || "")}${option("exact", draft.deploy_pattern_type || "")}${option("regex", draft.deploy_pattern_type || "")}</select>
        </label>
        <label>Pattern
          <input name="deploy_pattern" value="${attr(draft.deploy_pattern || "")}" placeholder="dev or ^v[0-9]+$">
        </label>
      </div>
    `;
  }

  function renderAddProjectComponentsStep(draft) {
    return renderWizardRows(draft, "components", "Components", "component", (row, key) => `
      ${wizardInput(row, key, "name", "Name", "app", "required")}
      <label>Mode <select name="${key}.mode">${["compose", "build", "image"].map((mode) => option(mode, row.mode)).join("")}</select></label>
      ${row.mode === "compose" ? wizardInput(row, key, "compose_service", "Compose service", "Defaults to component name") : ""}
      ${row.mode === "build" ? wizardInput(row, key, "build_context", "Build context", ".") + wizardInput(row, key, "dockerfile", "Dockerfile", "Dockerfile") : ""}
      ${row.mode === "image" ? wizardInput(row, key, "image", "Image", "nginx:alpine", "required") : ""}
      ${wizardInput(row, key, "port", "Container port", "8000", 'type="number" min="1" max="65535"')}
    `);
  }

  function renderAddProjectEndpointsStep(draft) {
    if (!draft.components?.length && !draft.endpoints?.length) return "<p>Add a component first to configure an endpoint.</p>";
    return renderWizardRows(draft, "endpoints", "Endpoints", "endpoint", (row, key) => `
      ${wizardInput(row, key, "name", "Name", "web", "required")}
      <label>Component <select name="${key}.component" required>
        ${option("", row.component, "Select a component")}
        ${(draft.components || []).map(({ name }) => option(name, row.component)).join("")}
      </select></label>
      ${wizardInput(row, key, "port", "Container port", "8000", 'type="number" min="1" max="65535" required')}
      ${wizardInput(row, key, "subdomain", "Subdomain", draft.name, "required")}
      <label>Auth <select name="${key}.auth">${option("sso", row.auth)}${option("none", row.auth)}</select></label>
      ${wizardInput(row, key, "healthcheck_path", "Healthcheck path", "/health")}
    `);
  }

  function renderAddProjectResourcesStep(draft) {
    return `
      <div class="paper-card flat">
        <h3>Step 6 · Env and resources</h3>
        ${renderWizardRows(draft, "env", "Project env vars", "variable", (row, key) => `
          ${wizardInput(row, key, "key", "Key", "APP_ENV", 'required pattern="[A-Za-z_][A-Za-z0-9_]*"')}
          ${wizardInput(row, key, "value", "Value", "")}
        `)}
        <p class="muted">Resource bindings can be added after project creation from the Resources tab, where plan/apply is available.</p>
      </div>
    `;
  }

  function wizardInput(row, key, field, label, placeholder, attributes = "") {
    return `<label>${label}<input name="${key}.${field}" value="${attr(row[field] || "")}" placeholder="${attr(placeholder)}" ${attributes}></label>`;
  }

  function renderWizardRows(draft, group, title, item, renderFields) {
    return `<div class="paper-card flat">
      <h3>${title}</h3>
      ${(draft[group] || []).map((row, index) => `
        <div class="paper-card flat wizard-row">
          <div class="wizard-fields">${renderFields(row, group + "." + index)}</div>
          <button type="button" class="btn ghost" data-action="wizard-remove-row" data-group="${group}" data-index="${index}">remove ${item}</button>
        </div>`).join("")}
      <button type="button" class="btn" data-action="wizard-add-row" data-group="${group}">+ ${item}</button>
    </div>`;
  }

  function renderAddProjectPreviewStep(draft) {
    return `
      <div class="paper-card flat">
        <h3>Step 7 · Preview</h3>
        <dl class="facts">
          <dt>environment</dt><dd>${mono(draft.environment || "-")}</dd>
          <dt>project</dt><dd>${mono(draft.name || "-")}</dd>
          <dt>source</dt><dd>${mono(`${draft.source_type || "git"} · ${draft.source || "-"}`)}</dd>
          <dt>policy</dt><dd>${mono(draft.deploy_mode || "manual")}</dd>
          <dt>components</dt><dd>${mono((draft.components || []).map(({ name }) => name).join(", "))}</dd>
          <dt>endpoints</dt><dd>${mono((draft.endpoints || []).map(({ subdomain }) => subdomain).join(", "))}</dd>
          <dt>env vars</dt><dd>${mono((draft.env || []).map(({ key }) => key).join(", "))}</dd>
        </dl>
      </div>
    `;
  }

  function renderComponentModal(modal) {
    const project = projectDetail(modal.environment, modal.project);
    const component = (project?.components || []).find((item) => item.name === modal.name) || {};
    const editing = Boolean(component.name);
    const sharedKeys = [...new Set([
      ...Object.keys(project?.env || {}),
      ...(project?.dependencies || []).flatMap((item) => Object.keys(item.outputs || {})),
      ...(project?.resource_bindings || []).filter((item) => !item.component || item.component === modal.name)
        .flatMap((item) => Object.keys(item.outputs || {})),
      ...(component.shared_env_keys || []),
    ])].sort();
    const inheritsAll = editing && component.shared_env_keys === null;
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>${editing ? "Edit" : "Add"} component</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="component">
            <label>Name
              <input name="name" value="${attr(component.name || "")}" ${editing ? "readonly" : ""} required>
            </label>
            <label>Mode
              <select name="mode">
                ${option("compose", component.mode || "compose")}
                ${option("build", component.mode || "compose")}
                ${option("image", component.mode || "compose")}
              </select>
            </label>
            <label>Compose service
              <input name="compose_service" value="${attr(component.compose_service || "")}" placeholder="app">
            </label>
            <label>Build context
              <input name="build_context" value="${attr(component.build_context || "")}" placeholder="backend">
            </label>
            <label>Dockerfile
              <input name="dockerfile" value="${attr(component.dockerfile || "")}" placeholder="Dockerfile">
            </label>
            <label>Image
              <input name="image" value="${attr(component.image || "")}" placeholder="nginx:alpine">
            </label>
            <label>Command
              <input name="command" value="${attr(component.command || "")}" placeholder="optional">
            </label>
            <label>Port
              <input name="port" type="number" min="1" max="65535" value="${attr(component.port || "")}" placeholder="8000">
            </label>
            <label>Env overrides
              <textarea name="env" rows="4" placeholder="KEY=value">${attr(formatEnvLines(component.env || {}))}</textarea>
            </label>
            <label class="check"><input type="checkbox" name="inherit_all_env" ${inheritsAll ? "checked" : ""}> Inherit all shared environment variables (legacy)</label>
            <fieldset>
              <legend>Shared keys to pass when legacy inheritance is off</legend>
              ${sharedKeys.map((key) => `<label class="check"><input type="checkbox" name="shared_env_keys" value="${attr(key)}" ${component.shared_env_keys?.includes(key) ? "checked" : ""}> ${escapeHtml(key)}</label>`).join("") || "<p class='muted'>No shared keys configured yet.</p>"}
            </fieldset>
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">${editing ? "save" : "add"}</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderEndpointModal(modal) {
    const project = projectDetail(modal.environment, modal.project);
    const endpoint = (project?.endpoints || []).find((item) => item.name === modal.name) || {};
    const editing = Boolean(endpoint.name);
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>${editing ? "Edit" : "Add"} endpoint</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="endpoint">
            <label>Name
              <input name="name" value="${attr(endpoint.name || "")}" ${editing ? "readonly" : ""} required>
            </label>
            <label>Component
              <select name="component" required>
                ${(project?.components || []).map((component) => option(component.name, endpoint.component || "")).join("")}
              </select>
            </label>
            <label>Port
              <input name="port" type="number" min="1" max="65535" value="${attr(endpoint.port || "")}" required>
            </label>
            <label>Subdomain
              <input name="subdomain" value="${attr(endpoint.subdomain || "")}" placeholder="${attr(project?.name || "app")}">
            </label>
            <label>Host override
              <input name="host" value="${attr(endpoint.host || "")}" placeholder="optional full host">
            </label>
            <label>Path prefix
              <input name="path_prefix" value="${attr(endpoint.path_prefix || "")}" placeholder="/">
            </label>
            <label>Auth
              <select name="auth">
                ${option("none", endpoint.auth || "none")}
                ${option("sso", endpoint.auth || "none")}
              </select>
            </label>
            <label>Middlewares
              <input name="middlewares" value="${attr((endpoint.middlewares || []).join(", "))}" placeholder="comma separated">
            </label>
            <label>Healthcheck path
              <input name="healthcheck_path" value="${attr(endpoint.healthcheck_path || "")}" placeholder="/health">
            </label>
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">${editing ? "save" : "add"}</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderEnvVarModal(modal) {
    const project = projectDetail(modal.environment, modal.project);
    const value = modal.key ? (project?.env || {})[modal.key] : "";
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>${modal.key ? "Edit" : "Add"} env var</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="env-var">
            <label>Key
              <input name="key" value="${attr(modal.key || "")}" ${modal.key ? "readonly" : ""} required>
            </label>
            <label>Value
              <textarea name="value" rows="4" required>${attr(value || "")}</textarea>
            </label>
            <div class="modal-actions">
              ${modal.key ? `<button type="button" class="btn ghost" data-action="delete-env-var">delete</button>` : ""}
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">save</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderPolicyModal(modal) {
    const project = projectDetail(modal.environment, modal.project) || {};
    const mode = project.deploy_mode || "manual";
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>Deploy policy</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="policy">
            <label>Mode
              <select name="deploy_mode">
                ${option("manual", mode)}
                ${option("webhook_auto", mode)}
                ${option("webhook_gated", mode)}
              </select>
            </label>
            <label>Source
              <select name="deploy_source">
                ${option("", project.deploy_source || "")}
                ${option("branch", project.deploy_source || "")}
                ${option("tag", project.deploy_source || "")}
              </select>
            </label>
            <label>Pattern type
              <select name="deploy_pattern_type">
                ${option("", project.deploy_pattern_type || "")}
                ${option("exact", project.deploy_pattern_type || "")}
                ${option("regex", project.deploy_pattern_type || "")}
              </select>
            </label>
            <label>Pattern
              <input name="deploy_pattern" value="${attr(project.deploy_pattern || "")}" placeholder="dev or ^v[0-9]+$">
            </label>
            <p class="muted">Manual mode ignores source and pattern. Webhook modes require source, pattern type, and pattern.</p>
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">save policy</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderEnvironmentResourceModal(modal) {
    const config = modal.config || defaultResourceConfig(modal.resourceType || "postgres");
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>Add environment resource</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          <form data-form="environment-resource">
            <label>Name
              <input name="name" value="${attr(modal.name || "")}" placeholder="postgres-main" required>
            </label>
            <label>Type
              <select name="type">
                ${option("postgres", modal.resourceType || "postgres")}
                ${option("docker-volumes", modal.resourceType || "postgres")}
                ${option("file-secret", modal.resourceType || "postgres")}
                ${option("checkpoint-client", modal.resourceType || "postgres")}
                ${option("generic", modal.resourceType || "postgres")}
              </select>
            </label>
            <label>Config JSON
              <textarea name="config" rows="10" required>${attr(JSON.stringify(config, null, 2))}</textarea>
            </label>
            <div class="modal-actions">
              <button type="button" class="btn" data-action="close-modal">cancel</button>
              <button class="btn primary" type="submit">add resource</button>
            </div>
          </form>
        </section>
      </div>
    `;
  }

  function renderResourceBindingModal(modal) {
    const project = projectDetail(modal.environment, modal.project);
    const resources = project?.environment_resources || state.environmentResources[modal.environment] || [];
    const step = modal.step || 1;
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal wide" data-modal>
          <div class="modal-head">
            <h2>Resource binding wizard</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          <ol class="wizard-steps">
            <li class="${step === 1 ? "active" : "done"}"><span>1</span>configure</li>
            <li class="${step === 2 ? "active" : step > 2 ? "done" : ""}"><span>2</span>plan</li>
            <li class="${step === 3 ? "active" : ""}"><span>3</span>apply</li>
          </ol>
          ${modal.error ? `<p class="bad-text">${escapeHtml(modal.error)}</p>` : ""}
          ${step === 1 ? `
            <form data-form="resource-binding">
              <div class="wizard-layout">
                <div class="paper-card flat">
                  <h3>Binding</h3>
                  <label>Name
                    <input name="name" value="${attr(modal.name || "")}" placeholder="app-db" required>
                  </label>
                  <label>Resource
                    <select name="resource_name" required>
                      ${resources.map((resource) => option(resource.name, modal.resourceName || "")).join("")}
                    </select>
                  </label>
                  <label>Component
                    <select name="component">
                      ${option("", modal.component || "")}
                      ${(project?.components || []).map((component) => option(component.name, modal.component || "")).join("")}
                    </select>
                  </label>
                  <label>Config JSON
                    <textarea name="config" rows="7">${attr(JSON.stringify(modal.config || {}, null, 2))}</textarea>
                  </label>
                </div>
                <div class="paper-card flat">
                  <h3>Outputs and mounts</h3>
                  <label>Outputs
                    <textarea name="outputs" rows="5" placeholder="DATABASE_URL=...">${attr(formatEnvLines(modal.outputs || {}))}</textarea>
                  </label>
                  <label>Mounts JSON
                    <textarea name="mounts" rows="5" placeholder='[{"target":"/data"}]'>${attr(JSON.stringify(modal.mounts || [], null, 2))}</textarea>
                  </label>
                </div>
              </div>
              <div class="modal-actions">
                <button type="button" class="btn" data-action="close-modal">cancel</button>
                <button class="btn primary" type="submit">create and plan</button>
              </div>
            </form>
          ` : ""}
          ${step === 2 ? renderBindingPlanStep(modal, false) : ""}
          ${step === 3 ? renderBindingPlanStep(modal, true) : ""}
        </section>
      </div>
    `;
  }

  function renderBindingPlanStep(modal, applied) {
    return `
      <div class="grid two">
        <div class="paper-card flat">
          <h3>${applied ? "Apply result" : "Plan"}</h3>
          <pre class="log small">${escapeHtml(JSON.stringify(modal.plan || {}, null, 2))}</pre>
        </div>
        <div class="paper-card flat">
          <h3>Log</h3>
          <pre class="log small">${escapeHtml(modal.log || (applied ? "Applied." : "Review the plan before apply."))}</pre>
        </div>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn" data-action="close-modal">${applied ? "close" : "cancel"}</button>
        ${applied ? "" : `<button type="button" class="btn" data-action="apply-binding" data-dry-run="true">dry run apply</button><button type="button" class="btn primary" data-action="apply-binding">apply</button>`}
      </div>
    `;
  }

  function renderPlaceholderModal(modal) {
    const title = modal.title || "Edit";
    return `
      <div class="modal-backdrop" data-action="close-modal">
        <section class="modal" data-modal>
          <div class="modal-head">
            <h2>${escapeHtml(title)}</h2>
            <button class="icon-btn" data-action="close-modal">×</button>
          </div>
          <p>This flow will be implemented as a focused modal/drawer. Inline add forms are intentionally not used.</p>
          <div class="modal-actions">
            <button class="btn primary" data-action="close-modal">close</button>
          </div>
        </section>
      </div>
    `;
  }

  async function submitRuntime(form) {
    const modal = state.modal;
    const action = modal.runtimeAction;
    const payload = {
      dry_run: Boolean(form.elements.dry_run?.checked),
    };
    if (action === "deploy" && form.elements.ref?.value.trim()) payload.ref = form.elements.ref.value.trim();
    const endpoint = action === "deploy-candidate"
      ? "deploy-candidate"
      : action;
    try {
      const job = await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/${endpoint}`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.modal = null;
      state.toast = `Job #${job.id} started`;
      await loadAll();
      location.hash = `#/jobs/${job.id}`;
    } catch (error) {
      state.toast = error.message;
      render();
    }
  }

  async function reloadProjectAfterMutation(environment, project, message) {
    await loadProjectDetail(environment, project);
    const summary = await api(`/api/environments/${encode(environment)}/projects`);
    state.projects = state.projects
      .filter((item) => item.environment !== environment)
      .concat(summary.projects || [])
      .sort((left, right) => `${left.environment}/${left.name}`.localeCompare(`${right.environment}/${right.name}`));
    state.modal = null;
    state.toast = message;
    render();
  }

  async function reloadEnvironmentAfterMutation(environment, message) {
    const resources = await api(`/api/environments/${encode(environment)}/resources`);
    state.environmentResources[environment] = resources.resources || [];
    state.modal = null;
    state.toast = message;
    render();
  }

  function setModalError(error) {
    state.modal = { ...state.modal, error: error.message };
    render();
  }

  async function submitComponent(form) {
    const modal = state.modal;
    const name = form.elements.name.value.trim();
    const payload = {
      name,
      mode: form.elements.mode.value,
      compose_service: optional(form.elements.compose_service.value),
      build_context: optional(form.elements.build_context.value),
      dockerfile: optional(form.elements.dockerfile.value),
      image: optional(form.elements.image.value),
      command: optional(form.elements.command.value),
      port: optionalNumber(form.elements.port.value),
      env: parseEnvLines(form.elements.env.value || ""),
      shared_env_keys: form.elements.inherit_all_env.checked ? null : new FormData(form).getAll("shared_env_keys"),
    };
    const editing = Boolean(modal.name);
    const path = editing
      ? `/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/components/${encode(modal.name)}`
      : `/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/components`;
    await api(path, {
      method: editing ? "PATCH" : "POST",
      body: JSON.stringify(payload),
    });
    await reloadProjectAfterMutation(modal.environment, modal.project, `Component ${name} saved`);
  }

  async function submitEndpoint(form) {
    const modal = state.modal;
    const name = form.elements.name.value.trim();
    const payload = {
      name,
      component: form.elements.component.value,
      port: Number(form.elements.port.value),
      host: optional(form.elements.host.value),
      subdomain: optional(form.elements.subdomain.value),
      path_prefix: optional(form.elements.path_prefix.value),
      auth: form.elements.auth.value,
      middlewares: splitList(form.elements.middlewares.value),
      healthcheck_path: optional(form.elements.healthcheck_path.value),
    };
    const editing = Boolean(modal.name);
    const path = editing
      ? `/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/endpoints/${encode(modal.name)}`
      : `/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/endpoints`;
    await api(path, {
      method: editing ? "PATCH" : "POST",
      body: JSON.stringify(payload),
    });
    await reloadProjectAfterMutation(modal.environment, modal.project, `Endpoint ${name} saved`);
  }

  async function submitEnvVar(form) {
    const modal = state.modal;
    const key = form.elements.key.value.trim();
    await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/env`, {
      method: "POST",
      body: JSON.stringify({
        key,
        value: form.elements.value.value,
      }),
    });
    await reloadProjectAfterMutation(modal.environment, modal.project, `Env var ${key} saved`);
  }

  async function deleteEnvVar() {
    const modal = state.modal;
    if (!modal?.key) return;
    await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/env/${encode(modal.key)}`, {
      method: "DELETE",
    });
    await reloadProjectAfterMutation(modal.environment, modal.project, `Env var ${modal.key} deleted`);
  }

  async function submitPolicy(form) {
    const modal = state.modal;
    const mode = form.elements.deploy_mode.value;
    const payload = {
      deploy_mode: mode,
      deploy_source: mode === "manual" ? null : optional(form.elements.deploy_source.value),
      deploy_pattern: mode === "manual" ? null : optional(form.elements.deploy_pattern.value),
      deploy_pattern_type: mode === "manual" ? null : optional(form.elements.deploy_pattern_type.value),
    };
    await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    await reloadProjectAfterMutation(modal.environment, modal.project, "Deploy policy saved");
  }

  async function submitEnvironmentResource(form) {
    const modal = state.modal;
    const payload = {
      name: form.elements.name.value.trim(),
      type: form.elements.type.value,
      config: parseJson(form.elements.config.value, {}),
    };
    await api(`/api/environments/${encode(modal.environment)}/resources`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    await reloadEnvironmentAfterMutation(modal.environment, `Resource ${payload.name} added`);
  }

  async function submitResourceBinding(form) {
    const modal = state.modal;
    const payload = {
      name: form.elements.name.value.trim(),
      resource_name: form.elements.resource_name.value,
      component: optional(form.elements.component.value),
      config: parseJson(form.elements.config.value, {}),
      outputs: parseEnvLines(form.elements.outputs.value || ""),
      mounts: parseJson(form.elements.mounts.value, []),
    };
    await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/resource-bindings`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const plan = await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/resource-bindings/${encode(payload.name)}/plan`);
    state.modal = {
      type: "resource-binding",
      environment: modal.environment,
      project: modal.project,
      name: payload.name,
      step: 2,
      plan: plan.plan,
      log: "",
    };
    await loadProjectDetail(modal.environment, modal.project);
    render();
  }

  async function applyResourceBinding(dryRun) {
    const modal = state.modal;
    const result = await api(`/api/environments/${encode(modal.environment)}/projects/${encode(modal.project)}/resource-bindings/${encode(modal.name)}/apply`, {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
    });
    state.modal = {
      ...modal,
      step: 3,
      plan: result.plan,
      log: result.log,
    };
    await loadProjectDetail(modal.environment, modal.project);
    render();
  }

  async function submitAddProjectWizard(form) {
    updateAddProjectDraftFromForm(form);
    const draft = state.modal.draft || {};
    const environment = draft.environment;
    const payload = {
      name: draft.name,
      source_type: draft.source_type || "git",
      default_ref: optional(draft.default_ref),
      compose_files: splitList(draft.compose_files || "docker-compose.yml"),
      deploy_mode: draft.deploy_mode || "manual",
      deploy_source: (draft.deploy_mode || "manual") === "manual" ? null : optional(draft.deploy_source),
      deploy_pattern: (draft.deploy_mode || "manual") === "manual" ? null : optional(draft.deploy_pattern),
      deploy_pattern_type: (draft.deploy_mode || "manual") === "manual" ? null : optional(draft.deploy_pattern_type),
    };
    if (payload.source_type === "git") payload.git_url = draft.source;
    else payload.path = draft.source;
    await api(`/api/environments/${encode(environment)}/projects`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    for (const row of draft.components || []) {
      const { name, mode, compose_service, build_context, dockerfile, image, port } = row;
      await api(`/api/environments/${encode(environment)}/projects/${encode(payload.name)}/components`, {
        method: "POST",
        body: JSON.stringify({
          name,
          mode: mode || "compose",
          compose_service: mode === "compose" ? optional(compose_service) || name : null,
          build_context: mode === "build" ? optional(build_context) : null,
          dockerfile: mode === "build" ? optional(dockerfile) : null,
          image: mode === "image" ? optional(image) : null,
          port: optionalNumber(port),
          env: {},
        }),
      });
    }
    for (const row of draft.endpoints || []) {
      const { name, component, port, subdomain, auth, healthcheck_path } = row;
      await api(`/api/environments/${encode(environment)}/projects/${encode(payload.name)}/endpoints`, {
        method: "POST",
        body: JSON.stringify({
          name,
          component,
          port: Number(port),
          subdomain: optional(subdomain),
          auth: auth || "none",
          healthcheck_path: optional(healthcheck_path),
          middlewares: [],
        }),
      });
    }
    for (const { key, value } of draft.env || []) {
      await api(`/api/environments/${encode(environment)}/projects/${encode(payload.name)}/env`, {
        method: "POST",
        body: JSON.stringify({ key, value }),
      });
    }
    state.modal = null;
    state.toast = `Project ${environment}/${payload.name} created`;
    await loadAll();
    location.hash = `#/project/${encode(environment)}/${encode(payload.name)}/overview`;
  }

  async function openLogs(environment, project) {
    state.modal = { type: "logs", environment, project, loading: true };
    render();
    try {
      const result = await api(`/api/environments/${encode(environment)}/projects/${encode(project)}/logs?tail=500`);
      state.modal = { type: "logs", environment, project, output: result.log || result.stdout || JSON.stringify(result, null, 2) };
    } catch (error) {
      state.modal = { type: "logs", environment, project, output: error.message };
    }
    render();
  }

  async function openPreview(environment, project) {
    state.modal = { type: "preview", environment, project, loading: true };
    render();
    try {
      const preview = await api(`/api/environments/${encode(environment)}/projects/${encode(project)}/preview`);
      state.modal = { type: "preview", environment, project, preview };
    } catch (error) {
      state.modal = { type: "preview", environment, project, error: error.message };
    }
    render();
  }

  function openPlaceholder(title) {
    state.modal = { type: "placeholder", title };
    render();
  }

  document.addEventListener("click", (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "toggle-env") {
      const env = target.dataset.env;
      state.openEnvironments[env] = state.openEnvironments[env] === false;
      localStorage.setItem("deployer-open-envs", JSON.stringify(state.openEnvironments));
      render();
      return;
    }
    if (action === "refresh") {
      loadAll();
      return;
    }
    if (action === "toggle-theme") {
      state.theme = state.theme === "dark" ? "light" : "dark";
      localStorage.setItem("deployer-theme", state.theme);
      document.documentElement.dataset.theme = state.theme;
      render();
      return;
    }
    if (action === "runtime-action") {
      state.modal = {
        type: "runtime",
        runtimeAction: target.dataset.runtimeAction,
        environment: target.dataset.env,
        project: target.dataset.project,
      };
      render();
      return;
    }
    if (action === "open-logs") {
      openLogs(target.dataset.env, target.dataset.project);
      return;
    }
    if (action === "open-preview") {
      openPreview(target.dataset.env, target.dataset.project);
      return;
    }
    if (action === "open-add-project") {
      state.modal = { type: "add-project", environment: target.dataset.env || "", step: 1, draft: { environment: target.dataset.env || "" } };
      render();
      return;
    }
    if (action === "open-component-modal") {
      state.modal = {
        type: "component",
        environment: target.dataset.env,
        project: target.dataset.project,
        name: target.dataset.name || "",
      };
      render();
      return;
    }
    if (action === "open-endpoint-modal") {
      state.modal = {
        type: "endpoint",
        environment: target.dataset.env,
        project: target.dataset.project,
        name: target.dataset.name || "",
      };
      render();
      return;
    }
    if (action === "open-env-modal") {
      state.modal = {
        type: "env-var",
        environment: target.dataset.env,
        project: target.dataset.project,
        key: target.dataset.key || "",
      };
      render();
      return;
    }
    if (action === "open-policy-modal") {
      state.modal = {
        type: "policy",
        environment: target.dataset.env,
        project: target.dataset.project,
      };
      render();
      return;
    }
    if (action === "open-resource-modal") {
      state.modal = {
        type: "environment-resource",
        environment: target.dataset.env,
        resourceType: "postgres",
      };
      render();
      return;
    }
    if (action === "open-binding-modal") {
      state.modal = {
        type: "resource-binding",
        environment: target.dataset.env,
        project: target.dataset.project,
        step: 1,
      };
      render();
      return;
    }
    if (action === "load-job") {
      loadJobDetail(Number(target.dataset.job));
      return;
    }
    if (action === "delete-env-var") {
      deleteEnvVar().catch(setModalError);
      return;
    }
    if (action === "wizard-add-row" || action === "wizard-remove-row") {
      updateAddProjectDraftFromForm(target.closest("form"));
      const draft = state.modal.draft;
      const group = target.dataset.group;
      const rows = draft[group] ||= [];
      if (action === "wizard-remove-row") {
        rows.splice(Number(target.dataset.index), 1);
      } else if (group === "components") {
        rows.push({ name: rows.length ? "" : "app", mode: "compose" });
      } else if (group === "endpoints") {
        const [component] = draft.components;
        rows.push({
          name: rows.length ? "" : "web",
          component: draft.components.length === 1 ? component.name : "",
          port: draft.components.length === 1 ? component.port : "",
          subdomain: draft.name,
          auth: "sso",
        });
      } else {
        rows.push({ key: "", value: "" });
      }
      render();
      return;
    }
    if (action === "wizard-next") {
      const form = target.closest("form");
      if (!form.reportValidity()) return;
      updateAddProjectDraftFromForm(form);
      const { step } = state.modal;
      state.modal = { ...state.modal, error: "", step: Math.min(7, step + 1) };
      render();
      return;
    }
    if (action === "wizard-back") {
      const form = target.closest("form");
      updateAddProjectDraftFromForm(form);
      state.modal = { ...state.modal, step: Math.max(1, (state.modal.step || 1) - 1) };
      render();
      return;
    }
    if (action === "apply-binding") {
      applyResourceBinding(target.dataset.dryRun === "true").catch(setModalError);
      return;
    }
    if (action === "close-modal") {
      if (event.target.closest("[data-modal]") && target.classList.contains("modal-backdrop")) return;
      state.modal = null;
      render();
      return;
    }
    if (action.startsWith("open-")) {
      openPlaceholder(target.textContent.trim() || "Edit");
    }
  });

  document.addEventListener("change", (event) => {
    const field = event.target;
    const form = field.closest('form[data-form="add-project-wizard"]');
    if (!form) return;
    if (/^components\.\d+\.mode$/.test(field.name)) {
      updateAddProjectDraftFromForm(form);
      render();
    }
    if (/^endpoints\.\d+\.component$/.test(field.name)) {
      const port = form.elements.namedItem(field.name.replace(/\.component$/, ".port"));
      const component = state.modal.draft.components.find(({ name }) => name === field.value);
      if (!port.value && component?.port) port.value = component.port;
    }
  });

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    event.preventDefault();
    if (form.dataset.form === "runtime") {
      submitRuntime(form);
      return;
    }
    if (form.dataset.form === "component") {
      submitComponent(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "endpoint") {
      submitEndpoint(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "env-var") {
      submitEnvVar(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "policy") {
      submitPolicy(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "environment-resource") {
      submitEnvironmentResource(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "resource-binding") {
      submitResourceBinding(form).catch(setModalError);
      return;
    }
    if (form.dataset.form === "add-project-wizard") {
      if (state.modal.step !== 7) {
        form.querySelector('[data-action="wizard-next"]').click();
        return;
      }
      submitAddProjectWizard(form).catch(setModalError);
    }
  });

  window.addEventListener("hashchange", async () => {
    state.route = parseRoute();
    await hydrateCurrentRoute();
  });

  loadAll();
})();
