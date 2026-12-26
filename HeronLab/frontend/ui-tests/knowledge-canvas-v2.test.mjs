import assert from "node:assert/strict";
import { test } from "node:test";
import {
  app,
  page,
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
  openAt,
  useApp,
} from "./knowledge-shared.mjs";

useApp();

async function openNodeMenu(title, item) {
  await canvas().getByRole("button", { name: `管理「${title}」`, exact: true }).click();
  await page.getByRole("menuitem", { name: item }).click();
}

async function dragFromOutlineTo(title, target) {
  await row(title).first().scrollIntoViewIfNeeded();
  const a = await row(title).first().locator(".side-row-main, .side-group-toggle").boundingBox();
  await page.mouse.move(a.x + 20, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(target.x, target.y, { steps: 10 });
  await page.mouse.up();
  await settle();
}

async function dragPortTo(sourceTitle, portSide, targetLocator) {
  const src = node(sourceTitle).first();
  await src.hover();
  const portBox = await src.locator(`[data-kg-port="${portSide}"]`).boundingBox();
  const dstBox = await targetLocator.boundingBox();
  await page.mouse.move(portBox.x + portBox.width / 2, portBox.y + portBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(dstBox.x + dstBox.width / 2, dstBox.y + dstBox.height / 2, { steps: 10 });
  await page.mouse.up();
  await settle();
}

test("empty branch can be created, renamed, switched to related, and reordered", async () => {
  await openAt("磷");
  await openNodeMenu("磷", "新建分支…");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("分支名称").fill("实验占位");
  await dialog.getByRole("button", { name: "新建分支", exact: true }).click();
  await dialog.waitFor({ state: "detached" });

  const emptyNode = node("实验占位");
  await emptyNode.waitFor();
  assert.equal(await emptyNode.getAttribute("data-empty"), "true");

  // Rename
  await openNodeMenu("实验占位", "重命名分支");
  await dialog.getByLabel("分支名称").fill("观察笔记");
  await dialog.getByRole("button", { name: "保存" }).click();
  await dialog.waitFor({ state: "detached" });
  await node("观察笔记").waitFor();

  // Switch child -> related
  await openNodeMenu("观察笔记", "改为关联分支");
  await settle();
  assert.equal(await node("观察笔记").getAttribute("data-branch-kind"), "related");
  const relKey = await node("观察笔记").getAttribute("data-kg-key");
  const linkPath = page.locator(`.kg-links path[data-link-kind="related"].kg-link--related`);
  assert.ok((await linkPath.count()) >= 1, `Expected dashed related link for ${relKey}`);

  // Reorder branch earlier
  const beforeOrder = (await app.get("/api/knowledge/graph")).cards
    .find((c) => c.title === "磷")
    .branches.map((b) => b.title);
  assert.equal(beforeOrder[beforeOrder.length - 1], "观察笔记");
  await openNodeMenu("观察笔记", "分支前移");
  await settle();
  const afterOrder = (await app.get("/api/knowledge/graph")).cards
    .find((c) => c.title === "磷")
    .branches.map((b) => b.title);
  assert.equal(afterOrder[afterOrder.length - 2], "观察笔记");
});

test("dragging from outline to blank canvas makes a temp card that moves, reads, and clears on switch", async () => {
  await openAt("氮族");
  await showAll();
  const cv = await canvas().boundingBox();
  const blank = { x: cv.x + cv.width - 140, y: cv.y + 110 };
  await dragFromOutlineTo("微积分", blank);

  const temp = canvas().locator('.kg-node--temp[data-kg-node="微积分"]');
  await temp.waitFor();

  // Not saved in backend graph branches
  const nitrogen = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "氮族");
  const calc = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "微积分");
  assert.ok(!nitrogen.branches.some((b) => b.card_ids.includes(calc.id)));

  // Move temp card
  const before = await temp.boundingBox();
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
  await page.mouse.down();
  await page.mouse.move(before.x + before.width / 2 - 80, before.y + before.height / 2 + 60, { steps: 6 });
  await page.mouse.up();
  await settle();
  const after = await temp.boundingBox();
  assert.ok(Math.abs(after.x - before.x) > 40, `Expected temp card to move horizontally: ${before.x} -> ${after.x}`);

  // Click to read, then close; temp card remains
  await temp.locator(".kg-node-name").click();
  await reader("微积分").waitFor();
  await reader("微积分").getByRole("button", { name: "关闭" }).click();
  await temp.waitFor();

  // Switch center card -> temp card clears while real card remains in DB
  await name("元素").click();
  await enter("磷").click();
  await heading("磷").waitFor();
  await settle();
  assert.equal(await canvas().locator(".kg-node--temp").count(), 0);
  const stillThere = (await app.get("/api/knowledge/graph")).cards.some((c) => c.title === "微积分");
  assert.ok(stillThere);
});

