"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";
const DEFAULT_CSRF_HEADER = "X-CSRF-Token";
const WORKSPACES = {
  data: { title: "数据", kind: "dataset", subtitle: "浏览已发布数据版本、表结构与公开样本。" },
  factor: { title: "因子", kind: "factor", subtitle: "查看因子定义、取值表、依赖版本与缺失原因。" },
  model: { title: "模型", kind: "model", subtitle: "查看模型版本、逐折预测、拟合状态与输入引用。" },
  strategy: { title: "策略", kind: "strategy", subtitle: "查看策略版本、决策表与所依赖的模型和因子。" },
  simulation: { title: "模拟", kind: null, subtitle: "预检并控制本地模拟；查看净值、持仓、成交与版本引用。" },
  trace: { title: "任务与追溯", kind: null, subtitle: "按版本或成交逐层追溯，查看任务与命令审计。" },
};
const KIND_LABELS = { dataset: "数据", factor: "因子", model: "模型", strategy: "策略", simulation: "模拟" };
const ACTION_LABELS = { start: "开盘", pause: "暂停", resume: "恢复", stop: "停止" };
const STAGE_LABELS = { decision: "决策", prediction: "预测", factor: "因子", dataset: "数据" };
const ACTION_BY_BUTTON = { "sim-start-submit": "start", "sim-pause": "pause", "sim-resume": "resume", "sim-stop": "stop" };

function newArtifactState() {
  return {
    artifacts: [],
    loaded: false,
    loading: false,
    error: null,
    release: null,
    detail: null,
    detailError: null,
    table: null,
    page: 1,
    pageSize: 25,
    tableData: null,
    tableError: null,
    tableLoading: false,
    versionToken: 0,
    tableToken: 0,
    artifactsToken: 0,
    controller: null,
    tableController: null,
  };
}

const state = {
  csrfToken: null,
  csrfHeader: DEFAULT_CSRF_HEADER,
  pollingMs: 2000,
  sessionReady: false,
  workspaces: [],
  diagnostics: [],
  current: "data",
  artifactState: {
    data: newArtifactState(),
    factor: newArtifactState(),
    model: newArtifactState(),
    strategy: newArtifactState(),
  },
  status: null,
  statusSeq: 0,
  statusError: null,
  pendingCommands: new Map(),
  pendingConflicts: new Map(),
  commandBusy: new Set(),
  commands: [],
  traceSeq: 0,
  fillTraceSeq: 0,
  workspacesSeq: 0,
};

let sessionPromise = null;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function withAttrs(node, attrs) {
  if (!attrs) return node;
  Object.keys(attrs).forEach((key) => {
    const value = attrs[key];
    if (value !== undefined && value !== null && value !== false) node.setAttribute(key, String(value));
  });
  return node;
}

