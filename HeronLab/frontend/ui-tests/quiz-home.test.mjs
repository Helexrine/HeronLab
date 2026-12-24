import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

async function createDeck(title, itemCount = 1) {
  const deck = await app.post("/api/modules/quiz/decks", { title });
  for (let i = 1; i <= itemCount; i++) {
    await app.post(`/api/modules/quiz/decks/${deck.id}/items`, {
      prompt: `${title} question ${i}`,
      answer_canonical: `answer${i}`,
    });
  }
  return deck;
}

const createFolder = (name) => app.post("/api/folders", { module_type: "quiz", name });
const deckById = async (id) =>
  (await app.get("/api/modules/quiz/decks")).find((d) => d.id === id);
const folderNames = async () =>
  (await app.get("/api/folders?module_type=quiz"))
    .sort((a, b) => a.sort_order - b.sort_order)
    .map((f) => f.name);

const card = (deck) => page.locator(`[data-grid-item="${deck.id}"]`);
const tile = (folder) => page.locator(`[data-grid-folder="${folder.id}"]`);
const dialog = () => page.getByRole("dialog");

async function until(check, what) {
  for (let i = 0; i < 50; i++) {
    if (await check()) return;
    await page.waitForTimeout(100);
  }
  assert.fail(`Timed out waiting until ${what}`);
}

/** Drags by the corner handle to a point given as fractions of the target box. */
async function drag(source, target, fx, fy) {
  await target.scrollIntoViewIfNeeded();
  const from = await source.locator(".grid-nav-drag").first().boundingBox();
  const to = await target.boundingBox();
  await page.mouse.move(from.x + 3, from.y + 3);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width * fx, to.y + to.height * fy, { steps: 5 });
  await page.mouse.up();
}

test("the page title is readable in both themes", async () => {
  for (const theme of ["day", "night"]) {
    page = await app.openTab("quiz", { settings: { theme } });
    const [text, background] = await page
      .getByRole("heading", { name: "记忆测验" })
      .evaluate((el) => [
        getComputedStyle(el).color,
        getComputedStyle(el.closest(".panel")).backgroundColor,
      ]);
    const luminance = (rgb) => {
      const [r, g, b] = rgb.match(/[\d.]+/g).slice(0, 3).map((v) => {
        const c = Number(v) / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const [hi, lo] = [luminance(text), luminance(background)].sort((a, b) => b - a);
    assert.ok((hi + 0.05) / (lo + 0.05) >= 4.5, `${theme}: ${text} on ${background}`);
    if (theme === "day") await page.context().close();
  }
});

test("folders can be created, renamed and deleted without losing decks", async () => {
  const deck = await createDeck("Folder CRUD");
  page = await app.openTab("quiz");

  await page.getByRole("button", { name: "新建文件夹" }).click();
  await dialog().getByRole("textbox").fill("Exams");
  await dialog().getByRole("button", { name: "保存" }).click();
  const folderTile = page.locator("[data-grid-folder]", { hasText: "Exams" });
  await folderTile.waitFor();

  await folderTile.getByRole("button", { name: "重命名文件夹" }).click();
  await dialog().getByRole("textbox").fill("Finals");
  await dialog().getByRole("button", { name: "保存" }).click();
  const renamed = page.locator("[data-grid-folder]", { hasText: "Finals" });
  await renamed.waitFor();

  await card(deck).getByRole("checkbox").check();
  await page.getByRole("button", { name: "移入文件夹" }).click();
  await dialog().getByRole("radio", { name: "Finals" }).click();
  await dialog().getByRole("button", { name: "确认" }).click();
  await until(async () => (await deckById(deck.id)).folder_id, "the deck is in the folder");

  await renamed.click({ position: { x: 120, y: 90 } });
  await page.getByRole("button", { name: "删除文件夹" }).click();
  await dialog().getByRole("button", { name: "删除", exact: true }).click();
  await card(deck).waitFor();
  assert.deepEqual(await folderNames(), []);
  assert.equal((await deckById(deck.id)).folder_id, "");
});

test("drag and drop moves decks between folders and reorders folders", async () => {
  const deck = await createDeck("Dragged");
  const first = await createFolder("First");
  const second = await createFolder("Second");
  page = await app.openTab("quiz");

  await drag(card(deck), tile(first), 0.5, 0.5);
  await until(
    async () => (await deckById(deck.id)).folder_id === first.id,
    "the deck is dropped into the folder"
  );

  await tile(first).dblclick({ position: { x: 120, y: 90 } });
  await drag(tile(first).locator(`[data-grid-item="${deck.id}"]`), tile(second), 0.5, 0.5);
  await until(
    async () => (await deckById(deck.id)).folder_id === second.id,
    "the deck is dropped into the other folder"
  );

  await drag(tile(second), tile(first), 0.1, 0.5);
  await until(
    async () => (await folderNames()).join() === "Second,First",
    "the folders swap places"
  );
});

test("a deck name that is taken is refused", async () => {
  await createDeck("Taken");
  const deck = await createDeck("Free");
  page = await app.openTab("quiz");
  await card(deck).getByRole("button", { name: "重命名卡组" }).click();
  await dialog().getByRole("textbox").fill("taken");
  await dialog().getByRole("button", { name: "保存" }).click();
  await dialog().getByText("已存在同名卡组").waitFor();
  assert.equal((await deckById(deck.id)).title, "Free");
});

test("double click starts a quiz and answers are checked", async () => {
  const deck = await createDeck("Playable", 2);
  page = await app.openTab("quiz");
  await card(deck).dblclick({ position: { x: 120, y: 90 } });
  // Text decks open as a whole list; this one goes card by card.
  await page.getByRole("button", { name: "逐题弹出" }).click();
  // Question order is shuffled by default.
  const prompt = await page.getByText(/Playable question \d/).innerText();
  const input = page.getByPlaceholder("输入答案");
  await input.fill(`answer${prompt.at(-1)}`);
  await input.press("Enter");
  await page.getByText("回答正确").first().waitFor();
});

test("due items show as a badge and under messages", async () => {
  const deck = await createDeck("Due", 3);
  await app.post("/api/modules/quiz/review", { action: "add", deck_ids: [deck.id] });
  page = await app.openTab("textbook");
  await page.locator(".message-trigger").click();
  await page.getByText("今天有 3 项要复习").waitFor();
  assert.match(await page.locator('[data-rail-tab-id="review"]').innerText(), /3/);
  await page.getByRole("button", { name: "去复习" }).click();
  await page.getByRole("heading", { name: "复习", exact: true }).waitFor();
});

test("the directory sidebar shares the same folder operations", async () => {
  const book = await app.post("/api/modules/textbook/workspaces", { title: "Calculus" });
  const folder = await app.post("/api/folders", { module_type: "textbook", name: "Maths" });
  page = await app.openTab("textbook");
  const item = page.locator(`[data-dir-drop-item="${book.id}"]`);
  const from = await item.locator(".dir-drag-handle").boundingBox();
  const to = await page.locator(`[data-dir-drop-folder="${folder.id}"]`).boundingBox();
  await page.mouse.move(from.x + 5, from.y + 5);
  await page.mouse.down();
  await page.mouse.move(to.x + 100, to.y + 15, { steps: 6 });
  await page.mouse.up();
  await until(async () => {
    const books = await app.get("/api/modules/textbook/workspaces");
    return books.find((b) => b.id === book.id).folder_id === folder.id;
  }, "the workspace is in the folder");
});
