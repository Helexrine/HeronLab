// The pure functions behind the syllabus map; no browser or backend.
import assert from "node:assert/strict";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
let server;
let lib;

before(async () => {
  server = await createServer({
    root,
    configFile: false,
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  lib = await server.ssrLoadModule("/src/modules/syllabus/syllabusMap.ts");
});
after(() => server?.close());

const t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key);
const part = (id, code) => ({ id, part_code: code, title: `${code} title` });
const point = (code, extra = {}) => ({
  point_id: `id-${extra.part_id ?? "p1"}-${code}`,
  part_id: "p1",
  part_code: "A",
  topic_code: "1",
  topic_title: "Topic",
  code,
  title: `Point ${code}`,
  ...extra,
});
const build = (points, { parts = [part("p1", "A")], route = [], coverage = null } = {}) =>
  lib.buildSyllabusMap({ title: "Spec", parts, points }, coverage, route, t);

const byId = (data) => new Map(data.items.map((i) => [i.id, i]));
const titlesBelow = (data, id) =>
  (byId(data).get(id)?.branches ?? []).flatMap((b) => b.itemIds.map((c) => byId(data).get(c).title));
const itemOf = (data, title) => data.items.find((i) => i.title === title);
const eachPointOnce = (data, count) => {
  const listed = data.items.flatMap((i) => i.branches.flatMap((b) => b.itemIds));
  assert.equal(new Set(listed).size, listed.length, "an item is listed twice");
  assert.equal(listed.length, data.items.length - 1, "every item but the top is listed");
  assert.equal(data.points.size, count);
};

test("a single part is left out, and topics keep the order of the server", () => {
  const data = build([point("1.2"), point("1.10"), point("2.1", { topic_code: "2", topic_title: "B" })]);
  assert.deepEqual(titlesBelow(data, lib.SYLLABUS_ROOT), ["1 Topic", "2 B"]);
  assert.deepEqual(titlesBelow(data, "topic:p1:1"), ["1.2 Point 1.2", "1.10 Point 1.10"]);
  eachPointOnce(data, 3);
});

test("several parts are a level of their own, and a route shows only its parts", () => {
  const points = [point("1.1"), point("1.1", { part_id: "p2", part_code: "B" })];
  const parts = [part("p1", "A"), part("p2", "B")];
  const all = build(points, { parts });
  assert.deepEqual(titlesBelow(all, lib.SYLLABUS_ROOT), ["A · A title", "B · B title"]);
  eachPointOnce(all, 2);
  const one = build(points, { parts, route: ["p2"] });
  assert.deepEqual(titlesBelow(one, lib.SYLLABUS_ROOT), ["1 Topic"]);
  assert.ok(one.points.has("id-p2-1.1"));
  eachPointOnce(one, 1);
});

test("sub-points hang on their point; a topic's number does not make one", () => {
  const data = build([
    point("1"),
    point("1.1", { parent_code: "1" }),
    point("1.1.1", { parent_code: "1.1" }),
    point("1.2", { parent_code: "9" }),
  ]);
  assert.deepEqual(titlesBelow(data, "topic:p1:1"), ["1 Point 1", "1.2 Point 1.2"]);
  assert.deepEqual(titlesBelow(data, "id-p1-1"), ["1.1 Point 1.1"]);
  assert.deepEqual(titlesBelow(data, "id-p1-1.1"), ["1.1.1 Point 1.1.1"]);
  eachPointOnce(data, 4);
});

test("points without a topic, without ids, and in circles are all kept", () => {
  const data = build([
    point("a", { topic_code: "", topic_title: "", point_id: "" }),
    point("b", { parent_code: "b" }),
    point("c", { parent_code: "d" }),
    point("d", { parent_code: "c" }),
    point("e", { parent_code: "f" }),
    point("f", { parent_code: "g" }),
    point("g", { parent_code: "e" }),
  ]);
  assert.ok(itemOf(data, "syllabus.map.uncategorized"));
  assert.ok(data.points.has("point:A:a"));
  eachPointOnce(data, 7);
});

test("points outside every part stay reachable", () => {
  const data = build([point("1.1"), point("x", { part_id: "", part_code: "" })]);
  assert.deepEqual(titlesBelow(data, lib.SYLLABUS_ROOT), ["A · A title", "syllabus.map.uncategorized"]);
  eachPointOnce(data, 2);
});

const hit = (status, book = "w1") => ({ status, workspace_id: book, book_title: book });

test("the colour follows what is confirmed", () => {
  const state = (...hits) => lib.pointState(hits);
  assert.deepEqual(state(), { tone: "bad", books: 0, pending: 0 });
  assert.deepEqual(state(hit("rejected")), { tone: "bad", books: 0, pending: 0 });
  assert.deepEqual(state(hit("suggested"), hit("stale"), hit("rejected")), {
    tone: "warn",
    books: 0,
    pending: 2,
  });
  assert.deepEqual(state(hit("confirmed"), hit("confirmed"), hit("confirmed", "w2")), {
    tone: "good",
    books: 2,
    pending: 0,
  });
  assert.deepEqual(state(hit("confirmed"), hit("suggested", "w2")), { tone: "good", books: 1, pending: 1 });
});

test("badges and the summary use the same rule, and wait for the coverage", () => {
  const points = [point("1"), point("1.1", { parent_code: "1" }), point("2")];
  const without = build(points);
  assert.ok(without.items.every((i) => !i.badge));

  const covered = (code, ...hits) => ({ ...point(code), books_evidence: hits });
  const data = build(points, {
    coverage: { points: [covered("1", hit("confirmed"), hit("stale")), covered("1.1", hit("suggested")), covered("2")] },
  });
  const badge = (title) => itemOf(data, title).badge;
  assert.deepEqual(badge("1 Point 1"), {
    text: 'syllabus.map.books{"count":1} · syllabus.map.pending{"count":1}',
    tone: "good",
  });
  assert.equal(badge("1.1 Point 1.1").tone, "warn");
  assert.deepEqual(badge("2 Point 2"), { text: "syllabus.map.noMaterial", tone: "bad" });
  assert.deepEqual(badge("1 Topic"), { text: 'syllabus.map.group{"total":3,"gaps":1}', tone: "plain" });
  assert.deepEqual(lib.summarize(data, lib.SYLLABUS_ROOT), { total: 3, confirmed: 1, pending: 1, gaps: 1 });
  assert.deepEqual(lib.summarize(data, "id-p1-1"), { total: 2, confirmed: 1, pending: 1, gaps: 0 });
});
