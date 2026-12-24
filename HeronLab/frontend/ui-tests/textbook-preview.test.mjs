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
