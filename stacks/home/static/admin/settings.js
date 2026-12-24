// Settings page: every change saves at once through /api/settings/*, then the page redraws from the server.
// One section per thing you'd come here to do; one control per row.
import { esc, moveItem, pageLink, NUMBER_NAMES } from "/lib.js";
import { bufToB64url, toCreateOptions, passkeysAvailable } from "/passkey.js";

const $ = (id) => document.getElementById(id);
const at = (port, scheme) => pageLink(location, port, scheme).href;
const pane = $("pane");

const SECTIONS = { apps: "Apps", alerts: "Alerts", numbers: "Numbers", feeds: "News", account: "Account" };
const OLD_LINKS = { services: "apps" };   // bookmarks from before the sections were renamed
const TOPICS = { tech: "Tech", markets: "Markets", discoveries: "Discoveries" };
const LANGS = { en: "English", it: "Italian" };
const ALERTS = [   // limits match settings.ALERT_LIMITS; the server checks them again
  { key: "free_pct", name: "Free space", hint: "Warn me when less than this is left", min: 5, max: 50, step: 5, unit: "%" },
  { key: "service_down_min", name: "App not answering", hint: "Urgent when it lasts this long", min: 1, max: 60, step: 1, unit: " min" },
  { key: "intrusion_min", name: "Possible intrusion", hint: "Urgent when it lasts this long", min: 1, max: 60, step: 1, unit: " min" },
  { key: "hot_c", name: "Hot disk", hint: "Warn me above this temperature", min: 40, max: 70, step: 1, unit: " °C" },
  { key: "slow_pct", name: "Slow internet", hint: "Warn me when a test is below this share of the usual speed", min: 10, max: 90, step: 5, unit: "%" },
];
// Cards in Mission Control carry the app's name; the numbers on Home say what they measure
const CARD_NAMES = { qbittorrent: "qBittorrent", adguard: "AdGuard", speedtest: "Speedtest", tailscale: "Tailscale", connections: "Connections" };
const nameOf = (list, id) => (list === "cards" ? CARD_NAMES[id] : NUMBER_NAMES[id]) || id;

let S = null;                 // the settings, as last read from the server
let section = sectionFromHash();
let ordering = false;         // "Change order" is on: rows show arrows instead of their usual control
let editing = null;           // id of the added app whose name and address are open
let passkeyList = [];
let passkeyState = "loading"; // loading | ok | insecure (not the HTTPS name) | error
let telegram = null;          // the bot: { state: off | waiting | expired | on | refused, bot, link, morning }
let tokenOpen = false;        // the steps to connect it are open
let updates = [];             // newer versions, looked for once a day by the NAS
let armed = null;             // the destructive button waiting for its second click

function sectionFromHash() {
  const h = location.hash.slice(1);
  return SECTIONS[h] ? h : OLD_LINKS[h] || "apps";
}

// ---------- talking to the server ----------
async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) return { ok: false, status: 0, data: { error: "Couldn't reach the NAS." } };
  if (r.status === 401) { location.reload(); return { ok: false, status: 401, data: {} }; }   // session ended: this lands on the login
  return { ok: r.ok, status: r.status, data: await r.json().catch(() => ({})) };
}

async function load() {
  const r = await fetch("/api/settings").catch(() => null);
  if (!r) return false;
  if (r.status === 401) { location.reload(); return false; }
  if (!r.ok) return false;
  S = await r.json();
  updates = (await fetch("/api/updates").then((u) => (u.ok ? u.json() : null)).catch(() => null))?.items ?? updates;
  return true;
}

async function loadTelegram() {
  const r = await fetch("/api/telegram").catch(() => null);
  if (r?.ok) telegram = await r.json();
}

let toastTimer;
function toast(text, bad = false) {
  const t = $("toast");
  t.textContent = text;
  t.classList.toggle("bad", bad);
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 2500);
}

// The passkey list; off the HTTPS name the server answers 404 and the section shows the secure-address line
async function loadPasskeys() {
  passkeyList = [];
  if (!(await passkeysAvailable())) { passkeyState = "insecure"; return; }
  const r = await fetch("/api/passkeys").catch(() => null);
  if (r?.ok) { passkeyList = (await r.json()).passkeys; passkeyState = "ok"; }
  else passkeyState = r?.status === 404 ? "insecure" : "error";   // 404 = not the HTTPS name
}

