// News carousel shared by the guest page and the owner's page: topic tabs, pages of stories, arrows, swipe.
import { esc, formatAgo, arrowAction } from "./lib.js";
import { mountCarousel } from "./carousel.js";

const $ = (id) => document.getElementById(id);
const TOPIC_LABEL = { tech: "Tech", markets: "Markets", discoveries: "Discoveries" };

// topics: { key: label }. onOpen(id): record a story being opened (the owner's page only).
export function mountNews({ getJSON, topics, onOpen, keysBlocked = () => false }) {
  let topic = "all";
  try {
    const saved = sessionStorage.getItem("home.topic");
    if (saved in topics) topic = saved;
  } catch { /* private mode */ }

  let ids = [], shownAt = 0;   // the first story on screen
  const carousel = mountCarousel($("deck"), $("track"), {
    onMove({ first, last, count, page, pages }) {
      shownAt = first;
      $("count").textContent = !count ? "" : last > first + 1 ? `${first + 1}–${last} of ${count}` : `${first + 1} of ${count}`;
      $("prev").disabled = page <= 0;
      $("next").disabled = page >= pages - 1;
      if (count) try { sessionStorage.setItem("home.index", String(first)); } catch { /* private mode */ }
    },
  });

  const storyHtml = (s) => `<article class="story ${esc(s.topic)}">
    <span class="tag">${esc(TOPIC_LABEL[s.topic] || s.topic)} · ${esc(s.lang.toUpperCase())}</span>
    <h3>${esc(s.title)}</h3>
    <p>${esc(s.summary)}</p>
    <footer><span>${esc(s.source)} · ${s.opened_at ? `opened ${esc(formatAgo(s.opened_at))}` : esc(formatAgo(s.published))}</span>
      <a href="${esc(s.link)}" target="_blank" rel="noopener" draggable="false" aria-label="Read: ${esc(s.title)}"${onOpen ? ` data-open="${esc(s.id)}"` : ""}>Read more ↗</a></footer>
  </article>`;

  function renderTopics() {
    $("topics").innerHTML = Object.entries(topics).map(([k, v]) =>
      `<button role="tab" data-t="${k}" aria-selected="${k === topic}">${v}</button>`).join("");
  }

  // first: the story to start from; null keeps the page you're on
  async function refresh(first = null) {
    let data;
    try { data = await getJSON(`/api/news?topic=${topic}`); } catch { return; }
    const items = data.items || [], stories = items.map(storyHtml);
    // Reading further on: stay on that story when new ones arrive above it. On the first page: show the new ones.
    const now = first === null && shownAt > 0 ? items.findIndex((x) => x.id === ids[shownAt]) : -1;
    ids = items.map((x) => x.id);
    $("deck").classList.toggle("no-news", !stories.length);
    $("deck").dataset.empty = stories.length ? "" : topic === "opened" ? "Stories you open stay here for 30 days" : data.updated ? "No stories right now" : "Fetching the news…";
    carousel.set(stories, now >= 0 && now !== shownAt ? now : first);
  }

  $("topics").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || b.dataset.t === topic) return;
    topic = b.dataset.t;
    try { sessionStorage.setItem("home.topic", topic); sessionStorage.setItem("home.index", "0"); } catch { /* ignore */ }
    renderTopics();
    refresh(0);
  });
  if (onOpen) {
    $("track").addEventListener("click", (e) => {
      const a = e.target.closest("a[data-open]");
      if (a) onOpen(a.dataset.open);
    });
  }
  $("prev").addEventListener("click", () => carousel.prev());
  $("next").addEventListener("click", () => carousel.next());
  document.addEventListener("keydown", (e) => {
    if (keysBlocked() || e.target.closest("input, textarea, select, [contenteditable]")) return;
    const act = arrowAction(e);
    if (act) { carousel[act](); e.preventDefault(); }
  });

  renderTopics();
  return {
    refresh,
    // first load: back to the stories you were on
    start() {
      let saved = 0;
      try { saved = Number(sessionStorage.getItem("home.index")) || 0; } catch { /* private mode */ }
      return refresh(saved);
    },
  };
}
