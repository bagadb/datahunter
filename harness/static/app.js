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

function esc(value) {
  return String(value ?? "n/a").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
}

function num(value) {
  return value === null || value === undefined || value === "" ? "n/a" : esc(value);
}

function panel(title, body, open) {
  return `<details class="panel" ${open ? "open" : ""}><summary>${title}</summary><div class="panel-body">${body}</div></details>`;
}

function desktopOpen() {
  return window.matchMedia("(min-width: 681px)").matches;
}

function renderKpis(status) {
  const llm = status.llm || {};
  const primary = llm.primary || {};
  const lastPub = status.last_publish;
  $("kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Reports</div><div class="kpi-num">${status.products.length}</div><div class="kpi-sub">food_intelligence · trade_intelligence</div></div>
    <div class="kpi-card"><div class="kpi-label">LM Studio</div><div class="kpi-num">${primary.reachable ? "up" : "down"}</div><div class="kpi-sub">${esc(primary.model)} · ${num(primary.latency_ms)} ms</div></div>
    <div class="kpi-card"><div class="kpi-label">Last publish</div><div class="kpi-num">${lastPub ? esc(lastPub.status) : "none"}</div><div class="kpi-sub">${lastPub ? esc(lastPub.commit_sha || "no sha") : "no publish rows"}</div></div>
    <div class="kpi-card"><div class="kpi-label">Heartbeat</div><div class="kpi-num">${fmt(status.heartbeat || status.started_at).split(",")[1] || "now"}</div><div class="kpi-sub">${fmt(status.now)}</div></div>
  `;
  $("answers").innerHTML = [
    pill(`lmstudio ${primary.reachable ? "HTTP " + (primary.status_code || 200) : "unreachable"} · loaded=${primary.model_loaded ? "yes" : "no"} · ctx=${num(primary.context_size)}`, primary.reachable ? "ok" : "warn"),
    pill(`groq configured=${llm.fallback && llm.fallback.configured ? "yes" : "no"}`, llm.fallback && llm.fallback.configured ? "ok" : "stale"),
  ].join("");
}

function systemTables(status) {
  const llm = status.llm || {};
  const p = llm.primary || {};
  const fb = llm.fallback || {};
  const llmTable = `<div class="table-wrap"><table class="data"><thead><tr><th>Provider</th><th>Base URL</th><th>Model</th><th>Loaded</th><th>Context</th><th class="num">Probe ms</th><th>HTTP</th><th>Checked</th><th>Error</th></tr></thead><tbody>
    <tr><td>lmstudio</td><td class="mono">${esc(p.base_url)}</td><td>${esc(p.model)}</td><td>${p.model_loaded ? "yes" : "no"}</td><td>${num(p.context_size)}</td><td class="num">${num(p.latency_ms)}</td><td>${num(p.status_code)}</td><td>${fmt(p.checked_at)}</td><td>${esc(p.error || "")}</td></tr>
    <tr><td>groq</td><td class="mono">${esc(fb.base_url)}</td><td>${esc(fb.model)}</td><td>${fb.configured ? "key set" : "no key"}</td><td>n/a</td><td class="num">${num(fb.latency_ms)}</td><td>${num(fb.status_code)}</td><td>${fmt(fb.checked_at)}</td><td>${esc(fb.error || "")}</td></tr>
  </tbody></table></div>`;
  const sched = (status.products || []).map((prod) => {
    const last = (prod.latest) || {};
    return `<tr><td>${esc(prod.id)}</td><td>${prod.config.schedule_enabled ? esc(prod.config.schedule_time) + " IST" : "off"}</td><td>${prod.next_run_at ? fmt(prod.next_run_at) : "n/a"}</td><td>${esc(last.status || "none")}</td><td>${prod.last_skip ? fmt(prod.last_skip.recorded_at) : "n/a"}</td><td>${prod.last_skip ? esc(prod.last_skip.reason) : ""}</td></tr>`;
  }).join("");
  const events = (status.schedule_events || []).map((e) => `<tr><td>${esc(e.product)}</td><td>${esc(e.outcome)}</td><td>${fmt(e.due_at)}</td><td>${fmt(e.recorded_at)}</td><td>${esc(e.reason)}</td></tr>`).join("");
  const pubs = (status.publishes || []).map((e) => `<tr><td>${esc(e.product)}</td><td>${esc(e.run_date)}</td><td>${esc(e.status)}</td><td class="mono">${esc(e.commit_sha || "n/a")}</td><td>${fmt(e.finished_at || e.started_at)}</td><td>${esc(e.detail || "")}</td></tr>`).join("");
  return `
    ${panel("LM Studio / Groq health", llmTable, true)}
    ${panel("Scheduler", `<div class="table-wrap"><table class="data"><thead><tr><th>Product</th><th>Schedule</th><th>Next run</th><th>Last run</th><th>Last skip</th><th>Skip reason</th></tr></thead><tbody>${sched}</tbody></table></div>
      <div class="table-wrap" style="margin-top:8px"><table class="data"><thead><tr><th>Product</th><th>Outcome</th><th>Due</th><th>Recorded</th><th>Reason</th></tr></thead><tbody>${events || "<tr><td colspan='5'>No schedule events</td></tr>"}</tbody></table></div>`, desktopOpen())}
    ${panel("Publish history", `<div class="table-wrap"><table class="data"><thead><tr><th>Product</th><th>Run date</th><th>Result</th><th>Commit</th><th>Time</th><th>Detail</th></tr></thead><tbody>${pubs || "<tr><td colspan='6'>No publish attempts</td></tr>"}</tbody></table></div>`, desktopOpen())}
  `;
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
    <div class="spread"><h2 class="font-head" style="margin:0">Reports</h2><span class="muted mono">GET /api/status · ${fmt(status.now)}</span></div>
    <div class="report-grid" style="margin-top:12px">${status.products.map(reportCard).join("")}</div>
    ${systemTables(status)}
  `;
  $("app").querySelectorAll("[data-open]").forEach((btn) => btn.onclick = () => openProduct(btn.dataset.open));
  $("app").querySelectorAll("[data-run]").forEach((btn) => btn.onclick = () => runNow(btn.dataset.run));
}

function stageTable(run) {
  const stages = ((run.telemetry || {}).stages) || {};
  const keys = [["fetch_s", "fetch"], ["compute_s", "compute"], ["validate_s", "validate"], ["llm_s", "LLM"], ["render_s", "render"]];
  if (!Object.keys(stages).length) return `<div class="muted">Stage timings were not recorded for this run. Re-run to capture fetch / compute / validate / LLM / render.</div>`;
  return `<div class="table-wrap"><table class="data"><thead><tr>${keys.map((k) => `<th class="num">${k[1]}</th>`).join("")}<th class="num">total s</th></tr></thead>
    <tbody><tr>${keys.map((k) => `<td class="num">${num(stages[k[0]])}</td>`).join("")}<td class="num">${num(run.elapsed_s)}</td></tr></tbody></table></div>`;
}

function sourceTable(run) {
  const stats = ((run.telemetry || {}).sources) || [];
  const fresh = run.freshness_raw || {};
  if (!stats.length) {
    return `<div class="table-wrap"><table class="data"><thead><tr><th>Source</th><th>State</th><th>Data date</th><th>Fetch time</th></tr></thead><tbody>
      ${(run.freshness || []).map((r) => `<tr><td>${esc(r.source)}</td><td>${esc(r.state)}</td><td>${esc(r.last_updated)}</td><td>${esc(r.fetched_at || "n/a")}</td></tr>`).join("")}
    </tbody></table></div>`;
  }
  return `<div class="table-wrap"><table class="data"><thead><tr><th>Source</th><th>Mode counts</th><th>HTTP</th><th class="num">Req</th><th class="num">Retry</th><th class="num">429</th><th class="num">Bytes</th><th class="num">Latency ms</th><th>Data date</th><th>Fetched</th></tr></thead><tbody>
    ${stats.map((s) => {
      const f = fresh[s.source] || {};
      const modes = Object.entries(s.modes || {}).map(([k, v]) => `${k}:${v}`).join(" ");
      const http = Object.entries(s.statuses || {}).map(([k, v]) => `${k}×${v}`).join(" ") || "n/a";
      return `<tr><td>${esc(s.source)}</td><td class="mono">${esc(modes)}</td><td class="mono">${esc(http)}</td><td class="num">${num(s.requests)}</td><td class="num">${num(s.retries)}</td><td class="num">${num(s.http_429)}</td><td class="num">${num(s.bytes)}</td><td class="num">${num(s.latency_ms_avg)}</td><td>${esc(f.last_updated || "n/a")}</td><td>${esc(s.fetched_at || f.fetched_at || "n/a")}</td></tr>`;
    }).join("")}
  </tbody></table></div>`;
}

function validationTable(run) {
  const checks = ((run.validation || {}).checks) || [];
  if (!checks.length) return `<div class="muted">No validation checks recorded.</div>`;
  return `<div class="table-wrap"><table class="data"><thead><tr><th>Result</th><th>Check</th><th>Actual / detail</th><th>Severity</th></tr></thead><tbody>
    ${checks.map((c) => `<tr><td class="${c.ok ? "pass" : "fail"}">${c.ok ? "PASS" : "FAIL"}</td><td>${esc(c.name)}</td><td class="mono">${esc(c.detail || (c.ok ? "ok" : "failed"))}</td><td>${esc(c.severity || "error")}</td></tr>`).join("")}
  </tbody></table></div>`;
}

function llmTable(run) {
  const calls = ((run.telemetry || {}).llm_calls) || [];
  if (!calls.length) {
    return `<div class="muted">No LLM HTTP calls recorded. commentary_source=${esc(run.commentary_source || "n/a")}. ${esc(run.commentary_detail || "")}</div>`;
  }
  return `<div class="table-wrap"><table class="data"><thead><tr><th>Section</th><th>Provider</th><th>Model</th><th class="num">Prompt tok</th><th class="num">Completion tok</th><th class="num">tok/s</th><th class="num">Latency ms</th><th class="num">Retries</th><th>HTTP</th><th>Accepted</th><th>Rejection</th></tr></thead><tbody>
    ${calls.map((c) => `<tr><td>${esc(c.section || "call")}</td><td>${esc(c.provider || c.provider_url)}</td><td>${esc(c.model)}</td><td class="num">${num(c.prompt_tokens)}</td><td class="num">${num(c.completion_tokens)}</td><td class="num">${num(c.tokens_per_sec)}</td><td class="num">${num(c.latency_ms)}</td><td class="num">${num(c.retries)}</td><td>${num(c.http_status)}</td><td class="${c.accepted ? "pass" : "fail"}">${c.accepted ? "accepted" : "fallback"}</td><td>${esc(c.rejection_reason || c.error || "")}</td></tr>`).join("")}
  </tbody></table></div>`;
}

function logPanel(run) {
  const lines = String(run.log || "").split("\n");
  return `<div class="log-tools">
      <input id="logFilter" placeholder="Filter log text" />
      <select id="logLevel"><option value="">All lines</option><option>ERROR</option><option>INFO</option><option>Commentary</option><option>Status</option><option>fallback</option></select>
    </div>
    <div class="log" id="logView">${lines.map((line) => esc(line)).join("\n") || "No log file for this run."}</div>`;
}

function bindLogFilter(run) {
  const input = $("logFilter");
  const level = $("logLevel");
  const view = $("logView");
  if (!input || !view) return;
  const apply = () => {
    const q = (input.value || "").toLowerCase();
    const lv = level.value || "";
    const lines = String(run.log || "").split("\n").filter((line) => {
      if (q && !line.toLowerCase().includes(q)) return false;
      if (lv && !line.includes(lv)) return false;
      return true;
    });
    view.textContent = lines.join("\n") || "No log lines match the filter.";
  };
  input.oninput = apply;
  level.onchange = apply;
}

function sectionTable(run) {
  const open = desktopOpen();
  return `
    ${panel(`Stage timings · run ${run.id} · ${esc(run.run_date)}`, stageTable(run), true)}
    ${panel("Sources", sourceTable(run), open)}
    ${panel(`Validation · ${(run.validation || {}).n_failed || 0} failed`, validationTable(run), open)}
    ${panel("LLM calls", llmTable(run), open)}
    ${panel("Logs", logPanel(run), false)}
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
        <div class="spread"><strong>${esc(run.headline || "no headline")}</strong>${pill(run.status, run.status === "ok" ? "ok" : "err")}</div>
        <div class="table-wrap" style="margin-top:8px"><table class="data"><tbody>
          <tr><th>run_id</th><td class="mono">${run.id}</td><th>run_date</th><td>${esc(run.run_date)}</td><th>trigger</th><td>${esc(run.trigger)}</td></tr>
          <tr><th>status</th><td>${esc(run.status)}</td><th>generation</th><td>${esc(run.generation_status)}</td><th>approval</th><td>${esc(run.approval_status)}</td></tr>
          <tr><th>started</th><td>${fmt(run.started_at)}</td><th>finished</th><td>${fmt(run.finished_at)}</td><th>elapsed_s</th><td class="mono">${num(run.elapsed_s)}</td></tr>
          <tr><th>git_sha</th><td class="mono" colspan="3">${esc(run.git_sha || "n/a")}</td><th>offline</th><td>${run.offline ? "true" : "false"}</td></tr>
          <tr><th>commentary</th><td colspan="5" class="mono">${esc((run.commentary_source || "n/a").split(";")[0])}</td></tr>
          <tr><th>publish gate</th><td colspan="5">${esc(run.publish_gate.reason)}</td></tr>
          ${run.reject_reason ? `<tr><th>reject</th><td colspan="5">${esc(run.reject_reason)}</td></tr>` : ""}
          ${run.error ? `<tr><th>error</th><td colspan="5" class="mono">${esc(run.error)}</td></tr>` : ""}
        </tbody></table></div>
        <div class="row" style="margin-top:12px">
          <button class="btn btn-ghost" id="btnApprove" ${run.status === "ok" ? "" : "disabled"}>Approve</button>
          <button class="btn btn-ghost" id="btnReject">Reject</button>
          <button class="btn btn-primary" id="btnPublish" ${run.publish_gate.ok ? "" : "disabled"}>Publish now</button>
        </div>
      </div>
      ${sectionTable(run)}
    `;
    bindLogFilter(run);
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
    body.innerHTML = `<div class="table-wrap"><table class="data"><thead><tr><th>ID</th><th>Date</th><th>Status</th><th>Approval</th><th>Trigger</th><th class="num">Elapsed s</th><th>Started</th><th>Headline</th></tr></thead><tbody>
      ${(d.runs || []).map((r) => `<tr class="history-item" data-runid="${r.id}"><td class="mono">${r.id}</td><td>${esc(r.run_date)}</td><td>${esc(r.status)}</td><td>${esc(r.approval_status)}</td><td>${esc(r.trigger)}</td><td class="num">${num(r.elapsed_s)}</td><td>${fmt(r.started_at)}</td><td>${esc(r.headline || r.error || "")}</td></tr>`).join("") || "<tr><td colspan='8'>No runs</td></tr>"}
    </tbody></table></div>
    <div class="table-wrap" style="margin-top:10px"><table class="data"><thead><tr><th>Outcome</th><th>Due</th><th>Recorded</th><th>Reason</th></tr></thead><tbody>
      ${(d.events || []).map((e) => `<tr><td>${esc(e.outcome)}</td><td>${fmt(e.due_at)}</td><td>${fmt(e.recorded_at)}</td><td>${esc(e.reason)}</td></tr>`).join("") || "<tr><td colspan='4'>No schedule events</td></tr>"}
    </tbody></table></div>
    <div class="table-wrap" style="margin-top:10px"><table class="data"><thead><tr><th>Publish</th><th>Result</th><th>Commit</th><th>Time</th><th>Detail</th></tr></thead><tbody>
      ${(d.publishes || []).map((e) => `<tr><td>${esc(e.run_date)}</td><td>${esc(e.status)}</td><td class="mono">${esc(e.commit_sha || "n/a")}</td><td>${fmt(e.finished_at || e.started_at)}</td><td>${esc(e.detail || "")}</td></tr>`).join("") || "<tr><td colspan='5'>No publish attempts</td></tr>"}
    </tbody></table></div>`;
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