// Save, then redraw from what the server really has, so a refused change goes back by itself.
// One at a time: a port typed just before pressing Add has to be there when Add arrives.
let saving = Promise.resolve();
function save(path, body) {
  const now = async () => {
    const r = await post(path, body);
    if (!r.ok && r.status !== 401) toast(r.data.error || "That couldn't be saved.", true);
    await load();
    render();
    return r.ok;
  };
  return (saving = saving.then(now, now));
}

// ---------- small pieces ----------
const toggle = (on, label, attrs, disabled = false) =>
  `<button class="tog" role="switch" aria-checked="${on}" aria-label="${esc(label)}" ${attrs}${disabled ? " disabled" : ""}></button>`;

// Two steps for anything that can't be undone: the button is replaced by the question and a way out
function confirmButton(key, label, confirm) {
  if (armed !== key) return `<button type="button" class="quiet-btn soft" data-act="arm" data-key="${esc(key)}">${esc(label)}</button>`;
  return `<span class="confirm"><button type="button" class="quiet-btn" data-act="disarm" data-key="no-${esc(key)}">Cancel</button>
    <button type="button" class="btn danger-btn" data-act="arm" data-key="${esc(key)}">${esc(confirm)}</button></span>`;
}

// Title of a section, what it is for, and "Change order" where there is an order
function head(title, sub, canOrder = false) {
  return `<div class="pane-head"><h2>${title}</h2>${canOrder ? `<button class="quiet-btn" data-act="order" data-key="order">${ordering ? "Done" : "Change order"}</button>` : ""}</div>
    <p class="sub">${sub}</p>`;
}

const icon = (s) => s.mono ? `<span class="dock-icon mono" style="--icon:url('/icons/${esc(s.icon)}')" aria-hidden="true"></span>`
  : `<span class="dock-icon" aria-hidden="true"><img src="/icons/${esc(s.icon)}" alt=""></span>`;

const moveButtons = (list, id, name, i, n) => `<span class="move">
  <button data-act="move" data-list="${list}" data-id="${esc(id)}" data-to="${i - 1}" data-key="up-${list}-${esc(id)}" aria-label="Move ${esc(name)} up"${i === 0 ? " disabled" : ""}>↑</button>
  <button data-act="move" data-list="${list}" data-id="${esc(id)}" data-to="${i + 1}" data-key="down-${list}-${esc(id)}" aria-label="Move ${esc(name)} down"${i === n - 1 ? " disabled" : ""}>↓</button>
</span>`;

// A row while "Change order" is on: drag it, or use the arrows
const orderRow = (list, id, name, i, n, lead = "") => `<div class="row" draggable="true" data-list="${list}" data-index="${i}">
  <span class="handle" aria-hidden="true">≡</span>${lead}<div class="grow">${esc(name)}</div>${moveButtons(list, id, name, i, n)}</div>`;

// ---------- sections ----------
function drawFeeds() {
  const rows = S.feeds.map((f) => `<div class="row">
    <div class="grow">${esc(f.name)}<small>${esc(TOPICS[f.topic])} · ${esc(LANGS[f.lang])}</small></div>
    ${confirmButton(`rm-${f.id}`, "Remove", "Remove")}
    ${armed === `rm-${f.id}` ? "" : toggle(f.enabled, `Show ${f.name}`, `data-act="feed-on" data-id="${esc(f.id)}" data-key="feed-${esc(f.id)}"`)}
  </div>`).join("");
  const options = (o) => Object.entries(o).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  return `${head("News", "Where the stories on Home and on the guest page come from.")}
    <div class="group">${rows || `<div class="row"><span class="meta">No sources yet. Add one below.</span></div>`}</div>
    <h3>Add a source</h3>
    <form class="group add" id="add-feed">
      <input id="f-url" type="url" required placeholder="Address of its RSS feed" aria-label="Address of its RSS feed">
      <select id="f-topic" aria-label="Topic">${options(TOPICS)}</select>
      <select id="f-lang" aria-label="Language">${options(LANGS)}</select>
      <button class="btn" id="f-add">Add</button>
    </form>`;
}

