const state = {
  screen: location.pathname === "/lab" ? "lab" : "reports",
  status: null,
  product: null,
  detail: null,
  run: null,
  tab: "overview",
  poll: null,
};

const $ = (id) => document.getElementById(id);

function themeInit() {
  const saved = localStorage.getItem("dh-theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  $("themeLabel").textContent = saved === "dark" ? "Light" : "Dark";
  $("themeIcon").textContent = saved === "dark" ? "☀️" : "🌙";
}
$("btnTheme").onclick = () => {
  const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
  localStorage.setItem("dh-theme", next);
  themeInit();
};

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3200);
}

function fmt(ts) {
  if (!ts) return "n/a";
  try {
    return new Date(ts).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST";
  } catch { return ts; }
}

function pill(text, kind) {
  return `<span class="pill ${kind || ""}">${text}</span>`;
}

async function api(path, opts) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.reason || res.statusText);
  return data;
}

function renderKpis(status) {
  const llm = status.llm || {};
  const primary = llm.primary || {};
  const lastPub = status.last_publish;
  $("kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Reports</div><div class="kpi-num">${status.products.length}</div><div class="kpi-sub">Food and Port Pulse on this PC</div></div>
    <div class="kpi-card"><div class="kpi-label">LLM</div><div class="kpi-num">${primary.reachable ? "Ready" : "Offline"}</div><div class="kpi-sub">${primary.model || "LM Studio"} · ${fmt(primary.checked_at)}</div></div>
    <div class="kpi-card"><div class="kpi-label">Last publish</div><div class="kpi-num">${lastPub ? lastPub.status : "None"}</div><div class="kpi-sub">${lastPub ? fmt(lastPub.finished_at || lastPub.started_at) : "Nothing published from the harness yet"}</div></div>
    <div class="kpi-card"><div class="kpi-label">Harness started</div><div class="kpi-num">${fmt(status.started_at).split(",")[1] || "now"}</div><div class="kpi-sub">${fmt(status.now)}</div></div>
  `;
  const answers = [];
  answers.push(pill(primary.reachable ? "LM Studio reachable" : "LM Studio not reachable", primary.reachable ? "ok" : "warn"));
  answers.push(pill((llm.fallback && llm.fallback.configured) ? "Groq fallback configured" : "Groq key not set", llm.fallback && llm.fallback.configured ? "ok" : "stale"));
  answers.push(pill(lastPub ? `Last publish ${lastPub.status} · ${fmt(lastPub.finished_at)}` : "Never published from this harness", lastPub && lastPub.status === "ok" ? "ok" : "warn"));
  for (const p of status.products) {
    const latest = p.latest;
    answers.push(pill(`${p.short_name}: ${latest ? latest.status : "no run yet"} · next ${p.next_run_at ? fmt(p.next_run_at) : "schedule off"}`, latest && latest.status === "ok" ? "ok" : "warn"));
    if (p.last_skip) answers.push(pill(`${p.short_name} skipped ${fmt(p.last_skip.due_at)}`, "stale"));
  }
  $("answers").innerHTML = answers.join("");
}

function reportCard(p) {
  const latest = p.latest;
  const why = latest
    ? (latest.status === "ok"
      ? `Last run ${fmt(latest.finished_at)} finished cleanly in ${latest.elapsed_s || "n/a"}s. Approval: ${latest.approval_status}.`
      : `Last run ${fmt(latest.finished_at || latest.started_at)} ended as ${latest.status}. ${latest.error || "Open the report for the failed checks."}`)
    : "No run yet. Press Run now to build today's brief on this PC.";
  return `<article class="card">
    <div class="spread">
      <div>
        <h2>${p.name}</h2>
        <div class="muted">${p.short_name} · schedule ${p.config.schedule_enabled ? p.config.schedule_time + " IST" : "off"}</div>
      </div>
      ${pill(latest ? latest.status : "idle", latest && latest.status === "ok" ? "ok" : "warn")}
    </div>
    <div class="why">${why}${p.last_skip ? " Last skip: " + p.last_skip.reason + " at " + fmt(p.last_skip.recorded_at) : ""}</div>
    <div class="row" style="margin-top:12px">
      <button class="btn btn-primary" data-run="${p.id}">Run now</button>
      <button class="btn btn-ghost" data-open="${p.id}">Open report</button>
    </div>
  </article>`;
}

function renderReports() {
  const status = state.status;
  $("app").innerHTML = `
    <div class="spread"><h2 class="font-head" style="margin:0">Reports</h2><span class="muted">Every answer is on this page: last run, next run, LLM, freshness, publish.</span></div>
    <div class="report-grid" style="margin-top:12px">${status.products.map(reportCard).join("")}</div>
  `;
  $("app").querySelectorAll("[data-open]").forEach((btn) => btn.onclick = () => openProduct(btn.dataset.open));
  $("app").querySelectorAll("[data-run]").forEach((btn) => btn.onclick = () => runNow(btn.dataset.run));
}

function sectionTable(run) {
  const checks = ((run.validation || {}).checks || []);
  const failed = checks.filter((c) => !c.ok);
  return `
    <div class="section"><h3>Validation · ${(run.validation || {}).n_checks || 0} checks, ${(run.validation || {}).n_failed || 0} failed</h3>
      ${failed.length ? failed.map((c) => `<div class="why">${c.name}${c.detail ? " — " + c.detail : ""}</div>`).join("") : `<div class="why">Every check passed. Publish still waits for Approve unless auto-publish is on.</div>`}
    </div>
    <div class="section"><h3>Source freshness</h3>
      <table class="data"><thead><tr><th>Source</th><th>State</th><th>Last updated</th><th>Why</th></tr></thead>
      <tbody>${(run.freshness || []).map((r) => `<tr><td>${r.source}</td><td>${pill(r.state, r.state === "live" ? "ok" : r.state === "off" ? "" : "stale")}</td><td>${r.last_updated}</td><td>${r.why || ""}</td></tr>`).join("")}</tbody></table>
    </div>
    <div class="section"><h3>Who wrote each section</h3>
      <table class="data"><thead><tr><th>Section</th><th>Writer</th><th>Detail</th></tr></thead>
      <tbody>${(run.commentary_sections || []).map((r) => `<tr><td>${r.section}</td><td>${pill(r.writer, r.writer === "llm" ? "ok" : "warn")}</td><td>${r.detail}</td></tr>`).join("")}</tbody></table>
    </div>
  `;
}

function renderDetail() {
  const d = state.detail;
  const run = state.run || (d.runs && d.runs[0]) || null;
  const cfg = d.config;
  $("app").innerHTML = `
    <div class="spread">
      <div>
        <button class="btn btn-ghost" id="btnBack">← All reports</button>
        <h2 class="font-head" style="margin:10px 0 4px">${d.meta.name}</h2>
        <div class="muted">Next scheduled run: ${d.next_run_at ? fmt(d.next_run_at) : "schedule off"} · Last publish: ${d.last_publish ? fmt(d.last_publish.finished_at) + " · " + d.last_publish.status : "never"}</div>
      </div>
      <div class="row">
        <button class="btn btn-primary" id="btnRun">Run now</button>
      </div>
    </div>
    <div class="why">${(d.llm.primary && d.llm.primary.reachable) ? "LM Studio is reachable." : "LM Studio is not reachable. Commentary uses Groq if a key is set, otherwise the deterministic fallback."}</div>
    <div id="progressBox"></div>
    <div class="tabs">
      ${["overview", "preview", "history", "config"].map((t) => `<button class="tab ${state.tab === t ? "active" : ""}" data-tab="${t}">${t}</button>`).join("")}
    </div>
    <div id="tabBody"></div>
  `;
  $("btnBack").onclick = () => { state.product = null; state.detail = null; state.run = null; render(); };
  $("btnRun").onclick = () => runNow(d.id);
  $("app").querySelectorAll("[data-tab]").forEach((btn) => btn.onclick = () => { state.tab = btn.dataset.tab; renderDetail(); });
  const body = $("tabBody");
  if (!run && state.tab !== "config") {
    body.innerHTML = `<div class="placeholder"><h3>No run yet</h3><p>Press Run now. The harness will fetch sources, compute every metric in Python, then write commentary only if the LLM stays grounded.</p></div>`;
    return;
  }
  if (state.tab === "overview") {
    body.innerHTML = `
      <div class="card">
        <div class="spread"><strong>${run.headline || "Headline pending"}</strong>${pill(run.status, run.status === "ok" ? "ok" : "err")}</div>
        <p>${run.layman_summary || ""}</p>
        <div class="muted">Started ${fmt(run.started_at)} · finished ${fmt(run.finished_at)} · ${run.elapsed_s || "n/a"}s · trigger ${run.trigger} · approval ${run.approval_status}${run.reject_reason ? " · reject reason: " + run.reject_reason : ""}</div>
        <div class="why">${run.publish_gate.reason}</div>
        <div class="row" style="margin-top:12px">
          <button class="btn btn-ghost" id="btnApprove" ${run.status === "ok" ? "" : "disabled"}>Approve</button>
          <button class="btn btn-ghost" id="btnReject">Reject</button>
          <button class="btn btn-primary" id="btnPublish" ${run.publish_gate.ok ? "" : "disabled"}>Publish now</button>
        </div>
      </div>
      ${sectionTable(run)}
      <div class="section"><h3>Logs</h3><div class="log">${(run.log || "Logs appear after the run writes them.").replace(/[<>]/g, "")}</div></div>
    `;
    $("btnApprove").onclick = async () => { await api(`/api/runs/${run.id}/approve`, { method: "POST", body: "{}" }); toast("Approved. Publish now is unlocked."); await openRun(run.id); };
    $("btnReject").onclick = async () => {
      const reason = prompt("Why reject this run? The reason is saved with the history.") || "";
      await api(`/api/runs/${run.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) });
      toast("Rejected. It will not be published.");
      await openRun(run.id);
    };
    $("btnPublish").onclick = async () => {
      try {
        const result = await api(`/api/runs/${run.id}/publish`, { method: "POST", body: JSON.stringify({}) });
        toast(`Published. ${result.url}`);
      } catch (err) {
        toast(err.message);
      }
      await openRun(run.id);
    };
  } else if (state.tab === "preview") {
    body.innerHTML = `<iframe class="preview" title="Report preview" src="/preview/${run.product}/${run.run_date}/report.html"></iframe>`;
  } else if (state.tab === "history") {
    body.innerHTML = `<div class="card">${(d.runs || []).map((r) => `<div class="history-item" data-runid="${r.id}"><strong>${r.run_date}</strong> · ${r.status} · ${r.approval_status} · ${fmt(r.started_at)}<div class="muted">${r.headline || r.error || "No headline"}</div></div>`).join("") || "No history yet."}
      <h3>Schedule events</h3>
      ${(d.events || []).map((e) => `<div class="why">${e.outcome} · due ${fmt(e.due_at)} · recorded ${fmt(e.recorded_at)} · ${e.reason}</div>`).join("") || "<div class='muted'>No schedule events yet.</div>"}
    </div>`;
    body.querySelectorAll("[data-runid]").forEach((el) => el.onclick = () => openRun(Number(el.dataset.runid)));
  } else {
    body.innerHTML = `<div class="card">
      <h3>Sources</h3>
      ${d.sources.map((s) => `<label class="toggle-row"><span>${s.label}</span><span class="switch"><input type="checkbox" data-source="${s.id}" ${cfg.sources[s.id] !== false ? "checked" : ""}><span class="slider"></span></span></label>`).join("")}
      <div class="field"><label>Schedule time (IST)</label><input id="cfgTime" value="${cfg.schedule_time}"></div>
      <label class="toggle-row"><span>Schedule enabled</span><span class="switch"><input type="checkbox" id="cfgSched" ${cfg.schedule_enabled ? "checked" : ""}><span class="slider"></span></span></label>
      <label class="toggle-row"><span>Auto-publish when validation passes</span><span class="switch"><input type="checkbox" id="cfgAuto" ${cfg.auto_publish ? "checked" : ""}><span class="slider"></span></span></label>
      <label class="toggle-row"><span>Offline fixtures (this environment)</span><span class="switch"><input type="checkbox" id="cfgOff" ${cfg.offline ? "checked" : ""}><span class="slider"></span></span></label>
      <div class="field"><label>LLM provider</label><select id="cfgProv"><option value="lmstudio">LM Studio</option><option value="groq">Groq</option></select></div>
      <div class="field"><label>LLM base URL</label><input id="cfgUrl" value="${cfg.llm_base_url}"></div>
      <div class="field"><label>LLM model</label><input id="cfgModel" value="${cfg.llm_model}"></div>
      <label class="toggle-row"><span>Groq fallback</span><span class="switch"><input type="checkbox" id="cfgFb" ${cfg.llm_fallback_enabled ? "checked" : ""}><span class="slider"></span></span></label>
      <button class="btn btn-primary" id="btnSave">Save configuration</button>
      <div class="why">Saved on this PC in data/harness/harness.sqlite. The next run uses these settings.</div>
    </div>`;
    $("cfgProv").value = cfg.llm_provider;
    $("btnSave").onclick = async () => {
      const sources = {};
      body.querySelectorAll("[data-source]").forEach((el) => { sources[el.dataset.source] = el.checked; });
      await api(`/api/reports/${d.id}/config`, { method: "PUT", body: JSON.stringify({
        sources,
        schedule_time: $("cfgTime").value,
        schedule_enabled: $("cfgSched").checked,
        auto_publish: $("cfgAuto").checked,
        offline: $("cfgOff").checked,
        llm_provider: $("cfgProv").value,
        llm_base_url: $("cfgUrl").value,
        llm_model: $("cfgModel").value,
        llm_fallback_enabled: $("cfgFb").checked,
      }) });
      toast("Configuration saved.");
      await openProduct(d.id);
    };
  }
}