function append(parent) {
  for (let index = 1; index < arguments.length; index += 1) {
    const child = arguments[index];
    if (child) parent.appendChild(child);
  }
  return parent;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

function svgEl(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  return withAttrs(node, attrs);
}

function button(label, className, onClick) {
  const node = el("button", className, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function formatNumber(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function formatSignedPct(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const pct = value * 100;
  return (pct > 0 ? "+" : "") + pct.toFixed(2) + "%";
}

function shortSha(value) {
  if (typeof value !== "string" || !value) return "—";
  return value.length > 16 ? value.slice(0, 12) + "…" : value;
}

function pick(row, keys) {
  if (!row || typeof row !== "object") return undefined;
  for (let index = 0; index < keys.length; index += 1) {
    const value = row[keys[index]];
    if (value !== undefined && value !== null && value !== "") return value;
  }
  return undefined;
}

function displayValue(value) {
  if (value === undefined || value === null || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function showBanner(message, kind) {
  const banner = document.getElementById("global-banner");
  if (!banner) return;
  if (!message) {
    banner.hidden = true;
    banner.className = "banner";
    clear(banner);
    return;
  }
  clear(banner);
  banner.className = "banner" + (kind ? " is-" + kind : "");
  banner.appendChild(el("span", "", message));
  banner.appendChild(button("关闭", "btn btn-ghost btn-small", () => showBanner("")));
  banner.hidden = false;
}

function showEmpty(container, message) {
  if (!container) return;
  clear(container);
  container.appendChild(el("p", "empty", message));
}

function showLoading(container, message) {
  if (!container) return;
  clear(container);
  container.appendChild(el("div", "loading-box", message || "加载中…"));
}

function showError(container, error, retryLabel, retry) {
  if (!container) return;
  clear(container);
  const box = el("div", "error-box");
  const message = error && error.message ? error.message : "请求失败";
  box.appendChild(el("p", "", "加载失败：" + message));
  if (retry) box.appendChild(button(retryLabel || "重试", "btn btn-ghost btn-small", retry));
  container.appendChild(box);
}

function setSessionPill(message, className) {
  const pill = document.getElementById("session-state");
  if (!pill) return;
  pill.className = "pill " + (className || "");
  pill.textContent = message;
}

async function parseErrorResponse(response) {
  let body = null;
  try {
    body = await response.json();
  } catch (error) {
    body = null;
  }
  const problem = new Error((body && body.message) || "请求失败（" + response.status + "）");
  problem.code = (body && body.code) || "HTTP_" + response.status;
  problem.status = response.status;
  problem.definitive = response.status >= 400 && response.status < 500;
  return problem;
}

async function ensureSession(force) {
  if (state.sessionReady && !force) return;
  if (sessionPromise && !force) return sessionPromise;
  sessionPromise = (async () => {
    const response = await fetch("/api/session", {
      method: "GET",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!response.ok) throw await parseErrorResponse(response);
    const data = await response.json();
    state.csrfToken = data.csrf_token;
    state.csrfHeader = data.csrf_header || DEFAULT_CSRF_HEADER;
    state.pollingMs = typeof data.polling_ms === "number" ? data.polling_ms : 2000;
    state.sessionReady = true;
    setSessionPill("本地会话已连接", "pill-ok");
  })();
  try {
    return await sessionPromise;
  } finally {
    sessionPromise = null;
  }
}

async function apiRequest(path, options) {
  const opts = options || {};
  await ensureSession(false);
  const method = (opts.method || "GET").toUpperCase();
  const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
  if (method !== "GET" && method !== "HEAD") headers[state.csrfHeader || DEFAULT_CSRF_HEADER] = state.csrfToken;
  const fetchOptions = { method, credentials: "same-origin", headers, signal: opts.signal };
  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    fetchOptions.body = opts.body;
  }
  let response;
  try {
    response = await fetch(path, fetchOptions);
  } catch (error) {
    if (error && error.name === "AbortError") throw error;
    const networkProblem = new Error("网络连接失败，请确认本地服务仍在运行。");
    networkProblem.definitive = false;
    throw networkProblem;
  }
  if (response.status === 401 && !opts.retried) {
    state.sessionReady = false;
    await ensureSession(true);
    return apiRequest(path, Object.assign({}, opts, { retried: true }));
  }
  if (!response.ok) throw await parseErrorResponse(response);
  return response.json();
}

async function refreshWorkspaces() {
  const seq = ++state.workspacesSeq;
  const data = await apiRequest("/api/workspaces");
  if (seq !== state.workspacesSeq) return;
  state.workspaces = Array.isArray(data.workspaces) ? data.workspaces : [];
  state.diagnostics = Array.isArray(data.diagnostics) ? data.diagnostics : [];
  state.workspaces.forEach((workspace) => {
    const badge = document.querySelector('[data-count="' + workspace.id + '"]');
    if (badge) badge.textContent = String(workspace.count);
  });
  if (state.diagnostics.length) {
    const codes = [];
    state.diagnostics.forEach((item) => {
      const code = item && item.code ? String(item.code) : "INVALID_RELEASE";
      if (codes.indexOf(code) === -1) codes.push(code);
    });
    showBanner("发现 " + state.diagnostics.length + " 个不可用发布版本，已跳过：" + codes.join("、") + "。", "warn");
  }
}

function renderArtifactWorkspace(ws) {
  const st = state.artifactState[ws];
  const info = WORKSPACES[ws];
  const view = document.getElementById("view-" + ws);
  if (!view) return;
  clear(view);
  if (st.error) {
    showError(view, st.error, "重试", () => loadArtifactWorkspace(ws));
    return;
  }
  if (!st.loaded) {
    showLoading(view, "加载中…");
    return;
  }
  if (!st.artifacts.length) {
    showEmpty(view, "暂无已发布的" + info.title + "版本。");
    return;
  }
  const shell = el("div", "card");
  const head = el("div", "card-head");
  const headText = el("div");
  append(headText, el("h3", "", info.title + "版本浏览"), el("p", "muted", "按发布版本精确选择；切换版本会立即清空旧内容，只渲染当前版本。"));
  head.appendChild(headText);
  shell.appendChild(head);
  const toolbar = el("div", "toolbar");
  const select = document.createElement("select");
  select.id = "artifact-version-" + ws;
  select.setAttribute("aria-label", "选择" + info.title + "版本");
  st.artifacts.forEach((item) => {
    const option = document.createElement("option");
    option.value = item.release_sha256;
    option.textContent = item.name + " · " + item.version + " · " + shortSha(item.release_sha256);
    if (item.release_sha256 === st.release) option.selected = true;
    select.appendChild(option);
  });
  select.addEventListener("change", () => selectArtifact(ws, select.value));
  toolbar.appendChild(select);
  toolbar.appendChild(button("刷新版本", "btn btn-ghost btn-small", () => {
    st.loaded = false;
    loadArtifactWorkspace(ws);
  }));
  shell.appendChild(toolbar);
  view.appendChild(shell);

  const detailHost = el("div", "card");
  view.appendChild(detailHost);
  if (!st.release) {
    showEmpty(detailHost, "请选择一个发布版本。");
    return;
  }
  if (st.detailError) {
    showError(detailHost, st.detailError, "重试", () => selectArtifact(ws, st.release));
    return;
  }
  if (!st.detail) {
    showLoading(detailHost, "加载中…");
    return;
  }
  renderArtifactDetail(ws, detailHost);
  const tableCard = el("div", "card table-card");
  view.appendChild(tableCard);
  renderArtifactTable(ws, tableCard);
}

async function loadArtifactWorkspace(ws) {
  const st = state.artifactState[ws];
  const info = WORKSPACES[ws];
  if (st.loaded) {
    renderArtifactWorkspace(ws);
    return;
  }
  if (st.loading) return;
  st.loading = true;
  st.error = null;
  const token = ++st.artifactsToken;
  const view = document.getElementById("view-" + ws);
  showLoading(view, "加载中…");
  try {
    const query = new URLSearchParams({ kind: info.kind, page: "1", page_size: "100" });
    const data = await apiRequest("/api/artifacts?" + query.toString());
    if (token !== st.artifactsToken) return;
    st.artifacts = Array.isArray(data.items) ? data.items : [];
    st.loaded = true;
    st.loading = false;
    renderArtifactWorkspace(ws);
    if (st.artifacts.length) {
      const exists = st.artifacts.some((item) => item.release_sha256 === st.release);
      await selectArtifact(ws, exists ? st.release : st.artifacts[0].release_sha256);
    }
  } catch (err) {
    if (token !== st.artifactsToken) return;
    st.loading = false;
    st.error = err;
    renderArtifactWorkspace(ws);
  }
}

async function selectArtifact(ws, release) {
  const st = state.artifactState[ws];
  if (st.controller) st.controller.abort();
  if (st.tableController) st.tableController.abort();
  const controller = new AbortController();
  st.controller = controller;
  const versionToken = ++st.versionToken;
  st.release = release;
  st.detail = null;
  st.detailError = null;
  st.table = null;
  st.page = 1;
  st.tableData = null;
  st.tableError = null;
  st.tableLoading = false;
  renderArtifactWorkspace(ws);
  try {
    const query = new URLSearchParams({ release_sha256: release });
    const data = await apiRequest("/api/artifacts/detail?" + query.toString(), { signal: controller.signal });
    if (versionToken !== st.versionToken || st.release !== release) return;
    st.detail = data.artifact;
    const tables = Array.isArray(st.detail.tables) ? st.detail.tables : [];
    st.table = tables.length ? tables[0].name : null;
    renderArtifactWorkspace(ws);
    if (st.table) await loadArtifactTable(ws, st.table, 1);
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (versionToken !== st.versionToken) return;
    st.detailError = err;
    renderArtifactWorkspace(ws);
  }
}

async function loadArtifactTable(ws, table, page) {
  const st = state.artifactState[ws];
  if (!st.release) return;
  if (st.tableController) st.tableController.abort();
  const controller = new AbortController();
  st.tableController = controller;
  const tableToken = ++st.tableToken;
  const release = st.release;
  st.table = table;
  st.page = page;
  st.tableLoading = true;
  st.tableError = null;
  renderArtifactWorkspace(ws);
  try {
    const query = new URLSearchParams({
      release_sha256: release,
      table: table,
      page: String(page),
      page_size: String(st.pageSize),
    });
    const data = await apiRequest("/api/artifacts/table?" + query.toString(), { signal: controller.signal });
    if (tableToken !== st.tableToken || st.release !== release || st.table !== table) return;
    st.tableData = data;
    st.tableLoading = false;
    renderArtifactWorkspace(ws);
  } catch (err) {
    if (err && err.name === "AbortError") return;
    if (tableToken !== st.tableToken) return;
    st.tableLoading = false;
    st.tableError = err;
    renderArtifactWorkspace(ws);
  }
}

function renderArtifactDetail(ws, host) {
  const st = state.artifactState[ws];
  const artifact = st.detail;
  if (!artifact) return;
  clear(host);
  const header = el("div", "artifact-header");
  const titleWrap = el("div");
  const title = el("div", "artifact-title");
  title.appendChild(el("h3", "", artifact.name + " · " + artifact.version));
  title.appendChild(el("span", "badge kind", KIND_LABELS[artifact.kind] || artifact.kind || "版本"));
  const quality = artifact.quality && artifact.quality.status ? String(artifact.quality.status).toLowerCase() : "";
  if (quality) {
    const qClass = quality === "fail" || quality === "error" ? "error" : (quality === "warn" || quality === "warning" ? "warn" : "ok");
    title.appendChild(el("span", "badge " + qClass, "质量 " + quality));
  }
  titleWrap.appendChild(title);
  titleWrap.appendChild(el("p", "muted mono wrap", "release_sha256 · " + artifact.release_sha256));
  header.appendChild(titleWrap);
  header.appendChild(button("追溯该版本", "btn btn-ghost btn-small", () => openTraceForRelease(artifact.release_sha256)));
  host.appendChild(header);

  const grid = el("div", "meta-grid");
  const addPair = (label, value) => {
    const pair = el("div", "meta-pair");
    pair.appendChild(el("dt", "", label));
    const dd = document.createElement("dd");
    dd.className = "mono wrap";
    dd.textContent = value === undefined || value === null || value === "" ? "—" : String(value);
    pair.appendChild(dd);
    grid.appendChild(pair);
  };
  addPair("协议", artifact.protocol);
  addPair("发布时间", artifact.published_at);
  addPair("内容摘要 content_sha256", artifact.content_sha256);
  addPair("文件摘要 file_sha256", artifact.file_sha256);
  addPair("生产者", JSON.stringify(artifact.producer || {}));
  addPair("质量明细", JSON.stringify(artifact.quality || {}));
  addPair("刷新周期", artifact.refresh);
  host.appendChild(grid);

  const capabilities = Array.isArray(artifact.capabilities) ? artifact.capabilities : [];
  if (capabilities.length) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "能力与口径"));
    host.appendChild(sub);
    const chips = el("div", "chip-list");
    capabilities.forEach((cap) => chips.appendChild(el("span", "chip", displayValue(cap))));
    host.appendChild(chips);
  }

  const tables = Array.isArray(artifact.tables) ? artifact.tables : [];
  const tableSub = el("div", "section-subhead");
  tableSub.appendChild(el("h4", "", "公开表结构"));
  host.appendChild(tableSub);
  if (!tables.length) {
    host.appendChild(el("p", "muted", "该版本没有公开数据表。"));
  } else {
    const chips = el("div", "chip-list");
    tables.forEach((table) => {
      const columns = Array.isArray(table.columns) ? table.columns.map((column) => column.name).join("、") : "";
      chips.appendChild(el("span", "chip", table.name + "（" + (table.grain || "表") + "）· 列：" + (columns || "—")));
    });
    host.appendChild(chips);
  }

  const inputs = Array.isArray(artifact.inputs) ? artifact.inputs : [];
  const inputSub = el("div", "section-subhead");
  inputSub.appendChild(el("h4", "", "上游输入引用"));
  host.appendChild(inputSub);
  if (!inputs.length) {
    host.appendChild(el("p", "muted", "无上游输入引用。"));
  } else {
    const list = el("div", "input-list");
    inputs.forEach((input) => {
      const row = el("div", "input-row");
      const left = el("div");
      const line = el("div", "ref-line");
      line.appendChild(el("span", "badge kind", input.alias || "input"));
      line.appendChild(el("span", "badge", KIND_LABELS[input.kind] || input.kind || "未知"));
      line.appendChild(el("span", "", displayValue(input.name) + " · " + displayValue(input.version)));
      left.appendChild(line);
      left.appendChild(el("div", "node-meta mono wrap", input.release_sha256 || "—"));
      row.appendChild(left);
      if (input.release_sha256) {
        row.appendChild(button("查看血缘", "btn btn-ghost btn-small", () => openTraceForRelease(input.release_sha256)));
      }
      list.appendChild(row);
    });
    host.appendChild(list);
  }
}

function renderArtifactTable(ws, card) {
  const st = state.artifactState[ws];
  clear(card);
  const head = el("div", "card-head");
  const headText = el("div");
  headText.appendChild(el("h3", "", "公开数据表"));
  headText.appendChild(el("p", "muted", "按主键排序分页；仅允许读取清单声明的公开表与列。"));
  head.appendChild(headText);
  card.appendChild(head);
  const tables = st.detail && Array.isArray(st.detail.tables) ? st.detail.tables : [];
  if (!tables.length) {
    showEmpty(card, "该版本没有公开数据表。");
    return;
  }
  const toolbar = el("div", "toolbar");
  const select = document.createElement("select");
  select.id = "artifact-table-" + ws;
  select.setAttribute("aria-label", "选择数据表");
  tables.forEach((table) => {
    const option = document.createElement("option");
    option.value = table.name;
    option.textContent = table.name + (table.role ? " · " + table.role : "");
    if (table.name === st.table) option.selected = true;
    select.appendChild(option);
  });
  select.addEventListener("change", () => loadArtifactTable(ws, select.value, 1));
  const sizeSelect = document.createElement("select");
  sizeSelect.id = "artifact-page-size-" + ws;
  sizeSelect.setAttribute("aria-label", "每页行数");
  [10, 25, 50].forEach((size) => {
    const option = document.createElement("option");
    option.value = String(size);
    option.textContent = "每页 " + size + " 行";
    if (size === st.pageSize) option.selected = true;
    sizeSelect.appendChild(option);
  });
  sizeSelect.addEventListener("change", () => {
    const value = Number(sizeSelect.value);
    if (Number.isFinite(value) && value > 0) {
      st.pageSize = value;
      loadArtifactTable(ws, st.table, 1);
    }
  });
  append(toolbar, select, sizeSelect);
  card.appendChild(toolbar);
  const body = el("div");
  card.appendChild(body);
  if (st.tableLoading) {
    showLoading(body, "加载中…");
    return;
  }
  if (st.tableError) {
    showError(body, st.tableError, "重试", () => loadArtifactTable(ws, st.table, st.page));
    return;
  }
  const data = st.tableData;
  if (!data) {
    showEmpty(body, "请选择要查看的公开数据表。");
    return;
  }
  const columns = Array.isArray(data.columns) ? data.columns : [];
  const items = Array.isArray(data.items) ? data.items : [];
  if (!items.length) {
    showEmpty(body, "该数据表暂无记录。");
    renderPager(body, data, ws);
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  columns.forEach((column) => headRow.appendChild(el("th", "", column)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  items.forEach((row) => {
    const tr = document.createElement("tr");
    columns.forEach((column) => {
      const value = row[column];
      const text = displayValue(value);
      const cell = el("td", "", text);
      if (text.length > 40) cell.className = "wrap-cell mono";
      tr.appendChild(cell);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  body.appendChild(scroll);
  renderPager(body, data, ws);
}

function renderPager(host, data, ws) {
  const total = typeof data.total === "number" ? data.total : 0;
  const pageSize = typeof data.page_size === "number" && data.page_size > 0 ? data.page_size : 25;
  const page = typeof data.page === "number" ? data.page : 1;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const pager = el("div", "pager");
  const keyText = Array.isArray(data.key) ? data.key.join(", ") : "—";
  pager.appendChild(el("span", "", "第 " + page + " / " + pages + " 页 · 共 " + total + " 行 · 主键 " + keyText));
  const actions = el("div", "pager-actions");
  const previous = button("上一页", "btn btn-ghost btn-small", () => {
    if (page > 1) loadArtifactTable(ws, data.table, page - 1);
  });
  previous.disabled = page <= 1;
  const next = button("下一页", "btn btn-ghost btn-small", () => {
    if (page < pages) loadArtifactTable(ws, data.table, page + 1);
  });
  next.disabled = page >= pages;
  append(actions, previous, next);
  pager.appendChild(actions);
  host.appendChild(pager);
}

function updateControlButtons() {
  const status = state.status;
  const active = !!(status && status.active);
  const rules = [
    ["sim-start-submit", "start", true],
    ["sim-pause", "pause", active],
    ["sim-resume", "resume", active],
    ["sim-stop", "stop", active],
  ];
  rules.forEach(([id, action, allowed]) => {
    const node = document.getElementById(id);
    if (!node) return;
    node.disabled = state.commandBusy.has(action) || !allowed;
  });
}

function stateLabel(status) {
  if (!status) return "未连接";
  if (!status.active) return "未启动";
  const labels = {
    running: "运行中",
    paused: "已暂停",
    stopped: "已停止",
    completed: "已完成",
    failed: "失败",
    waiting_data: "等待数据",
    waiting: "等待中",
    idle: "空闲",
  };
  const key = String(status.state || "").toLowerCase();
  return labels[key] || String(status.state || "未知");
}

function extractNavPoints(history) {
  if (!Array.isArray(history)) return [];
  const points = [];
  history.forEach((item, index) => {
    if (!item || typeof item !== "object") return;
    const value = pick(item, ["nav", "value", "equity"]);
    if (typeof value !== "number" || !Number.isFinite(value)) return;
    const benchmark = typeof item.benchmark === "number" && Number.isFinite(item.benchmark) ? item.benchmark : null;
    const time = pick(item, ["at", "last_event_at", "time", "date", "ts"]);
    points.push({ time: time !== undefined ? String(time) : "#" + index, value: value, benchmark: benchmark });
  });
  return points;
}

function maxDrawdownFrom(history) {
  const values = extractNavPoints(history).map((point) => point.value);
  if (values.length < 2) return null;
  let peak = values[0];
  let worst = 0;
  values.forEach((value) => {
    if (value > peak) peak = value;
    if (peak > 0) {
      const drawdown = (peak - value) / peak;
      if (drawdown > worst) worst = drawdown;
    }
  });
  return worst > 0 ? -worst : 0;
}

function renderNavChart(host, history) {
  if (!host) return;
  clear(host);
  const points = extractNavPoints(history);
  if (!points.length) {
    host.appendChild(el("p", "empty", "暂无净值历史数据。"));
    return;
  }
  const width = 680;
  const height = 240;
  const left = 66;
  const right = 18;
  const top = 18;
  const bottom = 34;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const firstNav = points[0].value || 1;
  const firstBenchmark = points.find((point) => point.benchmark !== null);
  const benchmarkBase = firstBenchmark ? firstBenchmark.benchmark : null;
  const scaledBenchmark = points.map((point) => {
    if (point.benchmark === null || benchmarkBase === null || benchmarkBase === 0) return null;
    return (point.benchmark / benchmarkBase) * firstNav;
  });
  const numeric = points.map((point) => point.value).concat(scaledBenchmark.filter((value) => typeof value === "number"));
  let minimum = Math.min.apply(null, numeric);
  let maximum = Math.max.apply(null, numeric);
  if (!Number.isFinite(minimum) || !Number.isFinite(maximum)) {
    minimum = 0;
    maximum = 1;
  }
  if (minimum === maximum) {
    const pad = Math.abs(minimum) * 0.02 || 1;
    minimum -= pad;
    maximum += pad;
  }
  const padding = (maximum - minimum) * 0.08;
  minimum -= padding;
  maximum += padding;
  const xAt = (index) => left + (points.length === 1 ? plotWidth / 2 : (index / (points.length - 1)) * plotWidth);
  const yAt = (value) => top + (1 - (value - minimum) / (maximum - minimum)) * plotHeight;
  const svg = svgEl("svg", {
    viewBox: "0 0 " + width + " " + height,
    class: "chart-svg",
    role: "img",
    "aria-label": "模拟净值曲线图",
    preserveAspectRatio: "xMidYMid meet",
  });
  for (let step = 0; step <= 3; step += 1) {
    const value = minimum + ((maximum - minimum) * step) / 3;
    const yy = yAt(value);
    svg.appendChild(svgEl("line", { x1: left, y1: yy, x2: width - right, y2: yy, class: "chart-grid" }));
    const label = svgEl("text", { x: left - 8, y: yy + 4, "text-anchor": "end", class: "chart-axis-text" });
    label.textContent = formatNumber(value);
    svg.appendChild(label);
  }
  svg.appendChild(svgEl("line", { x1: left, y1: top + plotHeight, x2: width - right, y2: top + plotHeight, class: "chart-axis" }));
  const navPoints = points.map((point, index) => xAt(index) + "," + yAt(point.value)).join(" ");
  svg.appendChild(svgEl("polyline", { points: navPoints, class: "chart-line-nav" }));
  const benchmarkPoints = [];
  scaledBenchmark.forEach((value, index) => {
    if (typeof value === "number") benchmarkPoints.push([xAt(index), yAt(value)]);
  });
  if (benchmarkPoints.length >= 2) {
    svg.appendChild(svgEl("polyline", {
      points: benchmarkPoints.map((pair) => pair[0] + "," + pair[1]).join(" "),
      class: "chart-line-bench",
    }));
  }
  const lastPoint = points[points.length - 1];
  svg.appendChild(svgEl("circle", {
    cx: xAt(points.length - 1),
    cy: yAt(lastPoint.value),
    r: 3.5,
    class: "chart-dot-nav",
  }));
  const firstLabel = svgEl("text", { x: left, y: height - 10, "text-anchor": "start", class: "chart-axis-text" });
  firstLabel.textContent = points[0].time;
  svg.appendChild(firstLabel);
  if (points.length > 1) {
    const lastLabel = svgEl("text", { x: width - right, y: height - 10, "text-anchor": "end", class: "chart-axis-text" });
    lastLabel.textContent = lastPoint.time;
    svg.appendChild(lastLabel);
  }
  host.appendChild(svg);
  const legend = el("div", "chart-legend");
  const navItem = el("span", "legend-item");
  navItem.appendChild(el("span", "legend-swatch"));
  navItem.appendChild(el("span", "", "策略净值"));
  legend.appendChild(navItem);
  if (benchmarkPoints.length >= 2) {
    const benchItem = el("span", "legend-item");
    benchItem.appendChild(el("span", "legend-swatch is-bench"));
    benchItem.appendChild(el("span", "", "基准（按起点对齐）"));
    legend.appendChild(benchItem);
  }
  host.appendChild(legend);
}

function renderStatusCards(host, status) {
  clear(host);
  if (!status.active) {
    const card = el("div", "stat-card");
    card.appendChild(el("div", "stat-label", "当前状态"));
    card.appendChild(el("div", "stat-value", "尚无活动账户"));
    host.appendChild(card);
    host.appendChild(el("p", "muted", "填写参数后点击“预检”与“开盘”启动本地模拟。"));
    return;
  }
  const drawdown = maxDrawdownFrom(status.nav_history);
  const cards = [
    ["状态", stateLabel(status), ""],
    ["账户", displayValue(status.account_id), "is-small"],
    ["修订号", displayValue(status.revision), ""],
    ["事件序号", displayValue(status.seq), ""],
    ["最新净值", formatNumber(status.nav), ""],
    ["现金", formatNumber(status.cash), ""],
    ["初始资金", formatNumber(status.initial_cash), ""],
    ["累计收益", formatSignedPct(status.total_return), status.total_return > 0 ? "is-positive" : (status.total_return < 0 ? "is-negative" : "")],
    ["最大回撤", drawdown === null ? "—" : formatSignedPct(drawdown), drawdown !== null && drawdown < 0 ? "is-negative" : ""],
    ["策略版本 SHA", shortSha(status.strategy_sha), "is-small"],
    ["当前目标", displayValue(status.target_id), "is-small"],
    ["最近事件", displayValue(status.last_event_at), "is-small"],
  ];
  cards.forEach(([label, value, extraClass]) => {
    const card = el("div", "stat-card");
    card.appendChild(el("div", "stat-label", label));
    card.appendChild(el("div", "stat-value " + (extraClass || ""), value));
    if (label === "策略版本 SHA" && status.strategy_sha) card.title = status.strategy_sha;
    host.appendChild(card);
  });
}

function renderFills(status) {
  const host = document.getElementById("sim-fills");
  if (!host) return;
  const fills = Array.isArray(status.fills) ? status.fills : [];
  if (!fills.length) {
    showEmpty(host, "暂无成交记录。成交产生后可在此逐笔追溯版本。");
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["成交", "时间", "证券", "方向", "数量", "价格", "费用", "决策", "目标", "追溯"].forEach((label) => headRow.appendChild(el("th", "", label)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  fills.forEach((fill, index) => {
    const row = document.createElement("tr");
    const id = pick(fill, ["fill_id", "id"]);
    [
      displayValue(id === undefined ? "#" + index : id),
      displayValue(pick(fill, ["at", "time"])),
      displayValue(pick(fill, ["sid", "symbol"])),
      displayValue(pick(fill, ["side"])),
      displayValue(pick(fill, ["quantity"])),
      displayValue(pick(fill, ["price"])),
      displayValue(pick(fill, ["fee"])),
      displayValue(pick(fill, ["decision", "decision_id"])),
      displayValue(pick(fill, ["target_id", "target"])),
    ].forEach((value) => row.appendChild(el("td", "", value)));
    const traceCell = document.createElement("td");
    traceCell.appendChild(button("追溯", "trace-link", () => traceFillByIndex(index)));
    row.appendChild(traceCell);
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  clear(host);
  host.appendChild(scroll);
}

function renderPositions(status) {
  const host = document.getElementById("sim-positions");
  if (!host) return;
  const positions = status.positions && typeof status.positions === "object" ? status.positions : {};
  const sids = Object.keys(positions);
  if (!sids.length) {
    showEmpty(host, "暂无持仓。");
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["证券", "数量", "最新价", "市值"].forEach((label) => headRow.appendChild(el("th", "", label)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  sids.forEach((sid) => {
    const holding = positions[sid] || {};
    const row = document.createElement("tr");
    [sid, displayValue(holding.quantity), formatNumber(holding.last_price), formatNumber(holding.market_value)].forEach((value) => row.appendChild(el("td", "", value)));
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  clear(host);
  host.appendChild(scroll);
}

function renderOrders(status) {
  const host = document.getElementById("sim-orders");
  if (!host) return;
  const orders = Array.isArray(status.orders) ? status.orders : [];
  if (!orders.length) {
    showEmpty(host, "暂无订单记录。");
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["订单", "时间", "证券", "方向", "状态", "数量", "价格"].forEach((label) => headRow.appendChild(el("th", "", label)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  orders.forEach((order, index) => {
    const row = document.createElement("tr");
    const id = pick(order, ["order_id", "id"]);
    [
      displayValue(id === undefined ? "#" + index : id),
      displayValue(pick(order, ["at", "time", "created_at"])),
      displayValue(pick(order, ["sid", "symbol"])),
      displayValue(pick(order, ["side"])),
      displayValue(pick(order, ["status", "state"])),
      displayValue(pick(order, ["quantity"])),
      displayValue(pick(order, ["price"])),
    ].forEach((value) => row.appendChild(el("td", "", value)));
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  clear(host);
  host.appendChild(scroll);
}

function renderConfig(status) {
  const host = document.getElementById("sim-config");
  if (!host) return;
  clear(host);
  const entries = [
    ["策略版本 SHA（strategy_sha）", status.strategy_sha],
    ["版本引用（refs）", status.refs],
    ["当前决策（decision）", status.decision],
    ["目标标识（target_id）", status.target_id],
  ];
  let hasValue = false;
  const grid = el("div", "meta-grid");
  entries.forEach(([label, value]) => {
    if (value === null || value === undefined) return;
    hasValue = true;
    const pair = el("div", "meta-pair");
    pair.appendChild(el("dt", "", label));
    const dd = document.createElement("dd");
    dd.className = "mono wrap";
    dd.textContent = typeof value === "object" ? JSON.stringify(value, null, 2) : String(value);
    pair.appendChild(dd);
    grid.appendChild(pair);
  });
  if (!hasValue && !status.config) {
    showEmpty(host, "尚无运行配置与版本引用。");
    return;
  }
  if (hasValue) host.appendChild(grid);
  if (status.config) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "启动配置"));
    host.appendChild(sub);
    const pre = document.createElement("pre");
    pre.className = "json-view";
    pre.textContent = JSON.stringify(status.config, null, 2);
    host.appendChild(pre);
  }
}

function renderTasks(status) {
  const host = document.getElementById("tasks-list");
  if (!host) return;
  const tasks = status && Array.isArray(status.tasks) ? status.tasks : [];
  if (!tasks.length) {
    showEmpty(host, "暂无任务记录。");
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["任务", "状态", "更新时间", "说明"].forEach((label) => headRow.appendChild(el("th", "", label)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  tasks.forEach((task) => {
    const row = document.createElement("tr");
    [
      displayValue(pick(task, ["task_id", "id"])),
      displayValue(pick(task, ["state", "status"])),
      displayValue(pick(task, ["updated_at", "at", "created_at"])),
      displayValue(pick(task, ["message", "detail", "error"])),
    ].forEach((value) => row.appendChild(el("td", "", value)));
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  clear(host);
  host.appendChild(scroll);
}

function updateFillTraceOptions(status) {
  const select = document.getElementById("fill-trace-select");
  if (!select) return;
  const current = select.value;
  const fills = status && Array.isArray(status.fills) ? status.fills : [];
  clear(select);
  if (!fills.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "暂无成交记录";
    select.appendChild(option);
    return;
  }
  fills.forEach((fill, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.dataset.fillIndex = String(index);
    const fillId = pick(fill, ["fill_id", "id"]);
    if (typeof fillId === "string" && fillId) option.dataset.fillId = fillId;
    option.textContent = "#" + index + " · " + (fillId ? String(fillId) : "成交") + " · " + displayValue(pick(fill, ["sid", "symbol"])) + " · " + displayValue(pick(fill, ["side"]));
    select.appendChild(option);
  });
  if (current && Array.from(select.options).some((option) => option.value === current)) select.value = current;
}

function renderStatus(status) {
  state.status = status;
  state.statusError = null;
  const badge = document.getElementById("sim-state-badge");
  if (badge) {
    const stateKey = String(status.state || "").toLowerCase();
    const badgeClass = !status.active ? "" : (stateKey === "running" ? "ok" : stateKey === "paused" ? "warn" : stateKey === "failed" ? "error" : "info");
    badge.textContent = stateLabel(status);
    badge.className = "badge " + badgeClass;
  }
  renderStatusCards(document.getElementById("sim-status-cards"), status);
  renderNavChart(document.getElementById("sim-nav-chart"), status.nav_history);
  const note = document.getElementById("sim-metrics-note");
  if (note) {
    const drawdown = maxDrawdownFrom(status.nav_history);
    note.textContent = "累计收益 " + (status.total_return === null || status.total_return === undefined ? "—" : formatSignedPct(status.total_return)) + " · 最大回撤 " + (drawdown === null ? "—" : formatSignedPct(drawdown));
  }
  renderFills(status);
  renderPositions(status);
  renderOrders(status);
  renderConfig(status);
  renderTasks(status);
  updateFillTraceOptions(status);
  updateControlButtons();
}

function renderStatusError(error) {
  state.statusError = error;
  const badge = document.getElementById("sim-state-badge");
  if (badge) {
    badge.textContent = "连接失败";
    badge.className = "badge error";
  }
  showError(document.getElementById("sim-status-cards"), error, "重试", refreshStatus);
  const chart = document.getElementById("sim-nav-chart");
  if (chart) {
    clear(chart);
    chart.appendChild(el("p", "empty", "暂时无法读取模拟状态。"));
  }
  const note = document.getElementById("sim-metrics-note");
  if (note) note.textContent = "";
  ["sim-fills", "sim-positions", "sim-orders", "sim-config"].forEach((id) => {
    showEmpty(document.getElementById(id), "暂时无法读取模拟状态。");
  });
  updateControlButtons();
}

async function refreshStatus() {
  const seq = ++state.statusSeq;
  try {
    const data = await apiRequest("/api/simulation/status");
    if (seq !== state.statusSeq) return;
    renderStatus(data);
  } catch (err) {
    if (seq !== state.statusSeq) return;
    renderStatusError(err);
  }
}

function startPolling() {
  window.setInterval(() => {
    if (document.hidden) return;
    refreshStatus();
  }, state.pollingMs || 2000);
}

async function refreshCommands() {
  try {
    const data = await apiRequest("/api/simulation/commands?page=1&page_size=20");
    state.commands = Array.isArray(data.items) ? data.items : [];
    renderCommands();
  } catch (err) {
    showError(document.getElementById("commands-list"), err, "重试", refreshCommands);
  }
}

function renderCommands() {
  const host = document.getElementById("commands-list");
  if (!host) return;
  const items = state.commands || [];
  if (!items.length) {
    showEmpty(host, "暂无命令回执。");
    return;
  }
  const scroll = el("div", "table-scroll");
  const table = el("table", "table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["序号", "幂等键", "指令", "状态", "时间", "任务", "错误"].forEach((label) => headRow.appendChild(el("th", "", label)));
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  items.forEach((item) => {
    const row = document.createElement("tr");
    [
      displayValue(item.seq),
      displayValue(item.command_id),
      ACTION_LABELS[item.action] || displayValue(item.action),
      displayValue(item.status),
      displayValue(item.at),
      displayValue(item.task_id),
      displayValue(item.error_code),
    ].forEach((value) => row.appendChild(el("td", "", value)));
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  clear(host);
  host.appendChild(scroll);
}

async function loadTraceSelector() {
  const select = document.getElementById("trace-version-select");
  if (!select) return;
  const currentValue = select.value;
  const result = document.getElementById("trace-result");
  try {
    let items = [];
    let total = 0;
    let page = 1;
    do {
      const data = await apiRequest("/api/artifacts?page=" + page + "&page_size=100");
      items = items.concat(Array.isArray(data.items) ? data.items : []);
      total = typeof data.total === "number" ? data.total : items.length;
      page += 1;
    } while (items.length < total && page <= 10);
    clear(select);
    if (!items.length) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "暂无已发布版本";
      select.appendChild(option);
      return;
    }
    items.forEach((item) => {
      const option = document.createElement("option");
      option.value = item.release_sha256;
      option.textContent = "[" + (KIND_LABELS[item.kind] || item.kind) + "] " + item.name + " · " + item.version + " · " + shortSha(item.release_sha256);
      select.appendChild(option);
    });
    if (currentValue && items.some((item) => item.release_sha256 === currentValue)) select.value = currentValue;
  } catch (err) {
    showError(result, err, "重试", loadTraceSelector);
  }
}

function renderLineage(container, data) {
  if (!container) return;
  clear(container);
  const summary = el("div", "summary-row");
  summary.appendChild(el("span", "badge kind", "血缘版本"));
  summary.appendChild(el("span", "badge info", "节点 " + (Array.isArray(data.nodes) ? data.nodes.length : 0)));
  const missing = Array.isArray(data.missing) ? data.missing : [];
  summary.appendChild(el("span", "badge " + (missing.length ? "error" : "ok"), "缺失 " + missing.length));
  const nodes = Array.isArray(data.nodes) ? data.nodes : [];
  const rootNode = nodes.find((node) => node.release_sha256 === data.root);
  if (rootNode) summary.appendChild(el("span", "badge", (KIND_LABELS[rootNode.kind] || rootNode.kind) + " · " + rootNode.name + " · " + rootNode.version));
  summary.appendChild(el("span", "muted mono wrap", data.root || "—"));
  container.appendChild(summary);
  if (!nodes.length) {
    container.appendChild(el("p", "empty", "暂无可展示的版本节点。"));
    return;
  }
  const nodeList = el("div", "lineage-list");
  nodes.forEach((node) => {
    const depth = typeof node.depth === "number" ? Math.min(Math.max(node.depth, 0), 6) : 0;
    const card = el("div", "lineage-node depth-" + depth + (node.available === false ? " is-missing" : ""));
    const head = el("div", "node-head");
    head.appendChild(el("span", "badge kind", KIND_LABELS[node.kind] || node.kind || "未知"));
    head.appendChild(el("span", "badge " + (node.available === false ? "error" : "ok"), node.available === false ? "缺失版本" : "可用"));
    if (depth > 0) head.appendChild(el("span", "badge", "层级 " + depth));
    card.appendChild(head);
    card.appendChild(el("div", "mono wrap", (node.name || "—") + " · " + (node.version || "—")));
    card.appendChild(el("div", "node-meta mono", node.release_sha256 || ""));
    nodeList.appendChild(card);
  });
  container.appendChild(nodeList);
  const edges = Array.isArray(data.edges) ? data.edges : [];
  if (edges.length) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "依赖边"));
    container.appendChild(sub);
    const edgeList = el("div", "edge-list");
    edges.forEach((edge) => {
      const text = shortSha(edge.from) + " → " + shortSha(edge.to) + " · " + (edge.alias || "—") + " · " + (KIND_LABELS[edge.kind] || edge.kind || "") + " " + (edge.name || "") + " " + (edge.version || "");
      edgeList.appendChild(el("div", "edge-row mono wrap", text));
    });
    container.appendChild(edgeList);
  }
  if (missing.length) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "缺失缺口"));
    container.appendChild(sub);
    const list = el("div", "missing-list");
    missing.forEach((item) => {
      list.appendChild(el("div", "missing-item mono wrap", "来自 " + shortSha(item.from) + " · 别名 " + (item.alias || "—") + " · " + (item.reason || "缺失") + " · " + (item.release_sha256 || "—")));
    });
    container.appendChild(list);
  }
}

async function runArtifactTrace() {
  const select = document.getElementById("trace-version-select");
  const result = document.getElementById("trace-result");
  const release = select ? select.value : "";
  if (!release) {
    showEmpty(result, "暂无可追溯的发布版本。");
    return;
  }
  const seq = ++state.traceSeq;
  showLoading(result, "加载中…");
  try {
    const data = await apiRequest("/api/trace?release_sha256=" + encodeURIComponent(release));
    if (seq !== state.traceSeq) return;
    renderLineage(result, data);
  } catch (err) {
    if (seq !== state.traceSeq) return;
    showError(result, err, "重试", runArtifactTrace);
  }
}

async function openTraceForRelease(release) {
  await switchWorkspace("trace");
  await loadTraceSelector();
  const select = document.getElementById("trace-version-select");
  if (select) select.value = release;
  await runArtifactTrace();
}

function renderFillTrace(container, data) {
  if (!container) return;
  clear(container);
  const lineageComplete = data.lineage_complete === true;
  const rowTrace = data.row_trace && typeof data.row_trace === "object" ? data.row_trace : null;
  const rowTraceComplete = rowTrace ? rowTrace.complete === true : null;
  const summary = el("div", "summary-row");
  summary.appendChild(el("span", "badge " + (data.complete ? "ok" : "warn"), data.complete ? "链路完整" : "存在缺口"));
  summary.appendChild(el("span", "badge " + (lineageComplete ? "ok" : "warn"), lineageComplete ? "血缘完整" : "血缘缺口"));
  if (rowTrace) summary.appendChild(el("span", "badge " + (rowTraceComplete ? "ok" : "error"), rowTraceComplete ? "行级追溯完整" : "行级追溯缺口"));
  summary.appendChild(el("span", "badge kind", "成交 " + (data.fill_id || "—")));
  const fill = data.fill || {};
  if (fill.target_id) summary.appendChild(el("span", "badge info", "目标 " + displayValue(fill.target_id)));
  if (fill.decision) summary.appendChild(el("span", "badge info", "决策 " + displayValue(fill.decision)));
  container.appendChild(summary);
  const fillBox = el("div", "ref-card");
  fillBox.appendChild(el("div", "ref-line", "成交 " + (data.fill_id || "—") + " · 证券 " + displayValue(pick(fill, ["sid", "symbol"])) + " · 时间 " + displayValue(pick(fill, ["at", "time"]))));
  fillBox.appendChild(el("div", "node-meta mono wrap", JSON.stringify(fill)));
  container.appendChild(fillBox);
  if (rowTrace) {
    const rowBox = el("div", "ref-card" + (rowTraceComplete ? "" : " is-missing"));
    rowBox.appendChild(el("div", "ref-line", "行级追溯 row_trace · " + (rowTraceComplete ? "complete = true" : "complete 不为 true")));
    const pre = document.createElement("pre");
    pre.className = "json-view";
    pre.textContent = JSON.stringify(rowTrace, null, 2);
    rowBox.appendChild(pre);
    container.appendChild(rowBox);
  }
  const stages = data.stages || {};
  const grid = el("div", "stage-grid");
  ["decision", "prediction", "factor", "dataset"].forEach((stage) => {
    const refs = Array.isArray(stages[stage]) ? stages[stage] : [];
    const card = el("div", "stage-card" + (refs.length ? "" : " is-empty"));
    const title = el("div", "stage-title");
    title.appendChild(el("span", "", STAGE_LABELS[stage]));
    const anyAvailable = refs.some((ref) => ref.available);
    title.appendChild(el("span", "badge " + (refs.length ? (anyAvailable ? "ok" : "error") : "warn"), refs.length ? refs.length + " 个引用" : "未找到"));
    card.appendChild(title);
    if (!refs.length) card.appendChild(el("p", "muted", "该层暂无可用引用。"));
    refs.forEach((ref) => {
      const item = el("div", "ref-card" + (ref.available ? "" : " is-missing"));
      const line = el("div", "ref-line");
      line.appendChild(el("span", "badge " + (ref.available ? "ok" : "error"), ref.available ? "可用" : "未解析"));
      line.appendChild(el("span", "badge", KIND_LABELS[ref.kind] || ref.kind || "未知"));
      line.appendChild(el("span", "muted", ref.source || ""));
      item.appendChild(line);
      item.appendChild(el("div", "", (ref.name || "—") + " · " + (ref.version || "—")));
      item.appendChild(el("div", "node-meta mono wrap", ref.release_sha256 || ref.selector || "—"));
      card.appendChild(item);
    });
    grid.appendChild(card);
  });
  container.appendChild(grid);
  const unresolved = Array.isArray(data.unresolved) ? data.unresolved : [];
  if (unresolved.length) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "未解析引用"));
    container.appendChild(sub);
    const list = el("div", "missing-list");
    unresolved.forEach((item) => {
      list.appendChild(el("div", "missing-item mono wrap", (item.stage || "") + " · " + (item.release_sha256 || item.selector || "—") + " · " + (item.source || "")));
    });
    container.appendChild(list);
  }
  const missing = Array.isArray(data.missing) ? data.missing : [];
  if (missing.length) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "血缘缺口"));
    container.appendChild(sub);
    const list = el("div", "missing-list");
    missing.forEach((item) => {
      list.appendChild(el("div", "missing-item mono wrap", "来自 " + shortSha(item.from) + " · 别名 " + (item.alias || "—") + " · " + (item.reason || "缺失") + " · " + (item.release_sha256 || "—")));
    });
    container.appendChild(list);
  }
  if (data.lineage) {
    const sub = el("div", "section-subhead");
    sub.appendChild(el("h4", "", "关联版本血缘"));
    container.appendChild(sub);
    const nested = el("div", "trace-result");
    renderLineage(nested, data.lineage);
    container.appendChild(nested);
  }
}

async function runFillTrace() {
  const select = document.getElementById("fill-trace-select");
  const result = document.getElementById("fill-trace-result");
  if (!select || !select.value) {
    showEmpty(result, "暂无成交可追溯。");
    return;
  }
  const option = select.options[select.selectedIndex];
  const fillId = option && option.dataset.fillId ? option.dataset.fillId : "";
  const fillIndex = option && option.dataset.fillIndex ? option.dataset.fillIndex : "0";
  const query = fillId ? "fill_id=" + encodeURIComponent(fillId) : "fill_index=" + encodeURIComponent(fillIndex);
  const seq = ++state.fillTraceSeq;
  showLoading(result, "加载中…");
  try {
    const data = await apiRequest("/api/trace/fill?" + query);
    if (seq !== state.fillTraceSeq) return;
    renderFillTrace(result, data);
  } catch (err) {
    if (seq !== state.fillTraceSeq) return;
    showError(result, err, "重试", runFillTrace);
  }
}

function traceFillByIndex(index) {
  switchWorkspace("trace").then(() => {
    const select = document.getElementById("fill-trace-select");
    if (select) {
      const value = String(index);
      if (Array.from(select.options).some((option) => option.value === value)) select.value = value;
    }
    runFillTrace();
  });
}

function inputValue(id) {
  const node = document.getElementById(id);
  return node && typeof node.value === "string" ? node.value.trim() : "";
}

function buildStartPayload() {
  const payload = {
    strategy: inputValue("sim-strategy"),
    initial_cash: Number(inputValue("sim-initial-cash")),
    symbols: inputValue("sim-symbols").split(",").map((item) => item.trim()).filter(Boolean),
    start: inputValue("sim-start"),
    end_excl: inputValue("sim-end-excl"),
    frequency: inputValue("sim-frequency"),
    benchmark: inputValue("sim-benchmark"),
  };
  const feeRaw = inputValue("sim-fee-bps");
  if (feeRaw !== "") payload.fee_bps = Number(feeRaw);
  const slippageRaw = inputValue("sim-slippage-bps");
  if (slippageRaw !== "") payload.slippage_bps = Number(slippageRaw);
  return payload;
}

function precheckStartPayload(payload) {
  const errors = [];
  const strategy = payload.strategy || "";
  if (!strategy) {
    errors.push("请填写策略库相对路径。");
  } else if (strategy.startsWith("/") || strategy.includes("\\") || strategy.split("/").some((segment) => segment === "" || segment === "." || segment === "..")) {
    errors.push("策略库路径必须是无穿越的相对路径。");
  }
  if (!(typeof payload.initial_cash === "number" && Number.isFinite(payload.initial_cash) && payload.initial_cash > 0)) {
    errors.push("初始资金必须为大于 0 的数字。");
  }
  if (!Array.isArray(payload.symbols) || payload.symbols.length === 0) {
    errors.push("证券代码列表不能为空。");
  } else if (payload.symbols.some((item) => /\s/.test(item))) {
    errors.push("证券代码中不能包含空白字符。");
  }
  if (!payload.start) errors.push("请填写开始日期。");
  if (!payload.end_excl) errors.push("请填写结束日期。");
  if (payload.start && payload.end_excl) {
    const startMs = Date.parse(payload.start);
    const endMs = Date.parse(payload.end_excl);
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) {
      errors.push("起止日期格式无效，请使用 YYYY-MM-DD 或带时区的 ISO 时间。");
    } else if (startMs >= endMs) {
      errors.push("结束时间必须严格晚于开始时间（半开区间）。");
    }
  }
  if (!payload.frequency) errors.push("请填写数据频率。");
  if (!payload.benchmark) errors.push("请填写基准标识。");
  ["fee_bps", "slippage_bps"].forEach((key) => {
    if (key in payload && !(typeof payload[key] === "number" && Number.isFinite(payload[key]) && payload[key] >= 0)) {
      errors.push((key === "fee_bps" ? "手续费" : "滑点") + "必须为非负数字。");
    }
  });
  return { ok: errors.length === 0, errors: errors, payload: payload };
}

function renderPrecheck(result) {
  const host = document.getElementById("sim-precheck-result");
  if (!host) return;
  clear(host);
  host.className = "precheck " + (result.ok ? "is-ok" : "is-error");
  host.appendChild(el("div", "", result.ok ? "预检通过，可点击“开盘”提交本地模拟命令。" : "预检未通过：" + result.errors.join(" ")));
  if (result.ok) {
    const pre = document.createElement("pre");
    pre.className = "precheck-json";
    pre.textContent = JSON.stringify(result.payload, null, 2);
    host.appendChild(pre);
  }
}

function handlePrecheck() {
  renderPrecheck(precheckStartPayload(buildStartPayload()));
}

function fillDemo() {
  const demoButton = document.querySelector("#sim-demo-fill[data-demo-strategy]");
  if (!demoButton) return;
  const set = (id, value) => {
    const node = document.getElementById(id);
    if (node) node.value = value || "";
  };
  set("sim-strategy", demoButton.dataset.demoStrategy);
  set("sim-initial-cash", demoButton.dataset.demoInitialCash);
  set("sim-symbols", demoButton.dataset.demoSymbols);
  set("sim-start", demoButton.dataset.demoStart);
  set("sim-end-excl", demoButton.dataset.demoEndExcl);
  set("sim-frequency", demoButton.dataset.demoFrequency);
  set("sim-benchmark", demoButton.dataset.demoBenchmark);
  set("sim-fee-bps", demoButton.dataset.demoFeeBps);
  set("sim-slippage-bps", demoButton.dataset.demoSlippageBps);
  const host = document.getElementById("sim-precheck-result");
  if (host) {
    host.className = "precheck";
    host.textContent = "已填入首条联调样例：strategy/demo_strategy/v1，B,C,D，2025-04-25 至 2025-05-28，1d，基准 B，费用 3 bps，滑点 2 bps。可继续修改任意参数。";
  }
  showCommandMessage("样例参数已带入，可点击“预检”确认载荷。", "ok");
}

function newCommandId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
  if (window.crypto && typeof window.crypto.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return "cmd-" + Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  }
  return "cmd-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
}

function canonicalJson(value) {
  if (value === undefined) return "null";
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map((item) => canonicalJson(item)).join(",") + "]";
  const keys = Object.keys(value).sort();
  return "{" + keys.map((key) => JSON.stringify(key) + ":" + canonicalJson(value[key])).join(",") + "}";
}

function commandSignature(action, payload) {
  return canonicalJson({ action: action, payload: payload });
}

function showCommandMessage(message, kind, retryAction) {
  const host = document.getElementById("sim-command-status");
  if (!host) return;
  clear(host);
  host.className = "command-status" + (kind ? " is-" + kind : "");
  host.appendChild(el("span", "", message));
  if (retryAction) {
    host.appendChild(button("重试上次命令", "btn btn-ghost btn-small retry-inline", () => {
      const pending = state.pendingCommands.get(retryAction);
      if (pending) sendCommand(retryAction, pending.payload);
    }));
  }
}

function showCommandConflict(action) {
  showCommandMessage("参数已变更：与尚未确认结果的旧请求不同。请先核对旧任务结果，确认后才允许使用新参数重新提交。", "warn");
  const host = document.getElementById("sim-command-status");
  if (!host) return;
  host.appendChild(button("我已核对旧任务结果，确认提交新参数", "btn btn-soft btn-small retry-inline", () => confirmPendingReplacement(action)));
}

function confirmPendingReplacement(action) {
  const conflict = state.pendingConflicts.get(action);
  if (!conflict) return;
  const payload = conflict.payload;
  state.pendingConflicts.delete(action);
  state.pendingCommands.delete(action);
  sendCommand(action, payload);
}

async function sendCommand(action, payload) {
  if (state.commandBusy.has(action)) return;
  const signature = commandSignature(action, payload);
  let pending = state.pendingCommands.get(action);
  if (pending) {
    if (pending.signature !== signature) {
      state.pendingConflicts.set(action, { payload: payload });
      showCommandConflict(action);
      return;
    }
    state.pendingConflicts.delete(action);
  } else {
    pending = { commandId: newCommandId(), action: action, payload: payload, signature: signature };
    state.pendingCommands.set(action, pending);
    state.pendingConflicts.delete(action);
  }
  state.commandBusy.add(action);
  updateControlButtons();
  showCommandMessage("正在提交“" + (ACTION_LABELS[action] || action) + "”命令…", "");
  try {
    const body = JSON.stringify({ command_id: pending.commandId, action: pending.action, payload: pending.payload });
    const result = await apiRequest("/api/simulation/commands", { method: "POST", body: body });
    state.pendingCommands.delete(action);
    state.pendingConflicts.delete(action);
    const receipt = result && result.receipt ? result.receipt : {};
    if (receipt.ok === true) {
      showCommandMessage(
        "命令已受理：" + (ACTION_LABELS[action] || action) + "，状态 " + displayValue(receipt.state) + "，修订 " + displayValue(receipt.revision) + (result.replayed ? "（幂等重放，未重复执行）" : "") + "。",
        "ok"
      );
    } else {
      showCommandMessage("命令被拒绝：" + displayValue(receipt.error) + (result.replayed ? "（幂等重放）" : "") + "。", "error");
    }
    await refreshStatus();
    await refreshCommands();
    try {
      await refreshWorkspaces();
    } catch (err) {
      showBanner("工作区计数刷新失败：" + (err && err.message ? err.message : "请稍后重试") + "。", "warn");
    }
  } catch (err) {
    if (err && err.definitive) {
      state.pendingCommands.delete(action);
      state.pendingConflicts.delete(action);
      showCommandMessage("命令未提交：" + (err.message || "参数无效") + "。", "error");
    } else {
      showCommandMessage("提交结果未确认：" + (err && err.message ? err.message : "网络异常") + "。可重试，重试将沿用同一幂等键，不会重复执行。", "warn", action);
    }
  } finally {
    state.commandBusy.delete(action);
    updateControlButtons();
  }
}

function handleStartSubmit() {
  const result = precheckStartPayload(buildStartPayload());
  renderPrecheck(result);
  if (!result.ok) {
    showCommandMessage("请先修正预检错误再开盘。", "error");
    return;
  }
  sendCommand("start", result.payload);
}

function sendControlCommand(action) {
  const status = state.status;
  if (!status || !status.active) {
    showCommandMessage("尚无活动账户，无法执行“" + (ACTION_LABELS[action] || action) + "”。", "warn");
    return;
  }
  const payload = {};
  if (status.account_id) payload.account = status.account_id;
  if (typeof status.revision === "number") payload.expected_revision = status.revision;
  sendCommand(action, payload);
}

async function switchWorkspace(id) {
  if (!WORKSPACES[id]) return;
  state.current = id;
  document.querySelectorAll("#nav-workspaces [data-workspace]").forEach((navButton) => {
    const active = navButton.dataset.workspace === id;
    navButton.classList.toggle("is-active", active);
    if (active) navButton.setAttribute("aria-current", "page");
    else navButton.removeAttribute("aria-current");
  });
  document.querySelectorAll(".workspace").forEach((section) => {
    section.hidden = section.dataset.workspace !== id;
  });
  document.getElementById("page-title").textContent = WORKSPACES[id].title;
  document.getElementById("page-subtitle").textContent = WORKSPACES[id].subtitle;
  if (WORKSPACES[id].kind) await loadArtifactWorkspace(id);
  if (id === "simulation") {
    refreshStatus();
    refreshCommands();
    updateFillTraceOptions(state.status);
  }
  if (id === "trace") {
    loadTraceSelector();
    updateFillTraceOptions(state.status);
    refreshStatus();
    refreshCommands();
  }
}

async function refreshEverything() {
  try {
    await refreshWorkspaces();
    Object.keys(state.artifactState).forEach((ws) => {
      state.artifactState[ws].loaded = false;
    });
    if (WORKSPACES[state.current].kind) await loadArtifactWorkspace(state.current);
    if (state.current === "trace") await loadTraceSelector();
    await Promise.all([refreshStatus(), refreshCommands()]);
    showBanner("已刷新本地数据。", "ok");
    window.setTimeout(() => {
      const banner = document.getElementById("global-banner");
      if (banner && !banner.hidden && banner.classList.contains("is-ok")) showBanner("");
    }, 1800);
  } catch (err) {
    showBanner("刷新失败：" + (err && err.message ? err.message : "请稍后重试") + "。", "error");
  }
}

function bindEvents() {
  document.querySelectorAll("#nav-workspaces [data-workspace]").forEach((navButton) => {
    navButton.addEventListener("click", () => switchWorkspace(navButton.dataset.workspace));
  });
  document.getElementById("refresh-all").addEventListener("click", refreshEverything);
  document.getElementById("sim-start-form").addEventListener("submit", (event) => {
    event.preventDefault();
    handleStartSubmit();
  });
  document.getElementById("sim-precheck").addEventListener("click", handlePrecheck);
  const demoButton = document.querySelector("#sim-demo-fill[data-demo-strategy]");
  if (demoButton) demoButton.addEventListener("click", fillDemo);
  document.getElementById("sim-pause").addEventListener("click", () => sendControlCommand("pause"));
  document.getElementById("sim-resume").addEventListener("click", () => sendControlCommand("resume"));
  document.getElementById("sim-stop").addEventListener("click", () => sendControlCommand("stop"));
  document.getElementById("trace-run").addEventListener("click", runArtifactTrace);
  document.getElementById("trace-version-select").addEventListener("change", runArtifactTrace);
  document.getElementById("fill-trace-run").addEventListener("click", runFillTrace);
  document.getElementById("fill-trace-select").addEventListener("change", runFillTrace);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshStatus();
  });
}

async function init() {
  bindEvents();
  try {
    await ensureSession(false);
    await refreshWorkspaces();
    await switchWorkspace("data");
    await Promise.all([refreshStatus(), refreshCommands()]);
    startPolling();
  } catch (err) {
    setSessionPill("连接失败", "pill-err");
    showBanner("初始化失败：" + (err && err.message ? err.message : "无法连接本地服务") + "。请刷新页面重试。", "error");
  }
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
else init();
