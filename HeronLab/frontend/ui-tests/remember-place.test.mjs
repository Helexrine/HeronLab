// Coming back to a module, and the two page columns of the chapter table.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, startApp } from "./harness.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const ROOT = "/api/modules/textbook/workspaces";

const MAKE_PDF = `
import sys, pymupdf
doc = pymupdf.open()
for at in range(1, 41):
    page = doc.new_page()
    page.insert_text((72, 110), f"PDF page {at}", fontsize=16)
doc.save(sys.argv[1])
`;

let app;
before(async () => (app = await startApp()));
after(async () => app?.stop());

async function addBook(title) {
  const pdf = path.join(app.dataRoot, `${title}.pdf`);
  execFileSync(findPython(), ["-c", MAKE_PDF, pdf]);
  const book = await app.post(ROOT, { title, subject: "Chemistry" });
  await app.post(`${ROOT}/${book.id}/book/import-local`, { file_path: pdf, on_demand: true });
  await indexed(book.id);
  const chapters = [1, 11, 21].map((start, at) => ({
    chapter_no: String(at + 1),
    title: `Part ${at + 1}`,
    start_page: start,
    end_page: start + 8,
    sections: [],
  }));
  await app.post(`${ROOT}/${book.id}/book/slice-toc`, { chapters, page_offset: 5 });
  return { ...book, pdf };
}

async function indexed(id) {
  for (let i = 0; (await app.get(`${ROOT}/${id}`)).state.book?.status !== "indexed"; i++) {
    assert.ok(i < 100, "import did not finish");
    await new Promise((r) => setTimeout(r, 100));
  }
}

test("the book left open comes back, and typed PDF pages are kept", async () => {
  await addBook("First book");
  const second = await addBook("Second book");
  const page = await app.openTab("textbook", SHOTS ? { deviceScaleFactor: 2 } : {});
  await page.getByText("Second book", { exact: true }).first().click();

  const pdfFirst = page.getByLabel("2 PDF 页 1");
  const pdfLast = page.getByLabel("2 PDF 页 2");
  await pdfFirst.waitFor();
  // Grey guesses by the default offset, nothing saved.
  assert.equal(await pdfFirst.inputValue(), "");
  assert.equal(await pdfFirst.getAttribute("placeholder"), "16");
  await pdfFirst.fill("17");
  await pdfLast.fill("25");
  await page.getByText("你填的").waitFor();
  await page.getByRole("button", { name: "保存目录" }).click();
  await page.getByText("Contents saved.").waitFor();
  const saved = (await app.get(`${ROOT}/${second.id}`)).toc[1];
  assert.deepEqual([saved.pdf_start, saved.pdf_end, saved.pdf_source], [17, 25, "user"]);

  // A job that ends rereads the book; what is not saved stays.
  const title = page.locator('input[value="Part 3"]');
  await title.fill("Unsaved title");
  await app.post(`${ROOT}/${second.id}/book/import-local`, { file_path: second.pdf, on_demand: true });
  await indexed(second.id);
  await page.waitForTimeout(4000);
  assert.equal(await page.locator('input[value="Unsaved title"]').count(), 1);

  // Changing a printed page drops the PDF pages of that chapter.
  await page.getByLabel("2 书上页码 1").fill("12");
  assert.equal(await pdfFirst.inputValue(), "");
  await page.getByLabel("2 书上页码 1").fill("11");

  const main = page.locator("main");
  if (SHOTS) {
    await pdfFirst.fill("17");
    await pdfLast.fill("25");
    await page.getByRole("heading", { name: /步骤 B2|目录/ }).first().evaluate((e) => e.scrollIntoView());
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SHOTS, "chapter-table.png") });
  }
  await main.evaluate((e) => (e.scrollTop = 500));
  await page.waitForTimeout(300);
  const left = await main.evaluate((e) => e.scrollTop);

  const go = async (tab) => {
    await page.locator(`[data-rail-tab-id="${tab}"]`).click();
    await page.mouse.move(700, 895);
    await page.waitForTimeout(800);
  };
  await go("quiz");
  await go("textbook");
  await page.getByLabel("2 PDF 页 1").waitFor();
  assert.equal(await page.getByLabel("2 PDF 页 1").inputValue(), "17");
  await page.waitForTimeout(800);
  assert.equal(await main.evaluate((e) => e.scrollTop), left);

  // The same after the program is opened again.
  await page.reload();
  await go("textbook");
  await page.getByLabel("2 PDF 页 1").waitFor();
  assert.equal(await page.getByLabel("2 PDF 页 1").inputValue(), "17");

  await page.getByRole("heading", { name: /步骤 C/ }).evaluate((e) => e.scrollIntoView());
  await page.getByRole("button", { name: "映射到考纲拆解" }).waitFor();
  assert.equal(await page.getByRole("button", { name: "映射到考纲拆解" }).count(), 1);
  if (SHOTS) {
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SHOTS, "step-c-d.png") });
  }
});

test("the other modules come back to where they were left", async () => {
  await app.post("/api/knowledge/cards", { title: "Alkanes" });
  await app.post("/api/knowledge/cards", { title: "Alkenes" });
  // What the map remembered before this framework is carried over.
  const cards = (await app.get("/api/knowledge/graph")).cards;
  const page = await app.openTab("modules");
  const former = cards.find((c) => c.title === "Alkenes").id;
  await page.evaluate((id) => window.localStorage.setItem("heron.knowledge.lastCard.v1", id), former);
  const go = async (tab) => {
    await page.locator(`[data-rail-tab-id="${tab}"]`).click();
    await page.mouse.move(700, 895);
    await page.waitForTimeout(600);
  };
  await go("knowledge");
  await page.locator('.kg-node[data-kg-node="Alkenes"]').first().waitFor();

  await go("modules");
  await page.locator(".mm-module-card").nth(1).click();
  await page.locator(".mm-title").waitFor();
  const heading = await page.locator(".mm-title").innerText();

  // A chat page reopens the workspace whose instructions were open.
  await app.post("/api/modules/textbook/workspaces", { title: "Chat book", subject: "Chemistry" });
  await go("sessions");
  await page.getByRole("button", { name: "按工作区" }).click();
  const newChat = page.getByRole("button", { name: /: Chat book$/ });
  if (!(await newChat.isVisible())) await page.getByRole("button", { name: /^教材/ }).first().click();
  await newChat.click();
  const chatTitle = page.locator(".sessions-detail-title-group");
  await chatTitle.getByText("Chat book").waitFor();

  await go("modules");
  await page.locator(".mm-title").waitFor();
  assert.equal(await page.locator(".mm-title").innerText(), heading);

  await go("sessions");
  await chatTitle.getByText("Chat book").waitFor();

  // Review's settings page.
  await go("review");
  await page.getByRole("button", { name: "⚙" }).click();
  const reviewSettings = await page.locator("main h1, main h2").first().innerText();
  await go("textbook");
  await go("review");
  assert.equal(await page.locator("main h1, main h2").first().innerText(), reviewSettings);

  // A quiz's list of questions is reopened.
  const deck = await app.post("/api/modules/quiz/decks", { title: "Elements" });
  await go("quiz");
  await page.getByText("Elements", { exact: true }).first().click();
  await go("textbook");
  await go("quiz");
  await page.waitForTimeout(500);
  assert.equal(await page.evaluate(() => window.localStorage.getItem("heron.place.quiz.item")), JSON.stringify(deck.id ?? deck.deck?.id));
});