function renderLab() {
  $("app").innerHTML = `<div class="placeholder">
    <h2>Lab · coming next</h2>
    <p>This screen will let you pick sources, write an open prompt, then normalize, backtest, and draft a report. It is not built in v1.</p>
    <div class="why">${state.status.placeholders.lab}</div>
  </div>`;
}

function render() {
  document.querySelectorAll(".bottom-nav button").forEach((btn) => btn.classList.toggle("active", btn.dataset.screen === state.screen));
  if (state.screen === "lab") return renderLab();
  if (state.screen === "catalogue") { location.href = "/catalogue"; return; }
  if (state.product && state.detail) return renderDetail();
  renderReports();
}

async function refresh() {
  state.status = await api("/api/status");
  renderKpis(state.status);
  if (state.product) await openProduct(state.product, true);
  else render();
}

async function openProduct(id, keepTab) {
  state.product = id;
  state.screen = "reports";
  state.detail = await api(`/api/reports/${id}`);
  if (!keepTab) state.tab = "overview";
  const latest = state.detail.runs && state.detail.runs[0];
  if (latest) await openRun(latest.id, true);
  else { state.run = null; render(); }
}

async function openRun(id, silent) {
  state.run = await api(`/api/runs/${id}`);
  if (!silent) state.tab = "overview";
  render();
}

