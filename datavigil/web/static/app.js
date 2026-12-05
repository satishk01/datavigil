// DataVigil dashboard client
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const state = { source: null, dataset: null, lastRun: null };

async function api(path, opts = {}) {
  const r = await fetch(path, {
    headers: { "Content-Type": "application/json" }, ...opts,
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.status === 204 ? null : r.json();
}

function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (isErr ? " err" : "");
  setTimeout(() => t.classList.add("hidden"), 3800);
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const scoreColor = (v) => v >= 90 ? "var(--good)" : v >= 75 ? "var(--warning)"
  : v >= 50 ? "var(--serious)" : "var(--critical)";
const sevPill = (s) => ({ info: "pill-info", warning: "pill-warn",
  error: "pill-crit", critical: "pill-crit" }[s] || "pill-info");

/* ---------- theme ---------- */
$("#theme-toggle").onclick = () => {
  const cur = document.documentElement.getAttribute("data-theme");
  document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
  if (state.lastRun) renderScore(state.lastRun);
};

/* ---------- tabs ---------- */
$$(".tab").forEach(t => t.onclick = () => {
  $$(".tab").forEach(x => x.classList.remove("active"));
  t.classList.add("active");
  $$(".view").forEach(v => v.classList.add("hidden"));
  $("#empty-state").classList.add("hidden");
  $("#view-" + t.dataset.view).classList.remove("hidden");
  if (t.dataset.view === "report") loadHistory();
  if (t.dataset.view === "dedup") loadSynonyms();
  if (t.dataset.view === "govern") loadGovern();
  if (t.dataset.view === "connections") loadConnections();
  if (t.dataset.view === "etl") etlInit();
  if (t.dataset.view === "etlrun") runMonInit();
});

/* ---------- sources ---------- */
function shortName(d) {   // dataset keys may be full paths — show basename
  return String(d).split(/[\\/]/).pop() || d;
}
function selectDataset(d) {
  if (state.dataset !== d) {
    // stale views from the previous dataset must not linger
    $("#gauge").innerHTML = ""; $("#dim-scores").innerHTML = "";
    $("#run-results").innerHTML = "";
  }
  state.dataset = d;
  $("#dataset-select").value = d;
  $("#empty-state").classList.add("hidden");
  const active = $(".tab.active").dataset.view;
  $("#view-" + active).classList.remove("hidden");
  $("#prof-dataset").textContent = "· " + shortName(d);
  renderGateInfo();
  if ($(".tab.active")?.dataset.view === "report") loadHistory();
  loadRules();
}
async function refreshSources() {
  const sources = await api("/api/sources");
  const sel = $("#source-select");
  sel.innerHTML = sources.map(s => `<option value="${esc(s.name)}">${esc(s.name)} (${esc(s.type)})</option>`).join("");
  if (state.source && sources.some(s => s.name === state.source))
    sel.value = state.source;
  else if (sources.length) sel.value = sources[0].name;
  state.source = sel.value || null;
  if (state.source) await refreshDatasets();
  else { state.dataset = null; $("#dataset-select").innerHTML = ""; }
}
async function refreshDatasets() {
  if (!state.source) return;
  const { datasets } = await api(`/api/sources/${encodeURIComponent(state.source)}/datasets`);
  const sel = $("#dataset-select");
  sel.innerHTML = datasets.map(d =>
    `<option value="${esc(d)}" title="${esc(d)}">${esc(shortName(d))}</option>`).join("");
  sel.size = Math.min(Math.max(datasets.length, 3), 10);
  if (!datasets.includes(state.dataset)) state.dataset = null;
  if (state.dataset) sel.value = state.dataset;
  else if (datasets.length) selectDataset(datasets[0]);   // auto-activate first
}
$("#source-select").onchange = async (e) => { state.source = e.target.value; await refreshDatasets(); };
$("#dataset-select").onchange = (e) => selectDataset(e.target.value);

$("#src-remove").onclick = async () => {
  const name = $("#source-select").value;
  if (!name) return toast("Select a source to remove", true);
  if (!confirm(`Remove source “${name}” and all its datasets?`)) return;
  try {
    await api(`/api/sources/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (state.source === name) { state.source = null; state.dataset = null;
      $("#dataset-select").innerHTML = ""; }
    await refreshSources(); await fillMapSources();
    toast(`Removed source “${name}”`);
  } catch (err) { toast("Remove failed: " + err.message, true); }
};

$("#file-input").onchange = async (e) => {
  const file = e.target.files[0]; if (!file) return;
  e.target.value = "";  // reset so the same file can be re-selected later
  const fd = new FormData(); fd.append("file", file);
  const opts = $("#file-options").value.trim();
  if (opts) fd.append("options", opts);
  try {
    const r = await fetch("/api/upload", { method: "POST", body: fd });
    const info = await r.json();
    if (!r.ok) throw new Error(info.detail || r.statusText);
    toast(`Uploaded ${file.name} → source “${info.name}”`);
    state.source = info.name; await refreshSources();
    await fillMapSources();
  } catch (err) { toast("Upload failed: " + err.message, true); }
};

// Aurora IAM toggle: show region field + warn that password is generated
$("#db-iam").onchange = (e) => {
  $("#db-region").classList.toggle("hidden", !e.target.checked);
  $("#db-pass").disabled = e.target.checked;
  if (e.target.checked) $("#db-pass").value = "";
};
// show the region field when IAM auth is on OR Aurora is picked
$("#db-dialect").onchange = () => {
  const aurora = $("#db-dialect").value.startsWith("aurora");
  $("#db-region").classList.toggle("hidden", !(aurora || $("#db-iam").checked));
};

/* ---------- connections tab ---------- */
function connSummary(type, params) {
  if (!params) return "";
  if (type === "s3")
    return params.path || ("s3://" + (params.bucket || "") + (params.prefix ? "/" + params.prefix : ""));
  if (type === "copybook" || type === "file")
    return params.path || "";
  if (type === "mcp")
    return params.method + " · " + (params.cluster || params.db_endpoint || params.database || "");
  return params.url ||
    [params.dialect, params.host, params.database].filter(Boolean).join(" · ") || "";
}

async function loadConnections() {
  const host = $("#conn-table");
  if (!host) return;
  let sources = [];
  try { sources = await api("/api/sources"); } catch { /* server unreachable */ }
  if (!sources.length) {
    host.innerHTML = `<div class="muted">No stored connections yet — create one on the left.</div>`;
    return;
  }
  const rows = await Promise.all(sources.map(async (src) => {
    let detail = null;
    try { detail = await api(`/api/sources/${encodeURIComponent(src.name)}`); } catch {}
    return { ...src, params: detail ? detail.params : {} };
  }));
  host.innerHTML = `<table><thead><tr>
    <th>name</th><th>type</th><th>connection</th><th></th></tr></thead><tbody>` +
    rows.map(r => `<tr>
      <td><b>${esc(r.name)}</b></td>
      <td><span class="pill pill-info">${esc(r.type)}</span></td>
      <td class="tiny mono">${esc(connSummary(r.type, r.params))}</td>
      <td style="white-space:nowrap">
        <button class="btn ghost tiny" data-conn-use="${esc(r.name)}">Use</button>
        <button class="btn ghost tiny" data-conn-test="${esc(r.name)}">Test</button>
        <button class="btn ghost tiny" data-conn-edit="${esc(r.name)}">Edit</button>
        <button class="btn ghost tiny" data-conn-del="${esc(r.name)}">Delete</button>
      </td></tr>`).join("") + `</tbody></table>`;

  host.querySelectorAll("[data-conn-use]").forEach(b => b.onclick = async () => {
    state.source = b.dataset.connUse;
    await refreshSources(); await fillMapSources();
    toast(`“${b.dataset.connUse}” is now the active source`);
  });
  host.querySelectorAll("[data-conn-test]").forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = "…";
    try {
      const r = await api(`/api/sources/${encodeURIComponent(b.dataset.connTest)}/test`,
        { method: "POST" });
      toast(`“${b.dataset.connTest}” OK — ${r.dataset_count} dataset(s)` +
            (r.sample.length ? `: ${r.sample.slice(0, 3).join(", ")}` : ""));
    } catch (e) { toast(`“${b.dataset.connTest}” failed: ` + e.message, true); }
    finally { b.disabled = false; b.textContent = "Test"; }
  });
  host.querySelectorAll("[data-conn-del]").forEach(b => b.onclick = async () => {
    const name = b.dataset.connDel;
    if (!confirm(`Delete connection “${name}”?`)) return;
    try {
      await api(`/api/sources/${encodeURIComponent(name)}`, { method: "DELETE" });
      if (state.source === name) { state.source = null; state.dataset = null; }
      await refreshSources(); await fillMapSources(); await loadConnections();
      toast(`Deleted connection “${name}”`);
    } catch (e) { toast("Delete failed: " + e.message, true); }
  });
  host.querySelectorAll("[data-conn-edit]").forEach(b => b.onclick = async () => {
    const name = b.dataset.connEdit;
    let d;
    try { d = await api(`/api/sources/${encodeURIComponent(name)}`); }
    catch (e) { return toast(e.message, true); }
    const prm = d.params || {};
    const rest = (skip) => {
      const out = Object.fromEntries(Object.entries(prm).filter(([k]) => !skip.includes(k)));
      return Object.keys(out).length ? JSON.stringify(out) : "";
    };
    if (d.type === "file" || d.type === "copybook") {
      $("#fs-name").value = name;
      $("#fs-path").value = prm.path || "";
      $("#fs-copybook").value = prm.copybook || "";
      $("#fs-options").value = rest(["path", "copybook"]);
    } else if (d.type === "s3") {
      $("#s3-name").value = name;
      $("#s3-bucket").value = prm.path || prm.bucket || "";
      $("#s3-prefix").value = prm.prefix || "";
      $("#s3-region").value = prm.region || "";
      $("#s3-endpoint").value = prm.endpoint_url || "";
      $("#s3-access").value = "";   // blank inherits the stored credential
      $("#s3-secret").value = "";
      $("#s3-options").value = rest(["path", "url", "bucket", "prefix", "region",
        "endpoint_url", "aws_access_key_id", "aws_secret_access_key", "aws_session_token"]);
    } else if (d.type === "mcp") {
      $("#mcp-name").value = name;
      $("#mcp-method").value = prm.method || "rdsapi";
      $("#mcp-method").dispatchEvent(new Event("change"));
      $("#mcp-cluster-arn").value = prm.cluster || "";
      $("#mcp-endpoint").value = prm.db_endpoint || "";
      $("#mcp-secret-arn").value = prm.secret_arn && !prm.secret_arn.startsWith("•") ? prm.secret_arn : "";
      $("#mcp-database").value = prm.database || "";
      $("#mcp-region").value = prm.region || "";
      $("#mcp-schema").value = prm.schema || "";
    } else {   // database family
      $("#db-name").value = name;
      $("#db-url").value = prm.url || "";
      if (!prm.url) {
        $("#db-dialect").value = prm.dialect || "postgres";
        $("#db-host").value = prm.host || "";
        $("#db-port").value = prm.port || "";
        $("#db-user").value = prm.user || "";
        $("#db-pass").value = "";   // blank inherits the stored password
        $("#db-database").value = prm.database || "";
        $("#db-schema").value = prm.schema || "";
        $("#db-region").value = prm.region || "";
        $("#db-iam").checked = !!prm.iam_auth;
      }
    }
    toast(`Editing “${name}” — adjust and save; blank passwords/keys keep the stored values`);
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
}

/* Create or update a stored connection. Updating an existing name goes
   through PUT so blank sensitive fields (passwords/keys) inherit the
   stored values — secrets never round-trip through the browser. */
async function saveConnection(name, type, params) {
  const existing = (await api("/api/sources")).map(x => x.name);
  if (existing.includes(name)) {
    return api(`/api/sources/${encodeURIComponent(name)}`, { method: "PUT",
      body: JSON.stringify({ name, type, params }) });
  }
  return api("/api/sources", { method: "POST",
    body: JSON.stringify({ name, type, params }) });
}

$("#fs-connect").onclick = async () => {
  const name = $("#fs-name").value.trim();
  const path = $("#fs-path").value.trim();
  if (!name || !path) return toast("Give a name and a file path", true);
  const params = { path };
  const opts = $("#fs-options").value.trim();
  if (opts) { try { Object.assign(params, JSON.parse(opts)); }
              catch { return toast("Reader options is not valid JSON", true); } }
  const cpy = $("#fs-copybook").value.trim();
  const type = cpy ? "copybook" : "file";
  if (cpy) params.copybook = cpy;
  try {
    const info = await saveConnection(name, type, params);
    toast(`Saved connection “${name}” (${type}) — ${info.datasets.length} dataset(s)`);
    state.source = name; await refreshSources();
    await fillMapSources(); await loadConnections();
  } catch (err) { toast("Register failed: " + err.message, true); }
};

$("#db-connect").onclick = async () => {
  const name = $("#db-name").value.trim();
  if (!name) return toast("Give the source a name", true);
  const params = {};
  const url = $("#db-url").value.trim();
  if (url) { params.url = url; }
  else {
    params.dialect = $("#db-dialect").value;
    for (const [k, id] of [["host", "db-host"], ["user", "db-user"],
      ["password", "db-pass"], ["database", "db-database"], ["schema", "db-schema"],
      ["region", "db-region"]]) {
      const v = $("#" + id).value.trim(); if (v) params[k] = v;
    }
    const port = $("#db-port").value.trim(); if (port) params.port = +port;
    if ($("#db-iam").checked) params.iam_auth = true;
  }
  try {
    const info = await saveConnection(name, "database", params);
    toast(`Saved connection “${name}” — ${info.datasets.length} datasets`);
    state.source = name; await refreshSources();
    await fillMapSources(); await loadConnections();
  } catch (err) { toast("Connect failed: " + err.message, true); }
};

$("#s3-connect").onclick = async () => {
  const name = $("#s3-name").value.trim();
  const rawBucket = $("#s3-bucket").value.trim();
  if (!name || !rawBucket) return toast("Give a name and a bucket", true);
  const params = {};
  if (rawBucket.startsWith("s3://")) params.path = rawBucket;
  else params.bucket = rawBucket;
  for (const [k, id] of [["prefix", "s3-prefix"], ["region", "s3-region"],
    ["endpoint_url", "s3-endpoint"], ["aws_access_key_id", "s3-access"],
    ["aws_secret_access_key", "s3-secret"]]) {
    const v = $("#" + id).value.trim(); if (v) params[k] = v;
  }
  const opts = $("#s3-options").value.trim();
  if (opts) { try { Object.assign(params, JSON.parse(opts)); }
              catch { return toast("Reader options is not valid JSON", true); } }
  try {
    const info = await saveConnection(name, "s3", params);
    toast(`Saved connection “${name}” (s3) — ${info.datasets.length} dataset(s)`);
    state.source = name; await refreshSources();
    await fillMapSources(); await loadConnections();
  } catch (err) { toast("S3 register failed: " + err.message, true); }
};

// pgwire needs an endpoint; Data API does not
$("#mcp-method").onchange = (e) => {
  $("#mcp-endpoint").classList.toggle("hidden", e.target.value !== "pgwire");
};

$("#mcp-connect").onclick = async () => {
  const name = $("#mcp-name").value.trim();
  if (!name) return toast("Give the source a name", true);
  const params = { method: $("#mcp-method").value };
  for (const [k, id] of [["cluster", "mcp-cluster-arn"],
    ["secret_arn", "mcp-secret-arn"], ["database", "mcp-database"],
    ["region", "mcp-region"], ["schema", "mcp-schema"],
    ["db_endpoint", "mcp-endpoint"]]) {
    const v = $("#" + id).value.trim(); if (v) params[k] = v;
  }
  const btn = $("#mcp-connect"); btn.disabled = true; btn.textContent = "Connecting…";
  try {
    const info = await saveConnection(name, "mcp", params);
    toast(`Saved connection “${name}” via AWS (${params.method}) — ${info.datasets.length} datasets`);
    state.source = name; await refreshSources();
    await fillMapSources(); await loadConnections();
  } catch (err) { toast("MCP connect failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Connect via AWS (MCP)"; }
};

/* ---------- guard ---------- */
function need() {
  if (!state.source || !state.dataset) { toast("Pick a dataset first", true); return false; }
  return true;
}

/* ---------- profiling ---------- */
$("#btn-profile").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-profile"); btn.disabled = true; btn.textContent = "Profiling…";
  try {
    const insights = $("#insights-chk").checked;
    const p = await api(`/api/profile?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}&insights=${insights}`);
    renderProfile(p);
  } catch (err) { toast("Profile failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Profile dataset"; }
};

function renderProfile(p) {
  $("#prof-summary").innerHTML = [
    ["Rows", p.row_count.toLocaleString()],
    ["Columns", p.column_count],
    ["Duplicate rows", p.duplicate_row_count.toLocaleString()],
    ["Correlated pairs", p.correlations.length],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");

  const ins = $("#prof-insight");
  if (p.llm_summary) { ins.textContent = p.llm_summary; ins.classList.remove("hidden"); }
  else ins.classList.add("hidden");

  const rows = p.columns.map(c => {
    let detail = "";
    if (c.inferred_type === "numeric")
      detail = `min ${fmt(c.min)} · max ${fmt(c.max)} · μ ${fmt(c.mean)}${c.negatives ? ` · <span style="color:var(--critical)">${c.negatives} neg</span>` : ""}`;
    else if (c.inferred_type === "datetime")
      detail = `${c.min_date?.slice(0,10) ?? ""} → ${c.max_date?.slice(0,10) ?? ""}`;
    else if (c.patterns?.length)
      detail = `<span class="mono">${esc(c.patterns[0].pattern)}</span> (${c.patterns[0].pct}%)`;
    const nullClass = c.null_pct > 5 ? "pill-warn" : c.null_pct > 0 ? "pill-info" : "pill-good";
    return `<tr>
      <td><b>${esc(c.name)}</b></td>
      <td><span class="pill pill-info">${c.inferred_type}</span></td>
      <td class="num"><span class="pill ${nullClass}">${c.null_pct}%</span></td>
      <td class="num">${c.distinct_count.toLocaleString()}</td>
      <td class="num">${c.is_unique ? '<span class="pill pill-good">key</span>' : ""}</td>
      <td>${detail}</td>
    </tr>`;
  }).join("");
  $("#prof-columns").innerHTML = `<div class="sectionlabel">Columns</div><table>
    <thead><tr><th>Column</th><th>Type</th><th class="num">Null %</th><th class="num">Distinct</th><th>Unique</th><th>Detail</th></tr></thead>
    <tbody>${rows}</tbody></table>`;

  if (p.correlations.length) {
    const cr = p.correlations.map(c => `<tr><td>${esc(c.col_a)}</td><td>${esc(c.col_b)}</td>
      <td class="num">${c.coefficient}</td></tr>`).join("");
    $("#prof-corr").innerHTML = `<div class="sectionlabel">Correlations (|r| ≥ threshold)</div><table>
      <thead><tr><th>Column A</th><th>Column B</th><th class="num">Pearson r</th></tr></thead><tbody>${cr}</tbody></table>`;
  } else $("#prof-corr").innerHTML = "";
}
const fmt = (v) => v == null ? "–" : (Math.abs(v) >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 1 }) : (+v).toFixed(2));

/* ---------- rules & score ---------- */
async function loadRules() {
  if (!state.source || !state.dataset) { $("#rules-table").innerHTML = ""; return; }
  try {
    const rules = await api(`/api/rules?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`);
    renderRules(rules);
  } catch { /* no saved ruleset yet — leave table as-is */ }
}
$("#btn-suggest").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-suggest"); btn.disabled = true; btn.textContent = "Suggesting…";
  try {
    const rules = await api(`/api/rules/suggest?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    renderRules(rules); toast(`Suggested ${rules.length} rules`);
  } catch (err) { toast("Suggest failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Suggest rules"; }
};
$("#btn-nl").onclick = async () => {
  if (!need()) return;
  const request = $("#nl-input").value.trim(); if (!request) return;
  const btn = $("#btn-nl"); btn.disabled = true; btn.textContent = "…";
  try {
    const { rules } = await api("/api/rules/nl", { method: "POST",
      body: JSON.stringify({ source: state.source, dataset: state.dataset, request }) });
    renderRules(rules); $("#nl-input").value = ""; toast("Rule(s) added");
  } catch (err) { toast(err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Add via AI"; }
};
$("#btn-run").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-run"); btn.disabled = true; btn.textContent = "Running…";
  try {
    const run = await api(`/api/run?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    state.lastRun = run; renderScore(run); renderRunResults(run);
  } catch (err) { toast("Run failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Run & score"; }
};

function renderRules(rules) {
  const rows = rules.map(r => `<tr>
    <td><b>${esc(r.name)}</b></td>
    <td><span class="pill pill-info">${r.dimension}</span></td>
    <td class="mono">${r.rule_type}</td>
    <td>${esc(r.column ?? "—")}</td>
    <td><span class="pill ${sevPill(r.severity)}">${r.severity}</span></td>
    <td class="num">${Math.round(r.threshold * 100)}%</td>
    <td class="mono">${r.source === "nl" ? "AI" : r.source}</td>
  </tr>`).join("");
  $("#rules-table").innerHTML = `<div class="sectionlabel">Rules (${rules.length})</div><table>
    <thead><tr><th>Name</th><th>Dimension</th><th>Type</th><th>Column</th><th>Severity</th><th class="num">Pass thr.</th><th>Src</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function renderScore(run) {
  const v = run.score, col = scoreColor(v);
  const r = 60, c = 2 * Math.PI * r, off = c * (1 - v / 100);
  $("#gauge").innerHTML = `<svg viewBox="0 0 150 150" width="150" height="150">
    <circle cx="75" cy="75" r="${r}" fill="none" stroke="var(--surface-3)" stroke-width="12"/>
    <circle cx="75" cy="75" r="${r}" fill="none" stroke="${col}" stroke-width="12"
      stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${off}"
      transform="rotate(-90 75 75)"/>
    <text x="75" y="72" text-anchor="middle" font-size="30" font-weight="700" fill="var(--text-primary)">${v}</text>
    <text x="75" y="94" text-anchor="middle" font-size="12" fill="var(--text-muted)">${run.passed_rules}/${run.total_rules} rules</text>
  </svg>`;
  const dims = Object.entries(run.dimension_scores);
  $("#dim-scores").innerHTML = dims.map(([k, val]) => `<div class="dim">
    <div class="dk">${k}</div><div class="dv" style="color:${scoreColor(val)}">${val}</div>
    <div class="track"><span style="width:${val}%;background:${scoreColor(val)}"></span></div>
  </div>`).join("");
}

function renderRunResults(run) {
  const rows = run.results.map(r => `<tr>
    <td>${r.passed ? '<span class="pill pill-good">pass</span>' : '<span class="pill pill-crit">fail</span>'}</td>
    <td><b>${esc(r.rule_name)}</b></td>
    <td>${esc(r.column ?? "—")}</td>
    <td class="num">${(r.pass_rate * 100).toFixed(1)}%</td>
    <td class="num">${r.rows_failed.toLocaleString()}</td>
    <td class="mono">${r.failed_examples.slice(0, 3).map(e => esc(JSON.stringify(e))).join(", ")}</td>
  </tr>`).join("");
  $("#run-results").innerHTML = `<div class="sectionlabel">Run results</div><table>
    <thead><tr><th>Status</th><th>Rule</th><th>Column</th><th class="num">Pass rate</th><th class="num">Failed</th><th>Examples</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/* ---------- anomalies ---------- */
$("#btn-anomaly").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-anomaly"); btn.disabled = true; btn.textContent = "Detecting…";
  try {
    const a = await api(`/api/anomalies?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`);
    $("#anomaly-summary").innerHTML = [
      ["Total anomalies", a.anomaly_count.toLocaleString()],
      ["Rows scanned", a.total_rows.toLocaleString()],
      ["Methods", a.methods_used.length],
    ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
    const rows = a.anomalies.slice(0, 200).map(x => `<tr>
      <td class="mono">${x.method}</td>
      <td>${esc(x.column ?? "(row)")}</td>
      <td class="num">${x.score}</td>
      <td class="mono">${esc(JSON.stringify(x.value)).slice(0, 60)}</td>
      <td>${esc(x.reason)}</td>
    </tr>`).join("");
    $("#anomaly-table").innerHTML = `<div class="sectionlabel">Anomalies (showing up to 200)</div><table>
      <thead><tr><th>Method</th><th>Column</th><th class="num">Score</th><th>Value</th><th>Reason</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  } catch (err) { toast("Detection failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Detect anomalies"; }
};

/* ---------- semantic de-duplication ---------- */
$("#btn-dedup").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-dedup"); btn.disabled = true; btn.textContent = "Scanning…";
  let synonyms = null;
  const stxt = $("#dd-synonyms").value.trim();
  if (stxt) {
    try { synonyms = JSON.parse(stxt); }
    catch (e) {
      btn.disabled = false; btn.textContent = "Find duplicates";
      return toast("Synonyms is not valid JSON: " + e.message, true);
    }
  }
  const cols = $("#dd-columns").value.split(",").map(s => s.trim()).filter(Boolean);
  const doms = $("#dd-domains").value.split(",").map(s => s.trim()).filter(Boolean);
  try {
    const r = await api("/api/dedup", { method: "POST", body: JSON.stringify({
      source: state.source, dataset: state.dataset,
      columns: cols.length ? cols : null,
      threshold: +$("#dd-threshold").value || 0.85,
      domains: doms.length ? doms : null,
      synonyms, use_builtin_synonyms: $("#dd-builtin").checked }) });
    renderDedup(r);
  } catch (err) { toast("Dedup failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Find duplicates"; }
};

function renderDedup(r) {
  $("#dd-summary").innerHTML = [
    ["Rows scanned", r.rows_evaluated.toLocaleString()],
    ["Duplicate clusters", r.cluster_count],
    ["Semantic clusters", r.semantic_clusters],
    ["Rows in clusters", r.duplicate_rows.toLocaleString()],
    ["Dup %", (r.duplicate_row_pct * 100).toFixed(1) + "%"],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  const rows = (r.clusters || []).map(c => {
    const canon = (typeof c.canonical === "object" && c.canonical !== null)
      ? JSON.stringify(c.canonical) : String(c.canonical);
    const mem = (c.members || []).slice(0, 6)
      .map(m => esc(JSON.stringify(m.value))).join("<br>");
    const more = c.size > (c.members || []).length
      ? `<br>… +${c.size - c.members.length} more` : "";
    return `<tr>
      <td class="num">${c.cluster_id}</td>
      <td><b>${esc(canon)}</b></td>
      <td class="num">${c.size}</td>
      <td class="num">${c.distinct_records}</td>
      <td>${c.exact ? '<span class="pill pill-info">exact</span>'
                    : '<span class="pill pill-warn">semantic</span>'}</td>
      <td class="num">${c.score.toFixed(2)}</td>
      <td class="mono tiny">${mem}${more}</td>
      <td class="tiny">${esc((c.match_reasons || []).join(", "))}</td>
    </tr>`;
  }).join("");
  $("#dd-table").innerHTML =
    `<div class="sectionlabel">Duplicate clusters` +
    (r.pairs_truncated ? ` <span class="pill pill-warn">pair search truncated — narrow columns or raise threshold</span>` : "") +
    `</div>` +
    (rows ? `<table>
      <thead><tr><th class="num">#</th><th>Canonical</th><th class="num">Rows</th><th class="num">Distinct</th><th>Type</th><th class="num">Min sim</th><th>Members</th><th>Why matched</th></tr></thead>
      <tbody>${rows}</tbody></table>`
    : `<p class="muted">No duplicates found at this threshold.</p>`);
}

/* ---------- shared synonym dictionary ---------- */
async function loadSynonyms() {
  try {
    const d = await api("/api/synonyms");
    const entries = Object.entries(d);
    $("#syn-table").innerHTML = entries.length
      ? `<div class="sectionlabel">${entries.length} alias(es)</div><table>
        <thead><tr><th>Alias</th><th>Canonical</th><th></th></tr></thead><tbody>` +
        entries.map(([a, c]) => `<tr>
          <td class="mono">${esc(a)}</td><td class="mono">${esc(c)}</td>
          <td><button class="btn ghost" data-syn="${esc(a)}" style="padding:2px 10px">remove</button></td>
        </tr>`).join("") + `</tbody></table>`
      : `<p class="muted tiny">Empty — add your domain aliases above
         (e.g. nyc → new york city).</p>`;
  } catch { /* dictionary endpoint unavailable — leave as-is */ }
}
$("#btn-syn-add").onclick = async () => {
  const a = $("#syn-alias").value.trim(), c = $("#syn-canon").value.trim();
  if (!a || !c) return toast("Give both an alias and a canonical value", true);
  try {
    await api("/api/synonyms", { method: "PUT", body: JSON.stringify({ [a]: c }) });
    $("#syn-alias").value = ""; $("#syn-canon").value = "";
    await loadSynonyms(); toast(`Saved ${a} → ${c}`);
  } catch (err) { toast("Save failed: " + err.message, true); }
};
$("#syn-table").onclick = async (e) => {
  const b = e.target.closest("[data-syn]"); if (!b) return;
  try {
    await api(`/api/synonyms/${encodeURIComponent(b.dataset.syn)}`, { method: "DELETE" });
    await loadSynonyms();
  } catch (err) { toast(err.message, true); }
};

/* ---------- reconcile (source -> target mappings) ---------- */
async function fillMapSources() {
  const sources = await api("/api/sources");
  for (const id of ["#map-src-a", "#map-src-b"]) {
    const sel = $(id);
    const cur = sel.value;
    sel.innerHTML = sources.map(s =>
      `<option value="${esc(s.name)}">${esc(s.name)}</option>`).join("");
    if (cur) sel.value = cur;
  }
}
async function fillMapDatasets(srcSel, dsSel) {
  const src = $(srcSel).value; if (!src) return;
  const { datasets } = await api(`/api/sources/${encodeURIComponent(src)}/datasets`);
  $(dsSel).innerHTML = datasets.map(d =>
    `<option value="${esc(d)}" title="${esc(d)}">${esc(shortName(d))}</option>`).join("");
}
$("#map-src-a").onchange = () => fillMapDatasets("#map-src-a", "#map-ds-a");
$("#map-src-b").onchange = () => fillMapDatasets("#map-src-b", "#map-ds-b");

async function refreshMappings() {
  const list = await api("/api/mappings");
  const sel = $("#map-saved");
  sel.innerHTML = `<option value="">saved mappings…</option>` +
    list.map(m => `<option value="${esc(m.name)}">${esc(m.name)}</option>`).join("");
}
$("#map-saved").onchange = (e) => {
  const name = e.target.value; if (!name) return;
  api("/api/mappings").then(list => {
    const m = list.find(x => x.name === name);
    if (m) {
      $("#map-spec").value = JSON.stringify(m, null, 2);
      $("#map-src-a").value = m.source_a; fillMapDatasets("#map-src-a", "#map-ds-a").then(() => $("#map-ds-a").value = m.dataset_a);
      $("#map-src-b").value = m.source_b; fillMapDatasets("#map-src-b", "#map-ds-b").then(() => $("#map-ds-b").value = m.dataset_b);
    }
  });
};

function mapSpec() {
  const txt = $("#map-spec").value.trim();
  if (!txt) return null;
  try { return JSON.parse(txt); }
  catch (e) { toast("Mapping spec is not valid JSON: " + e.message, true); return undefined; }
}

$("#btn-map-suggest").onclick = async () => {
  const sa = $("#map-src-a").value, da = $("#map-ds-a").value;
  const sb = $("#map-src-b").value, db = $("#map-ds-b").value;
  if (!sa || !da || !sb || !db) return toast("Pick a dataset on both sides", true);
  const btn = $("#btn-map-suggest"); btn.disabled = true;
  try {
    const s = await api(`/api/mappings/suggest?source_a=${encodeURIComponent(sa)}&dataset_a=${encodeURIComponent(da)}&source_b=${encodeURIComponent(sb)}&dataset_b=${encodeURIComponent(db)}`);
    $("#map-spec").value = JSON.stringify(s, null, 2);
    toast(`Suggested ${s.columns.length} column map(s)` +
      (s.unmatched_source.length || s.unmatched_target.length
        ? ` — unmatched: ${[...s.unmatched_source, ...s.unmatched_target].join(", ")}` : ""));
  } catch (err) { toast("Suggest failed: " + err.message, true); }
  finally { btn.disabled = false; }
};

$("#btn-map-save").onclick = async () => {
  const spec = mapSpec(); if (!spec) return;
  if (!spec.name) return toast('Mapping needs a "name"', true);
  try {
    await api(`/api/mappings/${encodeURIComponent(spec.name)}`,
              { method: "PUT", body: JSON.stringify(spec) });
    await refreshMappings();
    toast(`Saved mapping “${spec.name}”`);
  } catch (err) { toast("Save failed: " + err.message, true); }
};

$("#btn-map-del").onclick = async () => {
  const name = $("#map-saved").value;
  if (!name) return toast("Pick a saved mapping to delete", true);
  if (!confirm(`Delete mapping “${name}”?`)) return;
  try {
    await api(`/api/mappings/${encodeURIComponent(name)}`, { method: "DELETE" });
    $("#map-spec").value = ""; await refreshMappings();
    toast(`Deleted mapping “${name}”`);
  } catch (err) { toast("Delete failed: " + err.message, true); }
};

/* ---------- compare schemas (ad-hoc drift, no mapping) ---------- */
$("#btn-compare").onclick = async () => {
  const sa = $("#map-src-a").value, da = $("#map-ds-a").value;
  const sb = $("#map-src-b").value, db = $("#map-ds-b").value;
  if (!sa || !da || !sb || !db) return toast("Pick a dataset on both sides", true);
  const btn = $("#btn-compare"); btn.disabled = true; btn.textContent = "Comparing…";
  try {
    const c = await api(`/api/compare?source_a=${encodeURIComponent(sa)}&dataset_a=${encodeURIComponent(da)}&source_b=${encodeURIComponent(sb)}&dataset_b=${encodeURIComponent(db)}`);
    renderCompare(c);
  } catch (err) { toast("Compare failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Compare schemas"; }
};

function renderCompare(c) {
  const chips = (list, cls) => (list || []).map(x =>
    `<span class="pill ${cls}" style="margin-right:6px">${esc(x)}</span>`).join("");
  const cards = [
    ["Rows A", c.row_count_a], ["Rows B", c.row_count_b],
    ["Row delta", c.row_count_delta],
    ["Only in A", (c.only_in_a || []).length],
    ["Only in B", (c.only_in_b || []).length],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  const rows = (c.column_diffs || []).map(d => `<tr>
    <td>${esc(d.column)}</td><td>${esc(d.type_a)}</td><td>${esc(d.type_b)}</td>
    <td>${d.type_changed ? '<span class="pill pill-crit">changed</span>'
                          : '<span class="pill pill-good">same</span>'}</td>
    <td class="num">${d.null_pct_a}% → ${d.null_pct_b}%</td>
    <td class="num">${d.distinct_a} → ${d.distinct_b}</td></tr>`).join("");
  $("#cmp-result").innerHTML = `<div class="cards">${cards}</div>` +
    ((c.only_in_a || []).length
      ? `<div class="sectionlabel">Only in A — removed on B</div>` + chips(c.only_in_a, "pill-crit") : "") +
    ((c.only_in_b || []).length
      ? `<div class="sectionlabel">Only in B — added on B</div>` + chips(c.only_in_b, "pill-good") : "") +
    `<div class="sectionlabel">Column comparison (${(c.column_diffs || []).length} shared)</div><table>
    <thead><tr><th>Column</th><th>Type A</th><th>Type B</th><th>Type</th><th class="num">Null %</th><th class="num">Distinct</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

$("#btn-map-run").onclick = async () => {
  const spec = mapSpec(); if (!spec) return;
  const btn = $("#btn-map-run"); btn.disabled = true; btn.textContent = "Reconciling…";
  try {
    const res = await api("/api/reconcile", { method: "POST",
      body: JSON.stringify({ mapping: spec }) });
    renderReconcile(res);
  } catch (err) { toast("Reconcile failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Run reconciliation"; }
};

function renderReconcile(res) {
  const head = `<div class="sectionlabel">${esc(res.mapping)} · ${esc(res.cardinality)} · ` +
    `${res.row_count_a} → ${res.row_count_b} rows · ` +
    (res.passed ? `<span class="pill pill-good">PASS</span>`
                : `<span class="pill pill-crit">FAIL</span>`) + `</div>`;
  const rows = res.checks.map(c => `<tr>
    <td>${c.passed ? '<span class="pill pill-good">pass</span>'
                   : `<span class="pill ${c.severity === "warning" ? "pill-warn" : "pill-crit"}">fail</span>`}</td>
    <td><b>${esc(c.name)}</b></td>
    <td>${esc(c.detail)}</td>
    <td class="mono">${c.examples.slice(0, 3).map(e => esc(JSON.stringify(e))).join(", ")}</td>
  </tr>`).join("");
  $("#map-result").innerHTML = head + `<table>
    <thead><tr><th>Status</th><th>Check</th><th>Detail</th><th>Examples</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/* ---------- schema gate ---------- */
async function renderGateInfo() {
  if (!state.source || !state.dataset) return;
  try {
    const v = await api(`/api/schema/versions?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`);
    $("#gate-versions").textContent = v.length
      ? `baselines for ${state.dataset}: ` + v.map(x => `v${x.version} (${x.column_count} cols)`).join(" · ")
      : `no baseline pinned for ${state.dataset} yet`;
  } catch {}
}
$("#btn-gate-pin").onclick = async () => {
  if (!need()) return;
  try {
    const e = await api(`/api/schema/pin?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    toast(`Pinned baseline v${e.version} (${e.columns.length} columns)`);
    renderGateInfo();
  } catch (err) { toast("Pin failed: " + err.message, true); }
};
$("#btn-gate-run").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-gate-run"); btn.disabled = true; btn.textContent = "Checking…";
  try {
    const g = await api(`/api/schema/gate?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    const cls = c => c === "breaking" ? "pill-crit" : c === "warning" ? "pill-warn" : "pill-good";
    const all = [...(g.breaking || []), ...(g.warnings || []), ...(g.compatible || [])];
    const rows = all.map(c => `<tr>
      <td><span class="pill ${cls(c.classification)}">${c.classification}</span></td>
      <td class="mono">${esc(c.kind)}</td><td><b>${esc(c.column ?? "—")}</b></td>
      <td>${esc(c.from ?? "—")} → ${esc(c.to ?? "—")}</td></tr>`).join("");
    $("#gate-result").innerHTML =
      `<div class="sectionlabel">${esc(g.message)}</div>` +
      (rows ? `<table><thead><tr><th>Class</th><th>Change</th><th>Column</th><th>From → To</th></tr></thead><tbody>${rows}</tbody></table>` : "");
  } catch (err) { toast("Gate failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Run gate"; }
};

/* ---------- batch manifest runner ---------- */
const SAMPLE_BATCH = {
  name: "ui-validation-pack", parallelism: 4, fail_fast: false,
  jobs: [
    { name: "customers-gate", type: "gate",
      source_file: "samples/customers_src.csv", pin_if_missing: true },
    { name: "customers-to-stg", type: "pair",
      source_file: "samples/customers_src.csv", target_file: "samples/stg_customers.csv",
      mapping: { cardinality: "1:1",
        key_pairs: [{ src: "customer_id", tgt: "customer_id" }],
        columns: [{ tgt: "full_name", transform: "first_name + ' ' + last_name" },
                  { src: "email", tgt: "email" },
                  { src: "segment", tgt: "segment" }] } },
    { name: "orders-to-stg", type: "pair",
      source_file: "samples/orders_src.csv", target_file: "samples/stg_orders.csv",
      mapping: { cardinality: "1:1",
        key_pairs: [{ src: "order_id", tgt: "order_id" }],
        columns: [{ tgt: "order_total", transform: "qty * unit_price", tolerance: 0.01 },
                  { src: "status", tgt: "status" }],
        aggregates: [{ src: "order_total", tgt: "order_total", op: "sum", tolerance: 0.5 }] } },
    { name: "orders-to-lines", type: "pair",
      source_file: "samples/orders_src.csv", target_file: "samples/order_lines.csv",
      mapping: { cardinality: "1:N",
        key_pairs: [{ src: "order_id", tgt: "order_id" }], columns: [] } },
    { name: "txn-to-daily", type: "pair",
      source_file: "samples/txn.csv", target_file: "samples/daily_summary.csv",
      mapping: { cardinality: "N:1",
        key_pairs: [{ src: "txn_date", tgt: "txn_date" }], columns: [],
        aggregates: [{ src: "amount", tgt: "total_amount", op: "sum", tolerance: 0.01 }] } },
    { name: "parts-audit", type: "audit",
      source_file: "samples/parts_inventory.csv", use_ai: false, fail_under: 50 },
  ],
};
$("#batch-spec").value = JSON.stringify(SAMPLE_BATCH, null, 2);

$("#btn-batch").onclick = async () => {
  const txt = $("#batch-spec").value.trim();
  if (!txt) return toast("Paste a JSON manifest first", true);
  let manifest;
  try { manifest = JSON.parse(txt); }
  catch (e) { return toast("Manifest must be JSON here (YAML works from the CLI): " + e.message, true); }
  const btn = $("#btn-batch"); btn.disabled = true; btn.textContent = "Running…";
  try {
    const r = await api("/api/batch", { method: "POST", body: JSON.stringify({ manifest }) });
    renderBatch(r);
    await refreshSources(); await fillMapSources();
  } catch (err) { toast("Batch failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Run batch"; }
};

function renderBatch(r) {
  const head = `<div class="sectionlabel">${esc(r.name)} · ` +
    (r.passed ? `<span class="pill pill-good">PASSED</span>`
              : `<span class="pill pill-crit">FAILED</span>`) +
    ` · ${r.jobs_failed} / ${r.jobs_total} jobs failed</div>`;
  const rows = (r.results || []).map(j => {
    const detail = j.error ||
      (j.checks ? `${j.checks.filter(c => c.passed).length}/${j.checks.length} checks` : "") ||
      (j.score !== undefined ? `score ${j.score}` : "") ||
      (j.passed ? "ok" : "");
    return `<tr>
      <td>${j.passed ? '<span class="pill pill-good">pass</span>'
                     : '<span class="pill pill-crit">fail</span>'}</td>
      <td><b>${esc(j.name)}</b></td><td>${esc(j.type)}</td>
      <td class="mono">${esc(detail)}</td></tr>`;
  }).join("");
  $("#batch-result").innerHTML = head + `<table>
    <thead><tr><th>Status</th><th>Job</th><th>Type</th><th>Detail</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/* ---------- AI failure analysis ---------- */
function renderAnalysis(a, boxId, tableId) {
  const box = $(boxId), wrap = $(tableId);
  if (!a) { box.classList.add("hidden"); wrap.classList.add("hidden"); return; }
  box.innerHTML = `<b>${esc(a.summary || "")}</b>` +
    (a.overall_severity ? ` <span class="pill ${sevPill(a.overall_severity)}">${esc(a.overall_severity)}</span>` : "") +
    (a.generated_by === "heuristic" ? ` <span class="pill pill-info">heuristic</span>` : "");
  box.classList.remove("hidden");
  const issues = a.issues || [];
  if (!issues.length) { wrap.classList.add("hidden"); return; }
  const rows = issues.map(i => `<tr>
    <td><b>${esc(i.rule)}</b><div class="muted tiny">${esc(i.column ?? "table")}</div></td>
    <td>${esc(i.root_cause || "")}</td>
    <td>${esc(i.recommended_fix || "")}</td>
    <td><span class="pill ${i.priority === "high" ? "pill-crit" : i.priority === "medium" ? "pill-warn" : "pill-info"}">${esc(i.priority || "")}</span></td>
  </tr>`).join("");
  wrap.innerHTML = `<div class="sectionlabel">What to fix (worst first)</div><table>
    <thead><tr><th>Issue</th><th>Likely root cause</th><th>Recommended fix</th><th>Priority</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
  wrap.classList.remove("hidden");
}

$("#btn-analyze").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-analyze"); btn.disabled = true; btn.textContent = "Analysing…";
  try {
    const a = await api(`/api/analyze?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    renderAnalysis(a, "#ai-analysis", "#ai-issues");
  } catch (err) { toast("Analysis failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Explain failures (AI)"; }
};

/* ---------- audit & report ---------- */
$("#btn-audit").onclick = async () => {
  if (!need()) return;
  const btn = $("#btn-audit"); btn.disabled = true; btn.textContent = "Auditing…";
  try {
    const a = await api(`/api/audit?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`, { method: "POST" });
    renderAudit(a);
    toast("Audit complete — export the report below");
  } catch (err) { toast("Audit failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Audit this table"; }
};

function renderAudit(a) {
  const prof = a.profile || {}, run = a.run || {}, anom = a.anomalies || {};
  $("#audit-summary").innerHTML = [
    ["Rows", (prof.row_count ?? "—").toLocaleString?.() ?? "—"],
    ["Columns", prof.column_count ?? "—"],
    ["DQ score", run.score != null ? run.score + " / 100" : "—"],
    ["Rules passed", `${run.passed_rules ?? "—"} / ${run.total_rules ?? "—"}`],
    ["Anomalies", anom.count ?? "—"],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  renderAnalysis(a.analysis, "#audit-analysis", "#audit-issues");
  renderHistory(a.history || []);
}

async function loadHistory() {
  const wrap = $("#history-table"); if (!wrap) return;
  if (!state.source || !state.dataset) { wrap.innerHTML = ""; return; }
  try {
    const hist = await api(`/api/history?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}`);
    renderHistory(hist);
  } catch {}
}

function renderHistory(hist) {
  const wrap = $("#history-table");
  if (!hist.length) { wrap.innerHTML = ""; return; }
  const rows = hist.slice(0, 15).map(h => `<tr>
    <td>${esc(String(h.started_at || "").slice(0, 19).replace("T", " "))}</td>
    <td class="num" style="color:${scoreColor(h.score ?? 0)};font-weight:600">${h.score ?? "—"}</td>
    <td class="num">${h.passed_rules ?? "—"}</td>
    <td class="num">${h.failed_rules ?? "—"}</td>
  </tr>`).join("");
  wrap.innerHTML = `<div class="sectionlabel">Recent runs for this dataset</div><table>
    <thead><tr><th>When (UTC)</th><th class="num">DQ score</th><th class="num">Passed</th><th class="num">Failed</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

async function downloadReport(fmt) {
  if (!need()) return;
  const btn = $(`#btn-${fmt}`); btn.disabled = true;
  try {
    const url = `/api/report?source=${encodeURIComponent(state.source)}&dataset=${encodeURIComponent(state.dataset)}&format=${fmt}`;
    const r = await fetch(url);
    if (!r.ok) {
      let msg = r.statusText;
      try { msg = (await r.json()).detail || msg; } catch {}
      throw new Error(msg);
    }
    const blob = await r.blob();
    const cd = r.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="?([^";]+)"?/);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = (m && m[1]) || `datavigil_report.${fmt}`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast(`${fmt.toUpperCase()} report downloaded`);
  } catch (err) { toast("Report failed: " + err.message, true); }
  finally { btn.disabled = false; }
}
$("#btn-docx").onclick = () => downloadReport("docx");
$("#btn-pdf").onclick = () => downloadReport("pdf");

/* ---------- schema audit (all tables) ---------- */
$("#btn-audit-schema").onclick = async () => {
  if (!state.source) return toast("Pick a source first", true);
  const btn = $("#btn-audit-schema");
  btn.disabled = true; btn.textContent = "Auditing schema…";
  try {
    const a = await api(`/api/audit/schema?source=${encodeURIComponent(state.source)}`,
                        { method: "POST" });
    renderSchemaAudit(a);
    toast(`Schema audit complete — ${a.summary?.tables_audited ?? 0} tables`);
  } catch (err) { toast("Schema audit failed: " + err.message, true); }
  finally { btn.disabled = false; btn.textContent = "Audit whole schema"; }
};

function renderSchemaAudit(a) {
  $("#schema-audit").classList.remove("hidden");
  const s = a.summary || {};
  $("#schema-summary").innerHTML = [
    ["Tables audited", s.tables_audited ?? "—"],
    ["Avg DQ score", s.avg_score != null ? s.avg_score + " / 100" : "—"],
    ["Worst table", s.min_score != null ? s.min_score + " / 100" : "—"],
    ["Rules failed", `${s.total_failed_rules ?? "—"} / ${s.total_rules ?? "—"}`],
    ["Anomalies", s.total_anomalies ?? "—"],
    ["Could not audit", s.tables_failed ?? "—"],
  ].map(([k, v]) => `<div class="card"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");

  const rows = (a.tables || []).map(t => `<tr>
    <td>${esc(t.dataset)}</td>
    <td class="num" style="color:${t.score == null ? "inherit" : scoreColor(t.score)};font-weight:600">${t.score == null ? "—" : t.score}</td>
    <td class="num">${t.rows == null ? "—" : t.rows.toLocaleString()}</td>
    <td class="num">${t.rules_failed} / ${t.rules_total}</td>
    <td class="num">${t.anomalies}</td>
    <td>${esc(t.severity || "—")}</td>
  </tr>`).join("");
  const errRows = (a.errors || []).map(e =>
    `<tr><td>${esc(e.dataset)}</td><td colspan="5" class="muted">${esc(e.error)}</td></tr>`).join("");
  $("#schema-tables").innerHTML = `<div class="sectionlabel">Score by table (worst first)</div><table>
    <thead><tr><th>Table</th><th class="num">Score</th><th class="num">Rows</th><th class="num">Rules failed</th><th class="num">Anomalies</th><th>Severity</th></tr></thead>
    <tbody>${rows}${errRows}</tbody></table>`;
}

async function downloadSchemaReport(fmt) {
  if (!state.source) return toast("Pick a source first", true);
  const btn = $(`#btn-schema-${fmt}`); btn.disabled = true;
  try {
    const url = `/api/report/schema?source=${encodeURIComponent(state.source)}&format=${fmt}`;
    const r = await fetch(url);
    if (!r.ok) {
      let msg = r.statusText;
      try { msg = (await r.json()).detail || msg; } catch {}
      throw new Error(msg);
    }
    const blob = await r.blob();
    const cd = r.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="?([^";]+)"?/);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = (m && m[1]) || `datavigil_schema_report.${fmt}`;
    a.click();
    URL.revokeObjectURL(a.href);
    toast(`Schema ${fmt.toUpperCase()} report downloaded`);
  } catch (err) { toast("Schema report failed: " + err.message, true); }
  finally { btn.disabled = false; }
}
$("#btn-schema-docx").onclick = () => downloadSchemaReport("docx");
$("#btn-schema-pdf").onclick = () => downloadSchemaReport("pdf");

/* ---------- LLM settings ---------- */
const _modelHints = {
  bedrock: "us.amazon.nova-pro-v1:0",
  ollama: "llama3.1",
  openai: "gpt-4o",
  azure_openai: "",
  none: "",
};
// which fields are visible per provider + AWS auth method
function updateLlmFields() {
  const p = $("#llm-provider").value;
  const auth = $("#llm-aws-auth").value;
  const show = (id, on) => $(id).classList.toggle("hidden", !on);
  const aws = p === "bedrock";
  show("#f-llm-region", aws);
  show("#f-llm-aws-auth", aws);
  show("#f-llm-aws-profile", aws && auth === "profile");
  show("#f-llm-aws-access", aws && (auth === "keys" || auth === "keys_session"));
  show("#f-llm-aws-secret", aws && (auth === "keys" || auth === "keys_session"));
  show("#f-llm-aws-session", aws && auth === "keys_session");
  show("#f-llm-aws-apikey", aws && auth === "api_key");
  show("#f-llm-base-url", p === "ollama" || p === "openai" || p === "azure_openai");
  show("#f-llm-api-key", p === "openai" || p === "azure_openai");
}
$("#llm-provider").onchange = (e) => {
  const hint = _modelHints[e.target.value];
  if (hint !== undefined && hint) $("#llm-model").value = hint;
  updateLlmFields();
};
$("#llm-aws-auth").onchange = updateLlmFields;

$("#settings-btn").onclick = async () => {
  try {
    const c = await api("/api/llm/config");
    $("#llm-provider").value = c.provider || "ollama";
    $("#llm-model").value = c.model || "";
    $("#llm-region").value = c.region || "";
    $("#llm-aws-auth").value = c.aws_auth || "profile";
    $("#llm-aws-profile").value = c.aws_profile || "";
    $("#llm-base-url").value = c.base_url || "";
    // secrets are never sent back — show a marker when one is stored
    const mark = (id, has, ph) => {
      const el = $(id); el.value = "";
      el.placeholder = has ? "•••••• (saved — blank keeps it)" : ph;
    };
    mark("#llm-api-key", c.has_api_key, "API key");
    mark("#llm-aws-access", c.has_aws_access_key, "AKIA…");
    mark("#llm-aws-secret", c.has_aws_secret_key, "secret access key");
    mark("#llm-aws-session", c.has_aws_session_token, "session token");
    mark("#llm-aws-apikey", c.has_bedrock_api_key, "Bedrock API key");
    $("#llm-enabled").checked = !!c.enabled;
    updateLlmFields();
  } catch {}
  $("#settings-modal").classList.remove("hidden");
};
$("#llm-cancel").onclick = () => $("#settings-modal").classList.add("hidden");
$("#settings-modal").onclick = (e) => {
  if (e.target.id === "settings-modal") $("#settings-modal").classList.add("hidden");
};
$("#llm-save").onclick = async () => {
  const body = {
    provider: $("#llm-provider").value,
    model: $("#llm-model").value.trim() || null,
    region: $("#llm-region").value.trim() || null,
    aws_profile: $("#llm-aws-profile").value.trim() || null,
    aws_auth: $("#llm-aws-auth").value,
    base_url: $("#llm-base-url").value.trim() || null,
    enabled: $("#llm-enabled").checked,
  };
  // secret fields: blank = keep what's already saved
  for (const [k, id] of [["api_key", "llm-api-key"],
    ["aws_access_key_id", "llm-aws-access"],
    ["aws_secret_access_key", "llm-aws-secret"],
    ["aws_session_token", "llm-aws-session"],
    ["bedrock_api_key", "llm-aws-apikey"]]) {
    const v = $("#" + id).value.trim();
    if (v) body[k] = v;
  }
  try {
    const h = await api("/api/llm/config", { method: "POST", body: JSON.stringify(body) });
    $("#settings-modal").classList.add("hidden");
    const badge = $("#llm-badge");
    if (h.ok) { badge.textContent = `LLM: ${h.model}`; badge.className = "badge badge-ok"; }
    else { badge.textContent = "LLM: offline"; badge.className = "badge badge-off";
           toast("Saved, but the model did not respond: " + (h.error || ""), true); }
  } catch (err) { toast("Save failed: " + err.message, true); }
};

/* ---------- ask ---------- */
$("#btn-ask").onclick = ask;
$("#ask-input").onkeydown = (e) => { if (e.key === "Enter") ask(); };
async function ask() {
  if (!need()) return;
  const q = $("#ask-input").value.trim(); if (!q) return;
  const log = $("#chat-log");
  log.insertAdjacentHTML("beforeend", `<div class="msg user">${esc(q)}</div>`);
  $("#ask-input").value = "";
  log.insertAdjacentHTML("beforeend", `<div class="msg bot" id="pending">…</div>`);
  log.scrollTop = log.scrollHeight;
  try {
    const { answer } = await api("/api/ask", { method: "POST",
      body: JSON.stringify({ source: state.source, dataset: state.dataset, question: q }) });
    $("#pending").textContent = answer; $("#pending").id = "";
  } catch (err) { $("#pending").textContent = "⚠ " + err.message; $("#pending").id = ""; }
  log.scrollTop = log.scrollHeight;
}

/* ---------- boot ---------- */
(async () => {
  try {
    const h = await api("/api/health");
    const badge = $("#llm-badge");
    if (h.llm?.ok) { badge.textContent = `LLM: ${h.llm.model}`; badge.className = "badge badge-ok"; }
    else { badge.textContent = "LLM: offline"; badge.className = "badge badge-off"; }
    if (h.mcp_available === false) $("#mcp-note").classList.remove("hidden");
  } catch {}
  await refreshSources();
  try {
    await fillMapSources();
    await Promise.all([fillMapDatasets("#map-src-a", "#map-ds-a"),
                       fillMapDatasets("#map-src-b", "#map-ds-b")]);
    await refreshMappings();
  } catch {}
})();

/* ---------- govern: catalog / lineage / glossary ---------- */
const lvlPill = (l) => ({ restricted: "pill-crit", confidential: "pill-warn",
  internal: "pill-info" }[l] || "pill-info");

async function loadGovern() {
  // catalog
  try {
    const cat = await api("/api/catalog");
    $("#gov-catalog").innerHTML = cat.length
      ? `<table><thead><tr><th>dataset</th><th>owner</th><th>steward</th>
         <th>tier</th><th>sensitivity</th><th>tags</th>
         <th class="num">classified cols</th></tr></thead><tbody>` +
        cat.map(e => `<tr>
          <td class="mono">${e.source}.${e.dataset}</td>
          <td>${e.owner || '<span class="muted">—</span>'}</td>
          <td>${e.steward || '<span class="muted">—</span>'}</td>
          <td>${e.tier ? `<span class="pill pill-info">${e.tier}</span>` : ""}</td>
          <td><span class="pill ${lvlPill(e.level)}">${e.level}</span></td>
          <td>${(e.tags || []).map(t => `<span class="pill pill-info" style="margin-right:4px">${t}</span>`).join("")}</td>
          <td class="num">${Object.keys(e.columns || {}).length}</td>
        </tr>`).join("") + `</tbody></table>`
      : `<p class="muted">Nothing catalogued yet — classify a dataset or save stewardship below.</p>`;
  } catch {}

  // stewardship form for the selected dataset
  if (state.source && state.dataset) {
    try {
      const e = await api(`/api/catalog/${encodeURIComponent(state.source)}/${encodeURIComponent(state.dataset)}`);
      $("#gov-owner").value = e.owner || "";
      $("#gov-steward").value = e.steward || "";
      $("#gov-tier").value = e.tier || "";
      $("#gov-tags").value = (e.tags || []).join(", ");
      $("#gov-desc").value = e.description || "";
      renderGovColumns(e);
    } catch {}
  }

  // lineage
  try {
    const g = await api("/api/lineage");
    $("#lin-table").innerHTML = g.edges.length
      ? `<table><thead><tr><th>upstream</th><th></th><th>downstream</th>
         <th>job</th><th class="num">cols</th><th></th></tr></thead><tbody>` +
        g.edges.map(e => `<tr>
          <td class="mono">${e.upstream}</td><td>→</td>
          <td class="mono">${e.downstream}</td><td>${e.job}</td>
          <td class="num">${(e.column_map || []).length}</td>
          <td><button class="btn ghost lin-del" data-id="${e.id}">rm</button></td>
        </tr>`).join("") + `</tbody></table>`
      : `<p class="muted">No edges — reconcile a mapping or add one above.</p>`;
  } catch {}

  // glossary
  try {
    const terms = await api("/api/glossary");
    $("#gl-table").innerHTML = terms.length
      ? `<table><thead><tr><th>term</th><th>definition</th><th>owner</th>
         <th>columns</th><th></th></tr></thead><tbody>` +
        terms.map(t => `<tr>
          <td><b>${t.name}</b></td><td>${t.definition || ""}</td>
          <td>${t.owner || ""}</td>
          <td class="mono tiny">${(t.columns || []).join("<br/>")}</td>
          <td><button class="btn ghost gl-del" data-name="${t.name}">rm</button></td>
        </tr>`).join("") + `</tbody></table>`
      : `<p class="muted">No terms yet.</p>`;
  } catch {}
}

function renderGovColumns(entry) {
  const cols = Object.entries(entry.columns || {});
  $("#gov-columns").innerHTML = cols.length
    ? `<table><thead><tr><th>column</th><th>classification</th>
       <th>level</th><th>evidence</th><th>confirmed</th></tr></thead><tbody>` +
      cols.map(([c, m]) => `<tr>
        <td class="mono">${c}</td>
        <td>${m.classification || ""}</td>
        <td><span class="pill ${lvlPill(m.level)}">${m.level || ""}</span></td>
        <td class="tiny muted">${(m.signals || []).join("; ")}</td>
        <td>${m.confirmed ? "✔" : '<span class="muted">auto</span>'}</td>
      </tr>`).join("") + `</tbody></table>` : "";
}

$("#btn-gov-refresh").onclick = loadGovern;

$("#btn-gov-save").onclick = async () => {
  if (!state.source || !state.dataset) { toast("select a dataset first"); return; }
  const fields = {
    owner: $("#gov-owner").value || null,
    steward: $("#gov-steward").value || null,
    tier: $("#gov-tier").value || null,
    description: $("#gov-desc").value || null,
    tags: $("#gov-tags").value.split(",").map(s => s.trim()).filter(Boolean),
  };
  try {
    await api(`/api/catalog/${encodeURIComponent(state.source)}/${encodeURIComponent(state.dataset)}`,
              { method: "PUT", body: JSON.stringify(fields) });
    loadGovern();
  } catch (err) { toast(err.message, true); }
};

$("#btn-gov-classify").onclick = async () => {
  if (!state.source || !state.dataset) { toast("select a dataset first"); return; }
  try {
    const e = await api(`/api/catalog/${encodeURIComponent(state.source)}/${encodeURIComponent(state.dataset)}/classify`,
                        { method: "POST" });
    renderGovColumns(e);
    loadGovern();
  } catch (err) { toast(err.message, true); }
};

$("#btn-lin-add").onclick = async () => {
  const up = $("#lin-up").value.trim(), dn = $("#lin-down").value.trim();
  if (!up || !dn) return;
  const job = $("#lin-job").value.trim() || "manual";
  try {
    await api("/api/lineage", { method: "POST",
      body: JSON.stringify({ upstream: up, downstream: dn, job }) });
    $("#lin-up").value = $("#lin-down").value = $("#lin-job").value = "";
    loadGovern();
  } catch (err) { toast(err.message, true); }
};

$("#lin-table").onclick = async (e) => {
  const b = e.target.closest(".lin-del");
  if (!b) return;
  await api(`/api/lineage/${b.dataset.id}`, { method: "DELETE" });
  loadGovern();
};

$("#btn-lin-impact").onclick = async () => {
  const n = $("#lin-impact-node").value.trim();
  if (!n) return;
  const r = await api(`/api/lineage/${encodeURIComponent(n)}/impact`);
  $("#lin-impact").innerHTML =
    `<div class="sectionlabel">Impact of ${r.node} — ${r.impact_count} downstream node(s)</div>` +
    (r.affected.length
      ? `<table><thead><tr><th>node</th><th>sensitivity</th><th>tier</th>
         <th>owner</th></tr></thead><tbody>` +
        r.affected.map(a => `<tr><td class="mono">${a.node}</td>
          <td><span class="pill ${lvlPill(a.level)}">${a.level}</span></td>
          <td>${a.tier || ""}</td><td>${a.owner || ""}</td></tr>`).join("") +
        `</tbody></table>` : "");
};

$("#btn-gl-add").onclick = async () => {
  const name = $("#gl-name").value.trim();
  if (!name) return;
  await api(`/api/glossary/${encodeURIComponent(name)}`, { method: "PUT",
    body: JSON.stringify({
      definition: $("#gl-def").value,
      owner: $("#gl-owner").value || null,
      columns: $("#gl-cols").value.split(",").map(s => s.trim()).filter(Boolean) }) });
  $("#gl-name").value = $("#gl-def").value = $("#gl-owner").value = $("#gl-cols").value = "";
  loadGovern();
};

$("#gl-table").onclick = async (e) => {
  const b = e.target.closest(".gl-del");
  if (!b) return;
  await api(`/api/glossary/${encodeURIComponent(b.dataset.name)}`, { method: "DELETE" });
  loadGovern();
};

/* ---------- ETL designer ---------- */
const etl = { nodes: [], edges: [], selected: null,
              comps: {}, seq: 0, srcs: null, dsc: {} };

async function etlInit() {
  if (!Object.keys(etl.comps).length) {
    try {
      for (const c of await api("/api/etl/components")) etl.comps[c.type] = c;
      $("#etl-palette").innerHTML = Object.values(etl.comps).map(c =>
        `<span class="etl-pal" draggable="true" data-t="${c.type}" title="${esc(c.desc)}">${c.label}</span>`
      ).join("");
    } catch {}
  }
  try {
    const list = await api("/api/etl");
    $("#etl-load").innerHTML = `<option value="">—</option>` +
      list.map(n => `<option>${n}</option>`).join("");
  } catch {}
  try {   // sources for the property-form dropdowns (cached)
    etl.srcs = (await api("/api/sources")).map(s => s.name);
  } catch { etl.srcs = etl.srcs || []; }
}

$("#etl-palette").addEventListener("click", (e) => {
  const p = e.target.closest(".etl-pal");
  if (p) etlAddNode(p.dataset.t);
});

/* palette -> canvas drag & drop */
$("#etl-palette").addEventListener("dragstart", (e) => {
  const p = e.target.closest(".etl-pal");
  if (p) e.dataTransfer.setData("text/etl-type", p.dataset.t);
});
const _etlCv = $("#etl-canvas");
_etlCv.addEventListener("dragover", (e) => {
  if (e.dataTransfer.types.includes("text/etl-type")) {
    e.preventDefault(); _etlCv.classList.add("drop-ok");
  }
});
_etlCv.addEventListener("dragleave", () => _etlCv.classList.remove("drop-ok"));
_etlCv.addEventListener("drop", (e) => {
  const t = e.dataTransfer.getData("text/etl-type");
  _etlCv.classList.remove("drop-ok");
  if (!t) return;
  e.preventDefault();
  const r = _etlCv.getBoundingClientRect();
  etlAddNode(t, { x: e.clientX - r.left + _etlCv.scrollLeft - 70,
                  y: e.clientY - r.top + _etlCv.scrollTop - 20 });
});

const ETL_CONFIG_TEMPLATES = {
  source: { source: "my_source", dataset: "table_or_file" },
  target: { mode: "table", source: "my_source", dataset: "target_table",
    load_type: "insert" },   // load_type: insert | truncate | upsert (+ keys: ["id"] for upsert)
  expression: { columns: [{ name: "new_col", expr: "col_a + col_b" }] },
  filter: { condition: "amount > 0" },
  sorter: { by: ["col"], order: ["asc"] },
  rank: { by: "amount", group_by: ["region"], top_n: 5 },
  sequence: { as: "seq_id", start: 1 },
  select: { columns: [], rename: {}, drop: [] },
  lookup: { source: "ref_source", dataset: "ref_table", key: "id",
            return_columns: ["name"] },
  joiner: { master_key: "id", how: "inner" },
  union: {},
  router: { groups: [{ name: "valid", condition: "amount > 0" },
                     { name: "bad", condition: "amount <= 0" }] },
  aggregator: { group_by: ["key"],
                aggs: [{ col: "amount", op: "sum", as: "total" }] },
  dedup: { mode: "exact", columns: [] },
  pivot: { index: "row_key", columns: "pivot_col", values: "val",
           agg: "sum" },
  unpivot: { id_vars: ["id"], value_vars: [] },
};

function etlAddNode(type, pos, name, config) {
  const id = "n" + (++etl.seq);
  const n = { id, type, name: name || (type + "_" + etl.seq),
              config: config ??
                JSON.parse(JSON.stringify(ETL_CONFIG_TEMPLATES[type] || {})),
              pos: pos || { x: 30 + (etl.seq % 6) * 160,
                            y: 30 + Math.floor(etl.seq / 6) * 90 } };
  etl.nodes.push(n);
  etlDraw();
  etlSelect(id);
  return n;
}

function etlSpec() {
  return { name: $("#etl-name").value.trim() || "pipeline",
           nodes: etl.nodes.map(n => ({ id: n.id, type: n.type,
             name: n.name, config: n.config, pos: n.pos })),
           edges: etl.edges.map(e => ({ ...e })) };
}

function etlLoadSpec(spec) {
  etl.nodes = spec.nodes.map(n => ({ ...n }));
  etl.edges = spec.edges.map(e => ({ ...e }));
  etl.seq = Math.max(0, ...spec.nodes.map(n => {
    const m = /^n(\d+)$/.exec(n.id); return m ? +m[1] : 0; }));
  etl.selected = null;
  $("#etl-name").value = spec.name || "";
  etlDraw();
}

function etlCenter(n) {
  const el = document.querySelector(`.etl-node[data-id="${n.id}"]`);
  const w = el ? el.offsetWidth : 140, h = el ? el.offsetHeight : 50;
  return { x: n.pos.x + w / 2, y: n.pos.y + h / 2 };
}

/* port model — mirrors engine: router groups are out-ports,
   joiner inputs are in-ports 0 (master) / 1 (detail) */
function etlInPorts(n) {
  const c = etl.comps[n.type] || {};
  if (n.type === "joiner")
    return [{ port: 0, label: "M" }, { port: 1, label: "D" }];
  if ((c.min_inputs || 0) === 0 && (c.max_inputs || 0) === 0) return [];
  return [{ port: null, label: "" }];
}
function etlOutPorts(n) {
  if (n.type === "target") return [];
  if (n.type === "router") {
    const g = ((n.config || {}).groups || []).map(x => x.name)
      .concat(["default"]);
    return g.map(name => ({ port: name, label: name }));
  }
  return [{ port: null, label: "" }];
}

function etlPortXY(nodeId, dir, portVal) {
  const node = etl.nodes.find(n => n.id === nodeId);
  if (!node) return { x: 0, y: 0 };
  const el = [...document.querySelectorAll(
    `.etl-node[data-id="${nodeId}"] .etl-port.${dir}`)]
    .find(p => p.dataset.p === String(portVal ?? ""));
  const cv = $("#etl-canvas").getBoundingClientRect();
  const cvs = $("#etl-canvas");
  if (el) {
    const r = el.getBoundingClientRect();
    return { x: r.left + r.width / 2 - cv.left + cvs.scrollLeft,
             y: r.top + r.height / 2 - cv.top + cvs.scrollTop };
  }
  return etlCenter(node);
}

function etlDraw() {
  const cv = $("#etl-canvas");
  cv.querySelectorAll(".etl-node").forEach(x => x.remove());
  for (const n of etl.nodes) {
    const ins = etlInPorts(n), outs = etlOutPorts(n);
    const el = document.createElement("div");
    el.className = "etl-node" + (etl.selected === n.id ? " sel" : "");
    el.dataset.id = n.id;
    el.style.left = n.pos.x + "px"; el.style.top = n.pos.y + "px";
    el.style.minHeight =
      Math.max(50, 24 + Math.max(ins.length, outs.length) * 15) + "px";
    el.innerHTML = `<div class="n-name">${esc(n.name)}</div>
      <div class="n-type">${etl.comps[n.type]?.label || n.type}</div>
      <div class="n-ops"><span class="n-del" title="delete">✕</span></div>`
      + ins.map((p, i) =>
        `<span class="etl-port in" data-p="${p.port ?? ""}"
           style="top:${16 + i * 15}px" title="input${p.label ? " " + p.label : ""}">
           <span class="plabel">${esc(p.label)}</span></span>`).join("")
      + outs.map((p, i) =>
        `<span class="etl-port out" data-p="${p.port ?? ""}"
           style="top:${16 + i * 15}px" title="output${p.label ? " " + p.label : ""}">
           <span class="plabel">${esc(p.label)}</span></span>`).join("");
    el.onmousedown = (ev) => etlDrag(ev, n);
    el.querySelector(".n-del").onclick = (ev) => { ev.stopPropagation(); etlDelNode(n.id); };
    el.onclick = () => { etlSelect(n.id); };
    el.querySelectorAll(".etl-port.out").forEach(p =>
      p.onmousedown = (ev) => { ev.stopPropagation(); etlWireStart(ev, n, p.dataset.p || null); });
    cv.appendChild(el);
  }
  // edges — anchored port → port
  const svg = $("#etl-edges");
  svg.innerHTML = "";
  for (const e of etl.edges) {
    const a = etl.nodes.find(n => n.id === e.from),
          b = etl.nodes.find(n => n.id === e.to);
    if (!a || !b) continue;
    const p = etlPortXY(e.from, "out", e.from_port),
          q = etlPortXY(e.to, "in", e.to_port);
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    const mx = (p.x + q.x) / 2;
    path.setAttribute("d", `M${p.x},${p.y} C${mx},${p.y} ${mx},${q.y} ${q.x},${q.y}`);
    path.innerHTML = `<title>click to remove ${a.name}${e.from_port ? ":" + e.from_port : ""}→${b.name}${b.type === "joiner" ? " (" + (e.to_port ? "detail" : "master") + ")" : ""}</title>`;
    path.onclick = () => { etl.edges = etl.edges.filter(x => x !== e); etlDraw(); };
    svg.appendChild(path);
  }
  etlShowProps();
}

/* drag a wire from an out-port to an in-port — Informatica-style linking */
function etlWireStart(ev, fromNode, fromPort) {
  ev.preventDefault();
  const svg = $("#etl-edges"), cvs = $("#etl-canvas");
  const cv = cvs.getBoundingClientRect();
  const start = etlPortXY(fromNode.id, "out", fromPort);
  const wire = document.createElementNS("http://www.w3.org/2000/svg", "path");
  wire.setAttribute("class", "wire-tmp");
  svg.appendChild(wire);
  // highlight every in-port that can accept this wire (any node but self)
  const targets = [...document.querySelectorAll(".etl-port.in")]
    .filter(p => p.closest(".etl-node")?.dataset.id !== fromNode.id);
  targets.forEach(p => p.classList.add("hot"));
  const pt = (m) => ({ x: m.clientX - cv.left + cvs.scrollLeft,
                       y: m.clientY - cv.top + cvs.scrollTop });
  const move = (m) => {
    const q = pt(m), mx = (start.x + q.x) / 2;
    wire.setAttribute("d",
      `M${start.x},${start.y} C${mx},${start.y} ${mx},${q.y} ${q.x},${q.y}`);
  };
  move(ev);
  const up = (m) => {
    document.removeEventListener("mousemove", move);
    document.removeEventListener("mouseup", up);
    wire.remove();
    targets.forEach(p => p.classList.remove("hot"));
    const t = document.elementFromPoint(m.clientX, m.clientY)
      ?.closest?.(".etl-port.in");
    if (!t) { toast("drop the wire on an input port"); return; }
    const toEl = t.closest(".etl-node"), toId = toEl?.dataset.id;
    const toNode = etl.nodes.find(n => n.id === toId);
    if (!toNode) return;
    if (toId === fromNode.id) {
      toast("can't wire a node to itself", true); return;
    }
    const toPort = t.dataset.p === "" ? null : +t.dataset.p;
    const toComp = etl.comps[toNode.type] || {};
    if (toNode.type === "joiner")      // replace only the wire on that port
      etl.edges = etl.edges.filter(e =>
        !(e.to === toId && (e.to_port ?? 0) === (toPort ?? 0)));
    else if (toComp.max_inputs === 1)  // single-input: replace existing wire
      etl.edges = etl.edges.filter(e => e.to !== toId);
    // multi-input (union…): keep existing wires, add another
    if (etl.edges.some(e => e.from === fromNode.id && e.to === toId
        && e.from_port === fromPort && e.to_port === toPort)) {
      etlDraw(); return;
    }
    etl.edges.push({ from: fromNode.id, to: toId,
                     from_port: fromPort, to_port: toPort });
    etlDraw();
  };
  document.addEventListener("mousemove", move);
  document.addEventListener("mouseup", up);
}

function etlDrag(ev, n) {
  if (ev.target.closest(".n-ops")) return;
  ev.preventDefault();
  const sx = ev.clientX - n.pos.x, sy = ev.clientY - n.pos.y;
  const move = (m) => {
    n.pos.x = Math.max(0, m.clientX - sx);
    n.pos.y = Math.max(0, m.clientY - sy);
    const el = document.querySelector(`.etl-node[data-id="${n.id}"]`);
    el.style.left = n.pos.x + "px"; el.style.top = n.pos.y + "px";
    // redraw just the edges touching n
    etlDrawEdgesOnly();
  };
  const up = () => { document.removeEventListener("mousemove", move);
                     document.removeEventListener("mouseup", up); };
  document.addEventListener("mousemove", move);
  document.addEventListener("mouseup", up);
}

function etlDrawEdgesOnly() { etlDraw(); }

function etlSelect(id) {
  etl.selected = id;
  etlDraw();
}

function etlDelNode(id) {
  etl.nodes = etl.nodes.filter(n => n.id !== id);
  etl.edges = etl.edges.filter(e => e.from !== id && e.to !== id);
  if (etl.selected === id) etl.selected = null;
  etlDraw();
}

/* ---------- per-component property forms (Informatica-style dialogs) ----------
   Field types: text | num | bool | select{options} | source | dataset{src} |
   collist (comma input <-> array) | rows{cols,pack?,unpack?,keys?}.
   `show: cfg => bool` hides conditional fields; `refresh:true` re-renders
   the form on change (for fields others depend on, e.g. target mode). */
const _AGG_OPS = ["sum","count","avg","min","max","first","last","nunique",
                  "std","median"];
const ETL_FORMS = {
  source: [
    {k:"source", label:"source", type:"source", req:1},
    {k:"dataset", label:"dataset", type:"dataset", src:"source", req:1},
    {k:"limit", label:"row limit", type:"num"}],
  target: [
    {k:"mode", label:"mode", type:"select",
     options:["preview","file","dataset","table"], refresh:true, req:1},
    {k:"path", label:"output path", type:"text",
     show:c=>["file","dataset"].includes(c.mode), req:1},
    {k:"format", label:"format", type:"select", options:["csv","parquet"],
     show:c=>c.mode==="file"},
    {k:"source", label:"target source", type:"source",
     show:c=>c.mode==="table", req:1},
    {k:"dataset", label:"target table", type:"dataset", src:"source",
     show:c=>c.mode==="table", req:1},
    {k:"load_type", label:"load type", type:"select",
     options:["insert","truncate","upsert","fail"], show:c=>c.mode==="table",
     cur:c=>c.load_type || ({append:"insert",replace:"truncate",fail:"fail"}[c.if_exists]) || "insert",
     refresh:true},
    {k:"keys", label:"upsert keys (comma-separated)", type:"collist",
     show:c=>c.mode==="table" && (c.load_type==="upsert" ||
       (!c.load_type && c.if_exists==="upsert"))}],
  expression: [
    {k:"columns", label:"derived columns", type:"rows", req:1,
     cols:[{k:"name",label:"name"},{k:"expr",label:"expression"}]}],
  filter: [
    {k:"condition", label:"condition", type:"text", req:1}],
  sorter: [
    {k:"sort", label:"sort columns", type:"rows", req:1,
     keys:["by","order"],
     cols:[{k:"column",label:"column"},
           {k:"dir",label:"order",type:"select",options:["asc","desc"]}],
     pack:r=>({by:r.map(x=>x.column).filter(Boolean),
               order:r.map(x=>x.dir||"asc")}),
     unpack:c=>(c.by||[]).map((x,i)=>({column:x,dir:(c.order||[])[i]||"asc"}))}],
  rank: [
    {k:"by", label:"rank by", type:"text", req:1},
    {k:"order", label:"order", type:"select", options:["desc","asc"]},
    {k:"group_by", label:"group by", type:"collist"},
    {k:"as", label:"rank column", type:"text"},
    {k:"top_n", label:"top N", type:"num"}],
  sequence: [
    {k:"as", label:"sequence column", type:"text"},
    {k:"start", label:"start at", type:"num"}],
  select: [
    {k:"columns", label:"keep columns", type:"collist"},
    {k:"renames", label:"rename", type:"rows", keys:["rename"],
     cols:[{k:"from",label:"from"},{k:"to",label:"to"}],
     pack:r=>({rename:Object.fromEntries(
                r.map(x=>[x.from,x.to]).filter(([a,b])=>a&&b))}),
     unpack:c=>Object.entries(c.rename||{}).map(([from,to])=>({from,to}))},
    {k:"drop", label:"drop columns", type:"collist"}],
  lookup: [
    {k:"source", label:"ref source", type:"source", req:1},
    {k:"dataset", label:"ref dataset", type:"dataset", src:"source", req:1},
    {k:"key", label:"join key (input side)", type:"text", req:1},
    {k:"ref_key", label:"ref key (if different)", type:"text"},
    {k:"return_columns", label:"return columns", type:"collist"}],
  joiner: [
    {k:"master_key", label:"master key", type:"text", req:1},
    {k:"detail_key", label:"detail key (if different)", type:"text"},
    {k:"how", label:"join type", type:"select",
     options:["inner","left","right","outer"]}],
  union: [
    {k:"align_columns", label:"align columns by name", type:"bool"}],
  router: [
    {k:"groups", label:"output groups", type:"rows", req:1,
     cols:[{k:"name",label:"group"},{k:"condition",label:"condition"}]}],
  aggregator: [
    {k:"group_by", label:"group by", type:"collist"},
    {k:"aggs", label:"aggregates", type:"rows", req:1,
     cols:[{k:"col",label:"column"},
           {k:"op",label:"op",type:"select",options:_AGG_OPS},
           {k:"as",label:"as"}]}],
  dedup: [
    {k:"mode", label:"mode", type:"select", options:["exact","semantic"],
     refresh:true},
    {k:"columns", label:"key columns", type:"collist"},
    {k:"threshold", label:"similarity threshold", type:"num",
     show:c=>c.mode==="semantic"}],
  pivot: [
    {k:"index", label:"row keys", type:"collist", req:1},
    {k:"columns", label:"column field", type:"text", req:1},
    {k:"values", label:"value field", type:"text", req:1},
    {k:"agg", label:"aggregate", type:"select", options:_AGG_OPS}],
  unpivot: [
    {k:"id_vars", label:"id columns", type:"collist"},
    {k:"value_vars", label:"value columns", type:"collist"},
    {k:"name_col", label:"name column", type:"text"},
    {k:"value_col", label:"value column", type:"text"}],
};

async function etlFillDatasets(sel, srcName, curVal) {
  if (!srcName) {
    sel.innerHTML = `<option value="">— pick a source first —</option>`;
    return;
  }
  if (!etl.dsc[srcName]) {
    try {
      const r = await api(
        `/api/sources/${encodeURIComponent(srcName)}/datasets`);
      etl.dsc[srcName] = r.datasets || [];
    } catch { etl.dsc[srcName] = []; }
  }
  const opts = etl.dsc[srcName];
  sel.innerHTML = `<option value="">—</option>` +
    opts.map(d => `<option ${d === curVal ? "selected" : ""}>${esc(d)}</option>`)
        .join("") +
    (curVal && !opts.includes(curVal)
       ? `<option selected>${esc(curVal)}</option>` : "");
}

/* canonical stringify (key-order independent) for semantic comparison */
function etlCanon(o) {
  if (Array.isArray(o)) return "[" + o.map(etlCanon).join(",") + "]";
  if (o && typeof o === "object")
    return "{" + Object.keys(o).sort()
      .map(k => JSON.stringify(k) + ":" + etlCanon(o[k])).join(",") + "}";
  return JSON.stringify(o);
}

function etlRenderForm(n) {
  const host = $("#etl-p-form");
  if (!host) return;
  const spec = ETL_FORMS[n.type];
  host.innerHTML = "";
  if (!spec || !spec.length) {
    host.innerHTML = `<div class="tiny muted">no configurable properties</div>`;
    host.dataset.vis = "";
    return;
  }
  host.dataset.vis = spec.filter(f => !f.show || f.show(n.config))
    .map(f => f.k + ":" + f.type).join("|");
  for (const f of spec) {
    if (f.show && !f.show(n.config)) continue;
    const wrap = document.createElement("div");
    wrap.className = "etl-f";
    const req = f.req ? `<span class="etl-req">*</span>` : "";
    if (f.type === "rows") {
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>`;
      const tbl = document.createElement("table");
      tbl.className = "etl-rows"; tbl.dataset.f = f.k;
      tbl.innerHTML = `<thead><tr>${f.cols.map(c =>
        `<th>${esc(c.label)}</th>`).join("")}<th></th></tr></thead><tbody></tbody>`;
      const tb = tbl.querySelector("tbody");
      const addRow = (vals = {}) => {
        const tr = document.createElement("tr");
        tr.className = "etl-frow";
        for (const c of f.cols) {
          const td = document.createElement("td");
          td.innerHTML = c.type === "select"
            ? `<select data-ck="${c.k}">${c.options.map(o =>
                `<option ${String(vals[c.k]) === o ? "selected" : ""}>${o}</option>`
              ).join("")}</select>`
            : `<input data-ck="${c.k}" value="${esc(vals[c.k] ?? "")}"/>`;
          td.firstChild.addEventListener("input", () => etlSyncForm(n));
          tr.appendChild(td);
        }
        const td = document.createElement("td");
        td.innerHTML = `<span class="etl-row-del" title="remove">✕</span>`;
        td.firstChild.onclick = () => { tr.remove(); etlSyncForm(n); };
        tr.appendChild(td);
        tb.appendChild(tr);
      };
      const cur = f.unpack ? f.unpack(n.config) : (n.config[f.k] || []);
      (cur.length ? cur : [{}]).forEach(addRow);
      const addBtn = document.createElement("button");
      addBtn.className = "btn ghost etl-row-add"; addBtn.type = "button";
      addBtn.textContent = "+ row";
      addBtn.onclick = () => addRow();
      wrap.appendChild(tbl); wrap.appendChild(addBtn);
    } else if (f.type === "source") {
      const cur = n.config[f.k], opts = etl.srcs || [];
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>
        <select data-fk="${f.k}"><option value="">—</option>
        ${opts.map(s => `<option ${s === cur ? "selected" : ""}>${esc(s)}</option>`).join("")}
        ${cur && !opts.includes(cur) ? `<option selected>${esc(cur)}</option>` : ""}</select>`;
      wrap.querySelector("select").addEventListener("change", () => {
        etlSyncForm(n); etlRenderForm(n);   // refresh dependent datasets
      });
    } else if (f.type === "dataset") {
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>`;
      const sel = document.createElement("select");
      sel.dataset.fk = f.k;
      wrap.appendChild(sel);
      etlFillDatasets(sel, n.config[f.src], n.config[f.k]);
      sel.addEventListener("change", () => etlSyncForm(n));
    } else if (f.type === "select") {
      const cur = f.cur ? f.cur(n.config) : n.config[f.k];
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>
        <select data-fk="${f.k}"><option value="">—</option>
        ${f.options.map(o => `<option ${String(cur) === o ? "selected" : ""}>${o}</option>`).join("")}</select>`;
      wrap.querySelector("select").addEventListener("change", () => {
        etlSyncForm(n);
        if (f.refresh) etlRenderForm(n);
      });
    } else if (f.type === "num") {
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>
        <input type="number" step="any" data-fk="${f.k}" value="${n.config[f.k] ?? ""}"/>`;
      wrap.querySelector("input").addEventListener("input", () => etlSyncForm(n));
    } else if (f.type === "bool") {
      wrap.innerHTML = `<label class="tiny etl-chk">
        <input type="checkbox" data-fk="${f.k}" ${n.config[f.k] !== false ? "checked" : ""}/>
        ${esc(f.label)}</label>`;
      wrap.querySelector("input").addEventListener("change", () => etlSyncForm(n));
    } else {   /* text | collist */
      const v = f.type === "collist"
        ? (n.config[f.k] || []).join(", ") : (n.config[f.k] ?? "");
      wrap.innerHTML = `<label class="tiny">${esc(f.label)}${req}</label>
        <input data-fk="${f.k}" value="${esc(v)}"/>`;
      wrap.querySelector("input").addEventListener("input", () => etlSyncForm(n));
    }
    host.appendChild(wrap);
  }
}

/* reflect JSON edits into the form WITHOUT a full re-render when the
   visible structure is unchanged — a blind re-render destroys the input
   the user is clicking into (the textarea's change event fires on blur,
   i.e. in the middle of that click), swallowing the click and losing
   focus/keystrokes */
function etlRefreshForm(n) {
  const host = $("#etl-p-form");
  if (!host) return;
  const spec = ETL_FORMS[n.type] || [];
  const vis = spec.filter(f => !f.show || f.show(n.config))
    .map(f => f.k + ":" + f.type).join("|");
  if (host.dataset.vis !== vis) { etlRenderForm(n); return; }
  for (const f of spec) {
    if (f.show && !f.show(n.config)) continue;
    if (f.type === "rows") {
      const tbl = host.querySelector(`table.etl-rows[data-f="${f.k}"]`);
      if (!tbl) { etlRenderForm(n); return; }
      const cur = f.unpack ? f.unpack(n.config) : (n.config[f.k] || []);
      const existing = [...tbl.querySelectorAll(".etl-frow")].map(tr => {
        const o = {};
        tr.querySelectorAll("[data-ck]").forEach(el => {
          if (el.value !== "") o[el.dataset.ck] = el.value;
        });
        return o;
      }).filter(o => Object.keys(o).length);
      if (etlCanon(cur) !== etlCanon(existing)) { etlRenderForm(n); return; }
      continue;
    }
    const el = host.querySelector(`[data-fk="${f.k}"]`);
    if (!el || el === document.activeElement) continue;
    if (f.type === "bool") el.checked = n.config[f.k] !== false;
    else if (f.type === "collist") el.value = (n.config[f.k] || []).join(", ");
    else if (f.type === "source" || f.type === "select") {
      const cur = String((f.cur ? f.cur(n.config) : n.config[f.k]) ?? "");
      if (![...el.options].some(o => o.value === cur)) {
        etlRenderForm(n); return;   // unrepresentable value — needs structural rebuild
      }
      el.value = cur;
    } else if (f.type === "dataset") {
      if (![...el.options].some(o => o.value === (n.config[f.k] ?? ""))) {
        etlRenderForm(n); return;
      }
      el.value = n.config[f.k] ?? "";
    } else el.value = n.config[f.k] ?? "";
  }
}

/* form -> config: merge live form values into the JSON draft (keeps
   keys the form doesn't manage), then into n.config + the textarea */
function etlSyncForm(n) {
  const host = $("#etl-p-form");
  if (!host) return;
  const spec = ETL_FORMS[n.type] || [];
  let base;
  try { base = JSON.parse($("#etl-p-config").value || "{}"); }
  catch { base = { ...n.config }; }
  for (const f of spec) for (const k of (f.keys || [f.k])) delete base[k];
  for (const f of spec) {
    if (f.show && !f.show(base)) continue;
    if (f.type === "rows") {
      const rows = [...host.querySelectorAll(
        `table.etl-rows[data-f="${f.k}"] .etl-frow`)].map(tr => {
        const o = {};
        tr.querySelectorAll("[data-ck]").forEach(el => {
          if (el.value !== "") o[el.dataset.ck] = el.value;
        });
        return o;
      }).filter(o => Object.keys(o).length);
      if (f.pack) Object.assign(base, f.pack(rows));
      else if (rows.length) base[f.k] = rows;
    } else {
      const el = host.querySelector(`[data-fk="${f.k}"]`);
      if (!el) continue;
      if (f.type === "bool") base[f.k] = el.checked;
      else if (f.type === "num") {
        if (el.value !== "") base[f.k] = Number(el.value);
      } else if (f.type === "collist") {
        const arr = el.value.split(",").map(s => s.trim()).filter(Boolean);
        if (arr.length) base[f.k] = arr;
      } else if (el.value) base[f.k] = el.value;
    }
  }
  n.config = base;
  $("#etl-p-config").value = JSON.stringify(base, null, 1);
}

function etlShowProps() {
  const n = etl.nodes.find(x => x.id === etl.selected);
  const box = $("#etl-props");
  if (!n) { box.innerHTML = ""; return; }
  const c = etl.comps[n.type] || {};
  box.innerHTML = `<table><tbody>
    <tr><td style="width:110px"><b>${c.label || n.type}</b></td>
        <td class="tiny muted">${esc(c.desc || "")} required: ${(c.required || []).join(", ") || "—"}</td></tr>
    <tr><td>name</td><td><input id="etl-p-name" value="${esc(n.name)}"/></td></tr>
    <tr><td>properties</td><td><div id="etl-p-form"></div></td></tr>
    <tr><td>config (JSON)</td>
        <td><textarea id="etl-p-config" rows="4" class="mono">${esc(JSON.stringify(n.config, null, 1))}</textarea>
        <div class="tiny muted">auto-synced with the form above — edit either</div></td></tr>
    <tr><td></td><td><button id="btn-etl-apply" class="btn ghost">Apply</button>
        <span class="tiny muted"> inputs: ${c.min_inputs ?? 0}${c.max_inputs == null ? "+" : "–" + c.max_inputs}${c.multi_out ? " · multi-output" : ""}</span></td></tr>
  </tbody></table>`;
  etlRenderForm(n);
  $("#etl-p-config").addEventListener("change", () => {
    let cfg;
    try { cfg = JSON.parse($("#etl-p-config").value || "{}"); }
    catch { return; }   /* invalid JSON — Apply will flag it */
    /* no-op edit: re-rendering here would destroy the input the user is
       clicking into (change fires on blur, mid-click) for zero benefit */
    if (etlCanon(cfg) === etlCanon(n.config)) return;
    n.config = cfg;
    etlRefreshForm(n);
  });
  $("#btn-etl-apply").onclick = () => {
    n.name = $("#etl-p-name").value.trim() || n.name;
    try { n.config = JSON.parse($("#etl-p-config").value || "{}"); }
    catch (e) { toast("config is not valid JSON", true); return; }
    etlDraw();
  };
}

function etlResults(html) { $("#etl-results").innerHTML = html; }

function etlErrTable(list, cls) {
  if (!list.length) return "";
  return `<table><tbody>` + list.map(e =>
    `<tr><td><span class="pill ${cls}">${esc(e.node || "pipeline")}</span></td>
         <td>${esc(e.type || "")}</td><td>${esc(e.message)}</td></tr>`).join("")
    + `</tbody></table>`;
}

$("#btn-etl-validate").onclick = async () => {
  const spec = etlSpec();
  try {
    const v = await api("/api/etl/validate", { method: "POST",
      body: JSON.stringify({ spec, sample: +$("#etl-sample").value || 500 }) });
    let html = `<div class="sectionlabel">` +
      (v.valid ? '<span class="pill pill-good">VALID — ran clean on sample</span>'
               : '<span class="pill pill-crit">INVALID</span>') + `</div>`;
    html += etlErrTable(v.errors, "pill-crit") + etlErrTable(v.warnings, "pill-warn");
    if (Object.keys(v.schemas).length) {
      html += `<div class="sectionlabel">Output schemas (sample)</div><table>` +
        Object.entries(v.schemas).map(([n, cols]) =>
          `<tr><td class="mono">${esc(n)}</td><td class="tiny">${esc(JSON.stringify(cols))}</td>
           <td class="num">${JSON.stringify(v.row_counts[n])}</td></tr>`).join("") + `</table>`;
    }
    etlResults(html);
  } catch (e) { toast(e.message, true); }
};

$("#btn-etl-preview").onclick = async () => {
  const spec = etlSpec();
  try {
    const p = await api("/api/etl/preview", { method: "POST",
      body: JSON.stringify({ spec, sample: +$("#etl-sample").value || 500 }) });
    let html = `<div class="sectionlabel">Sample output — ${p.sample} source rows</div>`;
    html += etlErrTable(p.errors, "pill-crit");
    for (const [label, v] of Object.entries(p.views)) {
      html += `<div class="sectionlabel">${esc(label)}
        <span class="pill">${v.row_count} rows</span></div><table><tr>` +
        v.columns.map(c => `<th>${esc(c)}</th>`).join("") + `</tr>` +
        v.rows.map(r => `<tr>` +
          v.columns.map(c => `<td>${esc(r[c] == null ? "" : String(r[c]))}</td>`).join("") +
          `</tr>`).join("") + `</table>`;
    }
    etlResults(html);
  } catch (e) { toast(e.message, true); }
};

$("#btn-etl-run").onclick = async () => {
  const spec = etlSpec();
  if (!spec.nodes.length) return toast("nothing to run", true);
  if (!confirm("Run this pipeline and write to its targets?")) return;
  try {
    const r = await api("/api/etl/start", { method: "POST",
      body: JSON.stringify({ spec }) });
    toast(`run ${r.run_id} started - watch it in the ETL Run tab`);
    runMonWatch(r.run_id);
    $(`.tab[data-view="etlrun"]`).click();
    return;
  } catch (e) { toast(e.message, true); return; }
};

$("#btn-etl-pseudo").onclick = async () => {
  try {
    const r = await api("/api/etl/pseudocode", { method: "POST",
      body: JSON.stringify({ spec: etlSpec() }) });
    etlResults(`<div class="sectionlabel">Pseudocode — copy into a ticket/spec</div>
      <pre class="mono" style="white-space:pre-wrap">${esc(r.pseudocode)}</pre>`);
  } catch (e) { toast(e.message, true); }
};

$("#btn-etl-clear").onclick = () => {
  etl.nodes = []; etl.edges = []; etl.selected = null;
  etl.seq = 0; $("#etl-name").value = ""; etlDraw(); etlResults("");
};

$("#btn-etl-import").onclick = () => $("#etl-import-file").click();
$("#etl-import-file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    const spec = JSON.parse(await f.text());
    if (!Array.isArray(spec.nodes) || !Array.isArray(spec.edges))
      throw new Error("missing nodes/edges arrays");
    etlLoadSpec(spec);
    if (spec.name) $("#etl-name").value = spec.name;
    toast(`imported ${spec.name || f.name} — press Save to persist it`);
  } catch (ex) { toast("not a valid pipeline JSON: " + ex.message, true); }
  e.target.value = "";
});

$("#btn-etl-save").onclick = async () => {
  const spec = etlSpec();
  if (!spec.nodes.length) { toast("nothing to save", true); return; }
  try {
    await api(`/api/etl/${encodeURIComponent(spec.name)}`,
              { method: "PUT", body: JSON.stringify(spec) });
    toast(`saved ${spec.name}`);
    etlInit();                       // refresh saved list
  } catch (e) { toast(e.message, true); }
};

$("#etl-load").onchange = async () => {
  const name = $("#etl-load").value;
  if (!name) return;
  try {
    const spec = await api(`/api/etl/${encodeURIComponent(name)}`);
    etlLoadSpec(spec);
    toast(`loaded ${name}`);
  } catch (e) { toast(e.message, true); }
};

$("#btn-etl-del").onclick = async () => {
  const name = $("#etl-load").value;
  if (!name) { toast("pick a saved pipeline first", true); return; }
  if (!confirm(`Delete pipeline '${name}'?`)) return;
  try {
    await api(`/api/etl/${encodeURIComponent(name)}`, { method: "DELETE" });
    toast(`deleted ${name}`);
    $("#btn-etl-clear").click();
    etlInit();
  } catch (e) { toast(e.message, true); }
};


/* ================ ETL RUN MONITOR ================ */
const runmon = { id: null, idx: 0, timer: null };

function runMonStopTimer() {
  if (runmon.timer) { clearInterval(runmon.timer); runmon.timer = null; }
  $("#run-live-dot")?.classList.add("hidden");
}

async function runMonInit() {
  try {
    const list = await api("/api/etl");
    const sel = $("#run-pipeline");
    const cur = sel.value;
    sel.innerHTML = `<option value="">—</option>` +
      list.map(n => `<option>${esc(n)}</option>`).join("");
    if (list.includes(cur)) sel.value = cur;
    $("#btn-run-start").disabled = !sel.value;
  } catch {}
  runMonHistory();
}

$("#run-pipeline").onchange = () => {
  $("#btn-run-start").disabled = !$("#run-pipeline").value;
};

$("#btn-run-refresh").onclick = () => runMonHistory();

$("#btn-run-start").onclick = async () => {
  const name = $("#run-pipeline").value;
  if (!name) return;
  if (!confirm(`Run pipeline '${name}' now and write to its targets?`)) return;
  try {
    const r = await api("/api/etl/start", { method: "POST",
      body: JSON.stringify({ pipeline: name }) });
    runMonWatch(r.run_id);
  } catch (e) { toast(e.message, true); }
};

$("#btn-run-export").onclick = () => {
  if (!runmon.id) return;
  const a = document.createElement("a");
  a.href = `/api/etl/run/${runmon.id}/export`;
  a.download = "";
  document.body.appendChild(a); a.click(); a.remove();
};

function runMonWatch(runId) {
  runMonStopTimer();
  runmon.id = runId; runmon.idx = 0;
  $("#run-log").innerHTML = "";
  $("#run-node-summary").innerHTML = "";
  $("#btn-run-export").disabled = false;
  $("#run-live-dot").classList.remove("hidden");
  runMonPoll();
  runmon.timer = setInterval(runMonPoll, 800);
}

const _LV = { info: "INFO", success: "OK  ", warn: "WARN", error: "ERR " };
function runMonAppend(events) {
  if (!events.length) return;
  const log = $("#run-log");
  const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  for (const e of events) {
    const line = document.createElement("span");
    const lvl = e.level || "info";
    const ts = (e.ts || "").slice(11, 23);
    const node = e.node ? ` [${e.node}]` : "";
    line.innerHTML =
      `<span class="lg-ts">${esc(ts)}</span>` +
      `<span class="lg-${lvl}">${esc(_LV[lvl] || "INFO")}</span>` +
      (node ? `<span class="lg-node">${esc(node)}</span>` : "") +
      ` ${esc(e.message || "")}` +
      (e.trace ? `\n${esc(e.trace)}` : "") + "\n";
    line.className = `lg-${lvl}`;
    log.appendChild(line);
  }
  if (atBottom) log.scrollTop = log.scrollHeight;
}

function runMonRenderSummary(sum) {
  const pill = `<span class="status-pill ${sum.status}">${sum.status}</span>`;
  const wr = (sum.writes || []).reduce((a, w) => a + (w.rows || 0), 0);
  $("#run-status-line").innerHTML =
    `${pill} run <b>${esc(sum.run_id)}</b> - pipeline <b>${esc(sum.pipeline)}</b>` +
    ` - started ${esc((sum.started || "").slice(11, 19))}` +
    (sum.finished ? ` - finished ${esc(sum.finished.slice(11, 19))}` : " - running...") +
    ` - ${wr} row(s) written` + (sum.errors ? ` - ${sum.errors} error(s)` : "");
  const nodes = Object.entries(sum.nodes || {});
  if (!nodes.length) { $("#run-node-summary").innerHTML = ""; return; }
  $("#run-node-summary").innerHTML =
    `<table><tr><th>node</th><th>type</th><th>status</th>` +
    `<th class="num">rows in</th><th class="num">rows out</th>` +
    `<th class="num">ms</th><th>detail</th></tr>` +
    nodes.map(([name, n]) => {
      const ro = n.rows_out == null ? "" :
        (typeof n.rows_out === "object" ? JSON.stringify(n.rows_out) : n.rows_out);
      return `<tr><td><b>${esc(name)}</b></td><td>${esc(n.type || "")}</td>` +
        `<td><span class="status-pill ${n.status}">${n.status}</span></td>` +
        `<td class="num">${n.rows_in ?? ""}</td><td class="num">${ro}</td>` +
        `<td class="num">${n.ms ?? ""}</td>` +
        `<td class="tiny">${esc(n.message || "")}</td></tr>`;
    }).join("") + `</table>`;
}

async function runMonPoll() {
  if (!runmon.id) return runMonStopTimer();
  try {
    const r = await api(`/api/etl/run/${runmon.id}?since=${runmon.idx}`);
    runmon.idx = r.next_index;
    runMonAppend(r.events);
    runMonRenderSummary(r.summary);
    if (r.summary.status !== "RUNNING") {
      runMonStopTimer();
      runMonHistory();
    }
  } catch (e) {
    runMonStopTimer();
    toast(e.message, true);
  }
}

async function runMonHistory() {
  try {
    const runs = await api("/api/etl/run/list");
    const el = $("#run-history");
    if (!runs.length) {
      el.innerHTML = `<div class="muted tiny" style="padding:8px">No runs yet.</div>`;
      return;
    }
    el.innerHTML = `<table><tr><th>status</th><th>pipeline</th>` +
      `<th>run id</th><th>started</th></tr>` +
      runs.map(r =>
        `<tr class="run-history-row${r.run_id === runmon.id ? " active" : ""}" data-run="${esc(r.run_id)}">` +
        `<td><span class="status-pill ${r.status}">${r.status}</span></td>` +
        `<td>${esc(r.pipeline)}</td><td class="tiny">${esc(r.run_id)}</td>` +
        `<td class="tiny">${esc((r.started || "").slice(5, 19).replace("T", " "))}</td></tr>`
      ).join("") + `</table>`;
    $$(".run-history-row", el).forEach(row => row.onclick = () => {
      const id = row.dataset.run;
      runMonStopTimer();
      runmon.id = id; runmon.idx = 0;
      $("#run-log").innerHTML = "";
      $("#run-node-summary").innerHTML = "";
      $("#btn-run-export").disabled = false;
      $$(".run-history-row", el).forEach(x => x.classList.remove("active"));
      row.classList.add("active");
      runMonPoll();
      api(`/api/etl/run/${id}?since=0`).then(r => {
        if (r.summary.status === "RUNNING" && runmon.id === id) {
          $("#run-live-dot").classList.remove("hidden");
          runmon.timer = setInterval(runMonPoll, 800);
        }
      }).catch(() => {});
    });
  } catch {}
}
