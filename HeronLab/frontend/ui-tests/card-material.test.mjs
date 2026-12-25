// A second book on a card that already has a text: the update draft, the card's material and its
// earlier texts, against a scripted model.
import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp, startFakeModel } from "./harness.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
const FIRST = [
  ["reaction", "Hydrazine is made by oxidizing ammonia with hypochlorite."],
  ["fact", "Hydrazine is a weaker base than ammonia."],
  ["data", "The N-N distance in hydrazine is 145 pm."],
  ["fact", "Hydrazine is used to remove dissolved oxygen from boiler water."],
];
const SECOND = [
  ["reaction", "Hydrazine is made by oxidizing ammonia with hypochlorite."],
  ["reaction", "Gelatine is added to suppress a side reaction catalysed by metal ions."],
  ["data", "The N-N distance in hydrazine is 147 pm."],
];
const TEXT = [
  "**Preparation.** Hydrazine is made by oxidizing ammonia with hypochlorite [#1].",
  "**Structure.** The N–N distance is 145 pm [#3].",
  "**Properties.** Hydrazine is a weaker base than ammonia [#2]. It removes dissolved oxygen from boiler water [#4].",
].join("\n\n");

const answers = [];
/** The answers of the model from here on, by words in its instructions. */
const script = (extracted, extra) => {
  answers.splice(
    0,
    answers.length,
    ["list of self-contained items", { items: extracted.map(([kind, text]) => ({ kind, text, page: 428 })), suspects: [] }],
    ["plan knowledge cards", { cards: [{ title: "Hydrazine", items: [1], covers: "" }], reply: "" }],
    ["Assign every item", { assignments: extracted.map((_, i) => ({ item: i + 1, cards: ["k1"], confident: true })) }],
    ...extra
  );
};

let app;
let model;
let page;
let card;

