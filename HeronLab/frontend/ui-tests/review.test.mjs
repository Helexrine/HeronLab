import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const quiz = "/api/modules/quiz";

async function until(check, what) {
  for (let i = 0; i < 50; i++) {
    if (await check()) return;
    await page.waitForTimeout(100);
  }
  assert.fail(`Timed out waiting until ${what}`);
}

async function createDeck(title, words) {
  const deck = await app.post(`${quiz}/decks`, { title });
  for (const [prompt, answer] of words) {
    await app.post(`${quiz}/decks/${deck.id}/items`, { prompt, answer_canonical: answer });
  }
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck.id] });
  return deck;
}

async function createCard(title, body) {
  const graph = await app.post("/api/knowledge/cards", { title });
  const card = graph.cards.find((c) => c.title === title);
  await app.put(`/api/knowledge/cards/${card.id}/body`, { body });
  await app.post(`/api/knowledge/cards/${card.id}/review`, { action: "add" });
  return card;
}

/** Leaves nothing under review, so that each test starts from its own items. */
async function clearReview() {
  for (const deck of await app.get(`${quiz}/decks`)) {
    await app.post(`${quiz}/review`, { action: "pause", deck_ids: [deck.id] });
  }
  const graph = await app.get("/api/knowledge/graph");
  for (const card of graph.cards.filter((c) => c.review === "active")) {
    await app.post(`/api/knowledge/cards/${card.id}/review`, { action: "pause" });
  }
}

const overview = () =>
  app.get("/api/modules/review/overview?modules=quiz&modules=knowledge");
const heading = (name) => page.getByRole("heading", { name, exact: true });
const rateButton = (name) => page.locator(".rv-rate", { hasText: name });

test("a card and a question go through one round, with undo", async () => {
  await clearReview();
  await createDeck("Capitals", [["Capital of France", "Paris"]]);
  await createCard("Ammonia", "A weak base with a lone pair.");
  page = await app.openTab("review");
  await page.getByText("今天 2 项").waitFor();
  await page.getByRole("button", { name: "开始复习（2）" }).click();

  // The order is mixed, so handle whichever comes first.
  const names = ["Ammonia", "Capital of France"];
  const answered = new Set();
  while (answered.size < 2) {
    // The page moves on a moment after a rating is saved, and a face first shows "…"
    // while it loads, so wait for a name that has not been answered yet.
    let title = "";
    await until(async () => {
      title = await page.locator(".rv-card-face h2").innerText();
      return names.includes(title) && !answered.has(title);
    }, "the next item is shown");
    if (title === "Ammonia") {
      assert.equal(await page.getByText("A weak base with a lone pair.").count(), 0);
      await page.keyboard.press("Space");
      await page.getByText("A weak base with a lone pair.").waitFor();
      await page.getByText("和你刚才想的比，记得多少？").waitFor();
      await page.keyboard.press("3");
    } else {
      const box = page.locator(".quiz-review-form input");
      await box.fill("paris");
      await box.press("Enter");
      await page.getByText("答对了").waitFor();
      // The rating that fits the answer is picked, and Enter takes it.
      await page.locator(".rv-rate--3.is-suggested").waitFor();
      await page.keyboard.press("Enter");
    }
    answered.add(title);
    await until(async () => (await overview()).total === 2 - answered.size, "the rating is saved");
  }
  await page.getByRole("heading", { name: "这一轮复习完了" }).waitFor();

  await page.getByRole("button", { name: "撤销上一步" }).click();
  await until(async () => (await overview()).total === 1, "one item is due again");
  await page.locator(".rv-card-face h2").waitFor();
});

test("undo stays within the group being reviewed, and names what it cannot show", async () => {
  await clearReview();
  const first = await createDeck("First group", [["alpha", "a"]]);
  await createDeck("Second group", [["beta", "b"], ["gamma", "c"]]);
  const [{ item_id }] = (await app.get("/api/modules/review/queue?modules=quiz")).items.filter(
    (i) => i.group_id === first.id
  );
  const rate = () =>
    app.post("/api/modules/review/rate", { module_id: "quiz", item_id, rating: 3, reps: 0 });
  await rate();
  page = await app.openTab("review");
  await page.locator("tr", { hasText: "Second group" }).getByRole("button").click();
  await page.locator(".rv-card-face h2").waitFor();

  // The only rating today is outside this group, so there is nothing to take back here.
  await page.getByRole("button", { name: "撤销上一步" }).click();
  await page.getByText("今天还没有可以撤销的评分").waitFor();
  assert.equal((await overview()).total, 2);

  // An item paused after its rating does not come back to the queue, so say what was undone.
  await app.post(`${quiz}/review`, { action: "pause", item_ids: [item_id] });
  await page.getByRole("button", { name: "回到复习首页" }).click();
  await page.getByRole("button", { name: "开始复习（2）" }).click();
  await page.locator(".rv-card-face h2").waitFor();
  await page.getByRole("button", { name: "撤销上一步" }).click();
  await page.getByText("已撤销：alpha").waitFor();
});

