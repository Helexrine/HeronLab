import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(async () => {
  await page?.context().close();
  await app?.stop();
});

const quiz = "/api/modules/quiz";

test("image questions are reviewed in a grid, one check to a cell", async () => {
  const deck = await app.post(`${quiz}/decks`, { title: "Molecules" });
  for (const [prompt, answer, payload] of [
    ["Name molecule one", "ethanol", { smiles: "CCO" }],
    ["Name molecule two", "methanol", { smiles: "CO" }],
    ["Capital of France", "Paris", {}],
  ]) {
    await app.post(`${quiz}/decks/${deck.id}/items`, {
      prompt,
      answer_canonical: answer,
      payload,
    });
  }
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck.id] });

  page = await app.openTab("review");
  await page.getByRole("button", { name: "开始复习（3）" }).click();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await page.locator(".rv-tile").nth(1).waitFor();
  assert.equal(await page.locator(".rv-row").count(), 1);
  assert.equal(await page.locator(".rv-tile").count(), 2);
  const box = await page.locator(".quiz-review-tile-image svg").first().boundingBox();
  assert.ok(box.height >= 180, `picture is ${box.height}px high`);

  // Enter judges a cell and moves to the next; a wrong answer suggests "forgot".
  const cells = page.locator(".rv-tile");
  const answerFor = async (cell) =>
    (await cell.locator(".quiz-review-tile-prompt").innerText()).endsWith("one") ? "ethanol" : "methanol";
  await cells.first().locator("input").fill(await answerFor(cells.first()));
  await page.keyboard.press("Enter");
  await page.waitForFunction(
    () => document.activeElement === document.querySelectorAll(".rv-tile input")[1]
  );
  await page.keyboard.type("water");
  await page.keyboard.press("Enter");
  await cells.nth(1).locator(".quiz-review-badge.is-wrong").waitFor();
  assert.match(await cells.first().locator(".rv-rate.is-suggested").innerText(), /记得/);
  assert.match(await cells.nth(1).locator(".rv-rate.is-suggested").innerText(), /忘了/);
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/review-grid.png` });
  }

  // The focus is on the grid's button, so Enter takes the suggestions.
  await page.getByRole("button", { name: "按建议记分（2）" }).waitFor();
  await page.keyboard.press("Enter");
  await page.locator(".rv-tile.is-rated").nth(1).waitFor();

  await page.locator(".quiz-review-tile-image").first().click();
  await page.locator(".quiz-review-zoom svg").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".quiz-review-zoom").count(), 0);
});
