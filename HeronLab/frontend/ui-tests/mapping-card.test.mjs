// A mapping opened from an exam point: what the book says, beside the point or in a window.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp, startFakeModel } from "./harness.mjs";
import { createSyllabus } from "./syllabus-seed.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const ANSWERS = [];
const KPS = [
  {
    id: "KP-1",
    title: "Differentiating sin x and cos x",
    core_statement: "For $x$ in radians, $\\frac{d}{dx}\\sin kx = k\\cos kx$.",
    formulas_with_examples: [
      { name: "Sine", formula_latex: "\\frac{d}{dx}\\sin kx = k\\cos kx", worked_example_problem: "Differentiate $y = 3\\sin 2x$.", worked_example_solution: "$6\\cos 2x$" },
    ],
    pitfalls: ["Using degrees instead of radians."],
    pages: [215],
  },
  { id: "KP-2", title: "Differentiating exponentials", core_statement: "$\\frac{d}{dx}e^{kx} = ke^{kx}$", pages: [219] },
];

let app;
let model;
let page;
let chapterFile;

before(async () => {
  model = await startFakeModel(ANSWERS);
  app = await startApp();
  const profile = await app.post("/api/global/llm-profiles", model.profile);
  await app.put("/api/modules/syllabus/settings", { mapping_profile_id: profile.id });
  const book = await app.post("/api/modules/textbook/workspaces", { title: "Pure Mathematics Year 2", subject: "Mathematics" });
  const source = path.join(app.dataRoot, "book.md");
  await writeFile(source, '<a id="p0211"></a>\n\n## 9.1 First principles\n\nA chord.\n', "utf-8");
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  const parsed = path.join(app.dataRoot, "data", "workspaces", "textbook", book.slug, "parsed");
  await mkdir(path.join(parsed, "kp"), { recursive: true });
  const chapters = [{ chapter_no: "9", title: "Differentiation", start_page: 209, end_page: 245, sections: [] }];
  await writeFile(path.join(parsed, "toc.json"), JSON.stringify({ chapters }), "utf-8");
  chapterFile = path.join(parsed, "kp", "ch09.json");
  await writeFile(chapterFile, JSON.stringify({ chapter_no: "9", knowledge_points: KPS }), "utf-8");
  const d = ["Pure", "7", "Differentiation"];
  const syllabus = await createSyllabus(app, "Edexcel A Level Mathematics", [["Pure", "Pure Mathematics"]], [[...d, "7.2", "Functions"]]);
  const match = (kp_id, confident) => ({ kp_id, point_id: syllabus.pointIds.get("7.2"), role: "primary", confident, note: "直接对应" });
  ANSWERS.push(["refined Knowledge Points", { alignments: [match("KP-1", true), match("KP-2", false)], unassigned: [] }]);
  const units = [{ module: "textbook", kind: "chapter_point", workspace_id: book.id, key: "9" }];
  const job = await app.post(`/api/modules/syllabus/${syllabus.id}/mappings/run`, { units });
  for (let i = 0; i < 200; i += 1) {
    if ((await app.get(`/api/jobs/${job.id}`)).finished_at) return;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error("the job did not end");
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

test("a mapping opens beside the point, one at a time, and leads to the textbook", async () => {
  page = await app.openTab("syllabus", SHOTS ? { deviceScaleFactor: 2 } : {});
  await page.locator(".kg-canvas").getByRole("button", { name: "进入「7 Differentiation」", exact: true }).click();
  await page.locator('[data-kg-node="7.2 Functions"] .kg-node-name').click();
  const point = page.getByRole("region", { name: "7.2 Functions" });
  await point.getByRole("button", { name: /Differentiating sin x/ }).click();

  const card = page.getByRole("region", { name: "Differentiating sin x and cos x" });
  for (const text of ["要点", "公式和例题", "易错点", "Using degrees instead of radians.", "自动确认", "第 215 页"]) {
    await card.getByText(text, { exact: true }).waitFor();
  }
  assert.equal(await card.getByText("推导", { exact: true }).count(), 0);
  // Both cards are one node of the map, side by side; the map slides to make room for the second.
  await page.waitForTimeout(600);
  const [left, right] = [await point.boundingBox(), await card.boundingBox()];
  assert.ok(right.x > left.x + left.width, "the second card is to the right");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/mapping-card.png` });

  await point.getByRole("button", { name: /Differentiating exponentials/ }).click();
  await page.getByRole("region", { name: "Differentiating exponentials" }).waitFor();
  assert.equal(await page.locator(".syl-detail-card").count(), 1);
  await page.locator(".syl-detail-card").getByRole("button", { name: "在教材里打开" }).click();
  await page.getByText("Pure Mathematics Year 2").first().waitFor();
  assert.equal(await page.locator('[data-rail-tab-id="textbook"]').getAttribute("aria-selected"), "true");
});

test("the coverage table shows the same in a window, and says what changed or is gone", async () => {
  // The chapter was refined again, and one point is not in it any more.
  await writeFile(chapterFile, JSON.stringify({ chapter_no: "9", version: 2, knowledge_points: [KPS[0]] }), "utf-8");
  await page.locator('[data-rail-tab-id="syllabus"]').click();
  await page.getByRole("tab", { name: "跨书覆盖" }).click();
  await page.locator(".syl-cov-point-row").first().click();
  await page.getByRole("button", { name: /Differentiating sin x/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("教材已更新").waitFor();
  await dialog.getByText("Using degrees instead of radians.").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Differentiating exponentials/ }).click();
  await dialog.getByText("教材里已经没有这条内容。").waitFor();
  await dialog.getByText("直接对应").waitFor();
});
