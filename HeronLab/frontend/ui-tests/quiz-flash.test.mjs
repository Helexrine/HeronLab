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

test("a typed answer is judged, preselects the grade and Enter confirms it", async () => {
  const deckId = await createDeck("Flash typing");
  await openDeck("Flash typing");
  const box = page.getByRole("textbox", { name: "输入反应名，回车" });
  const first = await itemId();
  const item = (await app.get(`/api/modules/quiz/decks/${deckId}/items`)).items.find((i) => i.id === first);

  // Space, 1 and 2 are ordinary text while something is typed.
  await box.pressSequentially("secret name 1 2");
  assert.equal(await card().locator("[data-verdict]").count(), 0);
  await box.fill(item.answer_canonical.toLowerCase());
  await box.press("Enter");
  await card().locator('[data-verdict="right"]').waitFor();
  assert.equal(await itemId(), first);
  assert.equal(await card().getByRole("button", { name: /想起来了/ }).getAttribute("aria-pressed"), "true");
  await page.waitForTimeout(400);
  await page.keyboard.press("Enter");
  await page.locator(`.quiz-flash-card:not([data-item-id="${first}"])`).waitFor();
  assert.equal((await states(deckId)).find((s) => s.item_id === first).last_result, "known");

  await box.fill("something else");
  await box.press("Enter");
  await card().locator('[data-verdict="wrong"]').waitFor();
  assert.equal(await card().getByRole("button", { name: /没想起来/ }).getAttribute("aria-pressed"), "true");
  await page.keyboard.press("1"); // the grade can still be changed
  await box.waitFor();

  // An empty box only turns the card over, with nothing preselected.
  const third = await itemId();
  await box.press("Enter");
  await card().getByRole("button", { name: /想起来了/ }).waitFor();
  await page.waitForTimeout(400);
  await page.keyboard.press("Enter");
  assert.equal(await itemId(), third);
  assert.equal(await card().locator("[data-verdict]").count(), 0);
});