test("dragging from outline and from temp card into empty branch box adds cards", async () => {
  await openAt("磷");
  await openNodeMenu("磷", "新建分支…");
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("分支名称").fill("参考");
  await dialog.getByRole("button", { name: "新建分支", exact: true }).click();
  await dialog.waitFor({ state: "detached" });

  const refBranch = node("参考");
  await refBranch.waitFor();
  assert.equal(await refBranch.getAttribute("data-empty"), "true");

  // 1) Drag directly from outline onto empty branch box
  await showAll();
  const refBox = await refBranch.boundingBox();
  await dragFromOutlineTo("氨", { x: refBox.x + refBox.width / 2, y: refBox.y + refBox.height / 2 });
  await node("氨").waitFor();
  let phosphorus = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "磷");
  let ammonia = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "氨");
  assert.ok(phosphorus.branches.find((b) => b.title === "参考").card_ids.includes(ammonia.id));

  // 2) Drag from outline to blank canvas -> temp card -> drag temp card onto branch box
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("硝酸");
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("硝酸", { x: cv.x + cv.width - 140, y: cv.y + 110 });
  await search.fill("");
  const temp = canvas().locator('.kg-node--temp[data-kg-node="硝酸"]');
  await temp.waitFor();

  const tempBox = await temp.boundingBox();
  const refBox2 = await node("参考").boundingBox();
  await page.mouse.move(tempBox.x + tempBox.width / 2, tempBox.y + tempBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(refBox2.x + refBox2.width / 2, refBox2.y + refBox2.height / 2, { steps: 10 });
  await page.mouse.up();
  await settle();

  await temp.waitFor({ state: "detached" });
  await node("硝酸").waitFor();
  phosphorus = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "磷");
  const acid = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "硝酸");
  assert.ok(phosphorus.branches.find((b) => b.title === "参考").card_ids.includes(acid.id));
});

test("4-edge ports appear on cards only and create related or new child branches", async () => {
  await openAt("氮族");
  assert.equal(await node("氮族").locator(".kg-port").count(), 4);
  assert.equal(await node("元素").locator(".kg-port").count(), 0);

  await showAll();
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("氨", { x: cv.x + cv.width - 140, y: cv.y + 120 });
  const tempAmmonia = canvas().locator('.kg-node--temp[data-kg-node="氨"]');
  await tempAmmonia.waitFor();

  // Connect port -> temp card -> choose "拉虚线关联"
  await dragPortTo("氮族", "right", tempAmmonia);
  const pop = page.locator(".kg-connect-popover");
  await pop.waitFor();
  await pop.getByRole("menuitem", { name: "拉虚线关联" }).click();
  await pop.waitFor({ state: "detached" });
  await settle();

  await tempAmmonia.waitFor({ state: "detached" });
  let cards = (await app.get("/api/knowledge/graph")).cards;
  let nitrogen = cards.find((c) => c.title === "氮族");
  const ammonia = cards.find((c) => c.title === "氨");
  assert.ok(
    nitrogen.branches.some((b) => b.kind === "related" && b.card_ids.includes(ammonia.id)),
    "Expected ammonia in a related branch of 氮族"
  );

  // Connect port -> temp card -> choose "新建下级分支并放入"
  await dragFromOutlineTo("微积分", { x: cv.x + cv.width - 140, y: cv.y + 240 });
  const tempCalc = canvas().locator('.kg-node--temp[data-kg-node="微积分"]');
  await tempCalc.waitFor();
  await dragPortTo("氮族", "right", tempCalc);
  await pop.waitFor();
  await pop.getByRole("menuitem", { name: "新建下级分支并放入" }).click();
  await pop.getByLabel("分支名称").fill("拓展");
  await pop.getByRole("button", { name: "创建并放入" }).click();
  await pop.waitFor({ state: "detached" });
  await settle();

  await tempCalc.waitFor({ state: "detached" });
  cards = (await app.get("/api/knowledge/graph")).cards;
  nitrogen = cards.find((c) => c.title === "氮族");
  const calc = cards.find((c) => c.title === "微积分");
  const extBranch = nitrogen.branches.find((b) => b.title === "拓展");
  assert.ok(extBranch && extBranch.kind === "child" && extBranch.card_ids.includes(calc.id));
  await node("拓展").waitFor();
});
