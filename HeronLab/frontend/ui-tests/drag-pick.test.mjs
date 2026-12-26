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
    if (!cancel && !ctrl) {
      const boxAnim = await page.evaluate(() => {
        const el = document.querySelector(".drag-pick-box");
        return el ? getComputedStyle(el).animationName : "";
      });
      assert.equal(boxAnim, "drag-pick-march");
    }
    if (cancel) await page.keyboard.press("Escape");
    await page.mouse.up();
    if (ctrl) await page.keyboard.up("Control");
    await page.waitForTimeout(200);
  };

  const pickedAttrs = () =>
    page.evaluate(() =>
      Array.from(document.querySelectorAll("tbody tr[data-pick-id]")).map((tr) =>
        tr.getAttribute("data-picked")
      )
    );
  const borderOf = (idx) =>
    page.evaluate((i) => {
      const tr = document.querySelectorAll("tbody tr[data-pick-id]")[i];
      const first = tr.querySelector("td:first-child");
      const last = tr.querySelector("td:last-child");
      const sf = getComputedStyle(first);
      const sl = getComputedStyle(last);
      return {
        top: [sf.borderTopWidth, sf.borderTopColor],
        bottom: [sf.borderBottomWidth, sf.borderBottomColor],
        left: [sf.borderLeftWidth, sf.borderLeftColor],
        right: [sl.borderRightWidth, sl.borderRightColor],
        bg: sf.backgroundColor,
      };
    }, idx);

  await drag(2, 4, { shot: "drag-pick.png" });
  assert.deepEqual(await ticked(), [false, true, true, true, false]);
  assert.deepEqual(await pickedAttrs(), [null, "top", "mid", "bottom", null]);
  const dayYellow = "rgb(255, 183, 3)";
  const nightYellow = "rgb(255, 195, 0)";
  const topBorder = await borderOf(1);
  const midBorder = await borderOf(2);
  const botBorder = await borderOf(3);
  assert.notEqual(topBorder.bg, "rgba(0, 0, 0, 0)");
  assert.match(topBorder.bg, /^(rgba?\(255,\s*183,\s*3\b|color\(srgb 1 0\.717\d* 0\.011\d* \/ 0\.12\)$)/);
  assert.deepEqual(topBorder.top, ["2px", dayYellow]);
  assert.deepEqual(topBorder.left, ["2px", dayYellow]);
  assert.deepEqual(topBorder.right, ["2px", dayYellow]);
  assert.notEqual(topBorder.bottom[1], dayYellow);
  assert.notEqual(midBorder.top[1], dayYellow);
  assert.notEqual(midBorder.bottom[1], dayYellow);
  assert.deepEqual(midBorder.left, ["2px", dayYellow]);
  assert.deepEqual(midBorder.right, ["2px", dayYellow]);
  assert.deepEqual(botBorder.bottom, ["2px", dayYellow]);
  assert.deepEqual(botBorder.left, ["2px", dayYellow]);
  assert.deepEqual(botBorder.right, ["2px", dayYellow]);

  // Verify night theme yellow border clarity and row 1 directly under thead.
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "night"));
  await box(1).click();
  await page.waitForTimeout(100);
  assert.deepEqual(await pickedAttrs(), ["top", "mid", "mid", "bottom", null]);
  const firstRowTop = await page.evaluate(() => {
    const tr = document.querySelector("tbody tr[data-pick-id]");
    const th = tr.closest("table").querySelector("thead th");
    return getComputedStyle(th).borderBottomColor;
  });
  assert.equal(firstRowTop, nightYellow);
  assert.deepEqual((await borderOf(0)).left, ["2px", nightYellow]);
  assert.deepEqual((await borderOf(0)).top, ["2px", nightYellow]);
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "day"));
  await box(1).click();
  await page.waitForTimeout(100);

  await drag(1, 3, { cancel: true });
  assert.deepEqual(await ticked(), [false, true, true, true, false]);
  await drag(3, 4, { ctrl: true });
  assert.deepEqual(await ticked(), [false, true, false, false, false]);
  assert.deepEqual(await pickedAttrs(), [null, "single", null, null, null]);
  // A plain click still ticks one box; separated rows become separate frames.
  await box(5).click();
  assert.deepEqual(await ticked(), [false, true, false, false, true]);
  assert.deepEqual(await pickedAttrs(), [null, "single", null, null, "single"]);
  const singleBorder = await borderOf(4);
  assert.deepEqual(singleBorder.top, ["2px", dayYellow]);
  assert.deepEqual(singleBorder.bottom, ["2px", dayYellow]);
  assert.deepEqual(singleBorder.left, ["2px", dayYellow]);
  assert.deepEqual(singleBorder.right, ["2px", dayYellow]);
});