function drawAlerts() {
  const kuma = S.services.find((s) => s.id === "kuma");
  const kumaLink = kuma?.port ? ` <a href="${at(kuma.port, kuma.scheme)}/settings/notifications" target="_blank" rel="noopener">Change them there ↗</a>` : "";
  const rows = ALERTS.map((a) => {
    const v = S.alerts[a.key];
    return `<div class="row"><div class="grow">${a.name}<small id="hint-${a.key}">${a.hint}</small></div>
      <div class="stepper">
        <button data-act="step" data-k="${a.key}" data-v="${Math.max(a.min, v - a.step)}" data-key="less-${a.key}" aria-label="${a.name}: less"${v <= a.min ? " disabled" : ""}>−</button>
        <output>${v}${a.unit}</output>
        <button data-act="step" data-k="${a.key}" data-v="${Math.min(a.max, v + a.step)}" data-key="more-${a.key}" aria-label="${a.name}: more"${v >= a.max ? " disabled" : ""}>+</button>
      </div></div>`;
  }).join("");
  return `${head("Alerts", "When Home warns you, and when your phone buzzes.")}
    <div class="group"><div class="row"><div class="grow">Phone notifications
      <small>${S.alerts.push ? "Urgent alerts reach your phone." : "Off: urgent alerts only show on Home."} Uptime Kuma sends its own messages.${kumaLink}</small></div>
      ${toggle(S.alerts.push, "Phone notifications", `data-act="push" data-key="push"`)}</div></div>
    <div class="group">${rows}</div>
    ${drawTelegram()}`;
}

// The bot: connect it (token, then a link to open on the phone), or switch what it does
function drawTelegram() {
  if (!telegram) return "";
  const title = `<h3>Telegram</h3>`;
  const row = (text, small, right) => `<div class="row"><div class="grow">${text}<small>${small}</small></div>${right}</div>`;
  const button = (act, label, cls = "btn") => `<button type="button" class="${cls}" data-act="${act}" data-key="${act}">${label}</button>`;
  const { state } = telegram, name = esc(telegram.bot || "");
  if (tokenOpen) {
    return `${title}<form class="group" id="add-telegram">
      ${row("Make a bot", 'In Telegram, open <a href="https://t.me/BotFather" target="_blank" rel="noopener">@BotFather ↗</a> and send /newbot. Choose any name. It answers with a token, a long line of letters and numbers.', "")}
      <div class="row"><input class="grow" id="tg-token" required autocomplete="off" spellcheck="false" placeholder="Paste the token here" aria-label="Token from @BotFather">
        ${button("tg-close", "Cancel", "quiet-btn")}<button class="btn" id="tg-add">Connect</button></div></form>`;
  }
  if (state === "off") {
    return `${title}<div class="group">${row("Ask the NAS from your phone", "A bot that tells you how things are, from anywhere, and can restart an app.", button("tg-open", "Set up"))}</div>`;
  }
  if (state === "refused") {
    return `${title}<div class="group">${row(`@${name} doesn't work any more`, "Telegram refuses its token. Paste a new one from @BotFather.", button("tg-open", "Set up again"))}</div>`;
  }
  if (state === "on") {
    return `${title}<div class="group">
      ${row(`@${name}`, "It answers only you. Open the chat and type / to see what it can do.", confirmButton("tg-remove", "Disconnect", "Disconnect"))}
      ${row("Morning summary", "Every day at 7: the weather, what needs attention, new episodes.", toggle(telegram.morning, "Morning summary", `data-act="tg-morning" data-key="tg-morning"`))}</div>`;
  }
  const waiting = state === "waiting";
  return `${title}<div class="group">${row(waiting ? "Last step" : "The link is too old",
    waiting ? `Open @${name} on the phone or PC where you use Telegram, then press Start. The link works for 15 minutes.` : "It only works for 15 minutes.",
    `<span class="acts">${button("tg-cancel", "Cancel", "quiet-btn")}${waiting ? `<a class="btn" href="${esc(telegram.link)}" target="_blank" rel="noopener">Open Telegram</a>` : button("tg-link", "New link")}</span>`)}</div>`;
}

