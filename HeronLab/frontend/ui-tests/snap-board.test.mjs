import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
  for (let i = 1; i <= 12; i++) {
    const deck = await app.post("/api/modules/quiz/decks", { title: `Deck ${i}` });
    await app.post(`/api/modules/quiz/decks/${deck.id}/items`, {
      prompt: "question",
      answer_canonical: "answer",
    });
    await app.post(`/api/modules/quiz/decks/${deck.id}/reviews/enqueue`, {});
  }
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const block = (id) => page.locator(`[data-snap-id="${id}"]`);
const splitter = (name) => page.getByRole("separator", { name });
const columns = () => splitter("拖动调整左右宽度");
const rows = () => splitter("拖动调整上下高度");

async function boxes() {
  const [pending, overview, decks] = await Promise.all(
    ["pending-anki", "overview", "quiz-decks"].map((id) => block(id).boundingBox())
  );
  return { pending, overview, decks };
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

function assertStackedLeft({ pending, overview, decks }) {
  near(pending.x, overview.x, "same column");
  assert.ok(pending.y + pending.height <= overview.y, "pending is above overview");
  assert.ok(pending.x + pending.width <= decks.x, "both are left of the library");
  near(pending.y, decks.y, "tops line up");
  near(overview.y + overview.height, decks.y + decks.height, "bottoms line up");
}

test("small blocks are stacked left of the library and the page does not scroll", async () => {
  page = await app.openTab("quiz");
  assertStackedLeft(await boxes());
  const overflow = await page
    .locator(".container--workspace")
    .evaluate((el) => el.scrollHeight - el.clientHeight);
  assert.ok(overflow <= 0, `page scrolls by ${overflow}px`);
});

test("both splitters resize, keep a minimum, survive a reload and can be reset", async () => {
  page = await app.openTab("quiz");
  const start = await boxes();
  await dragBy(columns(), 120, 0);
  await dragBy(rows(), 0, -80);
  const resized = await boxes();
  near(resized.pending.width, start.pending.width + 120, "left width");
  near(resized.decks.width, start.decks.width - 120, "library width");
  near(resized.pending.height, start.pending.height - 80, "upper height");
  near(resized.overview.height, start.overview.height + 80, "lower height");

  await page.reload();
  await page.locator('[data-rail-tab-id="quiz"]').click();
  await page.mouse.move(720, 895);
  await page.waitForTimeout(500);
  const reloaded = await boxes();
  near(reloaded.pending.width, resized.pending.width, "stored width");
  near(reloaded.pending.height, resized.pending.height, "stored height");

  await dragBy(columns(), -900, 0);
  await dragBy(rows(), 0, -900);
  const smallest = await boxes();
  near(smallest.pending.width, 220, "minimum width");
  near(smallest.pending.height, 110, "minimum height");

  await columns().focus();
  await page.keyboard.press("ArrowRight");
  assert.ok((await boxes()).pending.width > smallest.pending.width + 10, "arrow key widens");

  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByText("重置布局").click();
  const reset = await boxes();
  near(reset.pending.width, start.pending.width, "reset width");
  near(reset.pending.height, start.pending.height, "reset height");
});

test("Escape cancels a resize", async () => {
  page = await app.openTab("quiz");
  const start = await boxes();
  const bar = await columns().boundingBox();
  await page.mouse.move(bar.x + 5, bar.y + 100);
  await page.mouse.down();
  await page.mouse.move(bar.x + 150, bar.y + 100, { steps: 3 });
  assert.ok((await boxes()).pending.width > start.pending.width + 100);
  await page.keyboard.press("Escape");
  await page.mouse.up();
  near((await boxes()).pending.width, start.pending.width, "width");
});

test("blocks can be swapped, pulled out and stacked again by dragging", async () => {
  page = await app.openTab("quiz");
  const start = await boxes();

  await dropBlock("quiz-decks", "overview", 0.1, 0.5);
  const swapped = await boxes();
  assert.ok(swapped.decks.x < swapped.pending.x, "the library is on the left");
  near(swapped.decks.width, start.decks.width, "library keeps its width");
  near(swapped.pending.x, swapped.overview.x, "still stacked");

  await dropBlock("overview", "pending-anki", 0.5, 0.1);
  const reordered = await boxes();
  assert.ok(reordered.overview.y < reordered.pending.y, "overview is on top");

  await dropBlock("pending-anki", "quiz-decks", 0.1, 0.5);
  const pulled = await boxes();
  assert.ok(pulled.pending.x < pulled.decks.x, "pending is left of the library");
  assert.ok(pulled.overview.y > pulled.pending.y, "overview got its own row");

  await dropBlock("overview", "pending-anki", 0.5, 0.9);
  assertStackedLeft(await boxes());
});

test("a layout stored by an older version still opens", async () => {
  page = await app.openTab("quiz");
  await page.evaluate(() =>
    localStorage.setItem(
      "heron.snapBoard.v1.quiz-home",
      JSON.stringify([
        { type: "full", id: "quiz-decks" },
        { type: "split", left: "overview", right: "pending-anki" },
      ])
    )
  );
  await page.reload();
  await page.locator('[data-rail-tab-id="quiz"]').click();
  await block("overview").waitFor();
  const { pending, overview, decks } = await boxes();
  assert.ok(decks.y + decks.height <= overview.y);
  assert.ok(overview.x + overview.width <= pending.x);
  near(overview.width, pending.width, "even columns");
});

test("a narrow window shows one column without splitters", async () => {
  page = await app.openTab("quiz", { viewport: { width: 800, height: 900 } });
  const { pending, overview, decks } = await boxes();
  near(pending.x, decks.x, "one column");
  assert.ok(pending.y + pending.height <= overview.y && overview.y + overview.height <= decks.y);
  assert.equal(await columns().count(), 0);
});
