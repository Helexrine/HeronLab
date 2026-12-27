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
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("氨");
  await row("氨").first().waitFor();
  const refBox = await refBranch.boundingBox();
  await dragFromOutlineTo("氨", { x: refBox.x + refBox.width / 2, y: refBox.y + refBox.height / 2 });
  await search.fill("");
  await node("氨").waitFor();
  let phosphorus = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "磷");
  let ammonia = (await app.get("/api/knowledge/graph")).cards.find((c) => c.title === "氨");
  assert.ok(phosphorus.branches.find((b) => b.title === "参考").card_ids.includes(ammonia.id));

  // 2) Drag from outline to blank canvas -> temp card -> drag temp card onto branch box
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
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("氨");
  await row("氨").first().waitFor();
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("氨", { x: cv.x + cv.width - 140, y: cv.y + 120 });
  await search.fill("");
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

  // Connect port -> temp card -> choose "设为下级（放入分支）"
  await search.fill("微积分");
  await row("微积分").first().waitFor();
  await dragFromOutlineTo("微积分", { x: cv.x + cv.width - 140, y: cv.y + 240 });
  await search.fill("");
  const tempCalc = canvas().locator('.kg-node--temp[data-kg-node="微积分"]');
  await tempCalc.waitFor();
  await dragPortTo("氮族", "right", tempCalc);
  await pop.waitFor();
  await pop.getByRole("menuitem", { name: "设为下级（放入分支）" }).click();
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

