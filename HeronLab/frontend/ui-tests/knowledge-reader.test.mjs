import assert from "node:assert/strict";
import { test } from "node:test";
import {
  app,
  page,
  openPage,
  node,
  name,
  reader,
  heading,
  canvas,
  row,
  showAll,
  enter,
  box,
  settle,
  shot,
  openAt,
  cardBody,
  useApp,
} from "./knowledge-shared.mjs";

useApp();

test("a card is dragged by its menu button and stays there", async () => {
  await openAt("氮族");
  await name("元素").click();
  await page.getByRole("button", { name: "看全图" }).click();
  await settle();
  const handle = (title) => canvas().getByRole("button", { name: `管理「${title}」`, exact: true });
  const grab = async (title) => {
    const at = await handle(title).boundingBox();
    const x = at.x + at.width / 2;
    const y = at.y + at.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    return { x, y };
  };
  const near = (a, b) => Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) < 2;

  const [before, sibling] = [await box("磷"), await box("氮")];
  let at = await grab("磷");
  // Held still, it becomes a drag and no menu.
  await page.locator(".kg-trash").waitFor();
  await page.mouse.move(at.x + 60, at.y + 210, { steps: 6 });
  await shot("15-drag");
  await page.mouse.up();
  await page.locator(".kg-trash").waitFor({ state: "detached" });
  assert.equal(await page.getByRole("menu").count(), 0);
  const target = { x: before.x + 60, y: before.y + 210 };
  assert.ok(near(await box("磷"), target), "the card is where it was dropped");
  assert.ok(near(await box("氮"), sibling), "its siblings did not move");

  // A branch takes its cards along, and on the other side they grow the other way.
  at = await grab("元素");
  const center = await box("氮族");
  await page.mouse.move(center.x + center.width + 330, center.y - 160, { steps: 6 });
  await page.mouse.up();
  await settle();
  assert.ok((await box("砷")).x > (await box("元素")).x);
  const offset = async () => {
    const [a, b] = [await box("元素"), await box("氮族")];
    return { x: (a.x - b.x) / b.width, y: (a.y - b.y) / b.height };
  };
  const placed = await offset();
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await node("元素").waitFor();
  await settle();
  const again = await offset();
  assert.ok(Math.abs(placed.x - again.x) < 0.02 && Math.abs(placed.y - again.y) < 0.05);

  await page.getByRole("button", { name: "自动整理" }).click();
  await settle();
  assert.ok((await box("元素")).x > (await box("氮族")).x, "auto-arrange preserves snapped right side");
  assert.equal(await page.getByRole("button", { name: "自动整理" }).count(), 0);
  // A short press still opens the menu.
  await handle("元素").click();
  await page.getByRole("menu").waitFor();
});

test("the bin asks before it removes a shared card", async () => {
  await openAt("氯");
  await name("经典化合物").click();
  await settle();
  const drop = async (title) => {
    const at = await canvas().getByRole("button", { name: `管理「${title}」`, exact: true }).boundingBox();
    await page.mouse.move(at.x + 5, at.y + at.height / 2);
    await page.mouse.down();
    await page.locator(".kg-trash").waitFor();
    const bin = await page.locator(".kg-trash").boundingBox();
    await page.mouse.move(bin.x + 40, bin.y + 40, { steps: 6 });
    await shot("16-trash");
    await page.mouse.up();
  };
  const dialog = page.getByRole("dialog");
  const before = await box("PCl₅");
  await drop("PCl₅");
  await dialog.getByText("它现在还出现在").waitFor();
  await shot("17-trash-dialog");
  await dialog.getByRole("button", { name: "取消" }).click();
  await settle();
  assert.ok(Math.abs((await box("PCl₅")).x - before.x) < 2, "cancelling puts it back");

  await drop("PCl₅");
  await dialog.getByRole("button", { name: "只从这里移出" }).click();
  await node("PCl₅").waitFor({ state: "detached" });
  const { cards } = await app.get("/api/knowledge/graph");
  const id = cards.find((c) => c.title === "PCl₅").id;
  assert.ok(cards.find((c) => c.title === "磷").branches.some((b) => b.card_ids.includes(id)));

  await drop("经典化合物");
  await dialog.getByText("删除分支「经典化合物」").waitFor();
  await page.keyboard.press("Escape");
});

