// Home page: attention (+ urgent takeover), news carousel, new episodes, numbers from Mission Control, dock.
import { esc, formatAgo, greeting, fmtTB, fmtMbps, applyLayout, pageLink, quietLine, updatesLine, backupsLine, NUMBER_NAMES } from "../lib.js";
import { mountNews } from "../news.js";
import { mountQuick } from "./quick.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
if (params.has("static")) document.documentElement.classList.add("static");   // headless screenshots
const DEMO = ["urgent", "many"].includes(params.get("demo")) ? `?demo=${params.get("demo")}` : "";
const at = (port, scheme) => pageLink(location, port, scheme).href;

// Where an alert can be dealt with (the server picks which one)
const APPS = {
  netwatch: { name: "Netwatch", port: 8790 },
  mission: { name: "Mission Control", port: 8800 },
  speedtest: { name: "Speedtest", port: 8765 },
  dockge: { name: "Dockge", port: 5001 },
  qbittorrent: { name: "qBittorrent", port: 8888 },
  autobangumi: { name: "AutoBangumi", port: 7892 },
  ugos: { name: "UGOS", port: 9443, scheme: "https" },
};

// Shown until the dock chosen in Settings arrives, or if it can't be read
const DOCK = [
  { id: "mission", name: "Mission Control", icon: "mdi-monitor-dashboard.svg", mono: true, port: 8800 },
  { id: "adguard", name: "AdGuard", icon: "adguard-home.svg", port: 8080 },
  { id: "qbittorrent", name: "qBittorrent", icon: "qbittorrent.svg", port: 8888 },
  { id: "dockge", name: "Dockge", icon: "dockge.svg", port: 5001 },
  { id: "ugos", name: "UGOS", icon: "mdi-nas.svg", mono: true, port: 9443, scheme: "https" },
];

// Attributes of a link: our own pages in this tab, other apps beside it
function linkAttrs(port, scheme, path = "") {
  const l = pageLink(location, port, scheme);
  return `href="${esc(l.href + path)}"${l.same ? "" : ' target="_blank" rel="noopener"'}`;
}

const UNDO_MS = 6000;       // how long a hidden alert can be brought back
let toastTimer;
function toast(text, action) {
  const t = $("toast");
  t.textContent = text;
  if (action) {
    const b = document.createElement("button");
    b.textContent = action.label;
    b.onclick = () => { t.hidden = true; action.run(); };
    t.append(b);
  }
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, action ? UNDO_MS : 4000);
}

async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  if (r.status === 401) location.reload();   // session ended: the reload lands on the login
  if (!r.ok) throw new Error(`${url} ${r.status}`);
  return r.json();
}

// ---------- header ----------
function renderHello() {
  const d = new Date();
  $("hello").textContent = greeting(d.getHours());
  $("today").textContent = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) +
    " · " + d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

// ---------- attention: one card per alert, highest priority first ----------
// A card says what happened, what to do, and has one button that goes where you can do it.
let ackedLocally = new Set();
const restarting = new Set(); // ids of the apps being restarted from here
let shown = null;             // the last answer from the NAS
const hiding = new Map();     // id -> timer. Hidden here at once; the NAS is told when Undo runs out
const LABEL = (it) => it.resolved ? "Solved" : it.level === "urgent" ? (it.acked ? "Urgent · seen" : "Urgent") : "Warning";

// Restart comes first when it is what usually helps; the app that could help is the second choice
function restartButton(it) {
  if (!it.restart) return "";
  return restarting.has(it.restart) ? `<button class="act" disabled>Restarting…</button>`
    : `<button class="act restart" data-app="${esc(it.restart)}">Restart</button>`;
}

function attCard(it) {
  const app = it.resolved ? null : APPS[it.app];
  const cls = it.resolved ? "resolved" : it.level === "urgent" ? (it.acked ? "urgent acked" : "urgent") : "normal";
  return `<article class="att ${cls}">
    <header><span class="lvl">${LABEL(it)}</span><span class="when">${esc(it.resolved ? "" : formatAgo(it.since))}</span></header>
    <b>${esc(it.title)}</b>
    <p>${it.resolved ? "Fine again. This note leaves by itself within a day." : esc(it.detail)}</p>
    <footer>${restartButton(it)}${app ? `<a class="${it.restart ? "act second" : "act"}" ${linkAttrs(app.port, app.scheme)}>Open ${esc(app.name)}${pageLink(location, app.port).same ? "" : " ↗"}</a>` : ""}
      <button class="hide" data-id="${esc(it.id)}" data-title="${esc(it.title)}" aria-label="Hide: ${esc(it.title)}">Hide</button></footer>
  </article>`;
}