test("a card under review is marked on the map and in the list beside it", async () => {
  await createCard("Marked card", "Some text.");
  page = await app.openTab("knowledge");
  await page.getByRole("searchbox", { name: "搜索名称或别名" }).fill("Marked");
  const row = page.locator('[data-outline-card="Marked card"]');
  await row.locator(".kg-review-mark").waitFor();
  await row.locator(".side-row-main").click();
  await page.locator('[data-kg-node="Marked card"] .kg-review-mark').waitFor();
});

test("a word list is worked through, switching to one at a time and back", async () => {
  await clearReview();
  await createDeck("Words", [["汽车", "car"], ["苹果", "apple"], ["香蕉", "banana"]]);
  page = await app.openTab("review");
  await page.getByRole("button", { name: "开始复习（3）" }).click();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await until(async () => (await page.locator(".rv-row").count()) === 3, "three rows");

  const answers = { 汽车: "car", 苹果: "apple", 香蕉: "banana" };
  const first = page.locator(".rv-row").first();
  // A row shows "…" until its item has loaded.
  let prompt = "";
  await until(async () => {
    prompt = await first.locator(".quiz-review-row-prompt strong").innerText();
    return prompt in answers;
  }, "the first row has loaded");
  await first.locator("input").fill(answers[prompt]);
  await first.locator("input").press("Enter");
  await first.locator(".rv-rate--3.is-suggested").waitFor();
  await page.keyboard.press("Enter");
  await first.locator(".rv-row-result").waitFor();
  // The next row is ready for typing.
  await until(
    () => page.evaluate(() => document.activeElement?.tagName === "INPUT"),
    "the next box has focus"
  );

  await page.getByRole("button", { name: "单张", exact: true }).click();
  await page.locator(".rv-card-face h2").waitFor();
  // Switching views keeps the progress of the day.
  const queue = await app.get("/api/modules/review/queue?modules=quiz&modules=knowledge");
  assert.equal(queue.items.length, 2);
  await page.getByText(`${queue.done + 1} / ${queue.done + 2}`, { exact: true }).waitFor();
  await page.getByRole("button", { name: "列表", exact: true }).click();
  await until(async () => (await page.locator(".rv-row").count()) === 2, "two rows are left");

  for (let i = 0; i < 2; i++) {
    const row = page.locator(".rv-row:not(.is-rated)").first();
    await row.getByRole("button", { name: "翻开" }).click();
    await row.locator(".rv-rate", { hasText: "记得" }).click();
    await until(async () => (await overview()).total === 1 - i, "the row is saved");
  }
  await page.getByRole("button", { name: "完成" }).click();
  await page.getByRole("heading", { name: "这一轮复习完了" }).waitFor();
});

test("settings change what is due, and switched-off modules drop out", async () => {
  await clearReview();
  await createDeck("Shown", [["one", "1"], ["two", "2"]]);
  await createCard("Phosphorus", "Forms PCl3 and PCl5.");
  page = await app.openTab("review");
  await page.getByText("今天 3 项").waitFor();

  await page.getByRole("button", { name: "⚙ 复习设置" }).click();
  const newPerDay = page.getByRole("spinbutton", { name: "每天最多新的" });
  const saved = async () => (await app.get("/api/modules/review/settings")).new_per_day;
  const before = await saved();
  await newPerDay.fill("1");
  await newPerDay.press("Enter");
  await until(async () => (await saved()) === 1, "the limit is saved");
  await newPerDay.fill(String(before));
  await newPerDay.press("Enter");
  await until(async () => (await saved()) === before, "the limit is restored");

  // With the graph switched off, its card and its part of the badge are gone.
  const without = await app.openTab("review", { settings: { hiddenModules: ["knowledge"] } });
  await without.getByText("今天 2 项").waitFor();
  assert.match(await without.locator('[data-rail-tab-id="review"]').innerText(), /2/);
  await without.context().close();
  const again = await app.openTab("review");
  await again.getByText("今天 3 项").waitFor();
  await again.context().close();
});

test("without the review module nothing can be added to review", async () => {
  const deck = await createDeck("Hidden", [["three", "3"]]);
  page = await app.openTab("quiz", { settings: { hiddenModules: ["review"] } });
  await page.locator(`[data-grid-item="${deck.id}"]`).dblclick({ position: { x: 120, y: 90 } });
  await page.getByRole("button", { name: "条目管理" }).click();
  await page.getByText("three", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: /加入复习|暂停复习|恢复复习/ }).count(), 0);
});
