import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

let book;

before(async () => {
  app = await startApp();
  book = await app.post("/api/modules/textbook/workspaces", { title: "Calculus" });
  for (let i = 1; i <= 12; i++) {
    await app.post("/api/modules/quiz/decks", { title: `Deck ${i}` });
  }
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const block = (id) => page.locator(`[data-snap-id="${id}"]`);
const splitter = (name) => page.getByRole("separator", { name });
const columns = () => splitter("拖动调整左右宽度");
const rows = () => splitter("拖动调整上下高度");

/** Two small blocks stacked left of a large one; the fourth block has its own row. */
const LAYOUT = [
  { type: "split", left: ["stepB", "stepB2"], right: "stepC", leftShare: 0.27 },
  { type: "full", id: "stepD" },
];

async function showBook() {
  await page.locator(`[data-dir-drop-item="${book.id}"]`).click();
  await block("stepC").waitFor();
}

async function openBoard(options, layout = LAYOUT) {
  page = await app.openTab("textbook", options);
  await page.evaluate(
    (value) => localStorage.setItem("heron.snapBoard.v1.textbook", value),
    JSON.stringify(layout)
  );
  await page.reload();
  await page.locator('[data-rail-tab-id="textbook"]').click();
  await page.mouse.move(720, 895);
  await page.waitForTimeout(500);
  await showBook();
}

async function boxes() {
  const [upper, lower, main] = await Promise.all(
    ["stepB", "stepB2", "stepC"].map((id) => block(id).boundingBox())
  );
  return { upper, lower, main };
}

async function dragBy(locator, dx, dy) {
  const box = await locator.boundingBox();
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y + dy, { steps: 5 });
  await page.mouse.up();
}

async function dropBlock(id, targetId, fx, fy) {
  const from = await block(id).locator(".snap-drag-triangle").first().boundingBox();
  const to = await block(targetId).boundingBox();
  await page.mouse.move(from.x + 3, from.y + 3);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width * fx, to.y + to.height * fy, { steps: 5 });
  await page.mouse.up();
}

const near = (actual, expected, what) =>
  assert.ok(Math.abs(actual - expected) <= 3, `${what}: ${actual}, expected about ${expected}`);

function assertStackedLeft({ upper, lower, main }) {
  near(upper.x, lower.x, "same column");
  assert.ok(upper.y + upper.height <= lower.y, "the upper block is above the lower one");
  assert.ok(upper.x + upper.width <= main.x, "both are left of the main block");
  near(upper.y, main.y, "tops line up");
  near(lower.y + lower.height, main.y + main.height, "bottoms line up");
}

test("the quiz home keeps its overview left of the library and does not scroll", async () => {
  page = await app.openTab("quiz");
  const overview = await block("overview").boundingBox();
  const decks = await block("quiz-decks").boundingBox();
  assert.ok(overview.x + overview.width <= decks.x, "the overview is left of the library");
  near(overview.y, decks.y, "tops line up");
});

test("small blocks are stacked left of the large one", async () => {
  await openBoard();
  assertStackedLeft(await boxes());
});

test("both splitters resize, keep a minimum, survive a reload and can be reset", async () => {
  await openBoard();
  const start = await boxes();
  await dragBy(columns(), 120, 0);
  await dragBy(rows(), 0, -80);
  const resized = await boxes();
  near(resized.upper.width, start.upper.width + 120, "left width");
  near(resized.main.width, start.main.width - 120, "large block width");
  near(resized.upper.height, start.upper.height - 80, "upper height");
  near(resized.lower.height, start.lower.height + 80, "lower height");

  await page.reload();
  await page.locator('[data-rail-tab-id="textbook"]').click();
  await page.mouse.move(720, 895);
  await page.waitForTimeout(500);
  await showBook();
  const reloaded = await boxes();
  near(reloaded.upper.width, resized.upper.width, "stored width");
  near(reloaded.upper.height, resized.upper.height, "stored height");

  await dragBy(columns(), -900, 0);
  await dragBy(rows(), 0, -900);
  const smallest = await boxes();
  near(smallest.upper.width, 220, "minimum width");
  near(smallest.upper.height, 110, "minimum height");

  await columns().focus();
  await page.keyboard.press("ArrowRight");
  assert.ok((await boxes()).upper.width > smallest.upper.width + 10, "arrow key widens");

  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByText("重置布局").click();
  // The textbook's default layout is one full-width row per block. The board redraws
  // itself, so wait for that before measuring.
  await page.locator(".snap-row--tiled").waitFor({ state: "detached" });
  await block("stepC").waitFor();
  const reset = await boxes();
  near(reset.upper.width, reset.main.width, "reset width");
  assert.ok(reset.upper.y + reset.upper.height <= reset.lower.y, "reset to separate rows");
});

test("Escape cancels a resize", async () => {
  await openBoard();
  const start = await boxes();
  const bar = await columns().boundingBox();
  await page.mouse.move(bar.x + 5, bar.y + 100);
  await page.mouse.down();
  await page.mouse.move(bar.x + 150, bar.y + 100, { steps: 3 });
  assert.ok((await boxes()).upper.width > start.upper.width + 100);
  await page.keyboard.press("Escape");
  await page.mouse.up();
  near((await boxes()).upper.width, start.upper.width, "width");
});

test("blocks can be swapped, pulled out and stacked again by dragging", async () => {
  await openBoard();
  const start = await boxes();

  await dropBlock("stepC", "stepB2", 0.1, 0.5);
  const swapped = await boxes();
  assert.ok(swapped.main.x < swapped.upper.x, "the large block is on the left");
  near(swapped.main.width, start.main.width, "the large block keeps its width");
  near(swapped.upper.x, swapped.lower.x, "still stacked");

  await dropBlock("stepB2", "stepB", 0.5, 0.1);
  const reordered = await boxes();
  assert.ok(reordered.lower.y < reordered.upper.y, "the lower block is on top");

  await dropBlock("stepB", "stepC", 0.1, 0.5);
  const pulled = await boxes();
  assert.ok(pulled.upper.x < pulled.main.x, "it is left of the large block");
  assert.ok(pulled.lower.y > pulled.upper.y, "the other got its own row");

  await dropBlock("stepB2", "stepB", 0.5, 0.9);
  assertStackedLeft(await boxes());
});

test("a layout stored by an older version still opens", async () => {
  await openBoard({}, [
    { type: "full", id: "stepC" },
    { type: "split", left: "stepB2", right: "stepB" },
    // A block that is gone is dropped from the stored layout.
    { type: "full", id: "removed-block" },
    { type: "full", id: "stepD" },
  ]);
  const { upper, lower, main } = await boxes();
  assert.ok(main.y + main.height <= lower.y);
  assert.ok(lower.x + lower.width <= upper.x);
  near(lower.width, upper.width, "even columns");
});

test("a narrow window shows one column without splitters", async () => {
  await openBoard({ viewport: { width: 800, height: 900 } });
  const { upper, lower, main } = await boxes();
  near(upper.x, main.x, "one column");
  assert.ok(upper.y + upper.height <= lower.y && lower.y + lower.height <= main.y);
  assert.equal(await columns().count(), 0);
});
