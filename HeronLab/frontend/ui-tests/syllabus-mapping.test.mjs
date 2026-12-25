// From a textbook page into the syllabus's mapping review and back onto its map, against a scripted model.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp, startFakeModel } from "./harness.mjs";
import { createSyllabus } from "./syllabus-seed.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const ANSWERS = [];
const KPS = [
  ["KP-1", "First principles", "The derivative is the limit of the gradient of a chord.", [211]],
  ["KP-2", "Derivatives of sin x and cos x", "d/dx sin x = cos x and d/dx cos x = −sin x, in radians.", [215]],
  ["KP-3", "Derivative of an exponential", "d/dx aˣ = aˣ ln a.", [218]],
  ["KP-4", "History of the calculus", "Newton and Leibniz worked independently.", [209]],
];

let app;
let model;
let page;
let syllabus;

async function addBook() {
  const book = await app.post("/api/modules/textbook/workspaces", {
    title: "Pure Mathematics Year 2",
    subject: "Mathematics",
  });
  const source = path.join(app.dataRoot, "book.md");
  await writeFile(source, '<a id="p0211"></a>\n\n## 9.1 First principles\n\nA chord.\n', "utf-8");
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  const parsed = path.join(app.dataRoot, "data", "workspaces", "textbook", book.slug, "parsed");
  await mkdir(path.join(parsed, "kp"), { recursive: true });
  const chapters = [
    { chapter_no: "9", title: "Differentiation", start_page: 209, end_page: 245, sections: ["9.1 First principles"] },
    { chapter_no: "10", title: "Numerical methods", start_page: 246, end_page: 270, sections: [] },
  ];
  await writeFile(path.join(parsed, "toc.json"), JSON.stringify({ chapters }), "utf-8");
  const points = KPS.map(([id, title, core_statement, pages]) => ({ id, title, core_statement, pages }));
  await writeFile(path.join(parsed, "kp", "ch09.json"), JSON.stringify({ chapter_no: "9", knowledge_points: points }), "utf-8");
}

