// Pure helpers for the Home page (tested with node --test)

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
// Escape text before it goes into innerHTML (feed text, Netwatch strings, show names)
export const esc = (v) => (v === null || v === undefined ? "" : String(v).replace(/[&<>"']/g, (c) => ESC[c]));

export function formatAgo(t, now = Date.now() / 1000) {
  if (!Number.isFinite(t) || t <= 0) return "—";
  const s = Math.max(0, now - t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return `${d} day${d === 1 ? "" : "s"} ago`;
}

// Move by delta and stay inside the list
export function step(index, delta, count, visible = 1) {
  const last = Math.max(0, count - visible);
  return Math.min(last, Math.max(0, Math.min(index, last) + delta));
}

// News: how many stories one page of the deck holds. A story is a headline and three or four lines, so a tall deck takes two rows.
export function deckShape(width, height) {
  const cols = width >= 1200 ? 3 : width >= 700 ? 2 : 1;
  return { cols, rows: cols > 1 && height >= 480 ? 2 : 1 };
}

export function inPages(list, size) {
  const out = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

export function greeting(hour) {
  if (hour >= 5 && hour < 12) return "Good morning";
  if (hour >= 12 && hour < 18) return "Good afternoon";
  if (hour >= 18 && hour < 23) return "Good evening";
  return "Good night";
}

// News keys: plain ← → only; with Alt/Ctrl/Cmd/Shift the browser keeps its own shortcuts (back/forward…)
export function arrowAction(e) {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return null;
  return e.key === "ArrowRight" ? "next" : e.key === "ArrowLeft" ? "prev" : null;
}

export const fmtTB = (v) => (v === null || v === undefined ? "—" : v >= 1e12 ? `${(v / 1e12).toFixed(1)} TB` : `${Math.round(v / 1e9)} GB`);
export const fmtMbps = (v) => (v === null || v === undefined ? "—" : `${Math.round(v / 1e6)} Mb/s`);

// On HTTPS pages our own apps are linked on their HTTPS port (Home 3443, Mission Control 8843, Netwatch 8793).
// same: Home and Mission Control are one place with two pages, so moving between them doesn't pile up tabs.
const HTTPS_PORTS = { 3001: 3443, 8800: 8843, 8790: 8793 };
export function pageLink(loc, port, scheme = "http") {
  const secure = loc.protocol === "https:" && HTTPS_PORTS[port];
  return { href: secure ? `https://${loc.hostname}:${secure}` : `${scheme}://${loc.hostname}:${port}`, same: port === 3001 || port === 8800 };
}

const plain = (s) => (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

// "Open or search": every typed word must match. A name that starts with it comes first, then a later word
// of the name, then the rest of the name, then what the app is for.
export function findActions(query, items) {
  const words = plain(query).split(/\s+/).filter(Boolean);
  const rank = (item, w) => {
    const name = plain(item.name);
    if (name.startsWith(w)) return 0;
    if (name.split(/\s+/).some((x) => x.startsWith(w))) return 1;
    if (name.includes(w)) return 2;
    return plain(`${item.about || ""} ${item.words || ""}`).split(/[\s,]+/).some((x) => x.startsWith(w)) ? 3 : null;
  };
  return items.map((item, i) => ({ item, i, ranks: words.map((w) => rank(item, w)) }))
    .filter((x) => !x.ranks.includes(null))
    .sort((a, b) => Math.max(0, ...a.ranks) - Math.max(0, ...b.ranks) || a.i - b.i)
    .map((x) => x.item);
}

// The line shown when nothing needs attention. It must not promise what couldn't be checked. null = no answer from the NAS.
const SOURCES = { kuma: "Uptime Kuma", prom: "the NAS sensors", netwatch: "Netwatch", restarts: "Docker" };
export function quietLine(data) {
  if (!data) return { ok: false, text: "Can't reach the NAS. Trying again…" };
  const down = (data.sources_down || []).map((s) => SOURCES[s] || s);
  if (!down.length) return { ok: true, text: "Everything is working" };
  const names = down.length > 1 ? `${down.slice(0, -1).join(", ")} and ${down.at(-1)}` : down[0];
  return { ok: false, text: `No problems found, but ${names} can't be read right now` };
}

// TV channels: online = plays well, lag = arrives slower than it plays, offline = can't be played
export const channelLine = (c) => [
  `${c.online} ${c.online === 1 ? "works" : "work"}`,
  `${c.lag} ${c.lag === 1 ? "is" : "are"} slow`,
  `${c.offline} ${c.offline === 1 ? "doesn't" : "don't"} answer`,
].join(" · ");

// Guest page: downloads it doesn't name are only counted
export const otherLabel = (n) => (n > 0 ? `${n} other download${n === 1 ? "" : "s"}` : "");

// The numbers beside the news, named for what they tell you (Home and Settings use the same words)
export const NUMBER_NAMES = { cpu: "Processor", memory: "Memory", temperature: "Temperature", free: "Free space",
  qbittorrent: "Upload", adguard: "Ads blocked", speedtest: "Internet speed" };

// Settings: items in order's sequence; show:false left out, unknown ids ignored, items order doesn't name stay at the end
export function applyLayout(items, order) {
  if (!order) return items;
  const byId = new Map(items.map((x) => [x.id, x]));
  const out = [];
  for (const o of order) {
    if (byId.has(o.id) && o.show !== false) out.push(byId.get(o.id));
  }
  const named = new Set(order.map((o) => o.id));
  return out.concat(items.filter((x) => !named.has(x.id)));
}

// A new list with one element moved; out-of-range positions change nothing
export function moveItem(list, from, to) {
  const out = [...list];
  if (from < 0 || from >= out.length || to < 0 || to >= out.length) return out;
  out.splice(to, 0, out.splice(from, 1)[0]);
  return out;
}
