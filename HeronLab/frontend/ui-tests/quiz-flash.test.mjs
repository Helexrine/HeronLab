import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, afterEach, before, test } from "node:test";
import { crc32, deflateSync } from "node:zlib";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

/** A plain grey rectangle, different for every shade. */
function png(shade, width = 120, height = 40) {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), body.length + 4);
    return out;
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8;
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(width, shade)]);
  return Buffer.concat([
    Buffer.from("\x89PNG\r\n\x1a\n", "latin1"),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(Array(height).fill(row)))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

const asset = (name, shade) => ({
  ref: `assets/${name}`,
  content_base64: png(shade).toString("base64"),
});

async function createDeck(title) {
  const item = (n) => ({
    item_order: n,
    section_title: `Chapter ${n}`,
    prompt: "Which one is it?",
    answer_canonical: `Secret Name ${n}`,
    asset_ref: `assets/front${n}.png`,
    card_ref: "Shared card",
    card_type: "generic",
    disambiguation_hint: title,
    payload: { source: { book_page: 40 + n } },
  });
  const res = await app.post("/api/modules/quiz/import/ingest", {
    mode: "commit",
    conflict_policy: "reject",
    payload: {
      schema_version: 1,
      deck: { title, question_type: "text_recall", meta: { default_play_mode: "flash" } },
      items: [item(1), item(2), item(3)],
      cards: [
        {
          card_type: "generic",
          canonical_name: "Shared card",
          disambiguation_hint: title,
          structured: { images: [{ ref: "assets/mech.png", kind: "mechanism" }] },
        },
      ],
      assets: [asset("front1.png", 40), asset("front2.png", 90), asset("front3.png", 140), asset("mech.png", 190)],
    },
  });
  return res.deck_id;
}

const states = async (deckId) =>
  (await app.get(`/api/modules/quiz/decks/${deckId}/flash`)).states;

async function openDeck(title, options) {
  page = await app.openTab("quiz", options);
  await page.locator("main").getByText(title, { exact: true }).last().click();
  await page.locator("main").getByRole("button", { name: "开始测验" }).first().click();
  await card().waitFor().catch(async (err) => {
    await shot("flash-debug");
    throw err;
  });
}

const card = () => page.locator(".quiz-flash-card");
const itemId = () => card().getAttribute("data-item-id");

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}

test("a card hides its name until revealed, then the self-grade is kept", async () => {
  const deckId = await createDeck("Flash grading");
  await openDeck("Flash grading");
  await card().locator("img").first().waitFor();
  assert.doesNotMatch(await page.locator("main").innerText(), /Secret Name|Chapter \d/);
  assert.equal(await card().locator("img").count(), 1);

  const first = await itemId();
  await page.keyboard.press("Space");
  await card().getByText(/Secret Name/).waitFor();
  await card().locator("img").nth(1).waitFor();
  assert.match(await card().innerText(), /书第 4\d 页/);
  await page.keyboard.press("2");
  await page.locator(`.quiz-flash-card:not([data-item-id="${first}"])`).waitFor();
  assert.equal((await states(deckId)).find((s) => s.item_id === first).last_result, "unknown");

  // The other two come once each before any card repeats.
  const seen = [first];
  for (let i = 0; i < 2; i++) {
    seen.push(await itemId());
    await page.keyboard.press("Space");
    await card().getByRole("button", { name: /想起来了/ }).click();
    await page.getByText(i === 0 ? /3\/3/ : /第 2 轮/).waitFor();
  }
  assert.equal(new Set(seen).size, 3);

  await page.getByRole("button", { name: "没想起来的" }).click();
  await page.getByText(/1\/1/).waitFor();
  assert.equal(await itemId(), first);
});

test("a flagged card leaves the draw, can be exported and comes back fixed", async () => {
  const deckId = await createDeck("Flash problems");
  await openDeck("Flash problems");
  const first = await itemId();
  await card().getByRole("button", { name: "有问题" }).click();
  await card().getByLabel("图裁错").check();
  await card().getByLabel("备注").fill("cut off");
  await shot("flash-flag-panel");
  await card().getByRole("button", { name: "确认" }).click();
  await page.getByRole("button", { name: "有问题的卡 (1)" }).waitFor();
  assert.notEqual(await itemId(), first);

  // Undo puts the very card back.
  await page.getByRole("button", { name: /^撤销/ }).click();
  await page.locator(`.quiz-flash-card[data-item-id="${first}"]`).waitFor();

  await card().getByRole("button", { name: "有问题" }).click();
  await card().getByRole("button", { name: "确认" }).click();
  await page.getByRole("button", { name: "有问题的卡 (1)" }).click();

  // The folder is opened by the system; a test only needs it written.
  const exported = await app.post(`/api/modules/quiz/decks/${deckId}/flash/exports`);
  const manifestPath = path.join(exported.path, "manifest.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf-8"));
  await writeFile(path.join(exported.path, manifest.items[0].front_image), png(230));
  manifest.items[0].answer_canonical = "Corrected Name";
  await writeFile(manifestPath, JSON.stringify(manifest));

  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "关闭" }).click();
  await page.getByRole("button", { name: "有问题的卡 (1)" }).click();
  await shot("flash-problem-list");
  await dialog.getByRole("button", { name: "导回修复" }).click();
  await dialog.getByText("已更新 1 张").waitFor();
  await dialog.getByText("没有标记的卡。").waitFor();

  const items = (await app.get(`/api/modules/quiz/decks/${deckId}/items`)).items;
  const fixed = items.find((i) => i.id === first);
  assert.equal(fixed.answer_canonical, "Corrected Name");
  assert.notEqual(fixed.asset_ref, "assets/front1.png");
});