function drawAttention() {
  const items = (shown?.items || []).filter((i) => !hiding.has(i.id)).map((i) => (ackedLocally.has(i.id) ? { ...i, acked: true } : i));
  const el = $("attention");
  el.classList.toggle("single", items.length === 1);
  const quiet = quietLine(shown), updates = updatesLine(shown?.updates);
  const html = items.length ? items.map(attCard).join("")
    : `<p class="quiet"><span class="dot${quiet.ok ? "" : " unsure"}"></span>${esc(quiet.text)}${shown?.disks ? ` · ${esc(shown.disks)}` : ""}${updates ? ` · <a href="/admin/settings#updates">${updates}</a>` : ""}</p>`;
  if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }   // same content: leave focus and screen readers alone
}

async function refreshAttention() {
  let data;
  try { data = await getJSON("/api/attention" + DEMO); } catch {
    if (!shown?.items?.length) shown = null;   // known problems stay on screen; "all is well" doesn't
    return drawAttention();
  }
  shown = data;
  drawAttention();
  document.querySelector("#takeover .t-note").hidden = data.push === false;   // only say it if it's true
  showTakeover(hiding.has(data.urgent?.id) ? null : data.urgent);
}

const tellHidden = (id, opts) => fetch(`/api/attention/${encodeURIComponent(id)}/dismiss`, { method: "POST", ...opts });

async function restart(app, done = "Restarted. If that was it, this card turns green within a minute or two.") {
  restarting.add(app);
  drawAttention();
  const r = await fetch(`/api/apps/${encodeURIComponent(app)}/restart`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => null);
  restarting.delete(app);
  if (r?.status === 401) return location.reload();
  const said = r ? await r.json().catch(() => ({})) : {};
  toast(r?.ok ? done : said.error || "Couldn't reach the NAS.");
  return drawAttention();
}

$("attention").addEventListener("click", (e) => {
  const again = e.target.closest("button.restart");
  if (again) { restart(again.dataset.app); return; }
  const b = e.target.closest("button.hide");
  if (!b) return;
  const { id } = b.dataset;
  hiding.set(id, setTimeout(async () => {
    const ok = id.startsWith("demo") || (await tellHidden(id).catch(() => null))?.ok;
    await refreshAttention();
    if (!id.startsWith("demo")) hiding.delete(id);
    if (!ok) toast("Couldn't hide it. Try again.");
    drawAttention();
  }, UNDO_MS));
  drawAttention();
  toast("Hidden, unless it happens again.", { label: "Undo", run: () => { clearTimeout(hiding.get(id)); hiding.delete(id); drawAttention(); } });
});
// Leaving the page before Undo runs out: tell the NAS now
addEventListener("pagehide", () => { for (const id of hiding.keys()) if (!id.startsWith("demo")) tellHidden(id, { keepalive: true }).catch(() => {}); });

// ---------- takeover ----------
let takeoverId = null;
function showTakeover(urgent) {
  const t = $("takeover");
  if (!urgent || ackedLocally.has(urgent.id)) { t.hidden = true; takeoverId = null; return; }
  if (takeoverId === urgent.id) return;
  takeoverId = urgent.id;
  $("t-title").textContent = urgent.title;
  $("t-detail").textContent = urgent.detail;
  const app = APPS[urgent.app];
  $("t-open").hidden = !app;
  if (app) { $("t-open").href = at(app.port, app.scheme); $("t-open").textContent = `Open ${app.name}`; }
  $("t-open").classList.toggle("second", Boolean(urgent.restart));
  $("t-restart").hidden = !urgent.restart;
  $("t-restart").textContent = "Restart it";
  $("t-restart").dataset.app = urgent.restart || "";
  t.hidden = false;
  (urgent.restart ? $("t-restart") : app ? $("t-open") : $("t-ack")).focus();
}
async function closeTakeover() {
  const id = takeoverId;
  ackedLocally.add(id);
  $("takeover").hidden = true;
  takeoverId = null;
  if (!id.startsWith("demo")) await fetch(`/api/attention/${encodeURIComponent(id)}/ack`, { method: "POST" }).catch(() => {});
  refreshAttention();   // it stays as a red card while the problem lasts
}
$("t-ack").addEventListener("click", closeTakeover);
$("t-restart").addEventListener("click", () => { restart($("t-restart").dataset.app); closeTakeover(); });
$("t-open").addEventListener("click", closeTakeover);   // going to fix it means you've seen it
// keep focus inside the takeover while it's open
document.addEventListener("keydown", (e) => {
  if ($("takeover").hidden || e.key !== "Tab") return;
  const f = [...$("takeover").querySelectorAll("a:not([hidden]), button:not([hidden])")];
  const i = f.indexOf(document.activeElement);
  e.preventDefault();
  f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
});

