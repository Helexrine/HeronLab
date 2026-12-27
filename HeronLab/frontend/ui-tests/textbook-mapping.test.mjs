// From a digitized book to card text, against a scripted model: no GPU, network or real model.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, startApp, startFakeModel } from "./harness.mjs";

const BOOK = `<a id="p0513"></a>

## 15.5 Hydrides

Thermal stability falls from NH3 to BiH3.

<a id="p0514"></a>

The rate of inversion of NH3 is of the order of 109 s-1. NH3 is trigonal pyramidal.
Tetraf1uoride melts at 175 K.

## 15.6 Nitrides

Nitrides are many.
`;

const ANSWERS = [
  [
    "list of self-contained items",
    {
      items: [
        { kind: "fact", text: "Thermal stability falls from NH3 to BiH3.", page: 513 },
        { kind: "data", text: "The rate of inversion of NH3 is of the order of 109 s-1.", page: 514 },
        { kind: "fact", text: "NH3 is trigonal pyramidal.", page: 514 },
        { kind: "other", text: "Tetraf1uoride melts at 157 K.", page: 514 },
      ],
      suspects: [
        { from: "109 s-1", to: "10^9 s-1", page: 514, confident: true, reason: "丢了上标" },
        { from: "Tetraf1uoride", to: "Tetrafluoride", page: 514, confident: false, reason: "l 读成 1" },
      ],
    },
  ],
  [
    "plan knowledge cards",
    {
      cards: [
        { title: "Group 15 hydrides", parent: null, items: [1], covers: "trends" },
        { title: "Ammonia", aliases: ["NH3"], existing: "氨", parent: "Group 15 hydrides", items: [2, 3] },
      ],
      reply: "氨单独建卡。",
    },
  ],
  [
    "Assign every item",
    {
      assignments: [
        { item: 1, cards: ["k1"], confident: true },
        { item: 2, cards: ["k2"], confident: true },
        { item: 3, cards: ["k2"], confident: false },
      ],
      unassigned: [{ item: 4, reason: "可能过时" }],
      duplicates: [{ items: [2, 3], type: "same", confident: true }],
    },
  ],
  [
    "Do not rewrite it",
    {
      edits: [
        {
          after: 1,
          markdown: "**Rate.** $NH_3$ inverts about $10^{9}$ times a second [#2]. It boils at 238.5 K [#2].",
        },
      ],
    },
  ],
  [
    "Write the text of one knowledge card",
    {
      markdown:
        "**Structure.** Thermal stability falls from NH3 to BiH3 [#1]. $NH_3$ inverts about $10^{9}$ times a second [#2]. It boils at 238.5 K [#2].",
    },
  ],
];

let app;
let model;
let page;

