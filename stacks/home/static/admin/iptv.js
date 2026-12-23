// TV channels: what works, the playlist for the TV, and the lists it is made from.
// Outside text only goes in through textContent.
import { formatAgo, channelLine } from "/lib.js";

const $ = (id) => document.getElementById(id);
const FILE_LIMIT = 5_000_000;
const FILTERS = { all: "All", online: "Work", lag: "Slow", offline: "Don't answer" };
const STATE_TEXT = { online: "works", lag: "slow", offline: "doesn't answer" };
const PLAYLIST = `http://${location.hostname}:3001/iptv.m3u`;   // plain HTTP on purpose: TV apps don't accept our certificate
let open = null, filter = "all";   // the list showing its channels, and which ones
let confirming = null;             // the list whose Remove is asking for confirmation
let last = null;                   // the last answer from the NAS: buttons redraw from it at once
let loaded = {};                   // channels already fetched, by list

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

let toastTimer;
function say(text, bad = false) {
  const t = $("toast");
  t.textContent = text;
  t.classList.toggle("bad", bad);
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3500);
}

async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => { throw new Error("Couldn't reach the NAS."); });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) location.href = "/?login=1";
  if (!r.ok) throw new Error(data.error || "That didn't work. Try again.");
  return data;
}

async function showChannels(box, id) {
  if (!loaded[id]) {
    const r = await fetch(`/api/iptv/channels?id=${encodeURIComponent(id)}`).catch(() => null);
    if (!r?.ok) return box.replaceChildren(el("p", "sub", "Couldn't load the channels."));
    loaded[id] = (await r.json()).channels;
  }
  const rows = loaded[id].filter((c) => filter === "all" || c.state === filter);
  return box.replaceChildren(...(rows.length ? rows.map((c) => {
    const row = el("div", "chan");
    row.title = c.url;
    row.append(el("b", "", c.group ? `${c.name} · ${c.group}` : c.name), el("span", c.state, STATE_TEXT[c.state] || ""));
    return row;
  }) : [el("p", "sub", "None")]));
}

function button(cls, text, onclick) {
  return Object.assign(el("button", cls, text), { type: "button", onclick });
}

function drawList(lst) {
  const box = el("div", "list"), row = el("div", "row"), text = el("div", "grow", lst.name);
  text.append(el("small", "", lst.counts.total ? channelLine(lst.counts) : "Its channels are being checked"));
  if (lst.error) text.append(el("small", "err", "This list couldn't be read last time, so these are the results from before."));
  text.title = lst.kind === "file" ? "Uploaded file" : lst.url;
  row.append(text);
  box.append(row);

  if (confirming === lst.id) {
    row.append(button("quiet-btn soft", "Cancel", () => { confirming = null; draw(); }), button("btn danger-btn", "Remove", async () => {
      confirming = null;
      try { await post(`/api/iptv/lists/${encodeURIComponent(lst.id)}/delete`); say("List removed."); } catch (e) { say(e.message, true); }
      refresh();
    }));
    return box;
  }
  const isOpen = open === lst.id;
  const show = button("quiet-btn", isOpen ? "Close" : "Channels", () => { open = isOpen ? null : lst.id; filter = "all"; draw(); });
  show.setAttribute("aria-expanded", String(isOpen));
  row.append(button("quiet-btn soft", "Remove", () => { confirming = lst.id; draw("Cancel"); }), show);
  if (isOpen) {
    const inner = el("div", "chans-box"), tabs = el("div", "segmented"), chans = el("div", "chans");
    for (const [key, label] of Object.entries(FILTERS)) {
      const n = key === "all" ? lst.counts.total : lst.counts[key];
      const b = button("", `${label} ${n}`, () => { filter = key; draw(`${label} ${n}`); });
      b.setAttribute("aria-pressed", String(filter === key));
      tabs.append(b);
    }
    inner.append(tabs, chans);
    box.append(inner);
    showChannels(chans, lst.id);
  }
  return box;
}

let timer = null;

async function refresh() {
  clearTimeout(timer);
  const r = await fetch("/api/iptv").catch(() => null);
  if (!r || !r.ok) { $("detail").textContent = "Can't reach the NAS. Trying again…"; timer = setTimeout(refresh, 15000); return; }
  const d = await r.json();
  const same = JSON.stringify(d.lists) === JSON.stringify(last?.lists);
  last = d;
  drawTotals();
  if (!same) { loaded = {}; draw(); }   // otherwise leave the open list, its scroll and the focus alone
  timer = setTimeout(refresh, last.checking ? 5000 : 60000);
}

function drawTotals() {
  const d = last;
  $("total").textContent = d.counts ? `${d.counts.online} of ${d.counts.total} channels work` : "No channels yet";
  $("detail").textContent = d.checking ? "Checking every channel now. It takes about 10 minutes, you can leave this page."
    : d.counts ? `${d.counts.lag} are slow · ${d.counts.offline} don't answer · checked ${formatAgo(d.checked)}` : "Add a list below to start.";
  $("check").disabled = d.checking;
  $("check").textContent = d.checking ? "Checking…" : "Check again";
}

// focus: the text of the button to put the keyboard on, when the one that was pressed is redrawn
function draw(focus) {
  $("lists").replaceChildren(...(last.lists.length ? last.lists.map(drawList) : [el("p", "row meta", "No lists yet. Add one below.")]));
  if (focus) [...$("lists").querySelectorAll("button")].find((b) => b.textContent === focus)?.focus();
}

$("check").onclick = async () => {
  try { await post("/api/iptv/check"); say("Checking started."); } catch (e) { say(e.message, true); }
  setTimeout(refresh, 800);
};

$("playlist").textContent = PLAYLIST;
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(PLAYLIST);   // only exists on https pages
    say("Address copied.");
  } catch {
    getSelection().selectAllChildren($("playlist"));
    say("The address is selected: copy it with Ctrl+C.");
  }
};

$("add").onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    await post("/api/iptv/lists", { url: $("url").value.trim(), name: $("name").value.trim() });
    $("url").value = ""; $("name").value = "";
    say("List added. Its channels are being checked.");
  } catch (e) { say(e.message, true); }
  setTimeout(refresh, 800);
};

document.querySelector(".upload").onkeydown = (e) => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); }
};
$("file").onchange = async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  if (file.size > FILE_LIMIT) return say("That file is larger than 5 MB.", true);
  try {
    await post("/api/iptv/upload", { name: $("name").value.trim() || file.name, content: await file.text() });
    $("name").value = "";
    say("List added. Its channels are being checked.");
  } catch (e) { say(e.message, true); }
  setTimeout(refresh, 800);
};

refresh();
