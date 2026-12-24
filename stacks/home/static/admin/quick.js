// "Open or search": one field that opens an app or a setting, or looks through the documents in Paperless.
// Opened with / (or Ctrl+K), so it appears at once: no animation.
import { esc, findActions, pageLink } from "../lib.js";

const $ = (id) => document.getElementById(id);

// More words an app answers to, in the languages used at home
const WORDS = {
  adguard: "dns pubblicita annunci", qbittorrent: "torrent download scaricare", autobangumi: "anime episodi serie rss",
  paperless: "documenti pdf scan bollette ricevute archive", speedtest: "velocita rete wifi", kuma: "monitor stato status uptime",
  dockge: "docker container restart riavvia update aggiorna", netwatch: "rete connessioni security sicurezza attacks",
  glances: "cpu ram processes processi", ugos: "nas file foto ugreen backup", mission: "grafici charts cpu ram dischi temperature",
  firefox: "browser web",
};

const PAGES = [
  { name: "TV channels", about: "Which IPTV channels work, and the playlist for the TV", words: "iptv m3u canali", href: "/admin/iptv.html" },
  { name: "Settings: Apps", about: "Choose and order the apps in the dock", words: "dock impostazioni", href: "/admin/settings#apps" },
  { name: "Settings: Alerts", about: "When you are warned, and phone notifications", words: "avvisi notifiche notifications impostazioni", href: "/admin/settings#alerts" },
  { name: "Settings: Numbers", about: "Which numbers Home and Mission Control show", words: "numeri impostazioni cards", href: "/admin/settings#numbers" },
  { name: "Settings: News", about: "Where the news comes from", words: "feed rss notizie impostazioni", href: "/admin/settings#feeds" },
  { name: "Settings: Account", about: "Password, passkeys, log out", words: "logout esci impostazioni", href: "/admin/settings#account" },
];

// Not from here: Home couldn't answer, and UGOS is the NAS itself
const NO_RESTART = ["home", "ugos"];

// restart(id, message): restarts an app and says so
export function mountQuick({ apps, blocked, restart }) {
  const dialog = $("quick"), input = $("q-text"), list = $("q-list");
  let items = [], restarts = [], documents = null, active = 0;
  let sure = null;   // the app whose Restart was picked once: the second time does it

  function setApps(all) {
    items = [...all.filter((a) => a.port).map((a) => {   // one without a page can only be restarted
      const link = pageLink(location, a.port, a.scheme);
      return { ...a, words: WORDS[a.id], href: link.href, beside: !link.same };
    }), ...PAGES];
    restarts = all.filter((a) => !NO_RESTART.includes(a.id)).map((a) => (
      { name: `Restart ${a.name}`, about: "Off and on again, takes a few seconds", words: "riavvia", app: a.id, title: a.name }));
    documents = items.find((x) => x.id === "paperless")?.href ?? null;
    if (dialog.open) draw();
  }

  function draw() {
    const text = input.value.trim();
    const rows = findActions(text, text ? [...items, ...restarts] : items);
    if (text && documents) {
      rows.push({ name: `Search your documents for “${text}”`, about: "Paperless", href: `${documents}/documents?query=${encodeURIComponent(text)}`, beside: true });
    }
    active = 0;
    sure = null;
    list.innerHTML = rows.map((r, i) => `<a class="q-row" id="q-${i}" role="option" tabindex="-1" aria-selected="${i === 0}"
      ${r.app ? `data-app="${esc(r.app)}" data-name="${esc(r.title)}"` : `href="${esc(r.href)}"`}${r.beside ? ' target="_blank" rel="noopener"' : ""}>
      <b>${esc(r.name)}</b><span>${esc(r.about || "")}</span></a>`).join("") || `<p class="q-none">Nothing with that name</p>`;
    list.scrollTop = 0;
    select(0);
  }

  function select(i) {
    const rows = list.querySelectorAll(".q-row");
    if (!rows.length) { input.removeAttribute("aria-activedescendant"); return; }
    active = (i + rows.length) % rows.length;
    rows.forEach((r, k) => r.setAttribute("aria-selected", String(k === active)));
    rows[active].scrollIntoView({ block: "nearest" });
    input.setAttribute("aria-activedescendant", rows[active].id);
  }

  function open() {
    if (dialog.open || blocked()) return;
    input.value = "";
    dialog.showModal();
    draw();
    input.focus();
  }

  input.addEventListener("input", draw);
  input.addEventListener("keydown", (e) => {
    if (e.isComposing) return;   // Enter and arrows belong to the Chinese input method while it is open
    if (e.key === "ArrowDown") { select(active + 1); e.preventDefault(); }
    if (e.key === "ArrowUp") { select(active - 1); e.preventDefault(); }
    if (e.key === "Enter") { list.querySelectorAll(".q-row")[active]?.click(); e.preventDefault(); }
  });
  list.addEventListener("click", (e) => {
    const row = e.target.closest("a");
    if (!row) return;
    const { app, name } = row.dataset;
    if (app && sure !== app) {
      sure = app;
      row.querySelector("b").textContent = `Restart ${name} now?`;
      row.querySelector("span").textContent = "Press again to do it";
      return;
    }
    dialog.close();
    if (app) restart(app, `${name} restarted.`);
  });
  $("find").addEventListener("click", open);
  $("q-close").addEventListener("click", () => dialog.close());
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest?.("input, textarea, select, [contenteditable]");
    const slash = e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !typing;
    const ctrlK = e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey;
    if (slash || ctrlK) { e.preventDefault(); open(); }
  });
  // Safari doesn't know closedby yet: a click on the backdrop closes it here
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    dialog.addEventListener("click", (e) => {
      if (e.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      const inside = r.top <= e.clientY && e.clientY <= r.bottom && r.left <= e.clientX && e.clientX <= r.right;
      if (!inside) dialog.close();
    });
  }

  setApps(apps);
  return { setApps };
}
