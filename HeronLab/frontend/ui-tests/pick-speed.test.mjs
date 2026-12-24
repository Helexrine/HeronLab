// Ticking a long list at once stays quick with the merged frame drawn around the ticked rows.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

const ROWS = 1000;
// Far above what a slow machine needs, far below the 11 s of measuring and marking row by row.
const LIMIT_MS = 2500;

let app;
before(async () => (app = await startApp()));
after(async () => app?.stop());

test(`${ROWS} rows are ticked and framed together without a stall`, async () => {
  const quiz = "/api/modules/quiz";
  const deck = await app.post(`${quiz}/decks`, { title: "Long" });
  for (let i = 0; i < ROWS; i++) {
    await app.post(`${quiz}/decks/${deck.id}/items`, { prompt: `Prompt ${i}`, answer_canonical: `a${i}` });
  }
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck.id] });

  const page = await app.openTab("review");
  await page.getByRole("button", { name: "管理", exact: true }).click();
  const rows = page.locator(".rv-table tbody tr");
  await rows.nth(2).waitFor();
  while ((await rows.count()) < ROWS) await page.getByRole("button", { name: /^再显示/ }).click();

  const all = page.getByRole("checkbox", { name: "全选筛出的项目" });
  const toggleAll = () =>
    all.evaluate(async (box) => {
      const start = performance.now();
      box.click();
      await new Promise((done) => requestAnimationFrame(() => setTimeout(done, 0)));
      return performance.now() - start;
    });
  const marks = () =>
    rows.evaluateAll((trs) => {
      const count = {};
      for (const tr of trs) {
        const mark = tr.getAttribute("data-picked") ?? "none";
        count[mark] = (count[mark] ?? 0) + 1;
      }
      return count;
    });

  const ticking = await toggleAll();
  assert.deepEqual(await marks(), { top: 1, mid: ROWS - 2, bottom: 1 });
  const clearing = await toggleAll();
  assert.deepEqual(await marks(), { none: ROWS });
  assert.ok(ticking < LIMIT_MS, `ticking all took ${Math.round(ticking)} ms`);
  assert.ok(clearing < LIMIT_MS, `clearing all took ${Math.round(clearing)} ms`);
});
