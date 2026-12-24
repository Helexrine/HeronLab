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

test("schedules are filtered, changed together and put back", async () => {
  const deck = await app.post(`${quiz}/decks`, { title: "Capitals" });
  for (const [prompt, answer] of [
    ["Capital of France", "Paris"],
    ["Capital of Japan", "Tokyo"],
    ["Capital of Italy", "Rome"],
  ]) {
    await app.post(`${quiz}/decks/${deck.id}/items`, { prompt, answer_canonical: answer });
  }
  await app.post(`${quiz}/review`, { action: "add", deck_ids: [deck.id] });

  page = await app.openTab("review");
  await page.getByRole("button", { name: "管理", exact: true }).click();
  const rows = page.locator(".rv-table tbody tr");
  await rows.nth(2).waitFor();
  const paused = () => rows.filter({ hasText: "已暂停" });

  // A box drawn down the column of checkboxes ticks the rows it crosses.
  const from = await rows.nth(0).locator("td").first().boundingBox();
  const to = await rows.nth(1).locator("td").first().boundingBox();
  await page.mouse.move(from.x + 3, from.y + 3);
  await page.mouse.down();
  await page.mouse.move(to.x + 8, to.y + to.height / 2, { steps: 5 });
  await page.mouse.up();
  await page.getByText("已选 2 项").waitFor();

  await page.getByRole("button", { name: "暂停", exact: true }).click();
  await paused().nth(1).waitFor();
  assert.equal(await paused().count(), 2);
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/review-manage.png` });
  }
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await paused().first().waitFor({ state: "detached" });

  // Actions apply to what the search leaves, and removing can be taken back.
  await page.getByRole("checkbox", { name: "全选筛出的项目" }).check();
  await page.getByPlaceholder("搜索标题或分组").fill("japan");
  await page.getByText("已选 1 项").waitFor();
  await page.getByRole("button", { name: "移出复习" }).click();
  await page.getByText("没有符合条件的项目").waitFor();
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await rows.first().waitFor();
  assert.equal(await rows.count(), 1);

  // The page is where it was after leaving.
  await page.reload();
  await page.locator('[data-rail-tab-id="review"]').click();
  await page.getByPlaceholder("搜索标题或分组").waitFor();

  // Coming from a message, it is today's page, whether the module was open or not.
  const fromMessage = async () => {
    await page.locator(".message-trigger").click();
    await page.getByRole("button", { name: "去复习" }).click();
    await page.getByRole("button", { name: /^开始复习/ }).waitFor();
  };
  await fromMessage();
  await page.getByRole("button", { name: "管理", exact: true }).click();
  await page.locator('[data-rail-tab-id="quiz"]').click();
  await fromMessage();
});