async function finished(job) {
  for (let i = 0; i < 100; i++) {
    const now = await app.get(`/api/jobs/${job.id}`);
    if (!["queued", "running"].includes(now.status)) {
      assert.notEqual(now.status, "failed", now.error);
      return now;
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error("the job does not end");
}

/** Maps a whole new book onto the card, up to the drafts. */
async function mapBook(title, texts) {
  const source = path.join(app.dataRoot, `${title}.md`);
  await writeFile(source, `<a id="p0428"></a>\n\n## 11.1 Hydrazine\n\n${texts.map(([, text]) => text).join("\n\n")}\n`);
  const book = await app.post("/api/modules/textbook/workspaces", { title, subject: "Chemistry" });
  await app.post(`/api/modules/textbook/workspaces/${book.id}/book/import-local`, { file_path: source });
  const sections = await app.get(`/api/modules/textbook/workspaces/${book.id}/sections`);
  const { key } = sections.find((s) => s.title === "Hydrazine");
  await finished(await app.post(`/api/modules/textbook/workspaces/${book.id}/sections/extract`, { keys: [key] }));
  const unit = { module: "textbook", kind: "text_item", workspace_id: book.id, key };
  const { run_id, job } = await app.post("/api/knowledge/mapping/runs", { sections: [unit] });
  await finished(job);
  await finished((await app.post(`/api/knowledge/mapping/runs/${run_id}/confirm`)).job);
  return run_id;
}

const bodyOf = async () => (await app.get(`/api/knowledge/cards/${card}/body`)).body;

before(async () => {
  model = await startFakeModel(answers);
  app = await startApp();
  await app.post("/api/global/llm-profiles", model.profile);
  script(FIRST, [["Write the text of one knowledge card", { markdown: TEXT }]]);
  const run = await mapBook("Greenwood", FIRST);
  await finished(await app.post(`/api/knowledge/mapping/runs/${run}/drafts/k1`, { feedback: "" }));
  await app.post(`/api/knowledge/mapping/runs/${run}/drafts/k1/write`, { mode: "replace" });
  card = (await app.get("/api/knowledge/graph")).cards[0].id;
  await app.put(`/api/knowledge/cards/${card}/body`, { body: `${await bodyOf()}\n\n我自己写的一段。` });
  // The old items are 4 to 7 in the second pass.
  script(SECOND, [
    ["Find the NEW items that repeat OLD ones", { repeats: [{ items: [3, 6], type: "differs", confident: true, note: "键长不同" }] }],
    [
      "Do not rewrite it",
      {
        edits: [
          { after: 1, markdown: "Gelatine is added to suppress a side reaction catalysed by metal ions [#2]." },
          { replace: 2, markdown: "**Structure.** The N–N distance is given differently:\n\n| | Greenwood | Housecroft |\n| --- | --- | --- |\n| N–N distance | 145 pm [#6] | 147 pm [#3] |" },
        ],
      },
    ],
  ]);
  await mapBook("Housecroft", SECOND);
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const tab = (name) => page.getByRole("tab", { name });

async function shot(label) {
  if (!SHOTS) return;
  await page.mouse.move(5, 5);
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${SHOTS}/${label}.png` });
}

test("a second book adds to the text and leaves the rest", async () => {
  const before = await bodyOf();
  page = await app.openTab("knowledge", { deviceScaleFactor: SHOTS ? 2 : 1 });
  await page.getByRole("img", { name: "材料有变化" }).first().waitFor();
  await button("映射记录 2").click();
  await button("继续").first().click();
  await page.getByText("卡片上原有").first().waitFor({ state: "attached" }).catch(() => undefined);
  await shot("1-跨书查重");
  await page.getByRole("button", { name: /4 短文$/ }).click();
  await button("让 AI 写这张的短文").click();
  await page.getByText("✓ 原来的 4 处出处都还在").waitFor();
  await page.getByText("✓ 新增 3 条都用上了").waitFor();
  await page.getByText("1 处数值不同，已并列").waitFor();
  await page.getByText("Housecroft 3 条（新增 3 条，其中 1 条和原有的说的一样）").waitFor();
  await page.getByText("补进已有短文 · 新增 3 条").first().waitFor();
  assert.equal(await page.getByText("我自己写的一段。").count(), 0);
  await shot("2-只看改动");
  await tab("看全文").click();
  await page.getByText("我自己写的一段。").waitFor();
  await shot("3-看全文");
  assert.equal(await bodyOf(), before);

  await button("写入图谱，看下一张").click();
  await page.getByText("已写入图谱 ✓").first().waitFor();
  const body = await bodyOf();
  assert.ok(body.endsWith("\n\n我自己写的一段。"));
  assert.match(body, /hypochlorite \[G p\. 428\]\(#src[^)]+\) \[H p\. 428\]/);
});

test("the card shows its material and gives an earlier text back", async () => {
  const written = await bodyOf();
  await button("返回导图").click();
  await button("导图").click();
  await page.getByRole("img", { name: "材料有变化" }).waitFor({ state: "detached" });
  await page.locator(".kg-canvas .kg-node-name").first().click();
  const reader = page.getByRole("region", { name: "Hydrazine" });
  await reader.getByRole("tab", { name: "材料 7" }).click();
  await reader.getByRole("tab", { name: "Housecroft 3" }).click();
  assert.equal(await reader.locator("tbody tr").count(), 3);
  await reader.getByRole("tab", { name: "全部 7" }).click();
  await shot("4-卡片材料");

  await reader.getByRole("tab", { name: "以前的版本 2" }).click();
  await reader.getByText("我自己写的一段。").waitFor();
  await shot("5-以前的版本");
  await button("换回这一版", reader).click();
  await reader.getByRole("tab", { name: "阅读", selected: true }).waitFor();
  const restored = await bodyOf();
  assert.ok(restored !== written && restored.endsWith("我自己写的一段。") && !restored.includes("Gelatine"));

  // The second book is news to this text again.
  await reader.getByRole("tab", { name: /^材料 7/ }).click();
  await reader.getByText(/写短文之后/).waitFor();
  await shot("6-材料有变化");
  await button("按新材料更新短文", reader).click();
  await page.getByRole("heading", { name: "更新短文「Hydrazine」" }).waitFor();
  assert.equal(await bodyOf(), restored);
});

test("books get the short names the user wants", async () => {
  await page.getByRole("button", { name: /映射设置/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /写短文/ }).click();
  await dialog.getByLabel("Greenwood").fill("GE");
  await dialog.getByLabel("Housecroft").fill("ge");
  await shot("7-书名缩写");
  await button("✓", dialog).click();
  await dialog.getByText(/有两本书的缩写都是/).waitFor();
  await dialog.getByLabel("Housecroft").fill("HS");
  await button("✓", dialog).click();
  await dialog.waitFor({ state: "detached" });
  const { books } = await app.get("/api/knowledge/mapping/settings");
  assert.deepEqual(books.map((b) => b.short), ["GE", "HS"]);
});
