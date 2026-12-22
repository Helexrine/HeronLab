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
const enter = (title) => page.getByRole("button", { name: `进入「${title}」`, exact: true });
const box = (title) => node(title).boundingBox();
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
  await enter("磷").click();
  await heading("磷").waitFor();
  await name("经典化合物").click();
  await name("PCl₃").click();
  await reader("PCl₃").locator(".katex-display").waitFor();
  await heading("磷").waitFor();
  await shot("3-reader");

  await reader("PCl₃").getByRole("button", { name: "进入" }).click();
  await heading("PCl₃").waitFor();
  await settle();
  const card = await box("PCl₃");
  for (const parent of ["磷", "氯"]) {
    const above = await box(parent);
    assert.ok(above.y + above.height < card.y, `${parent} is above the shared card`);
  }
  await page.getByRole("button", { name: "展开「磷」的上级" }).click();
  await settle();
  assert.ok((await box("氮族")).y < (await box("磷")).y);
  await shot("4-shared");
  await enter("氯").click();
  await heading("氯").waitFor();

  await page.getByRole("button", { name: "返回「PCl₃」" }).click();
  await node("磷").waitFor();
  await page.getByRole("button", { name: "返回「磷」" }).click();
  await node("PCl₃").waitFor();
  await page.getByRole("button", { name: "返回「氮族」" }).click();
  await node("铋").waitFor();
  assert.equal(await page.locator(".page-header-back").count(), 0);
});

test("branches spread around the card without overlapping, related cards are not above it", async () => {
  await app.post("/api/knowledge/sample");
  const graph = await app.get("/api/knowledge/graph");
  const group = graph.cards.find((c) => c.title === "氮族");
  const elements = group.branches[1];
  for (const title of ["上方", "下方"]) {
    group.branches.push({ ...elements, id: title, title });
  }
  group.branches.splice(2, 2, group.branches[3], group.branches[2]);
  page = await app.openTab("knowledge", { viewport: { width: 1500, height: 900 } });
  await page.route("**/api/knowledge/graph", (route) => route.fulfill({ json: graph }));
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("氮族").waitFor();
  for (const title of ["特性", "元素", "上方", "下方"]) await name(title).click();
  await settle();
  const center = await box("氮族");
  assert.ok((await box("特性")).x > center.x + center.width);
  assert.ok((await box("元素")).x < center.x);
  assert.ok((await box("下方")).y > center.y + center.height);
  assert.ok((await box("上方")).y < center.y);
  const boxes = await Promise.all(
    (await page.locator("[data-kg-node]").all()).map((n) => n.boundingBox())
  );
  assert.equal(boxes.length, 25);
  boxes.forEach((p, i) =>
    boxes.slice(i + 1).forEach((q) => {
      const apart =
        p.x + p.width <= q.x || q.x + q.width <= p.x || p.y + p.height <= q.y || q.y + q.height <= p.y;
      assert.ok(apart, `${JSON.stringify(p)} overlaps ${JSON.stringify(q)}`);
    })
  );
  await shot("9-four-sides");
  await page.unroute("**/api/knowledge/graph");

  await page.getByRole("button", { name: "选择卡片" }).click();
  await page.getByRole("option", { name: "极限", exact: true }).click();
  await heading("极限").waitFor();
  assert.equal(await page.locator(".kg-node--parent").count(), 1, "only 微积分 is above 极限");
  await name("关联自").click();
  await node("导数").waitFor();
});

test("with auto zoom off nothing changes the zoom, also after a restart", async () => {
  await openAt("氮族");
  const toggle = page.getByRole("switch", { name: /自动缩放/ });
  assert.equal(await toggle.getAttribute("aria-checked"), "true");
  await toggle.click();
  await name("特性").click();
  await settle();
  const before = await box("氮族的氧化态");
  const root = await box("氮族");
  await name("氮族的氧化态").click();
  await reader("氮族的氧化态").waitFor();
  await settle();
  assert.ok(Math.abs((await box("氮族")).width - root.width) < 1, "opening text kept the zoom");
  const frame = await reader("氮族的氧化态").boundingBox();
  const canvas = await page.locator(".kg-canvas").boundingBox();
  assert.ok(frame.x >= canvas.x && frame.x + frame.width <= canvas.x + canvas.width);
  await shot("10-no-zoom-reader");
  await page.keyboard.press("Escape");
  await settle();
  const closed = await box("氮族的氧化态");
  assert.ok(Math.abs(closed.x - before.x) < 2 && Math.abs(closed.y - before.y) < 2);

  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("氮族").waitFor();
  assert.equal(await toggle.getAttribute("aria-checked"), "false");
});

test("closing text brings back the view from before it was opened", async () => {
  await openAt("氮族");
  await name("特性").click();
  await settle();
  const before = await box("氮族");
  await name("氮族的氧化态").click();
  await reader("氮族的氧化态").waitFor();
  await settle();
  await page.keyboard.press("Escape");
  await settle();
  const after = await box("氮族");
  assert.ok(Math.abs(after.x - before.x) < 2 && Math.abs(after.width - before.width) < 1);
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
  // A card without text of its own does the same when its name is clicked.
  await name("氮").click();
  await node("经典化合物").nth(1).waitFor();
  await heading("氮族").waitFor();
  await name("氮").click();
  await node("经典化合物").nth(1).waitFor({ state: "detached" });
  await settle();
  assert.ok(Math.abs(before.y - after.y) < 3, `moved from ${before.y} to ${after.y}`);
  const canvas = await page.locator(".kg-canvas").boundingBox();
  const branch = await node("经典化合物").boundingBox();
  assert.ok(branch.x >= canvas.x && branch.x + branch.width <= canvas.x + canvas.width, "new nodes are visible");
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
  await enter("导数").click();
  await heading("导数").waitFor();
  await name("导数").click();
  await reader("导数").locator(".katex-display").waitFor();
  await shot("8-night-reader");
});