async function runNow(product) {
  const started = await api(`/api/reports/${product}/run`, { method: "POST", body: "{}" });
  toast("Run started. Progress stays on this screen.");
  state.product = product;
  await openProduct(product);
  watch(started.run_id);
}

function watch(runId) {
  if (state.poll) clearInterval(state.poll);
  state.poll = setInterval(async () => {
    const snap = await api(`/api/runs/${runId}/progress`);
    const box = $("progressBox");
    if (box) {
      box.innerHTML = `<div class="card"><strong>${snap.message || "Running"}</strong><div class="progress"><span style="width:${snap.pct || 8}%"></span></div><div class="muted">${snap.stage || ""} · ${snap.pct || 0}%</div></div>`;
    }
    if (snap.done) {
      clearInterval(state.poll);
      state.poll = null;
      await openRun(runId);
      await refresh();
    }
  }, 800);
}

document.querySelectorAll(".bottom-nav button").forEach((btn) => {
  btn.onclick = () => {
    state.screen = btn.dataset.screen;
    if (state.screen !== "reports") { state.product = null; }
    render();
  };
});

themeInit();
refresh().catch((err) => { $("app").innerHTML = `<div class="placeholder"><h2>Harness could not load</h2><p>${err.message}</p></div>`; });
setInterval(() => refresh().catch(() => {}), 15000);