// What an app is for; for one Docker brought in, the name and port it has there
const describe = (s) => s.about || [s.container, !s.port ? "no page" : s.container?.endsWith(`-${s.port}`) ? "" : `port ${s.port}`].filter(Boolean).join(" · ");
const stopped = (s) => (s.running ? "" : ' · <span class="off-label">not running</span>');

function portControl(s) {
  if (s.port_options.length) {
    const opts = s.port_options.map((p) => `<option value="${p}"${p === s.port ? " selected" : ""}>${p}</option>`).join("");
    return `<select data-act="port" data-id="${esc(s.id)}" data-key="port-${esc(s.id)}" aria-label="Port for ${esc(s.name)}">
      ${s.port ? "" : `<option value="">Pick a port</option>`}${opts}</select>`;
  }
  return `<input class="port-input" type="number" min="1" max="65535" placeholder="Port" value="${s.port ?? ""}"
    data-act="port" data-id="${esc(s.id)}" data-key="port-${esc(s.id)}" aria-label="Port for ${esc(s.name)}">`;
}

function schemeControl(s) {
  return `<select data-act="scheme" data-id="${esc(s.id)}" data-key="scheme-${esc(s.id)}" aria-label="Scheme for ${esc(s.name)}">
    ${["http", "https"].map((x) => `<option${x === s.scheme ? " selected" : ""}>${x}</option>`).join("")}</select>`;
}

const addLabel = (port) => (port ? "Add to dock" : "Add");

// Something Docker started that you haven't looked at yet: one button to add it, one to put it aside.
// Without a page (a bot, a helper) it is only listed among your apps.
function newRow(s, ignored = false) {
  const pick = s.port_options.length ? portControl(s) : s.port ? "" : portControl(s);
  return `<div class="row">${icon(s)}
    <div class="grow">${esc(s.name)}<small>${s.port ? esc(describe(s)) : `${esc(s.container)} · ${s.port_options.length ? "which port is its page on?" : "if it has a page, enter its port"}`}${stopped(s)}</small></div>
    <span class="acts">${pick}
    ${s.running ? "" : `<button class="quiet-btn soft" data-act="remove" data-id="${esc(s.id)}">Remove</button>`}
    ${ignored ? "" : `<button class="quiet-btn soft" data-act="ignore" data-id="${esc(s.id)}">Ignore</button>`}
    <button class="btn" data-act="add-app" data-id="${esc(s.id)}">${addLabel(s.port)}</button></span>
  </div>`;
}

// Name and address of an app you added yourself (the built-in ones already know theirs)
const editor = (s) => `<div class="editor">
    <label>Name<input value="${esc(s.name)}" maxlength="40" data-act="name" data-id="${esc(s.id)}" data-key="name-${esc(s.id)}"></label>
    <label>Opens with${schemeControl(s)}</label>
    <label>Port${portControl(s)}</label>
  </div>`;

function appRow(s) {
  const own = s.id.startsWith("c-");
  const settings = s.settings_path && s.running ? `<a href="${at(s.port, s.scheme)}${esc(s.settings_path)}" target="_blank" rel="noopener" aria-label="${esc(s.name)} settings">Settings ↗</a>` : "";
  return `<div class="row">${icon(s)}
    <div class="grow">${esc(s.name)}<small>${esc(describe(s))}${stopped(s)}</small></div>
    ${settings}
    ${own ? `<button class="quiet-btn" data-act="edit" data-id="${esc(s.id)}" data-key="edit-${esc(s.id)}" aria-expanded="${editing === s.id}">${editing === s.id ? "Done" : "Edit"}</button>` : ""}
    ${s.running ? "" : `<button class="quiet-btn soft" data-act="remove" data-id="${esc(s.id)}">Remove</button>`}
    ${toggle(s.on_dock, `${s.name} in the dock`, `data-act="dock-on" data-id="${esc(s.id)}" data-key="dock-${esc(s.id)}"`, !s.port)}
    ${own && editing === s.id ? editor(s) : ""}
  </div>`;
}