// ---------- news ----------
const news = mountNews({
  getJSON,
  topics: { all: "All", tech: "Tech", markets: "Markets", discoveries: "Discoveries", opened: "Opened" },
  // remember which stories you actually opened (kept on the NAS, see /api/news?topic=opened)
  onOpen: (id) => navigator.sendBeacon(`/api/news/${encodeURIComponent(id)}/open`),
  keysBlocked: () => !$("takeover").hidden || $("quick").open || $("backups").open,
});

// ---------- arrivals ----------
async function refreshArrivals() {
  let data;
  try { data = await getJSON("/api/arrivals"); } catch { return; }
  const label = (x) => esc(x.ep ? `${x.show} · ${x.ep}` : x.show);
  const done = (data.arrived || []).map((a) => `<div class="ep"><b>${label(a)}</b><span>Ready · ${esc(formatAgo(a.at))}</span></div>`);
  // Still on its way: a click opens qBittorrent, where a stuck one can be looked at
  const dl = (data.downloading || []).map((d) => `<a class="ep ${d.stalled ? "stalled" : ""}" ${linkAttrs(8888)}><b>${label(d)}</b>
    <span>${d.paused ? "Paused" : d.stalled ? "Stuck, nobody is sending it" : d.eta ? `${Math.ceil(d.eta / 60)} min left` : "Downloading"} · ${Math.floor(d.progress * 100)}%</span>
    <div class="bar"><i style="width:${(d.progress * 100).toFixed(1)}%"></i></div></a>`);
  const old = Date.now() / 1000 - (data.updated || 0) > 600;   // the list is only as fresh as qBittorrent's last answer
  const note = old ? `<div class="ep none">qBittorrent isn't answering${data.updated ? `, this is from ${esc(formatAgo(data.updated))}` : ""}</div>` : "";
  $("eps").innerHTML = note + ([...done, ...dl].join("") || (old ? "" : `<div class="ep none">Nothing new in the last 2 days</div>`));
}