before(async () => {
  model = await startFakeModel(ANSWERS);
  app = await startApp();
  await app.post("/api/global/llm-profiles", model.profile);
  const source = path.join(app.dataRoot, "book.md");
  await writeFile(source, BOOK, "utf-8");
  const book = await app.post("/api/modules/textbook/workspaces", { title: "Housecroft", subject: "Chemistry" });
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  await app.post("/api/knowledge/cards", { title: "氨" });
  const { cards } = await app.get("/api/knowledge/graph");
  const ammonia = cards.find((c) => c.title === "氨");
  await app.put(`/api/knowledge/cards/${ammonia.id}/body`, { body: "旧短文" });
  // Approving by hand is what is tested here; auto-confirm.test.mjs has the rest.
  await app.put("/api/knowledge/mapping/settings", { auto_confirm: "off" });
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png`, fullPage: true });
  }
}

test("sections become items, then cards, approvals and card text", async () => {
  page = await app.openTab("textbook");
  await button("维护").first().click().catch(() => undefined);
  await page.getByLabel("15.5 Hydrides").check();
  await button("提取所选小节（1）").click();
  await page.getByText("已提取 4 条").waitFor();
  await shot("1-sections");

  await button("核对").click();
  // One of the three was not reported: the model wrote 157 where the book says 175.
  await page.getByText("可能的识别错误（3）").waitFor();
  const entry = (text) => page.locator("[data-doubt]", { has: page.locator(".doubt-word, .doubt-hint", { hasText: text }) });
  const items = page.locator("table").last();
  await entry("157 K").getByText("原文里找不到").waitFor();
  assert.equal(await button("采用", entry("157 K")).count(), 0);
  // Each doubt shows the line it stands in, with the words asked about marked.
  assert.equal(await entry("109 s-1").locator(".doubt-context strong").textContent(), "109 s-1");
  // The model was certain, but a changed number that no text layer confirms is the user's to check.
  await entry("109 s-1").getByText("改到了数字、符号、单位或公式").waitFor();
  assert.equal(await page.getByRole("button", { name: /^采用有把握的/ }).count(), 0);
  await entry("109 s-1").locator(".doubt-context", { hasText: "of the order of" }).waitFor();
  await shot("2-review-items");
  await page.getByLabel("全选").check();
  await page.getByText("已选条目中有 1 条不能采用：1 条无修改建议").waitFor();
  await button("所选保留原样（3）").waitFor();
  await button("采用所选的建议（2）").click(); // 157 K has no suggestion
  await items.getByText("Tetrafluoride melts").waitFor();
  await button("撤回所选（2）").click();
  await items.getByText("Tetraf1uoride melts").waitFor();
  await button("采用", entry("109 s-1")).click();
  await entry("109 s-1").getByText("已采用").waitFor();
  await button("保留原样", entry("109 s-1")).click();
  await items.getByText("of the order of 109 s-1").waitFor();
  await button("采用", entry("109 s-1")).click();
  await items.getByText("of the order of 10^9 s-1").waitFor();
  await button("采用", entry("Tetraf1uoride")).click();
  await items.getByText("Tetrafluoride melts").waitFor();
  await button("自己填", entry("157 K")).click();
  await page.getByLabel("“157 K”改成").fill("175 K");
  await button("确定").click();
  await items.getByText("Tetrafluoride melts at 175 K.").waitFor();
  await shot("2-review-decided");
  await button("返回小节列表").click();

  await button("映射到知识图谱").click();
  // The picker opens at this book, with what was ticked on its page.
  assert.equal(await page.getByLabel("Housecroft 15.5 Hydrides").isChecked(), true);
  assert.equal(await page.getByLabel("Housecroft 15.6 Nitrides").isChecked(), false);
  await shot("3-start");
  await button("让 AI 列卡片清单").click();
  await page.getByText("并入「氨」").waitFor();
  await shot("4-card-list");
  await button("确认清单：新建 1 张，并入 1 张").click();

  await page.getByText("可能重复（1，可以不处理）").waitFor();
  await page.getByText("Tetrafluoride melts at 175 K.").waitFor(); // the graph reads what was decided
  await page.getByRole("button", { name: /^Group 15 hydrides/ }).click();
  await button("批准所选（1）").click();
  await page.getByText("已批准").first().waitFor();
  await page.getByRole("button", { name: /^Ammonia/ }).click();
  await shot("5-homes");
  await button("批准所选（1）").click();
  await page.getByText("已批准").first().waitFor();
  await button("重复 1").click();
  await shot("6-duplicates");
  await button("批准所选（1）").click();
  await button("下一步：写短文").click();

  await button("一键写完所有短文（剩余 2 张）").click();
  await page.getByText("2 张草稿都写好了，进图谱前不影响现有卡片").waitFor();
  // Ammonia stayed active from step 3, so it is shown at 2 / 2 and auto-marked read.
  await page.getByText("2 / 2").waitFor();
  await shot("7-draft");

  // Ammonia is auto-marked read in reader mode; Group 15 hydrides stays unread in list view.
  await page.getByRole("tab", { name: "列表" }).click();
  await page.getByRole("tab", { name: "全部 2" }).waitFor();
  await page.getByRole("tab", { name: "没读 1" }).click();
  assert.equal(await page.locator(".map-draft-table tbody tr").count(), 1);
  await page.locator(".map-draft-table tbody tr", { hasText: "Group 15 hydrides" }).waitFor();
  await page.getByRole("tab", { name: "全部 2" }).click();
  await page.getByLabel("勾选").check();
  await button("所选写入图谱 (2)").click();
  // A draft with something unsupported is only written after a yes.
  await page.getByRole("dialog", { name: "请确认" }).getByText(/找不到出处/).waitFor();
  await shot("8-confirm-unsupported");
  await button("确认").click();
  // The draft for Ammonia was written for the text it has, so it goes in as well.
  await page.getByText("已写入 2 张到图谱。").waitFor();
  await page.getByRole("tab", { name: "已写入 2" }).waitFor();

  // Open Ammonia in reader mode via "读", verify ArrowLeft/ArrowRight, the added text, jump, and citation modal.
  const ammoniaRow = page.locator(".map-draft-table tbody tr", { hasText: "Ammonia" });
  await button("读", ammoniaRow).click();
  await page.getByText("2 / 2").waitFor();
  await page.getByText("… 1 段没有改动").waitFor();
  await page.getByRole("tab", { name: "看全文" }).click();
  await page.getByText("旧短文").waitFor();
  await page.keyboard.press("ArrowLeft");
  await page.getByText("1 / 2").waitFor();
  await page.keyboard.press("ArrowRight");
  await page.getByText("2 / 2").waitFor();
  await page.getByRole("button", { name: /处找不到出处 ↓/ }).click();
  await page.getByRole("link", { name: "H p. 514" }).first().click();
  await page.getByText("没有可显示的原书 PDF。").waitFor();
  await page.keyboard.press("Escape");
  await page.getByText("已写入图谱 ✓").first().waitFor();

  await page.getByRole("button", { name: /映射设置/ }).click();
  const settingsDialog = page.getByRole("dialog");
  await settingsDialog.getByRole("button", { name: /写短文/ }).click();
  assert.equal(await settingsDialog.getByLabel("审核完成后，提示一次写完所有短文").isChecked(), true);
  await shot("8-settings");

  const { cards } = await app.get("/api/knowledge/graph");
  const hydrides = cards.find((c) => c.title === "Group 15 hydrides");
  const { body: hydridesBody } = await app.get(`/api/knowledge/cards/${hydrides.id}/body`);
  assert.match(hydridesBody, /H p\. 513/);
  const ammonia = cards.find((c) => c.title === "Ammonia");
  assert.ok(ammonia.aliases.includes("氨"));
  const { body } = await app.get(`/api/knowledge/cards/${ammonia.id}/body`);
  assert.ok(body.startsWith("旧短文"));
  assert.match(body, /H p\. 514/);
});

test("a pass comes back where it was left, and is listed in the records", async () => {
  await page.keyboard.press("Escape"); // the settings dialog
  const tab = (id) => page.locator(`[data-rail-tab-id="${id}"]`);
  await page.getByRole("button", { name: /2 卡片清单$/ }).click();
  await tab("textbook").click();
  await tab("knowledge").click();
  await page.getByText("并入「氨」").waitFor();
  await button("返回导图").click();

  await button("映射记录 1").click();
  const row = page.locator("tbody tr", { hasText: "Housecroft 15.5" });
  await shot("10-records");
  await row.getByText("审核：待审 1").waitFor();
  await row.getByText(/写短文：.+用时/).waitFor();
  await shot("10-records");
  await button("卡片清单", row).click();
  await page.getByText("并入「氨」").waitFor();
  await button("返回导图").click();
  await button("导图").click();
  await button("映射记录 1").waitFor();

  // The module manager shows the same settings, without a dialog.
  await tab("modules").click();
  await page.locator(".mm-module-card", { hasText: "知识图谱" }).first().click();
  await page.getByRole("tab", { name: "设置" }).click();
  await page.getByRole("button", { name: /归属与查重/ }).click();
  const auto = page.getByRole("checkbox").first();
  assert.equal(await auto.isChecked(), false); // switched off above
  await auto.check();
  await button("保存").click();
  await page.getByText("已保存 ✓").waitFor();
  await shot("10-module-settings");
  assert.equal((await app.get("/api/knowledge/mapping/settings")).settings.auto_confirm, "on");
  await page.locator(".mm-back-btn").click();
});

test("switching the graph off hides its tab and the textbook button, and keeps its content", async () => {
  const content = async () => ({
    graph: await app.get("/api/knowledge/graph"),
    runs: await app.get("/api/knowledge/mapping/runs"),
  });
  const before = await content();
  assert.ok(before.graph.cards.length > 0 && before.runs.length > 0);

  await page.context().close();
  page = await app.openTab("modules");
  const tab = (id) => page.locator(`[data-rail-tab-id="${id}"]`);
  const openBook = async () => {
    await tab("textbook").click();
    await button("维护").first().click().catch(() => undefined);
    await page.getByLabel("15.5 Hydrides").waitFor();
  };
  const graphSwitch = page.getByRole("switch", { name: "知识图谱" });

  assert.equal(await graphSwitch.getAttribute("aria-checked"), "true");
  await page.locator(".mm-module-card", { hasText: "教材" }).first().click();
  await page.getByText("使用的框架: 后台任务 · 文字识别 · Obsidian 发布 · 目录栏 · 文字核对 · 材料接口").waitFor();
  await shot("11-frameworks");
  await tab("textbook").click();
  await tab("modules").click();
  // The module manager comes back to the module left open; the switches are on the overview.
  await page.locator(".mm-back-btn").click();
  await graphSwitch.click();
  await tab("knowledge").waitFor({ state: "detached" });
  await shot("12-graph-off");
  await openBook();
  assert.equal(await button("映射到知识图谱").count(), 0);

  await tab("modules").click();
  await graphSwitch.click();
  await tab("knowledge").waitFor();
  await openBook();
  await button("映射到知识图谱").click();
  await page.getByLabel("Housecroft 15.5 Hydrides").waitFor();
  await page.keyboard.press("Escape");
  assert.deepEqual(await content(), before);

  // Without a module that offers material, there is nothing to map from.
  const bookSwitch = page.getByRole("switch", { name: "教材解构", exact: true });
  await button("从材料映射").waitFor();
  await tab("modules").click();
  await bookSwitch.click();
  await tab("textbook").waitFor({ state: "detached" });
  await tab("knowledge").click();
  await page.locator(".kg-page").first().waitFor();
  assert.equal(await button("从材料映射").count(), 0);
  await tab("modules").click();
  await bookSwitch.click();
  await tab("textbook").waitFor();
});

const MAKE_PDF = `
import sys, pymupdf
doc = pymupdf.open()
for _ in range(6):
    doc.new_page()
doc.set_toc([[1, "1 Hydrogen", 1], [1, "15 Group 15", 3]])
doc.save(sys.argv[1])
`;

test("a large book shows its contents first, and the mapping tree folds and searches", async () => {
  const pdf = path.join(app.dataRoot, "big.pdf");
  execFileSync(findPython(), ["-c", MAKE_PDF, pdf]);
  const book = await app.post("/api/modules/textbook/workspaces", { title: "Greenwood", subject: "Chemistry" });
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: pdf, on_demand: true });

  await page.context().close();
  page = await app.openTab("textbook");
  await page.getByText("Greenwood", { exact: true }).first().click();
  await button("维护").first().click().catch(() => undefined);
  await page.getByRole("checkbox", { name: "15 Group 15" }).check();
  await button("识别所选章节（4 页）").waitFor();
  // A scanned book is filled in from its contents pages; they stay beside the table.
  await button("找目录页").waitFor();
  await button("整理目录").waitFor();
  const stateFile = path.join(app.dataRoot, "data", "workspaces", "textbook", book.slug, "state.json");
  const state = JSON.parse(await readFile(stateFile, "utf-8"));
  state.book.contents_pages = [1, 2];
  state.book.contents_note = "没能从印刷页码对出页码偏移，请对照原书填写。";
  // A chapter whose page numbers led nowhere asks for its PDF pages, with the pages shown.
  const tocFile = path.join(path.dirname(stateFile), "parsed", "toc.json");
  const row = JSON.parse(await readFile(tocFile, "utf-8")).chapters.find((c) => c.chapter_no === "15");
  state.book.unlocated = { 15: { pdf_start: row.pdf_start, pages: [row.start_page, row.end_page] } };
  await writeFile(stateFile, JSON.stringify(state), "utf-8");
  await button("刷新").click();
  // The ticked chapter is being previewed; the contents pages are one press away.
  await button("回到目录页").click();
  await page.getByRole("img", { name: "PDF 1", exact: true }).first().waitFor();
  await page.getByText("没能按印刷页码对上").waitFor();
  assert.equal(await page.getByLabel("首页（PDF）").inputValue(), String(row.pdf_start));
  await shot("9-on-demand");

  // The page images zoom by the slider's buttons and Ctrl with the wheel, and are dragged about.
  const pane = page.locator(".zoom-pane", { has: page.getByRole("img", { name: "PDF 1", exact: true }) }).first();
  const view = pane.locator(".page-image-scroll");
  await button("适应宽度", pane).click();
  await button("100%", pane).waitFor();
  await button("放大", pane).click();
  await button("125%", pane).waitFor();
  await view.hover();
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -100);
  await page.mouse.wheel(0, -100);
  await page.keyboard.up("Control");
  await button("166%", pane).waitFor().catch(async (e) => {
    throw new Error(`${await pane.locator(".zoom-value").textContent()} ${e.message}`);
  });
  const scrolled = () => view.evaluate((el) => [el.scrollLeft, el.scrollTop]);
  const before = await scrolled();
  const box = await view.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 - 40, box.y + box.height / 2 - 30, { steps: 4 });
  await page.mouse.up();
  const after = await scrolled();
  assert.ok(after[0] > before[0] && after[1] > before[1], `${before} to ${after}`);
  await button("166%", pane).click();
  await button("100%", pane).waitFor();

  // With a chapter table, a book folds to its chapters.
  const housecroft = (await app.get("/api/modules/textbook/workspaces")).find((w) => w.title === "Housecroft");
  await app.post(`/api/modules/textbook/workspaces/${housecroft.id}/book/slice-toc`, {
    chapters: [{ chapter_no: "15", title: "Group 15", start_page: 513, end_page: 514 }],
  });
  const folder = await app.post("/api/folders", { module_type: "textbook", name: "化学" });
  await app.post("/api/folders/reorder", {
    module_type: "textbook",
    folder_orders: [],
    item_orders: [{ id: housecroft.id, folder_id: folder.id, sort_order: 0 }],
  });
  await button("映射到知识图谱").click();
  await page.getByText("未识别").first().waitFor();
  assert.equal(await page.getByLabel("Housecroft 15.6 Nitrides").count(), 0);
  await button("15 Group 15").click();
  assert.equal(await page.getByLabel("Housecroft 15.6 Nitrides").count(), 1);
  await button("15 Group 15").click();
  // Books are put away by the textbook page's groups.
  await button("化学").click();
  assert.equal(await page.getByLabel("Housecroft 15 Group 15").count(), 0);
  await button("化学").click();
  await page.getByLabel("按标题或编号查找，如 ammonia、15.5").fill("nitr");
  assert.equal(await page.getByLabel("Housecroft 15.5 Hydrides").count(), 0);
  await page.getByLabel("Housecroft 15.6 Nitrides").check();
  await shot("10-tree");
});
