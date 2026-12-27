import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";
import { attachSyllabusPdf, createSyllabus, seedSyllabus } from "./syllabus-seed.mjs";

let app;
let page;
let syllabus;

before(async () => {
  app = await startApp();
  // Created first, so the one the tests work with is listed and opened first.
  await createSyllabus(app, "AQA Physics", [["P", "Physics"]], [["P", "1", "Waves", "1.1", "Progressive waves"]]);
  syllabus = await seedSyllabus(app);
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const node = (title) => page.locator(`[data-kg-node="${title}"]`);
const name = (title) => node(title).locator(".kg-node-name");
const row = (title) => page.locator(`[data-outline-card="${title}"]`);
const button = (label) => page.getByRole("button", { name: label, exact: true });
const enter = (title) => page.locator(".kg-canvas").getByRole("button", { name: `进入「${title}」`, exact: true });
const summary = () => page.locator(".syl-map-summary");
const settle = () => page.waitForTimeout(450);
const world = () => page.locator(".kg-world").getAttribute("style");

const MAIN = "Edexcel A Level Mathematics";
const PURE = "Pure · Pure Mathematics";
const TOPIC = "7 Differentiation";

async function open(options) {
  page = await app.openTab("syllabus", options);
  await ensureMain();
  await node(PURE).waitFor();
}

/** Syllabuses saved within the same second may be listed in either order. */
async function ensureMain() {
  await page.locator(".kg-canvas").waitFor();
  if ((await page.getByRole("heading", { name: MAIN, exact: true }).count()) === 0) await choose(MAIN);
}

async function reload() {
  await page.reload();
  await page.locator('[data-rail-tab-id="syllabus"]').click();
}

async function choose(title) {
  await button("所有考纲").click();
  await page.locator(".dir-sidebar").getByText(title, { exact: true }).click();
  await page.locator(".kg-outline").waitFor();
}

async function openTopic() {
  await open();
  await enter(PURE).click();
  await enter(TOPIC).click();
  await node("7.1 First principles").waitFor();
  await settle();
}

test("the points open as a map with its outline, going down to a topic and back", async () => {
  await open();
  assert.equal(await page.getByRole("tab", { name: "考点" }).getAttribute("aria-selected"), "true");
  assert.match(await summary().innerText(), /本考纲 10 个考点：3 个有已确认的材料，3 个只有待确认的，4 个没有材料/);
  assert.equal(await node(PURE).locator("small").innerText(), "9 个考点 · 3 个空缺");
  await enter(PURE).click();
  await enter(TOPIC).click();
  await node("7.1 First principles").waitFor();
  assert.match(await summary().innerText(), /7 Differentiation\s+本主题 7 个考点/);
  const badge = (title) => node(title).locator("small").innerText();
  assert.equal(await badge("7.1 First principles"), "2 本书");
  assert.equal(await badge("7.2 Functions"), "待确认 2");
  assert.equal(await badge("7.3 Tangents and normals"), "1 本书 · 待确认 1");
  assert.equal(await badge("7.6 Forming differential equations"), "没有材料");
  await row("7.1 First principles").waitFor();
  await row(PURE).waitFor();

  await button(`返回「${PURE}」`).click();
  await node(TOPIC).waitFor();
  await button(`返回「${MAIN}」`).click();
  await node(PURE).waitFor();
  assert.equal(await page.locator(".syl-map-summary .page-header-back").count(), 0);

  // Numbers keep the order they were saved in.
  await enter(PURE).click();
  await enter("8 Integration").click();
  const titles = await page.locator(".kg-node--card:not(.kg-node--root):not(.kg-node--parent)").allInnerTexts();
  assert.ok(titles[0].startsWith("8.2 ") && titles[1].startsWith("8.10 "), titles.join(" / "));
});

test("a point opens in the map, and confirming a mapping changes its colour", async () => {
  await openTopic();
  await name("7.5 Implicit functions").click();
  const panel = page.getByRole("region", { name: "7.5 Implicit functions" });
  await panel.getByText("Differentiate simple functions defined implicitly.").waitFor();
  await panel.getByRole("button", { name: "确认" }).first().click();
  await panel.getByText("已确认").waitFor();
  await panel.getByRole("button", { name: "×" }).or(panel.getByRole("button", { name: "关闭" })).click();
  await node("7.5 Implicit functions").locator("small").getByText("1 本书 · 待确认 1").waitFor();
  assert.match(await node("7.5 Implicit functions").getAttribute("class"), /kg-node--good/);
});

test("a heading in the centre does nothing when clicked, and nothing can be changed", async () => {
  await openTopic();
  const before = await world();
  await name(TOPIC).click();
  await settle();
  assert.equal(await page.locator(".kg-reader").count(), 0);
  assert.equal(await world(), before);

  for (const area of [".kg-canvas", ".kg-outline"]) {
    assert.equal(await page.locator(area).getByRole("button", { name: /^管理/ }).count(), 0);
  }
  assert.equal(await page.locator(".kg-outline button[title='添加卡片…']").count(), 0);

  // Dragging a node moves the whole map, never the node alone.
  const gap = async () => {
    const a = await node("7.1 First principles").boundingBox();
    const b = await node("7.2 Functions").boundingBox();
    return [Math.round(b.x - a.x), Math.round(b.y - a.y)];
  };
  const apart = await gap();
  const from = await node("7.1 First principles").boundingBox();
  await page.mouse.move(from.x + 40, from.y + 15);
  await page.mouse.down();
  await page.mouse.move(from.x - 120, from.y - 90, { steps: 8 });
  assert.equal(await page.locator(".kg-trash").count(), 0);
  await page.mouse.up();
  await settle();
  assert.deepEqual(await gap(), apart);
});

test("full screen leaves the map the whole page, and keeps the place and the open point", async () => {
  await openTopic();
  const canvas = page.locator(".kg-canvas");
  const small = await canvas.boundingBox();
  await name("7.2 Functions").click();
  const panel = page.getByRole("region", { name: "7.2 Functions" });
  await panel.waitFor();
  await button("全屏阅读").click();
  await panel.waitFor();
  const large = await canvas.boundingBox();
  assert.ok(large.height > small.height + 80 && large.width >= small.width, JSON.stringify([small, large]));
  assert.ok(large.y + large.height <= 900, "the map ends inside the window");
  assert.equal(await page.getByRole("tab", { name: "考点" }).isVisible(), false);
  assert.equal(await page.getByRole("button", { name: "管理路线" }).isVisible(), false);
  await row("7.1 First principles").waitFor();

  await button("退出全屏").click();
  await page.getByRole("tab", { name: "考点" }).waitFor();
  await panel.waitFor();
});

test("the list is still there, and the choice is remembered", async () => {
  await openTopic();
  await button("列表").click();
  await page.getByPlaceholder("按编号、标题或说明筛选...").waitFor();
  assert.equal(await page.locator(".kg-outline").count(), 0);
  await page.locator(".dir-sidebar").getByText("AQA Physics", { exact: true }).waitFor();

  await reload();
  await page.getByPlaceholder("按编号、标题或说明筛选...").waitFor();
  await button("导图").click();
  await ensureMain();
  // The syllabus opens where it was left.
  await node("7.1 First principles").waitFor();
});

test("each syllabus keeps its place, and another route starts at the top", async () => {
  await openTopic();
  await choose("AQA Physics");
  await node("1 Waves").waitFor();
  await choose(MAIN);
  await node("7.1 First principles").waitFor();

  await app.post(`/api/modules/syllabus/${syllabus.id}/routes`, {
    name: "只考统计",
    part_ids: [syllabus.partIds.get("Stats")],
  });
  await reload();
  await ensureMain();
  await node("7.1 First principles").waitFor();
  await page.locator(".syl-browse-panel .custom-select").first().click();
  await page.getByRole("option", { name: /只考统计/ }).click();
  // Only one part is left, so its topics are right below the syllabus.
  await node("1 Sampling").waitFor();
  assert.equal(await node(TOPIC).count(), 0);
});

test("hundreds of points stay quick to unfold and zoom", async () => {
  const points = [];
  for (let topic = 1; topic <= 8; topic++) {
    for (let n = 1; n <= 45; n++) points.push(["B", `${topic}`, `Topic ${topic}`, `${topic}.${n}`, `Point ${n}`]);
  }
  await createSyllabus(app, "Large syllabus", [["B", "Everything"]], points);
  page = await app.openTab("syllabus");
  await page.locator(".kg-canvas").waitFor();
  await choose("Large syllabus");
  await node("1 Topic 1").waitFor();
  const timed = async (action) => {
    const started = Date.now();
    await action();
    return Date.now() - started;
  };
  const unfold = await timed(async () => {
    for (const topic of [1, 2, 3, 4]) {
      await node(`${topic} Topic ${topic}`).getByRole("button", { name: `展开「${topic} Topic ${topic}」` }).click();
      await node(`${topic} Topic ${topic}`).waitFor();
      await button("看全图").click();
    }
  });
  const zoom = await timed(async () => {
    for (let i = 0; i < 6; i++) await button("放大").click();
  });
  console.log(`# unfolding four topics ${unfold} ms, six zoom steps ${zoom} ms`);
  assert.ok(unfold < 8000 && zoom < 4000, `unfold ${unfold} ms, zoom ${zoom} ms`);
});

test("syllabus PDF page opens as a sidecar card in map view and defaults to PDF in preview modal", async () => {
  const syl = await createSyllabus(
    app,
    "PDF Spec",
    [["P", "Core"]],
    [["P", "1", "Algebra", "1.1", "Quadratics", { description: "Solve quadratic equations.", pdf_pages: [1] }]]
  );
  await app.put(`/api/modules/syllabus/${syl.id}/parts`, {
    parts: [
      {
        id: syl.partIds.get("P"),
        part_code: "P",
        title: "Core",
        page_ranges: [{ start_pdf_page: 1, end_pdf_page: 2, role: "content" }],
        sort_order: 0,
      },
    ],
  });
  attachSyllabusPdf(app, syl.id);

  page = await app.openTab("syllabus");
  await page.locator(".kg-canvas").waitFor();
  await choose("PDF Spec");
  await node("1 Algebra").waitFor();
  await enter("1 Algebra").click();
  await node("1.1 Quadratics").waitFor();
  await settle();

  // Open point and click PDF page button -> opens sidecar PDF page card beside the point
  await name("1.1 Quadratics").click();
  const panel = page.getByRole("region", { name: "1.1 Quadratics" });
  await panel.waitFor();
  await panel.locator(".syl-point-pages").getByRole("button", { name: "1" }).click();
  const sidecar = page.locator(".kg-page-card");
  await sidecar.waitFor();
  await sidecar.locator("img").waitFor();
  assert.match(await sidecar.locator(".kg-page-card-no").innerText(), /p\.1\s*\/\s*2/);

  // Flip to page 2
  await sidecar.getByRole("button", { name: "next page" }).click();
  await sidecar.locator(".kg-page-card-no", { hasText: "p.2" }).waitFor();

  // Switch to maintain view -> click "预览" -> modal opens in "原页" mode with "提取文字" toggle
  await button("编辑 / 维护").click();
  await button("预览").click();
  const modal = page.getByRole("dialog");
  await modal.waitFor();
  assert.equal(await modal.getByRole("tab", { name: "原页" }).getAttribute("aria-selected"), "true");
  await modal.locator(".page-image-sheet img").waitFor();
  await modal.getByRole("tab", { name: "提取文字" }).click();
  assert.equal(await modal.getByRole("tab", { name: "提取文字" }).getAttribute("aria-selected"), "true");
  await modal.getByText("Extracted text page 1").waitFor();
  await page.keyboard.press("Escape");
  await modal.waitFor({ state: "detached" });
});

