import test from "node:test";
import assert from "node:assert/strict";
import { autoRefresh, applyLayout, pageLink, summaryText, forStep, isolated, topLine } from "./lib.js";
import { RANGES, rateWindow, formatBytes, formatSize, formatBitrate, formatPercent, formatTemp, summarize, toSeries } from "./lib.js";

test("ranges", () => {
  assert.deepEqual(Object.keys(RANGES), ["1H", "24H", "1W", "1M", "1Y"]);
  assert.equal(RANGES["24H"].seconds, 86400);
  assert.equal(RANGES["24H"].step, 60);
});

test("rateWindow: smooth on short ranges, each sample read once on long ones", () => {
  assert.equal(rateWindow(15), "60s");
  assert.equal(rateWindow(60), "240s");
  assert.equal(rateWindow(600), "600s");
  assert.equal(rateWindow(21600), "21600s");
});

test("only short ranges auto-refresh", () => {
  assert.equal(autoRefresh("1H"), true);
  assert.equal(autoRefresh("24H"), true);
  assert.equal(autoRefresh("1W"), false);
  assert.equal(autoRefresh("1Y"), false);
});

test("formatters", () => {
  assert.equal(formatBytes(1_800_000), "1.8 MB/s");
  assert.equal(formatBytes(950), "950 B/s");
  assert.equal(formatBytes(22_400), "22 KB/s");
  assert.equal(formatBitrate(912_000_000), "912 Mb/s");
  assert.equal(formatBitrate(1_200_000_000), "1.2 Gb/s");
  assert.equal(formatPercent(12.34), "12%");
  assert.equal(formatPercent(0.4), "0.4%");
  assert.equal(formatTemp(47.2), "47°C");
  assert.equal(formatBytes(null), "—");
});

test("summary ignores nulls", () => {
  assert.deepEqual(summarize([1, null, 3, NaN, 2]), { last: 2, avg: 2, peak: 3, peakIndex: 2 });
});

test("summary of no data", () => {
  assert.deepEqual(summarize([null, null]), { last: null, avg: null, peak: null, peakIndex: -1 });
  assert.deepEqual(summarize([]), { last: null, avg: null, peak: null, peakIndex: -1 });
});

test("toSeries fills gaps with null", () => {
  const prom = [{ values: [[100, "1"], [130, "3"]] }, { values: [[115, "5"]] }];
  const s = toSeries(prom, 100, 130, 15);
  assert.deepEqual(s.x, [100, 115, 130]);
  assert.deepEqual(s.ys, [[1, null, 3], [null, 5, null]]);
  assert.equal(s.x.length, (130 - 100) / 15 + 1);
});

import { formatAgo, unavailable } from "./lib.js";

test("formatAgo", () => {
  assert.equal(formatAgo(1000, 1030), "just now");
  assert.equal(formatAgo(1000, 1000 + 5 * 60), "5 min ago");
  assert.equal(formatAgo(1000, 1000 + 2 * 3600 + 100), "2 h ago");
  assert.equal(formatAgo(1000, 1000 + 3 * 86400), "3 days ago");
  assert.equal(formatAgo(null, 5), "—");
});

test("card unavailable when source down or value missing", () => {
  assert.equal(unavailable(0, 12), true);
  assert.equal(unavailable(1, null), true);
  assert.equal(unavailable(null, 5), true);
  assert.equal(unavailable(1, 0), false);
});

import { esc } from "./lib.js";

test("esc neutralises markup", () => {
  assert.equal(esc('<img src=x onerror="alert(1)">&'), "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;&amp;");
  assert.equal(esc("it's"), "it&#39;s");
  assert.equal(esc(null), "");
  assert.equal(esc(42), "42");
});

test("applyLayout follows order, hides, appends missing, ignores unknown", () => {
  const items = [{ id: "a" }, { id: "b" }, { id: "c" }];
  const ids = (l) => l.map((x) => x.id);
  assert.deepEqual(ids(applyLayout(items, [{ id: "c", show: true }, { id: "b", show: false }, { id: "zzz", show: true }])), ["c", "a"]);
  assert.deepEqual(ids(applyLayout(items, null)), ["a", "b", "c"]);
});

