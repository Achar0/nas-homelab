import test from "node:test";
import assert from "node:assert/strict";
import { esc, formatAgo, step, pageSize, inPages, greeting, fmtTB, fmtMbps, otherLabel, applyLayout, moveItem, pageLink, findActions, quietLine, channelLine, updatesLine, shortAgo, backupsLine } from "./lib.js";

test("step clamps at both ends", () => {
  assert.equal(step(0, -1, 10), 0);
  assert.equal(step(0, 1, 10), 1);
  assert.equal(step(8, 1, 10, 2), 8);      // last pair: 8 and 9 already visible
  assert.equal(step(3, 1, 0), 0);
  assert.equal(step(5, 1, 3, 2), 1);       // list shrank under us
});

test("pageSize: two stories side by side, one on phones", () => {
  assert.equal(pageSize(2400), 2);
  assert.equal(pageSize(700), 2);
  assert.equal(pageSize(372), 1);
});

test("inPages", () => {
  assert.deepEqual(inPages(["a", "b", "c", "d", "e"], 2), [["a", "b"], ["c", "d"], ["e"]]);
  assert.deepEqual(inPages([], 6), []);
});

test("esc", () => {
  assert.equal(esc('<a href="x">&</a>'), "&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;");
  assert.equal(esc(undefined), "");
});

test("formatAgo", () => {
  assert.equal(formatAgo(1000, 1030), "just now");
  assert.equal(formatAgo(1000, 1000 + 7200), "2 h ago");
});

test("greeting by hour", () => {
  assert.equal(greeting(7), "Good morning");
  assert.equal(greeting(14), "Good afternoon");
  assert.equal(greeting(20), "Good evening");
  assert.equal(greeting(2), "Good night");
});

import { arrowAction } from "./lib.js";

test("only plain arrows move the cards", () => {
  const k = (key, mods = {}) => ({ key, altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, ...mods });
  assert.equal(arrowAction(k("ArrowRight")), "next");
  assert.equal(arrowAction(k("ArrowLeft")), "prev");
  assert.equal(arrowAction(k("ArrowLeft", { altKey: true })), null);    // browser back
  assert.equal(arrowAction(k("ArrowRight", { metaKey: true })), null);
  assert.equal(arrowAction(k("ArrowRight", { ctrlKey: true })), null);
  assert.equal(arrowAction(k("ArrowRight", { shiftKey: true })), null);
  assert.equal(arrowAction(k("ArrowUp")), null);
});

test("fmtTB", () => {
  assert.equal(fmtTB(3.2e12), "3.2 TB");
  assert.equal(fmtTB(250e9), "250 GB");
  assert.equal(fmtTB(null), "—");
});

test("fmtMbps", () => {
  assert.equal(fmtMbps(936e6), "936 Mb/s");
  assert.equal(fmtMbps(null), "—");
});

test("otherLabel", () => {
  assert.equal(otherLabel(0), "");
  assert.equal(otherLabel(1), "1 other download");
  assert.equal(otherLabel(3), "3 other downloads");
});

const items = [{ id: "a" }, { id: "b" }, { id: "c" }];
const ids = (list) => list.map((x) => x.id);

test("applyLayout follows order, hides, appends missing, ignores unknown", () => {
  assert.deepEqual(ids(applyLayout(items, [{ id: "c", show: true }, { id: "a", show: true }])), ["c", "a", "b"]);
  assert.deepEqual(ids(applyLayout(items, [{ id: "b", show: false }, { id: "c", show: true }, { id: "a", show: true }])), ["c", "a"]);
  assert.deepEqual(ids(applyLayout(items, [{ id: "zzz", show: true }])), ["a", "b", "c"]);
});

test("applyLayout without an order keeps the defaults", () => {
  assert.deepEqual(ids(applyLayout(items, null)), ["a", "b", "c"]);
  assert.deepEqual(ids(applyLayout(items, undefined)), ["a", "b", "c"]);
});

test("moveItem moves within bounds and ignores out-of-range", () => {
  assert.deepEqual(moveItem(["a", "b", "c"], 0, 2), ["b", "c", "a"]);
  assert.deepEqual(moveItem(["a", "b", "c"], 2, 0), ["c", "a", "b"]);
  assert.deepEqual(moveItem(["a", "b"], 0, 5), ["a", "b"]);
  assert.deepEqual(moveItem(["a", "b"], -1, 0), ["a", "b"]);
  const original = ["a", "b"];
  moveItem(original, 0, 1);
  assert.deepEqual(original, ["a", "b"]);   // doesn't change its input
});

const PLAIN = { protocol: "http:", hostname: "192.0.2.5" }, SECURE = { protocol: "https:", hostname: "nas.example" };