// One row per page of Dockge: Mission Control's parts are updated together
function drawUpdates() {
  if (!updates.length) return "";
  const dockge = S.services.find((s) => s.id === "dockge");
  const rows = Object.values(Object.groupBy(updates, (u) => u.stack || u.name)).map((parts) => {
    const what = parts.map((u) => (parts.length > 1 ? `${u.name} ` : "") + (u.current ? `${u.current} → ${u.latest}` : "")).map((x) => x.trim()).filter(Boolean).join(" · ");
    const name = parts.length > 1 ? parts[0].stack.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : parts[0].name;
    return `<div class="row"><div class="grow">${esc(name)}${what ? `<small>${esc(what)}</small>` : ""}</div>
      ${dockge?.port && parts[0].stack ? `<a href="${at(dockge.port, dockge.scheme)}/compose/${encodeURIComponent(parts[0].stack)}" target="_blank" rel="noopener">Open ↗</a>` : ""}</div>`;
  });
  return `<h3 id="updates">Updates</h3><div class="group">${rows.join("")}</div>
    <p class="note">Open one in Dockge and press Update. If a version is shown here, first change it after “image:”.</p>`;
}

const inDock = () => S.services.filter((s) => s.state === "known" && s.on_dock);

function drawApps() {
  const sub = ordering ? "Drag the rows, or use the arrows. The first one is on the left of the dock."
    : "Switch on what you want in the dock. Home and Mission Control share it.";
  const title = head("Apps", sub, true);
  if (ordering) {
    const rows = inDock();
    return `${title}<div class="group">${rows.map((s, i) => orderRow("dock", s.id, s.name, i, rows.length, icon(s))).join("")}</div>`;
  }
  const by = (state) => S.services.filter((s) => s.state === state);
  const fresh = by("new"), known = by("known"), ignored = by("ignored");
  return `${title}
    ${fresh.length ? `<h3>New on the NAS</h3><div class="group">${fresh.map((s) => newRow(s)).join("")}</div>` : ""}
    <h3 class="spread"><span>${fresh.length ? "Your apps" : ""}</span><span>In the dock</span></h3>
    <div class="group">${known.map(appRow).join("")}</div>
    ${drawUpdates()}
    ${ignored.length ? `<details class="ignored"${ignoredOpen ? " open" : ""}><summary>Ignored (${ignored.length})</summary><div class="group">${ignored.map((s) => newRow(s, true)).join("")}</div></details>` : ""}`;
}

function drawShown(list, items) {
  return `<div class="group">${items.map((x, i) => (ordering ? orderRow(list, x.id, nameOf(list, x.id), i, items.length) : `<div class="row">
    <div class="grow">${esc(nameOf(list, x.id))}</div>
    ${toggle(x.show, `Show ${nameOf(list, x.id)}`, `data-act="show" data-list="${list}" data-id="${esc(x.id)}" data-key="show-${list}-${esc(x.id)}"`)}
  </div>`)).join("")}</div>`;
}

function drawNumbers() {
  return `${head("Numbers", ordering ? "Drag the rows, or use the arrows." : "Switch on the numbers you want to see.", true)}
    <h3>On Home: the NAS</h3>${drawShown("rail_nas", S.rail.nas)}
    <h3>On Home: apps</h3>${drawShown("rail_services", S.rail.services)}
    <h3>In Mission Control</h3>${drawShown("cards", S.cards)}`;
}

const day = (t) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

// The HTTPS address for the hint, built only from a .ts.net host so no tailnet name lives in the code
const secureHint = () => location.hostname.endsWith(".ts.net")
  ? `Log in with your face or fingerprint. <a href="https://${esc(location.hostname)}:3443/admin/settings#account">Open the secure page to set it up</a>`
  : "Log in with your face or fingerprint. Open Home on its https address to set it up.";

function drawPasskeys() {
  const head = `<h3>Passkeys</h3>`;
  if (passkeyState === "loading") return "";
  if (passkeyState === "error") return `${head}<div class="group"><div class="row"><div class="grow"><small>Couldn't load passkeys.</small></div></div></div>`;
  if (passkeyState === "insecure") return `${head}<div class="group"><div class="row"><div class="grow"><small>${secureHint()}</small></div></div></div>`;
  const rows = passkeyList.map((p) => `<div class="row">
    <div class="grow">${esc(p.name)}<small>Added ${day(p.created)} · Last used ${p.last_used ? day(p.last_used) : "never"}</small></div>
    ${confirmButton(`pk-${p.id}`, "Remove", "Remove")}</div>`).join("");
  return `${head}<form class="group" id="add-passkey">${rows}
    <div class="row"><input class="grow" id="pk-name" placeholder="iPhone" maxlength="40" aria-label="Passkey name" autocomplete="off">
      <button class="btn" id="pk-add">Add passkey</button></div></form>`;
}