test("pageLink: Home opens in this tab and keeps HTTPS, other apps open beside it", () => {
  const secure = { protocol: "https:", hostname: "nas.example" }, plain = { protocol: "http:", hostname: "192.0.2.5" };
  assert.deepEqual(pageLink(secure, 3001), { href: "https://nas.example:3443", same: true });
  assert.deepEqual(pageLink(plain, 3001), { href: "http://192.0.2.5:3001", same: true });
  assert.deepEqual(pageLink(secure, 8790), { href: "https://nas.example:8793", same: false });
  assert.deepEqual(pageLink(secure, 8013, "https"), { href: "https://nas.example:8013", same: false });
});

test("summaryText says what was averaged when a chart has more than one line", () => {
  const f = (v) => `${v}%`;
  assert.equal(summaryText({ avg: 14, peak: 21, last: 12 }, f, "21:22"), "Average <b>14%</b> · highest <b>21%</b> at 21:22");
  assert.equal(summaryText({ avg: 14, peak: 21, last: 12 }, f, "21:22", "Read"), "Read: average <b>14%</b> · highest <b>21%</b> at 21:22");
  assert.equal(summaryText({ last: null }, f, "", "Read"), "Nothing measured in this period yet");
});

test("forStep wraps gauges at >= 600s and leaves short steps and rate queries alone", () => {
  const qMax = { expr: "mc_qbt_upload_bytes_per_second", agg: "max" };
  const qAvg = { expr: "mc_adguard_queries_24h", agg: "avg" };
  const qSub = { expr: "100 * (1 - a / b)", agg: "max", sub: true };
  const qRate = { expr: "rate(node_cpu_seconds_total[$w])" };
  assert.equal(forStep(qMax, 15), "mc_qbt_upload_bytes_per_second");
  assert.equal(forStep(qMax, 60), "mc_qbt_upload_bytes_per_second");
  assert.equal(forStep(qMax, 600), "max_over_time(mc_qbt_upload_bytes_per_second[600s])");
  assert.equal(forStep(qAvg, 1800), "avg_over_time(mc_adguard_queries_24h[1800s])");
  assert.equal(forStep(qSub, 600), "max_over_time((100 * (1 - a / b))[600s:60s])");
  assert.equal(forStep(qRate, 21600), "rate(node_cpu_seconds_total[$w])");
});

test("isolated finds single points whose neighbours are both missing", () => {
  assert.deepEqual(isolated([null, 5, null]), [1]);
  assert.deepEqual(isolated([5, null, null]), [0]);
  assert.deepEqual(isolated([null, null, 5]), [2]);
  assert.deepEqual(isolated([5]), [0]);
  assert.deepEqual(isolated([1, 2, null, 4, null, 6, 7]), [3]);
  assert.deepEqual(isolated([1, 2, 3]), []);
  assert.deepEqual(isolated([null, NaN, null]), []);
  assert.deepEqual(isolated([]), []);
});

test("topLine maps container names, sorts largest first, and escapes markup", () => {
  const res = [
    { metric: { name: "qbittorrent-app-1" }, value: [0, "265000000"] },
    { metric: { name: "adguardhome-8080" }, value: [0, "333000000"] },
    { metric: { name: "paperless-8000" }, value: [0, "328000000"] },
  ];
  assert.equal(topLine(res, formatSize), "Using the most: AdGuard 333 MB · Paperless 328 MB · qBittorrent 265 MB");
  const special = [
    { metric: { name: "mc-collector" }, value: [0, "2.5"] },
    { metric: { name: "uptime-kuma-3001" }, value: [0, "1.2"] },
    { metric: { name: "<b>bad</b>-80" }, value: [0, "0.5"] },
  ];
  assert.equal(topLine(special, formatPercent), "Using the most: Collector 2.5% · Uptime Kuma 1.2% · &lt;b&gt;bad&lt;/b&gt; 0.5%");
  assert.equal(topLine([], formatSize), "");
  assert.equal(topLine(null, formatSize), "");
});
