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

const api = "/api/modules/quiz";

async function createDeck(title, answers) {
  const deck = await app.post(`${api}/decks`, { title });
  for (const [i, answer] of answers.entries()) {
    await app.post(`${api}/decks/${deck.id}/items`, {
      prompt: `${title} question ${i + 1}`,
      answer_canonical: answer,
    });
  }
  return deck;
}

const items = async (deck) => (await app.get(`${api}/decks/${deck.id}/items`)).items;
const statuses = async (deck) =>
  (await items(deck)).map((it) => it.review_card?.status ?? "none").sort();

async function until(check, what) {
  for (let i = 0; i < 50; i++) {
    if (await check()) return;
    await page.waitForTimeout(100);
  }
  assert.fail(`Timed out waiting until ${what}`);
}

async function open(deck) {
  page = await app.openTab("quiz");
  await page.locator(`[data-grid-item="${deck.id}"]`).dblclick({ position: { x: 120, y: 90 } });
}

const row = (title, n) =>
  page.locator(".quiz-list-fill-row", {
    has: page.getByText(`${title} question ${n}`, { exact: true }),
  });

test("a text deck is filled in as one list", async () => {
  const deck = await createDeck("Words", ["car", "carpet", "banana", "apple"]);
  await open(deck);
  await row("Words", 4).waitFor();
  assert.equal(await page.locator(".quiz-list-fill-row").count(), 4);
  const box = page.getByRole("textbox", { name: "输入任意答案，对上就自动填入" });

  // "car" is filled but stays in the box, because "carpet" starts the same way.
  await box.pressSequentially("car");
  await row("Words", 1).getByText("car", { exact: true }).waitFor();
  assert.equal(await box.inputValue(), "car");
  await box.pressSequentially("pet");
  await row("Words", 2).getByText("carpet", { exact: true }).waitFor();
  await until(async () => (await box.inputValue()) === "", "the box is cleared");

  // A typo only counts after Enter.
  await box.pressSequentially("bananna");
  await box.press("Enter");
  await row("Words", 3).getByText("拼写近似").waitFor();

  await row("Words", 4).getByRole("button", { name: /单独填第/ }).click();
  await row("Words", 4).getByRole("textbox").fill("apple");
  await row("Words", 4).getByRole("textbox").press("Enter");
  await page.getByText("4 / 4").waitFor();
  await until(
    async () => (await app.get(`${api}/decks/${deck.id}`)).attempt_count === 1,
    "the round is recorded"
  );
});

test("giving up shows the answers, and the missed ones can join Anki", async () => {
  const deck = await createDeck("Missed", ["alpha", "bravo"]);
  await open(deck);
  await page.getByRole("button", { name: "放弃并看答案" }).click();
  await row("Missed", 1).getByText("alpha").waitFor();
  await page.getByRole("button", { name: "错题全部加入 Anki (2)" }).click();
  await until(async () => (await statuses(deck)).join() === "active,active", "both are in Anki");
});

test("batch changes and deletes are on the deck page and can be undone", async () => {
  const deck = await createDeck("Managed", ["one", "two", "three"]);
  await open(deck);
  await page.getByRole("button", { name: "条目管理" }).click();

  await page.getByRole("checkbox", { name: "全选当前列表" }).first().check();
  await page.getByRole("button", { name: "批量加入 Anki (3)" }).click();
  await until(async () => (await statuses(deck)).join() === "active,active,active", "all join");

  await page.getByRole("button", { name: "批量移出 Anki (3)" }).click();
  await page.getByText("已移出 Anki 3 题").waitFor();
  assert.equal((await statuses(deck)).join(), "retired,retired,retired");
  await page.getByRole("button", { name: "撤销" }).click();
  await until(async () => (await statuses(deck)).join() === "active,active,active", "undone");

  // Clicking on in the same spot must not delete.
  const remove = page.getByRole("button", { name: /^(删除题目|确认删除？)$/ });
  await remove.first().dblclick();
  assert.equal((await items(deck)).length, 3);

  for (let left = 2; left >= 1; left -= 1) {
    await page.waitForTimeout(900);
    if ((await page.getByRole("button", { name: "确认删除？" }).count()) === 0) {
      await remove.first().click();
      await page.waitForTimeout(600);
    }
    await page.getByRole("button", { name: "确认删除？" }).click();
    await until(async () => (await items(deck)).length === left, `${left} left`);
  }
  await page.getByText("已删除 2 道题").waitFor();
  await page.getByRole("button", { name: "撤销" }).click();
  await until(async () => (await items(deck)).length === 3, "both come back");
  assert.equal((await statuses(deck)).join(), "active,active,active");
  await page.getByText("Managed question 1", { exact: true }).waitFor();
});

test("decks are labelled by what they show", async () => {
  await createDeck("Plain", ["x"]);
  page = await app.openTab("quiz");
  await page.getByText("文字").first().waitFor();
  assert.equal(await page.getByText("text_recall").count(), 0);
});