function drawAccount() {
  const field = (id, label, auto) => `<label class="field" for="${id}">${label}<input id="${id}" type="password" required autocomplete="${auto}"></label>`;
  return `${head("Account", "One login for Home and for every app you open from it.")}
    ${drawPasskeys()}
    <h3>Change password</h3>
    <form class="group" id="change-pw">
      ${field("pw-current", "Current password", "current-password")}
      ${field("pw-new", "New password", "new-password")}
      ${field("pw-again", "Repeat new password", "new-password")}
      <div class="row"><span class="grow"><small>Other devices will need the new password. This one stays logged in.</small></span><button class="btn" id="pw-save">Change password</button></div>
    </form>
    <h3>Log out</h3>
    <div class="group">
      <div class="row"><div class="grow">This device</div><button type="button" class="quiet-btn" data-act="logout" data-key="logout">Log out</button></div>
      <div class="row"><div class="grow">All devices<small>Every browser and phone will ask for the password again, this one too.</small></div>
        ${confirmButton("logout-all", "Log out everywhere", "Log out everywhere")}</div>
    </div>`;
}

const DRAW = { apps: drawApps, alerts: drawAlerts, numbers: drawNumbers, feeds: drawFeeds, account: drawAccount };
let ignoredOpen = false;

function render() {
  if (!S) return;
  const focused = document.activeElement?.dataset?.key;   // redrawing replaces the buttons; keep keyboard users in place
  $("notice").hidden = !S.problem;
  $("notice").textContent = S.problem || "";
  $("nav").innerHTML = Object.entries(SECTIONS).map(([k, v]) => `<button data-s="${k}" aria-current="${k === section ? "page" : "false"}">${esc(v)}</button>`).join("");
  pane.innerHTML = DRAW[section]();
  if (focused) pane.querySelector(`[data-key="${CSS.escape(focused)}"]:not(:disabled)`)?.focus();
}

// ---------- actions ----------
function orderIds(list) {
  if (list === "dock") return inDock().map((s) => s.id);
  if (list === "cards") return S.cards.map((x) => x.id);
  return S.rail[list === "rail_nas" ? "nas" : "services"].map((x) => x.id);
}

function reorder(list, from, to) {
  const ids = moveItem(orderIds(list), from, to);
  if (list === "dock") ids.push(...S.services.filter((s) => s.state === "known" && !s.on_dock).map((s) => s.id));   // the server wants every settled app
  return save("/api/settings/order", { list, ids });
}

async function fireArmed(key) {
  armed = null;
  if (key.startsWith("pk-")) {
    const r = await post(`/api/passkeys/${encodeURIComponent(key.slice(3))}/remove`);
    if (r.ok) toast("Passkey removed.");
    else if (r.status !== 401) toast(r.data.error || "Couldn't remove the passkey.", true);
    await loadPasskeys();
    render();
  } else if (key === "tg-remove") {
    if (await telegramPost("remove")) toast("Disconnected. You can also delete the bot in @BotFather.");
  } else if (key === "logout-all") {
    const r = await post("/api/account/logout-everywhere");
    if (r.ok) location.href = "/";
    else if (r.status !== 401) { toast(r.data.error || "That couldn't be saved.", true); render(); }
  } else {
    await save(`/api/settings/feeds/${encodeURIComponent(key.slice(3))}/remove`);
  }
}

async function telegramPost(what, body) {
  const r = await post(`/api/telegram/${what}`, body);
  if (!r.ok && r.status !== 401) toast(r.data.error || "That couldn't be saved.", true);
  await loadTelegram();
  render();
  return r.ok;
}