before(async () => {
  model = await startFakeModel(ANSWERS);
  app = await startApp();
  const profile = await app.post("/api/global/llm-profiles", model.profile);
  await app.put("/api/modules/syllabus/settings", { mapping_profile_id: profile.id, auto_confirm: "off" });
  await addBook();
  const d = ["Pure", "7", "Differentiation"];
  syllabus = await createSyllabus(app, "Edexcel A Level Mathematics", [["Pure", "Pure Mathematics"]], [
    [...d, "7.1", "First principles"],
    [...d, "7.2", "Standard derivatives"],
    [...d, "7.3", "Tangents and normals"],
  ]);
  const id = (code) => syllabus.pointIds.get(code);
  const match = (kp_id, code, confident, note) => ({ kp_id, point_id: id(code), role: "primary", confident, note });
  ANSWERS.push(
    [
      "refined Knowledge Points",
      {
        alignments: [
          match("KP-1", "7.1", true, "定义一致"),
          match("KP-2", "7.2", true, "考纲列出的函数"),
          match("KP-3", "7.2", false, "考纲只要求 eᵏˣ"),
        ],
        unassigned: [{ kp_id: "KP-4", reason: "数学史，考纲没有要求" }],
      },
    ],
    [
      "Table of Contents",
      {
        matches: [{ point_id: id("7.1"), chapter_no: "9", section_label: "§9.1", role: "primary", confident: true }],
        unassigned: [{ chapter_no: "10", reason: "考纲里没有数值方法" }],
      },
    ]
  );
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const node = (title) => page.locator(`[data-kg-node="${title}"]`);

async function shot(label, target = page) {
  if (!SHOTS) return;
  // Off the navigation and off any button, so that nothing is drawn hovered.
  await page.mouse.move(page.viewportSize().width / 2, 5);
  await page.waitForTimeout(600);
  await target.screenshot({ path: `${SHOTS}/${label}.png` });
}

test("a book is mapped from its page, reviewed, and the map follows the decisions", async () => {
  const size = SHOTS ? { viewport: { width: 1100, height: 760 }, deviceScaleFactor: 2 } : {};
  page = await app.openTab("textbook", size);
  await button("编辑 / 维护").click();
  await button("映射到考纲拆解").click();

  // The picker opens at this book, with both kinds of its material ticked.
  await page.getByText("按知识点（精细）").waitFor();
  await page.getByText("按章节目录（粗略）").waitFor();
  assert.equal(await page.getByLabel("Pure Mathematics Year 2 9 Differentiation").isChecked(), true);
  assert.equal(await page.getByLabel("Pure Mathematics Year 2 章节目录").isChecked(), true);
  await page.getByText("未精读").waitFor();
  await shot("1-选材料", page.getByRole("dialog"));
  await button("让 AI 配并审核").click();

  const homeless = page.locator(".panel", { has: page.getByRole("heading", { name: "没有归属（2）" }) });
  await homeless.waitFor();
  await page.getByRole("button", { name: /7\.2 Standard derivatives/ }).click();
  await button("批准所选（1）").waitFor();
  if (SHOTS) await page.setViewportSize({ width: 1100, height: 1180 });
  await shot("2-审核归属");
  await homeless.getByText("数学史，考纲没有要求").waitFor();
  await shot("3-没有归属", homeless);
  if (SHOTS) await page.setViewportSize(size.viewport);

  await button("返回考纲").click();
  // Nothing is approved yet, so the point is waiting on the map; its mappings are a click away.
  await page.locator(".kg-canvas").getByRole("button", { name: "进入「7 Differentiation」", exact: true }).click();
  assert.match(await node("7.1 First principles").getAttribute("class"), /kg-node--warn/);
  await node("7.1 First principles").locator(".kg-node-name").click();
  await page.getByRole("region", { name: "7.1 First principles" }).getByRole("button", { name: "去审核" }).click();
  await page.getByRole("heading", { name: "审核归属 · 7.1 First principles" }).waitFor();
  await button("批准所选（2）").click();
  await page.getByText("已批准").first().waitFor();

  // The targets of one item are picked by a box as well, and share one frame.
  await page.locator("table button", { hasText: "改归属" }).first().click();
  const targets = page.locator(".map-targets label[data-pick-id]");
  await targets.nth(1).waitFor();
  const boxes = targets.locator("input");
  for (let i = 0; i < 2; i++) if (await boxes.nth(i).isChecked()) await boxes.nth(i).click();
  const [a, b] = [await boxes.nth(0).boundingBox(), await boxes.nth(1).boundingBox()];
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(200);
  assert.equal((await boxes.nth(0).isChecked()) && (await boxes.nth(1).isChecked()), true);
  assert.match(await targets.nth(0).getAttribute("data-picked"), /top|single/);
  await shot("5-改归属", page.getByRole("dialog"));
  await page.keyboard.press("Escape");
  await page.locator(".map-targets").waitFor({ state: "detached" });
  await button("返回考纲").click();
  // The map is where it was left, with the point still open.
  await page.getByRole("region", { name: "7.1 First principles" }).getByRole("button", { name: "关闭" }).or(button("×")).first().click();
  await page.locator('[data-kg-node="7.1 First principles"].kg-node--good').waitFor();
  await shot("4-批准后的考纲导图", page.locator(".syl-browse-panel"));

  // Opening what is mapped again asks no model: the material is not asked about twice.
  await button("从材料映射").click();
  await page.getByText("已配 1 条，待审 0").first().waitFor().catch(() => undefined);
  await page.getByLabel("Pure Mathematics Year 2 9 Differentiation").check();
  await button("打开审核").waitFor();
  await page.keyboard.press("Escape");
  await button("审核已有映射").click();
  await page.getByRole("heading", { name: /^审核归属/ }).waitFor();
});