test("a flash-only deck offers nothing else, and chapters can be searched", async () => {
  const deckId = await createDeck("Flash only");
  const res = await fetch(`${app.base}/api/modules/quiz/decks/${deckId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ meta: { play_modes: ["flash"] } }),
  });
  assert.ok(res.ok);
  await openDeck("Flash only");
  const main = page.locator("main");
  assert.equal(await main.getByRole("button", { name: "逐题弹出" }).count(), 0);
  assert.equal(await main.getByRole("button", { name: /加入复习/ }).count(), 0);
  assert.equal(await main.getByRole("button", { name: "小卡抽屉" }).count(), 0);
  const added = await app.post("/api/modules/quiz/review", { action: "add", deck_ids: [deckId] });
  assert.deepEqual(added.changed, []);

  await page.getByRole("button", { name: "选章节" }).click();
  await card().waitFor({ state: "detached" });
  await page.getByRole("searchbox", { name: "搜索章节" }).fill("chapter 2");
  await page.getByRole("button", { name: "全选" }).click();
  assert.equal(await page.locator(".quiz-section-row").count(), 1);
  assert.match(await page.locator(".quiz-section-row").innerText(), /Chapter 2\s+\d+ 张/);
  await page.getByRole("searchbox", { name: "搜索章节" }).fill("");
  await page.getByRole("button", { name: "清空" }).click();
  const boxes = page.locator(".quiz-section-row input");
  const total = await boxes.count();
  await boxes.first().click();
  await boxes.last().click({ modifiers: ["Shift"] });
  assert.equal(await page.locator(".quiz-section-row input:checked").count(), total);
  await page.getByRole("button", { name: "清空" }).click();
  await boxes.nth(1).press("Space");
  await shot("flash-chapters");
  await page.getByRole("button", { name: "开始抽卡（已选 1）" }).click();
  await page.getByText(/1\/1/).waitFor();
  assert.doesNotMatch(await main.innerText(), /Chapter \d/);

  await main.getByRole("button", { name: "条目管理" }).click();
  await main.getByText("Secret Name 1").first().waitFor();
  assert.equal(await main.getByRole("button", { name: /加入复习/ }).count(), 0);
});

test("written explanations sit above the picture, with the overview folded", async () => {
  await app.post("/api/modules/quiz/import/ingest", {
    mode: "commit",
    payload: {
      schema_version: 1,
      deck: { title: "Explained", question_type: "text_recall", meta: { play_modes: ["flash"] } },
      items: [1, 2].map((n) => ({
        prompt: "Which?",
        answer_canonical: `Explained ${n}`,
        card_ref: "Mech",
        card_type: "generic",
        disambiguation_hint: "Explained",
        payload: { explanation: "Instance line one\n<b>line two</b>" },
      })),
      cards: [
        {
          card_type: "generic",
          canonical_name: "Mech",
          disambiguation_hint: "Explained",
          body_md: "Mechanism words",
          structured: {
            overview: "Why it\nmatters",
            images: [{ ref: "assets/m.png", kind: "mechanism" }],
          },
        },
      ],
      assets: [asset("m.png", 120)],
    },
  });
  await openDeck("Explained");
  await page.keyboard.press("Space");
  await card().locator(".quiz-flash-back img").waitFor();
  const order = await card()
    .locator(".quiz-flash-back > *")
    .evaluateAll((nodes) => nodes.slice(1).map((n) => n.querySelector("img") ? "image" : n.innerText.trim()));
  assert.deepEqual(order, ["Instance line one\n<b>line two</b>", "Mechanism words", "image", "重点"]);
  assert.equal(await card().getByText("Why it").isVisible(), false);
  await shot("flash-explained");

  // Opening the overview from the keyboard must not grade the card.
  const first = await itemId();
  await card().locator("summary").focus();
  await page.waitForTimeout(400);
  await page.keyboard.press("Enter");
  await card().getByText("Why it").waitFor();
  assert.equal(await itemId(), first);

  await page.keyboard.press("1");
  await page.locator(`.quiz-flash-card:not([data-item-id="${first}"])`).waitFor();
  await page.keyboard.press("Space");
  await card().locator("summary").waitFor();
  assert.equal(await card().getByText("Why it").isVisible(), false);
});

test("explanation crops show in order and overview pictures stay folded", async () => {
  await app.post("/api/modules/quiz/import/ingest", {
    mode: "commit",
    payload: {
      schema_version: 1,
      deck: { title: "Cropped", question_type: "text_recall", meta: { play_modes: ["flash"] } },
      items: [
        {
          prompt: "Which?",
          answer_canonical: "Crop",
          card_ref: "Crops",
          card_type: "generic",
          disambiguation_hint: "Cropped",
          payload: { explanation_images: ["assets/said.png"] },
        },
      ],
      cards: [
        {
          card_type: "generic",
          canonical_name: "Crops",
          disambiguation_hint: "Cropped",
          structured: {
            images: [
              { ref: "assets/over.png", kind: "overview" },
              { ref: "assets/how.png", kind: "mechanism" },
            ],
          },
        },
      ],
      assets: [asset("said.png", 70), asset("over.png", 120), asset("how.png", 170)],
    },
  });
  await openDeck("Cropped");
  await page.keyboard.press("Space");
  const shown = card().locator(".quiz-flash-back img:visible");
  await shown.nth(1).waitFor();
  assert.equal(await shown.count(), 2);
  assert.equal(await shown.first().evaluate((n) => Boolean(n.closest("[data-explanation-image]"))), true);
  await card().locator("summary").click();
  await shown.nth(2).waitFor();
});

test("a zip deck is imported from the file picker", async () => {
  const file = path.join(app.dataRoot, "zipped.zip");
  await writeFile(
    file,
    zip({
      "deck.json": JSON.stringify({
        schema_version: 1,
        deck: { title: "Zipped", question_type: "text_recall", meta: { play_modes: ["flash"] } },
        items: [{ prompt: "Which?", answer_canonical: "Zed", asset_ref: "assets/z.png" }],
      }),
      "assets/z.png": png(60),
    })
  );
  page = await app.openTab("quiz");
  await page.locator("main").getByRole("button", { name: /^导入( \(\d+\))?$/ }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /卡组文件/ }).click();
  await dialog.locator("input[type=file]").setInputFiles(file);
  await dialog.getByRole("button", { name: "导入", exact: true }).click();
  await dialog.getByText("已导入“Zipped”").waitFor();
  await dialog.getByRole("button", { name: "继续导入" }).click();
  await dialog.locator("input[type=file]").setInputFiles(file);
  await dialog.getByRole("button", { name: "导入", exact: true }).click();
  await dialog.getByText("和已有卡组「Zipped」重复").waitFor();
  assert.doesNotMatch(await dialog.innerText(), /slug|deck-[0-9a-f]{8}/);
  await dialog.getByRole("button", { name: "导入为新卡组" }).click();
  await dialog.getByText("已导入“Zipped”").waitFor();
});

/** A zip with stored (uncompressed) entries. */
function zip(files) {
  const parts = [];
  const central = [];
  let offset = 0;
  for (const [name, content] of Object.entries(files)) {
    const data = Buffer.from(content);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc32(data), 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(Buffer.byteLength(name), 26);
    const entry = Buffer.alloc(46);
    entry.writeUInt32LE(0x02014b50, 0);
    entry.writeUInt16LE(20, 4);
    local.copy(entry, 6, 4, 30);
    entry.writeUInt32LE(offset, 42);
    parts.push(local, Buffer.from(name), data);
    central.push(entry, Buffer.from(name));
    offset += 30 + Buffer.byteLength(name) + data.length;
  }
  const directory = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(Object.keys(files).length, 8);
  end.writeUInt16LE(Object.keys(files).length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...parts, directory, end]);
}

test("a name shared by two reactions asks for the whole name", async () => {
  const ingest = await app.post("/api/modules/quiz/import/ingest", {
    mode: "commit",
    payload: {
      schema_version: 1,
      deck: {
        title: "Shared names",
        question_type: "text_recall",
        meta: { play_modes: ["flash"], name_answers: true },
      },
      items: [
        { prompt: "A", answer_canonical: "Claisen Condensation" },
        { prompt: "B", answer_canonical: "Claisen Rearrangement" },
      ],
    },
  });
  assert.ok(ingest);
  await openDeck("Shared names");
  const box = page.getByRole("textbox", { name: "输入反应名，回车" });
  await box.fill("claisen");
  await box.press("Enter");
  await card().locator("[data-ambiguous]").waitFor();
  assert.equal(await box.inputValue(), "claisen");
  assert.equal(await card().locator("[data-verdict]").count(), 0);
  const prompt = await card().innerText();
  await box.fill(prompt.includes("A") ? "claisen condensation" : "claisen rearrangement");
  await box.press("Enter");
  await card().locator("[data-verdict]").waitFor();
});
