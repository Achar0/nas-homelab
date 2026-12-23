// News carousel: one page of stories at a time (buttons, ← → keys, swipe that follows the finger).
import { step, deckShape, inPages } from "./lib.js";

export function mountCarousel(deck, track, { onMove = () => {} } = {}) {
  let cards = [], page = 0, pages = 0, size = 0;

  const offset = (i) => track.children[i]?.offsetLeft ?? 0;
  function place(animate = true) {
    track.style.transition = animate ? "" : "none";
    track.style.transform = `translateX(${-offset(page)}px)`;
    [...track.children].forEach((p, i) => { p.inert = i !== page; });   // Tab never lands on a story you can't see
    onMove({ first: page * size, last: Math.min((page + 1) * size, cards.length), count: cards.length, page, pages });
  }
  function go(delta) {
    const next = step(page, delta, pages);
    if (next !== page) { page = next; place(); }
  }
  function layout(first) {
    const { cols, rows } = deckShape(deck.clientWidth, deck.clientHeight);
    size = cols * rows;
    track.style.setProperty("--cols", cols);
    track.style.setProperty("--rows", rows);
    const groups = inPages(cards, size);
    pages = groups.length;
    track.innerHTML = groups.map((g) => `<div class="page">${g.join("")}</div>`).join("");
    page = step(Math.floor(first / size), 0, pages);
    place(false);
  }
  function resized() {
    const { cols, rows } = deckShape(deck.clientWidth, deck.clientHeight);
    if (cols * rows !== size) layout(page * size); else place(false);   // new shape: keep the story that was first
  }

  // Swipe / drag: the track follows the pointer 1:1, then settles one page over if the
  // gesture went far enough or was a quick flick
  let swiped = false;   // the whole card is a link: a swipe that ends on it must not open the story
  let startX = null, startY = 0, startT = 0, base = 0, dx = 0, horizontal = null;
  deck.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || startX !== null) return;   // a second finger doesn't take over
    swiped = false;
    startX = e.clientX; startY = e.clientY; startT = performance.now(); dx = 0; horizontal = null;
    base = -offset(page);
  });
  deck.addEventListener("pointermove", (e) => {
    if (startX === null) return;
    dx = e.clientX - startX;
    const dy = e.clientY - startY;
    if (horizontal === null && Math.hypot(dx, dy) > 8) {
      horizontal = Math.abs(dx) > Math.abs(dy);
      if (horizontal) { deck.setPointerCapture(e.pointerId); swiped = true; }
    }
    if (!horizontal) return;
    const atEdge = (dx > 0 && page === 0) || (dx < 0 && page >= pages - 1);
    const shown = atEdge ? dx * 0.3 : dx;   // rubber-band at the ends
    track.style.transition = "none";
    track.style.transform = `translateX(${base + shown}px)`;
  });
  const end = () => {
    if (startX === null) return;
    const fast = Math.abs(dx) / Math.max(1, performance.now() - startT) > 0.5;
    startX = null;
    if (!horizontal) return;
    const next = Math.abs(dx) > 40 || (fast && Math.abs(dx) > 12) ? step(page, dx < 0 ? 1 : -1, pages) : page;
    page = next;
    place();
  };
  deck.addEventListener("pointerup", end);
  deck.addEventListener("pointercancel", end);
  deck.addEventListener("click", (e) => {
    if (swiped && e.detail !== 0) { e.preventDefault(); e.stopPropagation(); }   // detail 0 = Enter on the link
    swiped = false;
  }, true);

  new ResizeObserver(resized).observe(deck);

  return {
    // cardsHtml: one string per story. first: the story to show, or null to stay on the current page
    set(cardsHtml, first = null) {
      const at = first ?? page * size;
      if (cardsHtml.join() === cards.join()) { if (first !== null) layout(at); return; }   // same news: nothing jumps
      cards = cardsHtml;
      layout(at);
    },
    next: () => go(1),
    prev: () => go(-1),
  };
}
