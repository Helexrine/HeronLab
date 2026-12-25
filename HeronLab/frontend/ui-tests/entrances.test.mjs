// Ways into things that were hard to find: module settings and archived items on the
// module's own page, adding a whole branch to review, and undo offers that wait.
import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";
import { createSyllabus } from "./syllabus-seed.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

const archivedTab = () => page.getByRole("button", { name: /^已归档/ });

test("the quiz page opens its module settings and the archived decks", async () => {
  page = await app.openTab("quiz");
  await page.getByRole("button", { name: "设置", exact: true }).last().click();
  const dialog = page.getByRole("dialog", { name: "记忆测验设置" });
  await dialog.getByText("默认打乱题目顺序").waitFor();
  await shot("u3-quiz-settings");
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });

  await archivedTab().click();
  await page.locator(".mm-page").getByText("记忆测验").first().waitFor();
  assert.equal(await page.evaluate(() => localStorage.getItem("heron.place.modules.tab")), '"archived"');
  await shot("u3-quiz-archived");
});

test("the syllabus page has settings with or without a syllabus, and archive under the list", async () => {
  page = await app.openTab("syllabus");
  await page.locator("main").getByRole("button", { name: "设置", exact: true }).click();
  await page.getByRole("dialog", { name: "考纲模块设置" }).waitFor();
  await page.getByRole("button", { name: "关闭" }).click();

  await createSyllabus(app, "Maths", [["P1", "Pure"]], []);
  await page.reload();
  await page.locator('[data-rail-tab-id="syllabus"]').click();
  await page.locator("main").getByRole("button", { name: "设置", exact: true }).waitFor();
  await shot("u3-syllabus");
});

for (const moduleId of ["textbook", "video_notes"]) {
  test(`${moduleId}: the directory leads to the archived items`, async () => {
    page = await app.openTab(moduleId);
    await page.locator(".dir-archive-link").click();
    await page.locator(".mm-page").waitFor();
    assert.equal(
      await page.evaluate(() => localStorage.getItem("heron.place.modules.item")),
      JSON.stringify(moduleId)
    );
    await shot(`u3-${moduleId}-archived`);
  });
}

test("a whole branch goes into review at once, and the undo offer waits", async () => {
  const place = (body) => app.post("/api/knowledge/placements", body);
  const { card_id: top } = await app.post("/api/knowledge/cards", { title: "卤素" });
  const idOf = ({ cards }, title) => cards.find((c) => c.title === title).id;
  const chlorine = idOf(await place({ owner_id: top, title: "氯", branch_title: "元素" }), "氯");
  const graph = await place({ owner_id: chlorine, title: "氯水", branch_title: "化合物" });
  await place({ owner_id: top, title: "砹", branch_title: "元素" });
  for (const id of [chlorine, idOf(graph, "氯水")]) {
    await app.put(`/api/knowledge/cards/${id}/body`, { body: "正文" });
  }
  const reviewing = async () =>
    (await app.get("/api/knowledge/graph")).cards.filter((c) => c.review === "active").map((c) => c.title).sort();

  page = await app.openTab("knowledge");
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("卤素");
  await page.locator('[data-outline-card="卤素"] .side-row-main').first().click();
  await page.getByRole("heading", { name: "卤素", exact: true }).waitFor();
  await search.fill("");
  const branch = page.locator('[data-outline-branch="元素"]').first();
  await branch.hover();
  await branch.getByRole("button", { name: /^管理/ }).click();
  await shot("u3-branch-menu");
  await page.getByRole("menuitem", { name: "整支加入复习（2 张）" }).click();

  const toast = page.locator(".undo-toast");
  await toast.getByText("已把 2 张卡片加入复习").waitFor();
  await page.getByText("这一支里还有 1 张卡片没有短文，没有加入").waitFor();
  assert.deepEqual(await reviewing(), ["氯", "氯水"].sort());
  // Offers used to close themselves after 15 seconds.
  await page.mouse.move(5, 5);
  await page.waitForTimeout(16_000);
  await shot("u3-branch-added");
  await toast.getByRole("button", { name: "撤销" }).click();
  await toast.waitFor({ state: "detached" });
  assert.deepEqual(await reviewing(), []);
});
