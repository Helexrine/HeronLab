import assert from "node:assert/strict";
import { test } from "node:test";
import { app, page, openPage, heading, reader, row, name, canvas, shot, settle, goTo, useApp } from "./knowledge-shared.mjs";

useApp();

async function card(title, body) {
  const { card_id } = await app.post("/api/knowledge/cards", { title });
  if (body) await app.put(`/api/knowledge/cards/${card_id}/body`, { body });
  return card_id;
}

async function branches(title) {
  const { cards } = await app.get("/api/knowledge/graph");
  return cards.find((c) => c.title === title).branches;
}

test("card names are links, texts are searched, and suggested connections are one click and one undo", async () => {
  await card(
    "Hydrazine",
    "Hydrazine is a weaker base than Ammonia and burns in air to Dinitrogen and water. Gelatine is added to suppress the loss."
  );
  await card("Ammonia", "Formed from $\\mathrm{N_2}$ (dinitrogen); see also Hydrazine.");
  await card("Dinitrogen", "");
  await card("Colloids", "A gelatine sol is one example.");
  await openPage();
  await goTo("Hydrazine");

  await name("Hydrazine").click();
  const text = reader("Hydrazine");
  await text.getByRole("link", { name: "Ammonia" }).waitFor();
  assert.equal(await text.getByRole("link").count(), 2);
  await shot("links-1-reader");
  await text.getByRole("link", { name: "Ammonia" }).click();
  await heading("Ammonia").waitFor();
  await reader("Ammonia").getByRole("link", { name: "Hydrazine" }).waitFor();
  await page.getByRole("button", { name: /Hydrazine/ }).first().waitFor();

  const search = page.getByLabel("搜索名称或别名");
  await search.fill("gelatine");
  await page.getByText("短文里提到（2）").waitFor();
  await page.getByText("名称里没有").waitFor();
  assert.equal(await row("Colloids").locator("mark").textContent(), "gelatine");
  await shot("links-2-search");
  await search.fill("N2");
  await page.getByText("短文里提到（1）").waitFor();
  await search.fill("");

  await page.getByRole("button", { name: "建议的连接 3" }).click();
  await page.getByRole("button", { name: "连上所选（3）" }).waitFor();
  await page.getByLabel("选中 Ammonia — Dinitrogen").waitFor();
  await shot("links-3-suggested");
  await page.getByLabel("选中 Ammonia — Dinitrogen").uncheck();
  await page.getByRole("button", { name: "连上所选（2）" }).click();
  await page.getByText("已连上 2 对卡片").waitFor();
  assert.equal((await branches("Hydrazine")).length, 1);
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await page.getByRole("button", { name: "连上所选（2）" }).waitFor();
  assert.equal((await branches("Hydrazine")).length, 0);

  // What is not wanted is not offered again.
  await page.getByRole("button", { name: "不连所选" }).click();
  await page.getByRole("button", { name: "连上所选（0）" }).waitFor();
  await shot("links-4-dismissed");
  assert.equal((await app.get("/api/knowledge/links")).length, 1);
});
