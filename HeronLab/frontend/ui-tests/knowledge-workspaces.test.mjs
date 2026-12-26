import assert from "node:assert/strict";
import { test } from "node:test";
import {
  app,
  page,
  node,
  heading,
  canvas,
  row,
  settle,
  openPage,
  openRowMenu,
  goTo,
  useApp,
} from "./knowledge-shared.mjs";

useApp();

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

test("drilldown workspace creation and switching do not jump the canvas", async () => {
  const first = await app.post("/api/knowledge/cards", { title: "氮气" });
  const wsDefaultId = first.cards[0].workspace_id;
  await app.post("/api/knowledge/cards", { title: "硝酸", workspace_id: wsDefaultId });
  await openPage();
  await heading("氮气").waitFor();

  // Navigate back to All Workspaces and create a second workspace
  await page.getByRole("button", { name: /所有工作区/ }).click();
  await page.getByRole("button", { name: "新建工作区" }).click();
  const wsDialog = page.getByRole("dialog");
  await wsDialog.getByLabel("工作区名称").fill("有机化学");
  await wsDialog.getByLabel("科目").fill("化学");
  await wsDialog.getByRole("button", { name: "确认", exact: true }).click();
  await wsDialog.waitFor({ state: "detached" });

  // Canvas center card must remain unchanged after creating/drilling into 有机化学
  await heading("氮气").waitFor();
  await page.getByText("没有符合条件的卡片。").waitFor();

  // Create a card inside 有机化学 via sidebar '+' button
  await page.getByRole("button", { name: "新建卡片" }).click();
  const cardDialog = page.getByRole("dialog");
  await cardDialog.getByLabel("卡片名称").fill("苯");
  await cardDialog.getByRole("button", { name: "保存", exact: true }).click();
  await cardDialog.waitFor({ state: "detached" });

  // Verify card belongs to 有机化学
  const graph = await app.get("/api/knowledge/graph");
  const organicWs = graph.workspaces.find((w) => w.title === "有机化学");
  const benzene = graph.cards.find((c) => c.title === "苯");
  assert.ok(organicWs, "expected 有机化学 workspace");
  assert.equal(benzene.workspace_id, organicWs.id);

  // Switch canvas center to 氮气, then switch sidebar to 有机化学 and verify canvas does not jump
  await page.getByRole("button", { name: /所有工作区/ }).click();
  await page.locator(".dir-sidebar .side-row", { hasText: "默认工作区" }).locator(".side-row-main").click();
  await row("氮气").locator(".side-row-main").first().click();
  await heading("氮气").waitFor();

  await page.getByRole("button", { name: /所有工作区/ }).click();
  await page.locator(".dir-sidebar .side-row", { hasText: "有机化学" }).locator(".side-row-main").click();
  await row("苯").waitFor();
  // Right canvas MUST still show 氮气
  assert.equal(await heading("氮气").isVisible(), true);
  assert.equal(await page.locator(".kg-node--root", { hasText: "氮气" }).count(), 1);
});

test("nested sidebar persists mode, allows multi-expand without jumping canvas, and double-click toggles", async () => {
  await app.post("/api/knowledge/cards", { title: "氨气" });
  const physChem = await app.post("/api/knowledge/workspaces", { title: "物理化学" });
  await app.post("/api/knowledge/cards", { title: "熵", workspace_id: physChem.id });

  await openPage();
  // Switch to nested mode
  await page.getByRole("button", { name: "单树嵌套式", exact: true }).click();
  await page.locator('[data-outline-workspace="默认工作区"]').waitFor();
  await page.locator('[data-outline-workspace="物理化学"]').waitFor();
  // Both workspaces open simultaneously
  await row("氨气").waitFor();
  await row("熵").waitFor();
  await goTo("氨气");

  // Persistence across reload
  await page.reload();
  await page.locator('[data-rail-tab-id="knowledge"]').click();
  await heading("氨气").waitFor();
  assert.equal(
    await page.getByRole("button", { name: "单树嵌套式", exact: true }).getAttribute("aria-pressed"),
    "true"
  );

  // Double-clicking a workspace toggles it closed and back open without jumping canvas
  const physHeader = page.locator('[data-outline-workspace="物理化学"]');
  await physHeader.dblclick();
  await row("熵").waitFor({ state: "detached" });
  await heading("氨气").waitFor();

  await physHeader.dblclick();
  await row("熵").waitFor();
  await heading("氨气").waitFor();
});