test("a card above can be taken out without deleting either card", async () => {
  await openAt("氮族");
  const linked = async () => {
    const { cards } = await app.get("/api/knowledge/graph");
    const id = cards.find((c) => c.title === "氮族").id;
    const upper = cards.find((c) => c.title === "主族元素");
    return upper.branches.some((b) => b.card_ids.includes(id));
  };
  const menu = () => canvas().getByRole("button", { name: "管理「主族元素」", exact: true });
  const at = await menu().boundingBox();
  await page.mouse.move(at.x + 5, at.y + at.height / 2);
  await page.mouse.down();
  await page.locator(".kg-trash").waitFor();
  const bin = await page.locator(".kg-trash").boundingBox();
  await page.mouse.move(bin.x + 40, bin.y + 40, { steps: 6 });
  await page.mouse.up();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("「氮族」不再放在「主族元素」的「族」里").waitFor();
  await shot("20-trash-upper");
  assert.equal(await linked(), true);
  await dialog.getByRole("button", { name: "取消" }).click();

  await menu().click();
  await page.getByRole("menuitem", { name: "从这里移出「氮族」" }).click();
  await node("主族元素").waitFor({ state: "detached" });
  assert.equal(await linked(), false);
  await heading("氮族").waitFor();
  await showAll();
  await row("主族元素").waitFor();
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
  const area = await canvas().boundingBox();
  assert.ok(frame.x >= area.x && frame.x + frame.width <= area.x + area.width);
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

test("positions and settings saved before the map became a framework still apply", async () => {
  await app.post("/api/knowledge/sample");
  const { cards } = await app.get("/api/knowledge/graph");
  const topic = cards.find((c) => c.title === "氮族");
  const branch = topic.branches.find((b) => b.title === "元素");
  // The node path, the storage keys and their values are written as earlier versions did.
  await app.put(`/api/knowledge/cards/${topic.id}/positions`, {
    node_key: `root/${branch.id}`,
    dx: -420,
    dy: 180,
    side: "left",
  });
  await openPage();
  await page.evaluate((id) => {
    localStorage.setItem("heron.knowledge.lastCard.v1", id);
    localStorage.setItem("heron.knowledge.autoZoom.v1", "off");
    localStorage.setItem("heron.knowledge.outline.v2", JSON.stringify({ view: "all", opened: [], closed: [] }));
  }, topic.id);
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("氮族").waitFor();
  await settle();

  assert.equal(await page.getByRole("switch", { name: /自动缩放/ }).getAttribute("aria-checked"), "false");
  assert.equal(
    await page.getByRole("button", { name: "全部", exact: true }).getAttribute("aria-pressed"),
    "true"
  );
  const [root, moved] = [await box("氮族"), await box("元素")];
  const scale = root.width / 224;
  const offset = (b) => [b.x + b.width / 2 - (root.x + root.width / 2), b.y + b.height / 2 - (root.y + root.height / 2)];
  const [dx, dy] = offset(moved).map((v) => v / scale);
  assert.ok(Math.abs(dy - 180) < 3 && dx < -200, `the branch is where it was left: ${dx}, ${dy}`);
  await page.getByRole("button", { name: "自动整理" }).waitFor();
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
  await canvas().getByRole("button", { name: "展开「磷」" }).click();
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
  const area = await canvas().boundingBox();
  const branch = await node("经典化合物").boundingBox();
  assert.ok(branch.x >= area.x && branch.x + branch.width <= area.x + area.width, "new nodes are visible");
  await shot("5-inline");

  await canvas().getByRole("button", { name: "收起「磷」" }).click();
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
  await canvas().getByRole("button", { name: "展开「导数」" }).click();
  await page.locator('[data-kg-node="联系"]').waitFor();
  await shot("7-calculus");
  await enter("导数").click();
  await heading("导数").waitFor();
  await name("导数").click();
  await reader("导数").locator(".katex-display").waitFor();
  await shot("8-night-reader");
});

test("card reader resize corner and split dialog entrance", async () => {
  await openAt("磷");
  await name("特性").click();
  await name("磷的同素异形体").click();
  const frame = reader("磷的同素异形体");
  await frame.waitFor();

  // Resize corner is present on expanded reader
  const corner = frame.locator(".kg-resize-corner");
  await corner.waitFor();

  // Split dialog entrance opens and closes
  const splitBtn = frame.getByRole("button", { name: "拆分短文" });
  if (await splitBtn.isVisible()) {
    await splitBtn.click();
    await page.locator(".kg-split-dialog").waitFor();
    await page.getByRole("button", { name: "取消" }).click();
    await page.locator(".kg-split-dialog").waitFor({ state: "detached" });
  }
});

test("resizing reader expands content area, reset restores width and height, and center card leaves left branches unoccluded", async () => {
  await openAt("氮族");
  // Turn off autoZoom so we can verify raw pixel expansion & reset
  await page.getByRole("switch", { name: /自动缩放/ }).click();
  await name("特性").click();
  await settle();

  // Open center card and confirm left-side branch is never occluded
  const leftBranch = node("元素");
  await name("氮族").click();
  const rootFrame = reader("氮族");
  await rootFrame.waitFor();
  await settle();
  const rootBox = await rootFrame.boundingBox();
  const leftBox = await leftBranch.boundingBox();
  assert.ok(
    leftBox.x + leftBox.width <= rootBox.x + 2,
    `left branch occluded by center card: leftRight=${leftBox.x + leftBox.width}, rootLeft=${rootBox.x}`
  );

  // Measure initial reader and body dimensions
  const initFrame = await rootFrame.boundingBox();
  const initBody = await rootFrame.locator(".kg-reader-body").boundingBox();
  const corner = rootFrame.locator(".kg-resize-corner");
  const cBox = await corner.boundingBox();
  assert.ok(cBox.width >= 24 && cBox.height >= 24, `expected resize corner >= 24x24, got ${cBox.width}x${cBox.height}`);

  // Drag corner to enlarge both width and height
  await page.mouse.move(cBox.x + cBox.width - 4, cBox.y + cBox.height - 4);
  await page.mouse.down();
  await page.mouse.move(cBox.x + cBox.width + 120, cBox.y + cBox.height + 160, { steps: 6 });
  await page.mouse.up();
  await settle();

  const grownFrame = await rootFrame.boundingBox();
  const grownBody = await rootFrame.locator(".kg-reader-body").boundingBox();
  assert.ok(grownFrame.width > initFrame.width + 60, `width should grow: ${initFrame.width} -> ${grownFrame.width}`);
  assert.ok(grownBody.height > initBody.height + 80, `body should fill grown height: ${initBody.height} -> ${grownBody.height}`);

  // Reset button restores both width and height
  await rootFrame.getByRole("button", { name: "复原尺寸" }).click();
  await settle();
  const resetFrame = await rootFrame.boundingBox();
  assert.ok(Math.abs(resetFrame.width - initFrame.width) < 4, `width should reset: ${initFrame.width} vs ${resetFrame.width}`);
  assert.ok(Math.abs(resetFrame.height - initFrame.height) < 4, `height should reset: ${initFrame.height} vs ${resetFrame.height}`);
});

