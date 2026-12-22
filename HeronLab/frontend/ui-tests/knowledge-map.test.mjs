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

const node = (title) => page.locator(`[data-kg-node="${title}"]`);
const name = (title) => node(title).locator(".kg-node-name");
const reader = (title) => page.getByRole("region", { name: title });
const heading = (title) => page.getByRole("heading", { name: title, exact: true });
const settle = () => page.waitForTimeout(450);

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await settle();
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

async function openAt(title, options) {
  await app.post("/api/knowledge/sample");
  page = await app.openTab("knowledge", options);
  await page.getByRole("button", { name: "选择卡片" }).click();
  await page.getByRole("option", { name: title, exact: true }).click();
  await heading(title).waitFor();
  await settle();
}

async function cardBody(title) {
  const { cards } = await app.get("/api/knowledge/graph");
  const { id } = cards.find((c) => c.title === title);
  return (await app.get(`/api/knowledge/cards/${id}/body`)).body;
}

test("an empty graph offers the sample, which can be removed again", async () => {
  page = await app.openTab("knowledge");
  await page.getByRole("button", { name: "载入示例卡片" }).click();
  await heading("氮族").waitFor();

  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "移除示例卡片" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "移除" }).click();
  await page.getByText("还没有卡片。").waitFor();
});

test("one shared card leads from phosphorus to chlorine and back", async () => {
  await openAt("氮族");
  await shot("1-group");
  await name("元素").click();
  await shot("2-elements");
  await name("磷").click();
  await heading("磷").waitFor();
  await name("经典化合物").click();
  await name("PCl₃").click();
  await reader("PCl₃").locator(".katex-display").waitFor();
  await shot("3-reader");

  await reader("PCl₃").getByRole("button", { name: "进入" }).click();
  await heading("PCl₃").waitFor();
  await name("出现在").click();
  await shot("4-shared");
  await name("氯").click();
  await heading("氯").waitFor();

  await page.getByRole("button", { name: "返回「PCl₃」" }).click();
  await node("磷").waitFor();
  await page.getByRole("button", { name: "返回「磷」" }).click();
  await node("PCl₃").waitFor();
  await page.getByRole("button", { name: "返回「氮族」" }).click();
  await node("铋").waitFor();
  assert.equal(await page.locator(".page-header-back").count(), 0);
});

test("the arrow expands a card in place and the clicked node does not jump", async () => {
  await openAt("氮族");
  await name("元素").click();
  await settle();
  const before = await node("磷").boundingBox();
  await page.getByRole("button", { name: "展开「磷」" }).click();
  await settle();
  const after = await node("磷").boundingBox();
  await heading("氮族").waitFor();
  assert.equal(await node("经典化合物").count(), 1);
  assert.ok(Math.abs(before.y - after.y) < 3, `moved from ${before.y} to ${after.y}`);
  const canvas = await page.locator(".kg-canvas").boundingBox();
  const branch = await node("经典化合物").boundingBox();
  assert.ok(branch.x + branch.width <= canvas.x + canvas.width, "new nodes are visible");
  await shot("5-inline");

  await page.getByRole("button", { name: "收起「磷」" }).click();
  await node("经典化合物").waitFor({ state: "detached" });
});

test("dragging pans without clicking, and the wheel zooms", async () => {
  await openAt("氮族");
  const start = await node("元素").boundingBox();
  const x = start.x + start.width / 2;
  const y = start.y + start.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 90, y + 60, { steps: 5 });
  await page.mouse.up();
  await settle();
  const moved = await node("元素").boundingBox();
  assert.ok(Math.abs(moved.x - start.x - 90) < 2 && Math.abs(moved.y - start.y - 60) < 2);
  assert.equal(await node("磷").count(), 0, "the drag did not expand the branch");

  await page.mouse.wheel(0, -100);
  await settle();
  assert.ok((await node("元素").boundingBox()).width > moved.width * 1.1);
});

test("text is edited inside the map and saved without a button", async () => {
  await openAt("磷");
  await name("特性").click();
  await name("磷的同素异形体").click();
  const frame = reader("磷的同素异形体");
  await frame.getByRole("tab", { name: "编辑" }).click();
  await shot("6-editor");
  await frame.getByRole("textbox").fill("第一次修改");
  await frame.getByRole("tab", { name: "阅读" }).click();
  await frame.getByText("第一次修改").waitFor();

  // Closing right after typing keeps the text too.
  await frame.getByRole("tab", { name: "编辑" }).click();
  await frame.getByRole("textbox").fill("**第二次修改**");
  await page.keyboard.press("Escape");
  await frame.waitFor({ state: "detached" });
  await name("磷的同素异形体").click();
  await frame.locator("strong", { hasText: "第二次修改" }).waitFor();
  assert.equal(await cardBody("磷的同素异形体"), "**第二次修改**");
});

test("text that could not be saved is still there when the card is reopened", async () => {
  await openAt("氯");
  await name("特性").click();
  await name("氯气的性质").click();
  const frame = reader("氯气的性质");
  await frame.getByRole("tab", { name: "编辑" }).click();
  const isSave = (route) => route.request().method() === "PUT";
  await page.route("**/api/knowledge/cards/*/body", (route) =>
    isSave(route) ? route.abort() : route.continue()
  );
  await frame.getByRole("textbox").fill("没存上的文字");
  await page.keyboard.press("Escape");
  await page.locator(".status-inline--error").waitFor();
  await page.unroute("**/api/knowledge/cards/*/body");

  await name("氯气的性质").click();
  await frame.getByText("没存上的文字").waitFor();
  await page.waitForTimeout(1200);
  assert.equal(await cardBody("氯气的性质"), "没存上的文字");
});

test("the same cards work for calculus, at night and in a narrow window", async () => {
  await openAt("微积分", { settings: { theme: "night" }, viewport: { width: 820, height: 640 } });
  await name("核心概念").click();
  await page.getByRole("button", { name: "展开「导数」" }).click();
  await page.locator('[data-kg-node="联系"]').waitFor();
  await shot("7-calculus");
  await name("导数").click();
  await heading("导数").waitFor();
  await name("导数").click();
  await reader("导数").locator(".katex-display").waitFor();
  await shot("8-night-reader");
});
