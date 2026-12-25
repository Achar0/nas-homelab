// The map's data (site/js/data.js) is written by hand: a wrong id or a caption too many stops the page half way.
//   node --test tests/map.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.window = {};
new Function(readFileSync(new URL("../site/js/data.js", import.meta.url), "utf8"))();
const { nodes, links, flows, linkTypes } = window.HOMELAB;
const ids = new Set(nodes.map((n) => n.id));

test("every node has its own id and its own cell", () => {
  assert.equal(ids.size, nodes.length);
  assert.equal(new Set(nodes.map((n) => `${n.col},${n.row}`)).size, nodes.length);
});

test("needs, soft and links name nodes that exist", () => {
  for (const n of nodes) for (const id of [...(n.needs ?? []), ...(n.soft ?? [])].flat()) assert.ok(ids.has(id), `${n.id}: ${id}`);
  for (const l of links) {
    assert.ok(ids.has(l.a) && ids.has(l.b), `${l.a} - ${l.b}`);
    assert.ok(linkTypes[l.type], `${l.a} - ${l.b}: ${l.type}`);
  }
});

test("a guided flow follows the links, with one caption per hop", () => {
  for (const f of flows) {
    assert.equal(f.steps.length, f.path.length - 1, `${f.id}: captions and hops`);
    f.path.slice(1).forEach((to, i) => {
      const from = f.path[i];
      assert.ok(links.some((l) => (l.a === from && l.b === to) || (l.a === to && l.b === from)), `${f.id}: ${from} - ${to}`);
    });
  }
});