test("cross-workspace drag shows gray eyebrow, connects directly as related, same-workspace pops choice, and move card updates workspace", async () => {
  const rA = await app.post("/api/knowledge/cards", { title: "磷化氢" });
  const wsDefaultId = rA.cards[0].workspace_id;
  await app.post("/api/knowledge/cards", { title: "氯气", workspace_id: wsDefaultId });
  const analytical = await app.post("/api/knowledge/workspaces", { title: "分析化学" });
  await app.post("/api/knowledge/cards", { title: "滴定", workspace_id: analytical.id });

  await openPage();
  // Ensure nested mode is active (localStorage starts fresh in new browser context)
  const nestedBtn = page.getByRole("button", { name: "单树嵌套式", exact: true });
  if ((await nestedBtn.getAttribute("aria-pressed")) !== "true") {
    await nestedBtn.click();
  }
  await row("磷化氢").waitFor();
  await row("氯气").waitFor();
  await row("滴定").waitFor();
  await goTo("磷化氢");
  await settle();

  const cv = await canvas().boundingBox();

  // 1. Cross-workspace drag onto blank canvas -> temp card with gray eyebrow
  await dragFromOutlineTo("滴定", { x: cv.x + cv.width - 150, y: cv.y + 120 });
  const tempTitration = canvas().locator('.kg-node--temp[data-kg-node="滴定"]');
  await tempTitration.waitFor();
  assert.equal((await tempTitration.locator(".kg-node-eyebrow").innerText()).trim(), "分析化学");

  // 2. Cross-workspace 4-edge port connect -> direct dashed related link, NO popover
  await dragPortTo("磷化氢", "right", tempTitration);
  const pop = page.locator(".kg-connect-popover");
  assert.equal(await pop.count(), 0, "cross-workspace connect must not open ConnectPopover");
  await tempTitration.waitFor({ state: "detached" });

  let graph = await app.get("/api/knowledge/graph");
  const phosphine = graph.cards.find((c) => c.title === "磷化氢");
  const titration = graph.cards.find((c) => c.title === "滴定");
  assert.ok(
    phosphine.branches.some((b) => b.kind === "related" && b.card_ids.includes(titration.id)),
    "expected related branch link from 磷化氢 to 滴定"
  );
  // Linked card on canvas displays gray eyebrow with workspace name
  const linkedTitration = node("滴定").first();
  await linkedTitration.waitFor();
  assert.equal((await linkedTitration.locator(".kg-node-eyebrow").innerText()).trim(), "分析化学");

  // 3. Same-workspace 4-edge port connect -> opens two-choice ConnectPopover
  await dragFromOutlineTo("氯气", { x: cv.x + cv.width - 150, y: cv.y + 260 });
  const tempChlorine = canvas().locator('.kg-node--temp[data-kg-node="氯气"]');
  await tempChlorine.waitFor();
  assert.equal(await tempChlorine.locator(".kg-node-eyebrow").count(), 0);
  await dragPortTo("磷化氢", "right", tempChlorine);
  await pop.waitFor();
  await page.keyboard.press("Escape");
  await pop.waitFor({ state: "detached" });

  // 4. Move card across workspaces via row menu
  await openRowMenu("氯气");
  await page.getByRole("menuitem", { name: "移入工作区…" }).click();
  const moveDialog = page.getByRole("dialog");
  await moveDialog.getByRole("button", { name: "工作区", exact: true }).click();
  await page.getByRole("option", { name: "分析化学", exact: true }).click();
  await moveDialog.getByRole("button", { name: "确认", exact: true }).click();
  await moveDialog.waitFor({ state: "detached" });
  await settle();

  graph = await app.get("/api/knowledge/graph");
  const chlorine = graph.cards.find((c) => c.title === "氯气");
  assert.equal(chlorine.workspace_id, analytical.id);
});