const ACTIONS = {
  "tg-open": () => { tokenOpen = true; render(); $("tg-token").focus(); },
  "tg-close": () => { tokenOpen = false; render(); },
  "tg-cancel": () => telegramPost("remove"),
  "tg-link": () => telegramPost("link"),
  "tg-morning": (b) => telegramPost("morning", { on: b.getAttribute("aria-checked") !== "true" }),
  "feed-on": (b) => save(`/api/settings/feeds/${encodeURIComponent(b.dataset.id)}`, { enabled: b.getAttribute("aria-checked") !== "true" }),
  arm: (b) => {
    const key = b.dataset.key;
    if (armed === key) return fireArmed(key);
    armed = key;                 // first click only asks
    render();
    pane.querySelector(`[data-key="no-${CSS.escape(key)}"]`)?.focus();
    return undefined;
  },
  disarm: (b) => { armed = null; render(); pane.querySelector(`[data-key="${CSS.escape(b.dataset.key.slice(3))}"]`)?.focus(); },
  order: () => { ordering = !ordering; render(); },
  edit: (b) => { editing = editing === b.dataset.id ? null : b.dataset.id; render(); },
  logout: async () => { await fetch("/api/logout", { method: "POST" }).catch(() => {}); location.href = "/"; },
  "add-app": async (b) => {
    if (!await save(`/api/settings/services/${encodeURIComponent(b.dataset.id)}/add`)) return;
    const { name, on_dock } = S.services.find((s) => s.id === b.dataset.id);
    toast(on_dock ? `${name} is in the dock.` : `${name} is one of your apps now.`);
  },
  push: (b) => save("/api/settings/alerts", { push: b.getAttribute("aria-checked") !== "true" }),
  step: (b) => save("/api/settings/alerts", { [b.dataset.k]: Number(b.dataset.v) }),
  move: (b) => { const i = orderIds(b.dataset.list).indexOf(b.dataset.id); return reorder(b.dataset.list, i, Number(b.dataset.to)); },
  show: (b) => save("/api/settings/show", { list: b.dataset.list, id: b.dataset.id, show: b.getAttribute("aria-checked") !== "true" }),
  "dock-on": (b) => save(`/api/settings/services/${encodeURIComponent(b.dataset.id)}`, { on_dock: b.getAttribute("aria-checked") !== "true" }),
  ignore: (b) => save(`/api/settings/services/${encodeURIComponent(b.dataset.id)}/ignore`),
  remove: (b) => save(`/api/settings/services/${encodeURIComponent(b.dataset.id)}/remove`),
};

$("nav").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  section = b.dataset.s;
  armed = editing = null;
  ordering = tokenOpen = false;
  history.replaceState(null, "", `#${section}`);
  render();
  if (section === "account") loadPasskeys().then(render);
});

pane.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-act]");
  if (!b || b.disabled) return;
  if (armed && !["arm", "disarm"].includes(b.dataset.act)) armed = null;
  ACTIONS[b.dataset.act]?.(b);
});

// Names and typed ports save when the field is left
pane.addEventListener("change", (e) => {
  const el = e.target;
  const url = `/api/settings/services/${encodeURIComponent(el.dataset.id)}`;
  if (el.dataset.act === "name") save(url, { name: el.value });
  if (el.dataset.act === "scheme") save(url, { scheme: el.value });
  if (el.dataset.act === "port") {
    if (el.value === "") save(url, { port: null });
    else if (/^\d+$/.test(el.value)) save(url, { port: Number(el.value) });
    else { toast("A port is a number from 1 to 65535.", true); render(); }
  }
});

// The button says what it will do while a port is being typed
pane.addEventListener("input", (e) => {
  const add = e.target.dataset.act === "port" && e.target.closest(".row").querySelector('[data-act="add-app"]');
  if (add) add.textContent = addLabel(e.target.value);
});

pane.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (e.target.id === "add-feed") {
    const button = $("f-add");
    button.disabled = true;
    button.textContent = "Checking…";   // the NAS test-fetches the feed first
    const url = $("f-url").value;
    const ok = await save("/api/settings/feeds", { url, topic: $("f-topic").value, lang: $("f-lang").value });
    if (ok) toast("Feed added.");
    else $("f-url").value = url;
  } else if (e.target.id === "add-telegram") {
    const token = $("tg-token").value;
    $("tg-add").disabled = true;
    const r = await post("/api/telegram/connect", { token });
    if (r.ok) { tokenOpen = false; await loadTelegram(); return render(); }
    $("tg-add").disabled = false;
    if (r.status !== 401) toast(r.data.error || "That couldn't be saved.", true);
  } else if (e.target.id === "add-passkey") {
    await addPasskey();
  } else if (e.target.id === "change-pw") {
    await changePassword();
  }
});

