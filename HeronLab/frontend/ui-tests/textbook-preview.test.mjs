// Checking a scanned book's page offset: the preview beside the chapter table.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, startApp } from "./harness.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;

// 80 pages; from PDF page 6 on, each shows its printed number at the top.
const MAKE_PDF = `
import sys, pymupdf
doc = pymupdf.open()
for at in range(1, 81):
    page = doc.new_page()
    if at > 5:
        page.insert_text((500, 50), str(at - 5), fontsize=20)
        page.insert_text((72, 110), f"Body text of printed page {at - 5}.", fontsize=16)
    else:
        page.insert_text((72, 110), "Contents", fontsize=20)
doc.save(sys.argv[1])
`;

let app;
before(async () => (app = await startApp()));
after(async () => app?.stop());

test("a chosen chapter shows its page by the offset, and a typed number goes there", async () => {
  const pdf = path.join(app.dataRoot, "scan.pdf");
  execFileSync(findPython(), ["-c", MAKE_PDF, pdf]);
  const root = "/api/modules/textbook/workspaces";
  const book = await app.post(root, { title: "Scanned", subject: "Chemistry" });
  await app.post(`${root}/${book.id}/book/import-local`, { file_path: pdf, on_demand: true });
  for (let i = 0; (await app.get(`${root}/${book.id}`)).state.book?.status !== "indexed"; i++) {
    assert.ok(i < 100, "import did not finish");
    await new Promise((r) => setTimeout(r, 100));
  }
  const chapters = [1, 10, 20, 30, 40, 50, 60, 70].map((start, at) => ({
    chapter_no: String(at + 1),
    title: `Part ${at + 1}`,
    start_page: start,
    end_page: start + 8,
    sections: [],
  }));
  await app.post(`${root}/${book.id}/book/slice-toc`, { chapters, page_offset: 5 });

  const page = await app.openTab("textbook");
  // Tall enough that reaching a box never scrolls the chosen row out of sight, which would rightly
  // hand the preview back to the scrolling.
  await page.setViewportSize({ width: 1440, height: 1300 });
  await page.getByText("Scanned", { exact: true }).first().click();
  const number = page.getByLabel("跳到 PDF 页码");
  // Nothing is chosen and no contents were read: the first chapter holds the place.
  await page.getByRole("img", { name: "PDF 6", exact: true }).waitFor();

  await page.getByRole("checkbox", { name: "5 Part 5" }).check();
  await page.getByRole("img", { name: "PDF 45", exact: true }).waitFor();
  assert.equal(await number.inputValue(), "45");
  await page.getByText("印刷第 40 页加偏移 5，是 PDF 第 45 页。请看页面上印的页码是不是 40").waitFor();

  await number.fill("61");
  await number.press("Enter");
  await page.getByRole("img", { name: "PDF 61" }).waitFor();
  // Choosing the row again returns to its page; another row moves to that one.
  await page.getByRole("checkbox", { name: "5 Part 5" }).click();
  await page.getByRole("img", { name: "PDF 45", exact: true }).waitFor();
  await page.getByRole("checkbox", { name: "7 Part 7" }).check();
  await page.getByRole("img", { name: "PDF 65" }).waitFor();

  await page.locator("label", { hasText: "默认页码偏移" }).locator("input").fill("7");
  await page.getByRole("img", { name: "PDF 67" }).waitFor();
  await number.fill("999");
  await number.press("Enter");
  await page.getByRole("img", { name: "PDF 80" }).waitFor();
  assert.equal(await number.inputValue(), "80");

  // Under 1600px the preview stays above the table without overlapping rows.
  await page.setViewportSize({ width: 1280, height: 720 });
  const scrollBox = page.locator(".chapter-table-scroll");
  await scrollBox.evaluate((el) => {
    el.scrollTop = 0;
  });
  await page.waitForTimeout(500);
  const previewRect = await page.locator(".chapter-preview").boundingBox();
  const tableRect = await scrollBox.boundingBox();
  assert.ok(previewRect && tableRect, "preview and table boxes exist");
  assert.ok(
    previewRect.y + previewRect.height <= tableRect.y + 2,
    `preview overlaps table: preview bottom=${previewRect.y + previewRect.height}, table top=${tableRect.y}`
  );

  // Clicking a chapter jumps immediately; scrolling the table must not change the preview page.
  await page.getByRole("checkbox", { name: "5 Part 5" }).click();
  await page.getByRole("img", { name: "PDF 47", exact: true }).waitFor();
  assert.equal(await number.inputValue(), "47");

  await scrollBox.evaluate((el) => {
    el.scrollTop = el.scrollHeight;
  });
  await page.waitForTimeout(400);
  assert.equal(await number.inputValue(), "47");

  // Sticky table header stays pinned with intact top/bottom borders after scrolling.
  const headerState = await page.evaluate(() => {
    const box = document.querySelector(".chapter-table-scroll");
    const th = box.querySelector("thead th");
    const style = getComputedStyle(th);
    return {
      top: th.getBoundingClientRect().top,
      boxTop: box.getBoundingClientRect().top,
      borderTopWidth: style.borderTopWidth,
      borderBottomWidth: style.borderBottomWidth,
    };
  });
  assert.equal(headerState.borderTopWidth, "2px");
  assert.equal(headerState.borderBottomWidth, "2px");
  assert.ok(
    headerState.top >= headerState.boxTop - 1,
    `expected sticky header inside scroll box: th.top=${headerState.top}, box.top=${headerState.boxTop}`
  );

  // Clicking another chapter row switches the PDF, and returning to chapter 5 switches back.
  await page.getByRole("checkbox", { name: "7 Part 7" }).click();
  await page.getByRole("img", { name: "PDF 67", exact: true }).waitFor();
  assert.equal(await number.inputValue(), "67");
  await page.getByRole("checkbox", { name: "5 Part 5" }).click();
  await page.getByRole("img", { name: "PDF 47", exact: true }).waitFor();
  assert.equal(await number.inputValue(), "47");

  // Fit-page fits the whole portrait PDF page inside the preview pane instead of clipping to a thin strip.
  const imgBox = await page.getByRole("img", { name: "PDF 47", exact: true }).boundingBox();
  const paneBox = await page.locator(".chapter-preview .page-image-scroll").boundingBox();
  assert.ok(imgBox && paneBox, "image and preview pane boxes exist");
  assert.ok(
    imgBox.height <= paneBox.height + 4,
    `expected fit-page image height (${imgBox.height}) <= pane height (${paneBox.height})`
  );
  // Toggle fit-width -> 100%, then back to fit-page.
  await page.getByRole("button", { name: "适应宽度" }).click();
  assert.equal(await page.locator(".chapter-preview .zoom-value").innerText(), "100%");
  await page.getByRole("button", { name: "适应整页" }).click();
  await page.getByRole("button", { name: "适应宽度" }).waitFor();

  // Dragging the resize handle changes preview height.
  const handle = page.locator(".chapter-preview .zoom-resize-handle");
  await handle.scrollIntoViewIfNeeded();
  const handleBox = await handle.boundingBox();
  assert.ok(handleBox, "resize handle exists");
  const heightBefore = (await page.locator(".chapter-preview .page-image-scroll").boundingBox()).height;
  await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2 + 120);
  await page.mouse.up();
  await page.waitForTimeout(200);
  const heightAfter = (await page.locator(".chapter-preview .page-image-scroll").boundingBox()).height;
  assert.ok(heightAfter > heightBefore + 40, `expected resized height (${heightAfter}) > before (${heightBefore})`);

  // Pop-out opens a large modal displaying the current page.
  await page.getByRole("button", { name: "大图", exact: true }).click();
  await page.getByRole("img", { name: "PDF 47 modal", exact: true }).waitFor();
  await page.keyboard.press("Escape");

  if (SHOTS) {
    await page.getByRole("checkbox", { name: "7 Part 7" }).click();
    await page.getByRole("img", { name: "PDF 67" }).waitFor();
    await page.getByRole("checkbox", { name: "7 Part 7" }).evaluate((e) => e.scrollIntoView({ block: "end" }));
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SHOTS, "preview-1440.png") });
    await page.setViewportSize({ width: 1920, height: 1000 });
    await page.getByRole("checkbox", { name: "7 Part 7" }).evaluate((e) => e.scrollIntoView({ block: "end" }));
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SHOTS, "preview-1920.png") });
  }
});