test("pageLink: our own pages stay in this tab and keep HTTPS", () => {
  assert.deepEqual(pageLink(PLAIN, 8800), { href: "http://192.0.2.5:8800", same: true });
  assert.deepEqual(pageLink(SECURE, 8800), { href: "https://nas.example:8843", same: true });
  assert.deepEqual(pageLink(SECURE, 3001), { href: "https://nas.example:3443", same: true });
  assert.deepEqual(pageLink(SECURE, 8790), { href: "https://nas.example:8793", same: false });
});

test("pageLink: other apps open beside it, on the scheme they speak", () => {
  assert.deepEqual(pageLink(SECURE, 5001), { href: "https://nas.example:5003", same: false });      // through Caddy
  assert.deepEqual(pageLink(SECURE, 9443, "https"), { href: "https://nas.example:9943", same: false });
  assert.deepEqual(pageLink(SECURE, 9000), { href: "http://nas.example:9000", same: false });      // one Caddy doesn't know
  assert.deepEqual(pageLink(PLAIN, 5001), { href: "http://192.0.2.5:5001", same: false });
  assert.deepEqual(pageLink(PLAIN, 9443, "https"), { href: "https://192.0.2.5:9443", same: false });
});

const APPS = [
  { name: "Mission Control", about: "How the NAS is doing" },
  { name: "AdGuard", about: "Blocks ads for the whole house" },
  { name: "Paperless", about: "Your documents, searchable", words: "scan pdf documenti" },
  { name: "Uptime Kuma", about: "Checks that every app answers" },
  { name: "Speedtest", about: "How fast the internet is" },
];
const found = (q) => findActions(q, APPS).map((x) => x.name);

test("findActions: nothing typed lists everything in dock order", () => {
  assert.deepEqual(found("  "), APPS.map((x) => x.name));
});

test("findActions: names first, then what an app is for", () => {
  assert.deepEqual(found("p"), ["Paperless", "Uptime Kuma", "Speedtest"]);
  assert.equal(found("ad")[0], "AdGuard");
  assert.equal(found("kuma")[0], "Uptime Kuma");       // start of a later word
  assert.equal(found("ADS")[0], "AdGuard");            // only in its description
  assert.equal(found("documenti")[0], "Paperless");    // only in its extra words
  assert.deepEqual(found("zzz"), []);
});

test("findActions: every typed word has to match, accents don't matter", () => {
  assert.deepEqual(found("mission nas"), ["Mission Control"]);
  assert.deepEqual(findActions("citta", [{ name: "Città" }]).map((x) => x.name), ["Città"]);
});

test("quietLine only says all is well when everything could be checked", () => {
  assert.deepEqual(quietLine({ items: [], sources_down: [] }), { ok: true, text: "Everything is working" });
  assert.deepEqual(quietLine({ items: [], sources_down: ["kuma"] }), { ok: false, text: "No problems found, but Uptime Kuma can't be read right now" });
  assert.equal(quietLine({ items: [], sources_down: ["kuma", "prom"] }).text, "No problems found, but Uptime Kuma and the NAS sensors can't be read right now");
  assert.deepEqual(quietLine(null), { ok: false, text: "Can't reach the NAS. Trying again…" });
});

test("channelLine uses plain words", () => {
  assert.equal(channelLine({ online: 96, lag: 60, offline: 100 }), "96 work · 60 are slow · 100 don't answer");
  assert.equal(channelLine({ online: 1, lag: 1, offline: 1 }), "1 works · 1 is slow · 1 doesn't answer");
});

test("updatesLine is silent when there is nothing to update", () => {
  assert.equal(updatesLine(0), "");
  assert.equal(updatesLine(undefined), "");
  assert.equal(updatesLine(1), "1 update ready");
  assert.equal(updatesLine(3), "3 updates ready");
});

test("backupsLine: one word, then how old each copy is", () => {
  const now = 1_800_000_000, row = (id, name, age, late = false) => ({ id, name, last: now - age, late });
  const rows = [row("iphone", "iPhone", 2 * 86400), row("pc", "PC", 3 * 3600), row("documents", "Documents", 60), row("disks", "Disk check", 9 * 86400)];
  assert.deepEqual(backupsLine(rows, now), { value: "Up to date", text: "iPhone 2 days · PC 3 h · Documents now" });
  assert.equal(backupsLine([row("iphone", "iPhone", 9 * 86400, true), ...rows.slice(1)], now).value, "1 late");
  assert.deepEqual(backupsLine([], now), { value: "—", text: "none yet" });
  assert.equal(shortAgo(now - 86400, now), "1 day");
});