async function addPasskey() {
  const name = $("pk-name").value.trim();
  if (!name) return toast("Give the passkey a name first, like iPhone.", true);
  $("pk-add").disabled = true;
  try {
    const opts = await post("/api/passkeys/options");
    if (!opts.ok) return opts.status === 401 ? undefined : toast(opts.data.error || "Couldn't add the passkey.", true);
    const cred = await navigator.credentials.create({ publicKey: toCreateOptions(opts.data.publicKey) });
    const r = await post("/api/passkeys", {
      name,
      clientDataJSON: bufToB64url(cred.response.clientDataJSON),
      attestationObject: bufToB64url(cred.response.attestationObject),
    });
    if (r.ok) toast("Passkey added.");
    else if (r.status !== 401) toast(r.data.error || "Couldn't add the passkey.", true);
    if (r.ok) { await loadPasskeys(); render(); }
  } catch (e) {
    if (e?.name !== "NotAllowedError") toast("Couldn't add the passkey.", true);   // a cancelled prompt stays quiet
  } finally {
    if ($("pk-add")) $("pk-add").disabled = false;
  }
  return undefined;
}

async function changePassword() {
  const current = $("pw-current").value, next = $("pw-new").value;
  if (next !== $("pw-again").value) return toast("The two new passwords don't match.", true);
  $("pw-save").disabled = true;
  const r = await post("/api/account/password", { current, new: next });
  $("pw-save").disabled = false;
  if (r.ok) {
    clearPasswords();
    return toast("Password changed.");
  }
  if (r.status === 401) return undefined;
  if (r.status === 403) return toast("That's not your current password.", true);
  if (r.status === 429) return toast(`Too many tries. Wait ${r.data.retry_after} seconds.`, true);
  return toast(r.data.error || "The password wasn't changed.", true);
}

function clearPasswords() {
  for (const id of ["pw-current", "pw-new", "pw-again"]) $(id).value = "";
}

// ---------- drag to reorder (the arrows do the same for touch and keyboard) ----------
let drag = null;
pane.addEventListener("dragstart", (e) => {
  const r = e.target.closest?.(".row[draggable]");
  if (!r) return;
  drag = { list: r.dataset.list, from: Number(r.dataset.index) };
  r.classList.add("dragging");
});
pane.addEventListener("dragover", (e) => {
  if (drag && e.target.closest?.(`.row[data-list="${drag.list}"]`)) e.preventDefault();
});
pane.addEventListener("drop", (e) => {
  const r = e.target.closest?.(`.row[data-list="${drag?.list}"]`);
  if (!r) return;
  e.preventDefault();
  const { list, from } = drag;
  drag = null;
  reorder(list, from, Number(r.dataset.index));
});
pane.addEventListener("dragend", () => { drag = null; render(); });

// "Ignored" stays as you left it when the page redraws
pane.addEventListener("toggle", (e) => { if (e.target.matches(".ignored")) ignoredOpen = e.target.open; }, true);

// Another section picked in "Open or search", or an edited address
addEventListener("hashchange", () => {
  section = sectionFromHash();
  render();
  if (section === "account") loadPasskeys().then(render);
});

// ---------- start ----------
(async () => {
  if (!(await load())) { pane.innerHTML = `<p class="sub">Couldn't load the settings. Reload to try again.</p>`; return; }
  await loadTelegram();
  render();
  if (location.hash === "#updates") $("updates")?.scrollIntoView({ block: "center" });
  if (section === "account") loadPasskeys().then(render);
})();
// Pick up new containers while the page is open, but never redraw under someone who is typing
setInterval(async () => {
  const typing = ["INPUT", "SELECT"].includes(document.activeElement?.tagName);
  if (document.hidden || typing || drag || section !== "apps") return;
  if (await load()) render();
}, 30000);
// Somebody just pressed Start in Telegram: say so here too
setInterval(async () => {
  if (document.hidden || section !== "alerts" || telegram?.state !== "waiting") return;
  await loadTelegram();
  if (telegram.state === "waiting") return;
  if (telegram.state === "on") toast("Telegram is connected.");
  render();
}, 3000);
