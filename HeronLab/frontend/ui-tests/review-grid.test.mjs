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
    ["Name molecule three", "methane", { smiles: "C" }],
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
  await page.getByRole("button", { name: "开始复习（4）" }).click();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await page.locator(".rv-tile").nth(2).waitFor();
  assert.equal(await page.locator(".rv-row").count(), 1);
  assert.equal(await page.locator(".rv-tile").count(), 3);
  const box = await page.locator(".quiz-review-tile-image svg").first().boundingBox();
  assert.ok(box.height >= 180, `picture is ${box.height}px high`);

  // Enter judges a cell and moves to the next; unanswered tile is excluded from the summary.
  const cells = page.locator(".rv-tile");
  const promptOf = async (cell) => (await cell.locator(".quiz-review-tile-prompt").innerText()).trim();
  const answerFor = async (cell) => {
    const p = await promptOf(cell);
    return p.endsWith("one") ? "ethanol" : p.endsWith("two") ? "methanol" : "methane";
  };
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
  const suggestedBg = await cells
    .first()
    .locator(".rv-rate.is-suggested")
    .evaluate((el) => getComputedStyle(el).backgroundColor);
  assert.equal(suggestedBg, "rgb(255, 183, 3)");
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/review-grid.png` });
  }

  // The summary reflects only answered tiles (2 of 3).
  await page.getByRole("button", { name: "按建议记分：记得 1 · 忘了 1" }).waitFor();
  await page.getByRole("button", { name: "按建议记分：记得 1 · 忘了 1" }).click();
  await page.locator(".rv-tile.is-rated").nth(1).waitFor();

  // One press of undo takes both ratings back, and both can be scored again.
  await page.getByRole("button", { name: "撤销上一步" }).click();
  await page.locator(".rv-tile.is-rated").first().waitFor({ state: "detached" });
  assert.equal(await page.locator(".rv-tile").count(), 3);
  const due = await app.get("/api/modules/review/items?modules=quiz");
  assert.deepEqual(due.items.map((i) => i.reps), [0, 0, 0, 0]);

  await page.locator(".quiz-review-tile-image").first().click();
  await page.locator(".quiz-review-zoom svg").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".quiz-review-zoom").count(), 0);
});

test("suggested scoring settings customize ratings and hide the batch button", async () => {
  await page.getByRole("button", { name: "回到复习首页" }).click();
  await page.getByRole("button", { name: "⚙ 复习设置" }).click();
  await page.getByRole("button", { name: "答对时建议" }).click();
  await page.getByRole("option", { name: "模糊" }).click();
  await page.getByRole("button", { name: "答错时建议" }).click();
  await page.getByRole("option", { name: "模糊" }).click();
  await page.waitForFunction(async () => {
    const res = await fetch("/api/modules/review/settings");
    const s = await res.json();
    return s.suggest_on_correct === "hard" && s.suggest_on_wrong === "hard";
  });

  // Start a fresh deck with 2 image items to test custom suggested ratings.
  const deck = await app.post(`${quiz}/decks`, { title: "Custom Suggest" });
  await app.post(`${quiz}/decks/${deck.id}/items`, {
    prompt: "Mol A",
    answer_canonical: "ethane",
    payload: { smiles: "CC" },
  });
  await app.post(`${quiz}/decks/${deck.id}/items`, {
    prompt: "Mol B",
    answer_canonical: "propane",
    payload: { smiles: "CCC" },
  });
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck.id] });

  await page.getByRole("button", { name: "回到复习首页" }).click();
  await page.locator("tr", { hasText: "Custom Suggest" }).getByRole("button").click();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await page.locator(".rv-tile").nth(1).waitFor();

  const cells = page.locator(".rv-tile");
  const isA = (await cells.first().locator(".quiz-review-tile-prompt").innerText()).includes("Mol A");
  await cells.first().locator("input").fill(isA ? "ethane" : "propane");
  await page.keyboard.press("Enter");
  await page.waitForFunction(
    () => document.activeElement === document.querySelectorAll(".rv-tile input")[1]
  );
  await page.keyboard.type("wrong");
  await page.keyboard.press("Enter");
  await cells.nth(1).locator(".quiz-review-badge.is-wrong").waitFor();

  assert.match(await cells.first().locator(".rv-rate.is-suggested").innerText(), /模糊/);
  assert.match(await cells.nth(1).locator(".rv-rate.is-suggested").innerText(), /模糊/);
  const batchBtn = page.getByRole("button", { name: "按建议记分：模糊 2" });
  await batchBtn.waitFor();
  const rateCalls = [];
  await page.route("**/api/modules/review/rate", async (route) => {
    rateCalls.push(route.request().postDataJSON().rating);
    await route.continue();
  });
  await batchBtn.click();
  await page.locator(".rv-tile.is-rated").nth(1).waitFor();
  assert.deepEqual(rateCalls, [2, 2]);
  await page.unroute("**/api/modules/review/rate");

  // Hiding the batch button via show_suggested_scoring removes it from the grid header.
  await page.getByRole("button", { name: "回到复习首页" }).click();
  await page.getByRole("button", { name: "⚙ 复习设置" }).click();
  await page.getByRole("switch", { name: '显示“按建议记分”' }).click();
  await page.waitForFunction(async () => {
    const res = await fetch("/api/modules/review/settings");
    const s = await res.json();
    return s.show_suggested_scoring === false;
  });
  const deck2 = await app.post(`${quiz}/decks`, { title: "Hidden Batch" });
  await app.post(`${quiz}/decks/${deck2.id}/items`, {
    prompt: "Mol C",
    answer_canonical: "butane",
    payload: { smiles: "CCCC" },
  });
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck2.id] });
  await page.getByRole("button", { name: "回到复习首页" }).click();
  await page.locator("tr", { hasText: "Hidden Batch" }).getByRole("button").click();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await page.locator(".rv-tile").first().waitFor();
  assert.equal(await page.locator(".rv-grid-rate").count(), 0);
});
