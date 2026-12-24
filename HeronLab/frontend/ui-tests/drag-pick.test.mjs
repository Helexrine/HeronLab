// Ticking rows by drawing a box over them, on the section table and the chapter tables.
import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const ROOT = "/api/modules/textbook/workspaces";

let app;
before(async () => (app = await startApp()));
after(async () => app?.stop());

test("a box ticks the rows it crosses, Ctrl unticks them and Esc calls it off", async () => {
  const book = await app.post(ROOT, { title: "Sections", subject: "Chemistry" });
  const source = path.join(app.dataRoot, "book.md");
  const text = [1, 2, 3, 4, 5]
    .map((n) => `<a id="p000${n}"></a>\n\n## 1.${n} Part ${n}\n\nSome words.\n`)
    .join("\n");
  await writeFile(source, text, "utf-8");
  await app.post(`${ROOT}/${book.id}/book/import-local`, { file_path: source });
  const page = await app.openTab("textbook", SHOTS ? { deviceScaleFactor: 2 } : {});
  await page.getByText("Sections", { exact: true }).first().click();

  const box = (n) => page.getByRole("checkbox", { name: `1.${n} Part ${n}` });
  await box(5).scrollIntoViewIfNeeded();
  await box(1).evaluate((e) => e.scrollIntoView({ block: "center" }));
  const ticked = async () => Promise.all([1, 2, 3, 4, 5].map((n) => box(n).isChecked()));
  const at = async (n) => {
    const r = await box(n).boundingBox();
    return [r.x + r.width / 2, r.y + r.height / 2];
  };
  const drag = async (from, to, { ctrl = false, cancel = false, shot = "" } = {}) => {
    const [x, y] = await at(from);
    const [, y2] = await at(to);
    if (ctrl) await page.keyboard.down("Control");
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 260, y2, { steps: 8 });
    if (shot && SHOTS) await page.screenshot({ path: path.join(SHOTS, shot) });
    if (cancel) await page.keyboard.press("Escape");
    await page.mouse.up();
    if (ctrl) await page.keyboard.up("Control");
    await page.waitForTimeout(200);
  };

  await drag(2, 4, { shot: "drag-pick.png" });
  assert.deepEqual(await ticked(), [false, true, true, true, false]);
  await drag(1, 3, { cancel: true });
  assert.deepEqual(await ticked(), [false, true, true, true, false]);
  await drag(3, 4, { ctrl: true });
  assert.deepEqual(await ticked(), [false, true, false, false, false]);
  // A plain click still ticks one box.
  await box(5).click();
  assert.deepEqual(await ticked(), [false, true, false, false, true]);
});