// ---------- rail: compact Mission Control ----------
const fmtPct = (v) => (v === null ? "—" : `${v < 10 ? v.toFixed(1) : Math.round(v)}%`);
const fmtBytes = (v) => {
  if (v === null) return "—";
  const u = ["B/s", "KB/s", "MB/s", "GB/s"]; let i = 0;
  while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${u[i]}`;
};

const RAIL_DEFAULT = [
  { id: "cpu", q: '100 * (1 - avg(rate(node_cpu_seconds_total{mode="idle"}[1m])))', f: fmtPct, mc: "#cpu/24H" },
  { id: "memory", q: "100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)", f: fmtPct, mc: "#mem/24H" },
  { id: "temperature", q: 'node_hwmon_temp_celsius{chip=~".*coretemp.*",sensor="temp1"}', f: (v) => (v === null ? "—" : `${Math.round(v)}°C`), mc: "#temps/24H" },
  { id: "free", q: 'node_filesystem_avail_bytes{mountpoint="/volume1"}', f: fmtTB, mc: "" },
];
const SERVICES_DEFAULT = [
  { id: "qbittorrent", s: "qBittorrent, right now", q: "mc_qbt_upload_bytes_per_second", f: fmtBytes, mc: "#card=qbittorrent/24H" },
  { id: "adguard", s: "of all lookups, last 24 h", q: "100 * mc_adguard_blocked_24h / mc_adguard_queries_24h", f: fmtPct, mc: "#card=adguard/24H" },
  { id: "speedtest", s: "download, last test", q: "mc_speedtest_download_bits_per_second", f: fmtMbps, mc: "#card=speedtest/24H" },
];

let RAIL = RAIL_DEFAULT, SERVICES = SERVICES_DEFAULT;

function buildRail() {
  const tile = (x, i, grp) => `<a class="tile" ${linkAttrs(8800, "http", `/${x.mc}`)}>
    <span class="k">${NUMBER_NAMES[x.id]}</span><span class="v" id="r-${grp}${i}">—</span>${x.s ? `<span class="s">${x.s}</span>` : ""}</a>`;
  $("rail").innerHTML = `<h2>NAS</h2><div class="grid2">${RAIL.map((x, i) => tile(x, i, "a")).join("")}</div>` +
    SERVICES.map((x, i) => tile(x, i, "b")).join("") +   // Mission Control itself is in the dock
    `<a class="tile" href="/admin/iptv.html"><span class="k">TV channels</span><span class="v" id="r-iptv">—</span><span class="s">work right now</span></a>` +
    `<button class="tile" id="backups-tile" aria-haspopup="dialog"><span class="k">Backups</span><span class="v" id="r-backups">—</span><span class="s" id="r-backups-s">&nbsp;</span></button>`;
  refreshIptv();
  refreshBackups();
}

// ---------- backups: a tile, and a window with the dates ----------
let backupRows = [];
const when = (t) => new Date(t * 1000).toLocaleString("en-GB", { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

async function refreshBackups() {
  const d = await getJSON("/api/backups").catch(() => null);
  if (!d || !$("r-backups")) return;
  backupRows = d.items;
  const line = backupsLine(backupRows);
  $("r-backups").textContent = line.value;
  $("r-backups-s").textContent = line.text;
}

$("rail").addEventListener("click", (e) => {
  if (!e.target.closest("#backups-tile")) return;
  $("b-rows").innerHTML = backupRows.map((r) => `<div class="b-row${r.late ? " late" : ""}"><b>${esc(r.name)}</b><span>${esc(formatAgo(r.last))}</span>
    <small>${esc(when(r.last))}</small>${r.late ? `<p>${esc(r.how)}</p>` : ""}</div>`).join("") || `<p class="b-none">No backup has finished yet.</p>`;
  $("backups").showModal();
});
$("b-close").addEventListener("click", () => $("backups").close());
$("backups").addEventListener("click", (e) => { if (e.target === $("backups")) $("backups").close(); });   // browsers without closedby

async function refreshIptv() {
  const d = await getJSON("/api/iptv").catch(() => null);
  if (!d?.counts || !$("r-iptv")) return;
  $("r-iptv").textContent = `${d.counts.online} of ${d.counts.total}`;
}

async function promValue(q) {
  try {
    const d = await getJSON(`/api/prom/query?${new URLSearchParams({ query: q })}`);
    const v = d.data?.result?.[0]?.value?.[1];
    return v === undefined || Number.isNaN(Number(v)) ? null : Number(v);
  } catch { return null; }
}

async function refreshRail() {
  await Promise.all([...RAIL.map((x, i) => [x, `a${i}`]), ...SERVICES.map((x, i) => [x, `b${i}`])].map(async ([x, id]) => {
    $(`r-${id}`).textContent = x.f(await promValue(x.q));
  }));
}

// ---------- dock ----------
function buildDock(apps = DOCK) {
  $("dock").innerHTML = apps.map((a) => `
    <a class="dock-app" ${linkAttrs(a.port, a.scheme)} title="${esc(a.about || a.name)}">
      ${a.mono ? `<span class="dock-icon mono" style="--icon:url('../icons/${esc(a.icon)}')"></span>`
               : `<span class="dock-icon"><img src="../icons/${esc(a.icon)}" alt=""></span>`}
      <span class="dock-label">${esc(a.name)}</span></a>`).join("");
}

// What Settings chose. Until it arrives, or if it can't be read, the built-in defaults stay.
async function applySettings() {
  const layout = await getJSON("/api/layout").catch(() => null);
  if (!layout) return;
  RAIL = applyLayout(RAIL_DEFAULT, layout.rail.nas);
  SERVICES = applyLayout(SERVICES_DEFAULT, layout.rail.services);
  buildRail();
  refreshRail();
  const apps = layout.dock.filter((a) => a.id !== "home");
  buildDock(apps);
  quick.setApps([...apps, ...layout.others]);
}

// ---------- open or search ----------
const quick = mountQuick({ apps: DOCK, blocked: () => !$("takeover").hidden || $("backups").open, restart });

// ---------- start ----------
renderHello(); buildRail(); buildDock();
refreshAttention(); refreshArrivals(); refreshRail(); applySettings();
news.start();
const every = (ms, fn) => setInterval(() => { if (!document.hidden) fn(); }, ms);
every(15000, refreshAttention);
every(15000, refreshRail);
every(60000, refreshArrivals);
every(300000, refreshIptv);
every(300000, refreshBackups);
every(300000, () => news.refresh());
every(30000, renderHello);
document.addEventListener("visibilitychange", () => { if (!document.hidden) { refreshAttention(); refreshRail(); } });