test("square ports, 3-choice set parent enters target focusing temp card, and parent arrow links back", async () => {
  const createdB = await app.post("/api/knowledge/cards", { title: "动量" });
  const wsId = createdB.cards.find((c) => c.title === "动量").workspace_id;
  const createdC = await app.post("/api/knowledge/cards", { title: "力学", workspace_id: wsId });
  const cId = createdC.cards.find((c) => c.title === "力学").id;
  await app.post(`/api/knowledge/cards/${cId}/branches`, { title: "核心概念", kind: "child" });

  await openAt("动量");
  // Ports are crisp right-angled squares
  const portRadius = await node("动量")
    .locator(".kg-port")
    .first()
    .evaluate((el) => getComputedStyle(el).borderRadius);
  assert.equal(portRadius, "0px");

  // Search for 力学 and drag to blank canvas as temp card
  await showAll();
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("力学", { x: cv.x + cv.width - 140, y: cv.y + 140 });
  const tempC = canvas().locator('.kg-node--temp[data-kg-node="力学"]');
  await tempC.waitFor();

  // Connect port -> temp C -> choose "设为上级"
  await dragPortTo("动量", "right", tempC);
  const pop = page.locator(".kg-connect-popover");
  await pop.waitFor();
  await pop.getByRole("menuitem", { name: "设为上级" }).click();

  // Transitions into 力学 with temp card 动量 placed and focused
  await heading("力学").waitFor();
  const tempB = canvas().locator('.kg-node--temp[data-kg-node="动量"]');
  await tempB.waitFor();
  await settle();
  const tempBox = await tempB.boundingBox();
  const branchBox = await node("核心概念").boundingBox();
  await page.mouse.move(tempBox.x + tempBox.width / 2, tempBox.y + tempBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(branchBox.x + branchBox.width / 2, branchBox.y + branchBox.height / 2, { steps: 10 });
  await page.mouse.up();
  await settle();

  await tempB.waitFor({ state: "detached" });
  await node("动量").waitFor();

  // Return to 动量 and verify parent arrow link C <- B
  await page.getByRole("button", { name: "返回「动量」" }).click();
  await heading("动量").waitFor();
  await node("力学").waitFor();
  const parentLink = canvas().locator('path[data-link-kind="parent"]');
  assert.equal(await parentLink.count(), 1);
  assert.equal(await parentLink.getAttribute("marker-end"), "url(#kg-parent-arrow)");
});

test("trackpad two-finger pan translates canvas while pinch zooms", async () => {
  await openAt("氮族");
  await settle();
  const before = await box("元素");

  // Trackpad two-finger pan: pixel delta with small/non-zero deltaX
  await canvas().dispatchEvent("wheel", {
    deltaMode: 0,
    deltaX: 60,
    deltaY: 40,
    ctrlKey: false,
    bubbles: true,
    cancelable: true,
  });
  await settle();
  const panned = await box("元素");
  assert.ok(Math.abs(panned.x - before.x + 60) < 3, `expected pan x by -60, got ${panned.x - before.x}`);
  assert.ok(Math.abs(panned.y - before.y + 40) < 3, `expected pan y by -40, got ${panned.y - before.y}`);
  assert.ok(Math.abs(panned.width - before.width) < 1, "pan should not change scale");

  // Trackpad pinch zoom: ctrlKey wheel
  await canvas().dispatchEvent("wheel", {
    deltaMode: 0,
    deltaX: 0,
    deltaY: -25,
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
  });
  await settle();
  const zoomed = await box("元素");
  assert.ok(zoomed.width > panned.width * 1.1, `expected pinch zoom in: ${panned.width} -> ${zoomed.width}`);
});

test("symmetric direct related links work from temp card to center, snap on 3 sides, and toggle via settings", async () => {
  const createdA = await app.post("/api/knowledge/cards", { title: "中心卡甲" });
  const wsId = createdA.cards.find((c) => c.title === "中心卡甲").workspace_id;
  await app.post("/api/knowledge/cards", { title: "相关卡乙", workspace_id: wsId });

  await openAt("中心卡甲");
  await showAll();
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("相关卡乙");
  await row("相关卡乙").first().waitFor();
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("相关卡乙", { x: cv.x + cv.width - 150, y: cv.y + 180 });
  await search.fill("");

  const tempRel = canvas().locator('.kg-node--temp[data-kg-node="相关卡乙"]');
  await tempRel.waitFor();

  // Drag wire FROM temp card TO center card -> choose "拉虚线关联"
  await dragPortTo("相关卡乙", "left", node("中心卡甲").first());
  const pop = page.locator(".kg-connect-popover");
  await pop.waitFor();
  await pop.getByRole("menuitem", { name: "拉虚线关联" }).click();
  await pop.waitFor({ state: "detached" });
  await settle();

  // Temp card is dismissed and replaced by direct dashed card
  await tempRel.waitFor({ state: "detached" });
  const directCard = node("相关卡乙").first();
  await directCard.waitFor();
  assert.equal(await canvas().locator('path[data-link-kind="related"]').count(), 1);

  // Drag direct related card to left side -> triggers green 3-way snap overlay and keeps side on auto-arrange
  const handle = canvas().getByRole("button", { name: "管理「相关卡乙」", exact: true });
  const hBox = await handle.boundingBox();
  await page.mouse.move(hBox.x + hBox.width / 2, hBox.y + hBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(cv.x + 120, cv.y + cv.height / 2, { steps: 8 });
  assert.equal(await canvas().locator('[data-snap-kind="branch"]').count(), 1);
  await page.mouse.up();
  await settle();
  assert.ok((await box("相关卡乙")).x < (await box("中心卡甲")).x);

  await page.getByRole("button", { name: "自动整理" }).click();
  await settle();
  assert.ok((await box("相关卡乙")).x < (await box("中心卡甲")).x, "auto-arrange keeps snapped side for direct related card");

  // Entering the other card shows the symmetric dashed link back
  await enter("相关卡乙").click();
  await heading("相关卡乙").waitFor();
  await settle();
  await node("中心卡甲").waitFor();
  assert.equal(await canvas().locator('path[data-link-kind="related"]').count(), 1);

  // Switching display mode to "branch" groups related cards into a branch box
  await app.put("/api/knowledge/mapping/settings", { related_display_mode: "branch" });
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("相关卡乙").waitFor();
  await settle();
  await node("关联自").waitFor();

  // Restore default auto mode
  await app.put("/api/knowledge/mapping/settings", { related_display_mode: "auto" });
});

test("expanded cards hide ports on normal hover, reveal target ports during wire drag, and parent arrow has no stroke halo", async () => {
  await openAt("氮族");
  await settle();

  // Verify parent arrow path has no stroke (prevents ugly gray ring around arrowhead)
  const arrowStroke = await page.locator("#kg-parent-arrow path").evaluate((el) => getComputedStyle(el).stroke);
  assert.equal(arrowStroke, "none");

  // Open center card and hover directly -> ports remain hidden
  await name("氮族").click();
  const openNode = canvas().locator(".kg-node--open").first();
  await openNode.waitFor();
  await settle();
  await openNode.hover();
  const hoverOpacity = await openNode.locator(".kg-port").first().evaluate((el) => getComputedStyle(el).opacity);
  assert.equal(hoverOpacity, "0");

  // Drag a floating card and pull a wire onto the open card -> all 4 ports appear
  await showAll();
  const search = page.getByLabel("搜索名称或别名");
  await search.fill("微积分");
  await row("微积分").first().waitFor();
  const cv = await canvas().boundingBox();
  await dragFromOutlineTo("微积分", { x: cv.x + cv.width - 130, y: cv.y + 120 });
  await search.fill("");
  const tempCalc = canvas().locator('.kg-node--temp[data-kg-node="微积分"]');
  await tempCalc.waitFor();

  await tempCalc.hover();
  const pBox = await tempCalc.locator('[data-kg-port="left"]').boundingBox();
  const oBox = await openNode.boundingBox();
  await page.mouse.move(pBox.x + pBox.width / 2, pBox.y + pBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(oBox.x + oBox.width / 2, oBox.y + oBox.height / 2, { steps: 10 });

  const duringOpacity = await openNode.locator(".kg-port").first().evaluate((el) => getComputedStyle(el).opacity);
  assert.equal(duringOpacity, "1");
  assert.equal(await openNode.locator(".kg-port.is-snapped").count(), 1);
  await page.keyboard.press("Escape");
  await page.mouse.up();
});