test("textbook directory sidebar hover-expands over workspace without reflow and expands cleanly on click", async () => {
  const pdf = path.join(app.dataRoot, "sidebar.pdf");
  execFileSync(findPython(), ["-c", MAKE_PDF, pdf]);
  const root = "/api/modules/textbook/workspaces";
  const book = await app.post(root, { title: "SidebarBook", subject: "Physics" });
  await app.post(`${root}/${book.id}/book/import-local`, { file_path: pdf, on_demand: true });
  for (let i = 0; (await app.get(`${root}/${book.id}`)).state.book?.status !== "indexed"; i++) {
    assert.ok(i < 100, "import did not finish");
    await new Promise((r) => setTimeout(r, 100));
  }
  const chapters = [1, 10, 20, 30].map((start, at) => ({
    chapter_no: String(at + 1),
    title: `Unit ${at + 1}`,
    start_page: start,
    end_page: start + 8,
    sections: [],
  }));
  await app.post(`${root}/${book.id}/book/slice-toc`, { chapters, page_offset: 5 });

  const page = await app.openTab("textbook", { settings: { directorySidebarCollapsed: true } });
  try {
    const sidebar = page.locator(".dir-sidebar");
    const expandedView = page.locator(".dir-sidebar-view--expanded");
    const resizer = page.locator(".dir-sidebar-resizer");
    const main = page.locator("main");

    await sidebar.waitFor();
    assert.equal((await sidebar.boundingBox()).width, 48);
    const mainBefore = (await main.boundingBox()).width;

    // 1. Hover expands as an overlay without reflowing <main> or changing flex slot width.
    await sidebar.hover();
    await page.locator(".dir-sidebar.is-hover-expanded").waitFor();
    await page.waitForFunction(() => {
      const el = document.querySelector(".dir-sidebar-view--expanded");
      return el && getComputedStyle(el).opacity === "1";
    });
    assert.equal((await expandedView.boundingBox()).width, 300);
    assert.equal((await sidebar.boundingBox()).width, 48);
    assert.equal((await main.boundingBox()).width, mainBefore);

    // Select the seeded book from the hover-expanded sidebar so ZoomPane is mounted.
    await expandedView.getByText("SidebarBook", { exact: true }).click();
    await page.getByRole("img", { name: "PDF 6", exact: true }).waitFor();

    // 2. Moving pointer away collapses the overlay back.
    await page.mouse.move(900, 450);
    await page.locator(".dir-sidebar.is-collapsed").waitFor();
    await page.waitForFunction(() => {
      const el = document.querySelector(".dir-sidebar-view--expanded");
      return el && el.getAttribute("aria-hidden") === "true";
    });
    assert.equal((await sidebar.boundingBox()).width, 48);
    assert.equal((await main.boundingBox()).width, mainBefore);

    // 3. Pinning from hover-expanded docks smoothly to 300px with an 8px resizer.
    await sidebar.hover();
    await page.locator(".dir-sidebar.is-hover-expanded").waitFor();
    await expandedView.getByRole("button", { name: "展开目录栏" }).click();
    await page.mouse.move(900, 450);
    await page.locator(".dir-sidebar.is-expanded").waitFor();
    await page.waitForTimeout(300);
    assert.equal((await sidebar.boundingBox()).width, 300);
    assert.equal((await resizer.boundingBox()).width, 8);

    // 4. Collapse back and settle to 48px.
    await expandedView.getByRole("button", { name: "折叠目录栏" }).click();
    await page.mouse.move(900, 450);
    await page.waitForFunction(() => {
      const el = document.querySelector(".dir-sidebar");
      return (
        el &&
        el.classList.contains("is-collapsed") &&
        !el.classList.contains("is-animating") &&
        Math.round(el.getBoundingClientRect().width) === 48
      );
    });

    // 5. Direct click-expand (via keyboard to bypass pointer hover) keeps expanded view full width
    //    and avoids ZoomPane thrashing mid-animation.
    await page.locator(".dir-sidebar-view--collapsed .dir-collapse-btn").focus();
    const probe = page.evaluate(
      () =>
        new Promise((resolve) => {
          const sidebarEl = document.querySelector(".dir-sidebar");
          const expEl = document.querySelector(".dir-sidebar-view--expanded");
          const sheetEl = document.querySelector(".page-image-sheet");
          const samples = [];
          const t0 = performance.now();
          function tick(now) {
            const t = now - t0;
            samples.push({
              t,
              sidebarW: sidebarEl.getBoundingClientRect().width,
              expW: expEl.getBoundingClientRect().width,
              sheetW: sheetEl ? sheetEl.style.width : null,
            });
            if (t < 360) requestAnimationFrame(tick);
            else resolve(samples);
          }
          requestAnimationFrame(tick);
        })
    );
    await page.keyboard.press("Enter");
    const samples = await probe;
    const minExpWidth = Math.min(...samples.map((s) => s.expW));
    const earlyZooms = new Set(
      samples.filter((s) => s.t <= 200 && s.sheetW !== null).map((s) => s.sheetW)
    );
    assert.ok(
      minExpWidth >= 295,
      `expected expanded sidebar view to stay un-squished (>=295px), got min=${minExpWidth}`
    );
    assert.ok(
      earlyZooms.size <= 2,
      `expected ZoomPane not to thrash during 200ms animation, saw ${[...earlyZooms].join(", ")}`
    );
    assert.equal(Math.round((await sidebar.boundingBox()).width), 300);

    // 6. Global setting in Settings -> General controls hover-expand and persists.
    await page.locator("button.settings-trigger-btn").click();
    const dialog = page.getByRole("dialog", { name: "设置" });
    const hoverToggle = dialog.getByRole("checkbox", { name: "目录栏折叠时鼠标悬停自动展开" });
    assert.equal(await hoverToggle.isChecked(), true);
    await hoverToggle.uncheck();
    await dialog.getByRole("button", { name: "关闭" }).click();
    await dialog.waitFor({ state: "detached" });

    assert.equal(
      await page.evaluate(() => JSON.parse(localStorage.getItem("heron.appSettings.v1") || "{}").directorySidebarHoverExpand),
      false
    );

    await expandedView.getByRole("button", { name: "折叠目录栏" }).click();
    await page.mouse.move(900, 450);
    await page.waitForFunction(() => {
      const el = document.querySelector(".dir-sidebar");
      return (
        el &&
        el.classList.contains("is-collapsed") &&
        !el.classList.contains("is-animating") &&
        Math.round(el.getBoundingClientRect().width) === 48
      );
    });

    await sidebar.hover();
    await page.waitForTimeout(250);
    assert.equal(await page.locator(".dir-sidebar.is-collapsed").count(), 1);
    assert.equal(Math.round((await sidebar.boundingBox()).width), 48);
    assert.equal(await expandedView.getAttribute("aria-hidden"), "true");

    // Re-enable setting and verify hover-expand works again.
    await page.locator("button.settings-trigger-btn").click();
    await hoverToggle.check();
    await dialog.getByRole("button", { name: "关闭" }).click();
    await dialog.waitFor({ state: "detached" });
    assert.equal(
      await page.evaluate(() => JSON.parse(localStorage.getItem("heron.appSettings.v1") || "{}").directorySidebarHoverExpand),
      true
    );

    await sidebar.hover();
    await page.locator(".dir-sidebar.is-hover-expanded").waitFor();
  } finally {
    await page.context().close();
  }
});
