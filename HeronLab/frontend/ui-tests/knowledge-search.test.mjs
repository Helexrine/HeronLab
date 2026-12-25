import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
before(async () => {
  app = await startApp();
});
after(() => app?.stop());

test("outline search finds words mentioned inside card bodies (K9)", async () => {
  const { card_id: alpha } = await app.post("/api/knowledge/cards", { title: "Alpha" });
  const { card_id: beta } = await app.post("/api/knowledge/cards", { title: "Beta" });
  await app.put(`/api/knowledge/cards/${alpha}/body`, {
    body: "Prepared from liquid $\\mathrm{NH_3}$ under catalyst.",
  });
  await app.put(`/api/knowledge/cards/${beta}/body`, {
    body: "Nothing about ammonia here.",
  });

  const page = await app.openTab("knowledge");
  try {
    const search = page.getByLabel("搜索名称或别名");
    await search.fill("NH₃");
    await page.getByText("名称里没有").waitFor();
    await page.getByText("短文里提到（1）").waitFor();
    const hitRow = page.locator('[data-outline-card="Alpha"]');
    await hitRow.waitFor();
    const text = await hitRow.innerText();
    assert.match(text, /NH3/);
    // Mark element highlights the matched substring
    assert.equal(await hitRow.locator(".side-found-text mark").innerText(), "NH3");
    assert.equal(await page.locator('[data-outline-card="Beta"]').count(), 0);
  } finally {
    await page.context().close();
  }
});
