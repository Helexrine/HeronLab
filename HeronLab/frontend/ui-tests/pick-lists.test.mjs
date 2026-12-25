// Drag-picking on the quiz grid and the syllabus pickers, and the frame around what is picked.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";
import { createSyllabus } from "./syllabus-seed.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
let app;
before(async () => (app = await startApp()));
after(async () => app?.stop());

/** Draws a box from one point to another with the mouse. */
async function draw(page, from, to) {
  await page.mouse.move(...from);
  await page.mouse.down();
  await page.mouse.move(...to, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(200);
}
const centre = async (locator) => {
  const r = await locator.boundingBox();
  return [r.x + r.width / 2, r.y + r.height / 2];
};
const marks = (rows) => rows.evaluateAll((els) => els.map((el) => el.getAttribute("data-picked")));
const shot = (page, name) => SHOTS && page.screenshot({ path: path.join(SHOTS, name) });

test("cards of the quiz grid are picked by a box, each with its own frame", async () => {
  for (const title of ["One", "Two", "Three"]) await app.post("/api/modules/quiz/decks", { title });
  const page = await app.openTab("quiz");
  const cards = page.locator(".grid-nav-card[data-pick-id]");
  await cards.nth(2).waitFor();
  const first = await cards.nth(0).boundingBox();
  const second = await cards.nth(1).boundingBox();
  // From the margin left of the first card, across to the second one.
  await draw(page, [first.x - 2, first.y + first.height / 2], [second.x + 40, second.y + second.height / 2]);
  await shot(page, "pick-grid.png");
  assert.deepEqual(await marks(cards), ["single", "single", null]);
  await page.context().close();
});

test("parts, prerequisites and exam sections of a syllabus are picked by a box", async () => {
  const syllabus = await createSyllabus(
    app,
    "Pick Maths",
    [["P1", "Pure one"], ["P2", "Pure two"], ["P3", "Pure three"], ["P4", "Mechanics"]],
    [["P1", "1", "Algebra", "1.1", "Surds"]]
  );
  const page = await app.openTab("syllabus");
  await page.getByText("Pick Maths", { exact: true }).first().click();

  await page.getByRole("button", { name: "管理路线" }).click();
  await page.getByRole("button", { name: "+ 新建路线" }).click();
  const parts = page.locator(".syl-route-part-row");
  const boxes = parts.locator("input");
  await boxes.nth(2).waitFor();
  for (let i = 0; i < 4; i++) if (await boxes.nth(i).isChecked()) await boxes.nth(i).click();
  await draw(page, await centre(boxes.nth(0)), await centre(boxes.nth(2)));
  assert.deepEqual(await marks(parts), ["top", "mid", "bottom", null]);
  await shot(page, "pick-route.png");
  await page.keyboard.press("Escape");
  await page.context().close();

  const editor = await app.openTab("syllabus");
  await editor.getByText("Pick Maths", { exact: true }).first().click();
  await editor.getByRole("button", { name: "编辑 / 维护" }).click();
  const trigger = editor.locator(".syl-prereq-trigger").first();
  await trigger.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await trigger.click();
  const options = editor.locator(".syl-prereq-option");
  await options.nth(1).waitFor();
  await draw(
    editor,
    await centre(options.nth(0).locator("input")),
    await centre(options.nth(1).locator("input"))
  );
  assert.deepEqual(await marks(options), ["top", "bottom", null]);
  await shot(editor, "pick-prereq.png");
  await editor.context().close();

  // A syllabus that only has a table of contents shows the sections table.
  const old = await createSyllabus(app, "Old Maths", [], []);
  const sections = [1, 2, 3].map((n) => ({
    section_no: String(n), title: `Section ${n}`, start_page: n, end_page: n, is_exam_content: false,
  }));
  const folder = path.join(app.dataRoot, "data", "workspaces", "syllabus", "Old Maths");
  await mkdir(folder, { recursive: true });
  await writeFile(path.join(folder, "toc.json"), JSON.stringify({ sections }), "utf-8");
  const legacy = await app.openTab("syllabus");
  await legacy.getByText("Old Maths", { exact: true }).first().click();
  const oldToggle = legacy.getByRole("button", { name: "旧版 TOC 切分" });
  const maintain = legacy.getByRole("button", { name: "编辑 / 维护" });
  await oldToggle.or(maintain).first().waitFor();
  if (await maintain.isVisible()) await maintain.click();
  await oldToggle.click();
  const rows = legacy.locator(".syl-table-scroll tr[data-pick-id]");
  await rows.nth(2).waitFor().catch(async (e) => { await legacy.screenshot({ path: "/tmp/legacy.png" }); throw e; });
  await draw(legacy, await centre(rows.nth(0).locator("input").first()), await centre(rows.nth(1).locator("input").first()));
  assert.deepEqual(await marks(rows), ["top", "bottom", null]);
  await legacy.context().close();
});