test("hierarchical div list excludes indeterminate parents and merges full-width frames", async () => {
  const book = await app.post(ROOT, { title: "Tree Book", subject: "Chemistry" });
  const source = path.join(app.dataRoot, "tree-book.md");
  await writeFile(
    source,
    [
      '<a id="p0001"></a>\n\n# 1 Foundations\n\nIntro.\n',
      '<a id="p0002"></a>\n\n## 1.1 Atoms\n\nWords.\n',
      '<a id="p0003"></a>\n\n## 1.2 Bonds\n\nWords.\n',
    ].join("\n"),
    "utf-8"
  );
  await app.post(`${ROOT}/${book.id}/book/import-local`, { file_path: source });

  const page = await app.openTab("textbook");
  await page.getByText("Tree Book", { exact: true }).first().click();
  await page.getByRole("button", { name: "映射到知识图谱", exact: true }).click();
  await page.locator(".map-tree-row").first().waitFor({ timeout: 10000 });
  const treeBookBtn = page.locator("button.map-tree-book", { hasText: "Tree Book" });
  if (await treeBookBtn.count() && (await treeBookBtn.getAttribute("aria-expanded")) === "false") {
    await treeBookBtn.click();
  }
  const allRows = await page.locator(".map-tree-row").allTextContents();
  assert.ok(
    allRows.some((txt) => txt.includes("1 Foundations")),
    `Expected '1 Foundations' in map-tree rows, got: ${JSON.stringify(allRows)}`
  );

  // Clear any auto-selected boxes inside Tree Book for a clean starting state.
  const parentRow = page.locator(".map-tree-row", { hasText: "1 Foundations" });
  const foldBtn = parentRow.locator("button.map-tree-fold");
  if ((await foldBtn.count()) && (await foldBtn.getAttribute("aria-expanded")) === "false") {
    await foldBtn.click();
  }
  const parentBox = parentRow.locator('input[type="checkbox"]');
  if (await parentBox.isChecked()) await parentBox.click();
  await page.waitForTimeout(100);
  // Ensure child checkboxes are unchecked even if parent was previously indeterminate.
  for (const label of ["1.1 Atoms", "1.2 Bonds"]) {
    const cb = page.locator(".map-tree-row", { hasText: label }).locator('input[type="checkbox"]');
    if (await cb.isChecked()) await cb.click();
  }
  await page.waitForTimeout(100);

  const treeState = () =>
    page.evaluate(() =>
      Array.from(document.querySelectorAll(".map-tree-row[data-pick-id]")).map((el) => {
        const input = el.querySelector('input[type="checkbox"]');
        const r = el.getBoundingClientRect();
        const after = getComputedStyle(el, "::after");
        return {
          text: el.textContent?.trim(),
          checked: Boolean(input?.checked),
          indeterminate: Boolean(input?.indeterminate),
          picked: el.getAttribute("data-picked"),
          left: Math.round(r.left),
          right: Math.round(r.right),
          paddingLeft: Number.parseFloat(getComputedStyle(el).paddingLeft),
          afterWidths: [
            after.borderTopWidth,
            after.borderRightWidth,
            after.borderBottomWidth,
            after.borderLeftWidth,
          ],
        };
      })
    );

  // Check only the first child: parent becomes indeterminate and must NOT enter the yellow frame.
  await page.locator(".map-tree-row", { hasText: "1.1 Atoms" }).locator('input[type="checkbox"]').click();
  await page.waitForTimeout(150);
  let rows = await treeState();
  const parent1 = rows.find((r) => r.text?.includes("1 Foundations"));
  const child1 = rows.find((r) => r.text?.includes("1.1 Atoms"));
  assert.ok(child1, "child 1.1 Atoms row should exist");
  if (parent1) {
    assert.equal(parent1.indeterminate, true);
    assert.equal(parent1.picked, null);
  }
  assert.equal(child1.picked, "single");
  assert.deepEqual(child1.afterWidths, ["2px", "2px", "2px", "2px"]);

  // Check second child too: parent still has its own unticked intro so it remains indeterminate,
  // while the two contiguous children merge into a top/bottom frame.
  await page.locator(".map-tree-row", { hasText: "1.2 Bonds" }).locator('input[type="checkbox"]').click();
  await page.waitForTimeout(150);
  rows = await treeState();
  let p = rows.find((r) => r.text?.includes("1 Foundations"));
  let c1 = rows.find((r) => r.text?.includes("1.1 Atoms"));
  let c2 = rows.find((r) => r.text?.includes("1.2 Bonds"));
  assert.equal(p.checked, false);
  assert.equal(p.indeterminate, true);
  assert.equal(p.picked, null);
  assert.equal(c1.picked, "top");
  assert.equal(c2.picked, "bottom");

  // Click the parent checkbox to tick the entire subtree: all three rows merge full-width.
  await page.locator(".map-tree-row", { hasText: "1 Foundations" }).locator('input[type="checkbox"]').click();
  await page.waitForTimeout(150);
  rows = await treeState();
  p = rows.find((r) => r.text?.includes("1 Foundations"));
  c1 = rows.find((r) => r.text?.includes("1.1 Atoms"));
  c2 = rows.find((r) => r.text?.includes("1.2 Bonds"));
  assert.equal(p.checked, true);
  assert.equal(p.indeterminate, false);
  assert.equal(p.picked, "top");
  assert.equal(c1.picked, "mid");
  assert.equal(c2.picked, "bottom");
  assert.equal(p.left, c1.left);
  assert.equal(p.right, c1.right);
  assert.equal(c1.left, c2.left);
  assert.equal(c1.right, c2.right);
  assert.ok(c1.paddingLeft > p.paddingLeft, "child should be indented by padding");
  assert.deepEqual(p.afterWidths, ["2px", "2px", "0px", "2px"]);
  assert.deepEqual(c1.afterWidths, ["0px", "2px", "0px", "2px"]);
  assert.deepEqual(c2.afterWidths, ["0px", "2px", "2px", "2px"]);
});
