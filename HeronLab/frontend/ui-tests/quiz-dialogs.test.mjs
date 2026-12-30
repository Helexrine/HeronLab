import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const dialog = () => page.getByRole("dialog");
/** Kept for a person to look at, when HERON_UI_SHOTS names a folder. */
async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png` });
  }
}
const listDecks = () => app.get("/api/modules/quiz/decks");

async function writeWordbook(name, content) {
  const file = path.join(app.dataRoot, name);
  await writeFile(file, content, "utf-8");
  return file;
}

async function openImport(source) {
  await page.locator("main").getByRole("button", { name: /^导入( \(\d+\))?$/ }).first().click();
  if (source) await dialog().getByRole("button", { name: source }).click();
}

const importButton = () => dialog().getByRole("button", { name: "导入", exact: true });

const jsonDeck = (title, items) =>
  JSON.stringify({ schema_version: 1, deck: { title, question_type: "text_recall" }, items });

async function startWordbookImport(file, llmLabel) {
  await openImport();
  await dialog().getByLabel(/单词书文件/).fill(file);
  await dialog().getByRole("button", { name: "LLM 模型" }).click();
  await page.getByRole("option", { name: llmLabel }).click();
  await dialog().getByRole("button", { name: "开始识别" }).click();
}

test("a wordbook becomes a draft and then a deck", async () => {
  const file = await writeWordbook(
    "core-words.md",
    "# Unit 1\n\n- **esoteric** (adj.) intended for few\n- **veracity** (n.) accuracy\n"
  );
  page = await app.openTab("quiz");
  await startWordbookImport(file, /离线/);

  await dialog().locator('[aria-current="step"]', { hasText: "检查" }).waitFor();
  assert.equal(await dialog().locator("tbody tr").count(), 2);
  await shot("quiz-import-check");
  await importButton().click();
  await dialog().getByText("已导入“core-words”").waitFor();
  assert.equal((await listDecks()).filter((d) => d.item_count === 2).length, 1);
  await dialog().getByRole("button", { name: "查看卡组" }).click();
  await dialog().waitFor({ state: "detached" });
});

test("a deck file goes straight in, and one that is there already is shown first", async () => {
  const text = jsonDeck("Capitals", [{ prompt: "France", answer_canonical: "Paris" }]);
  page = await app.openTab("quiz");
  await openImport(/卡组文件/);
  await dialog().getByRole("textbox", { name: "卡组文件" }).fill(text);
  await shot("quiz-import-json");
  await importButton().click();
  await dialog().getByText("已导入“Capitals”").waitFor();

  await dialog().getByRole("button", { name: "继续导入" }).click();
  await dialog().getByRole("textbox", { name: "卡组文件" }).fill(text);
  await importButton().click();
  await dialog().getByText(/和已有卡组「Capitals」重复/).waitFor();
  await dialog().getByRole("button", { name: "已有同名卡组时" }).click();
  await page.getByRole("option", { name: "另存一份" }).click();
  await importButton().click();
  await dialog().getByText("已导入“Capitals”").waitFor();
  assert.equal((await listDecks()).filter((d) => d.title === "Capitals").length, 2);
});

test("drafts wait under pending, where they are edited, brought in or dropped", async () => {
  for (const title of ["Draft one", "Draft two"]) {
    await app.post("/api/modules/quiz/import/ingest", {
      mode: "draft",
      payload: JSON.parse(jsonDeck(title, [{ prompt: "2 + 2", answer_canonical: "5" }])),
    });
  }
  page = await app.openTab("quiz");
  await openImport();
  await dialog().getByRole("button", { name: "待处理（2）" }).click();
  await dialog().getByRole("button", { name: /Draft one/ }).click();
  await dialog().locator("tbody input").nth(1).fill("4");
  await dialog().getByRole("button", { name: "保存修改" }).click();
  await dialog().getByText("修改已保存").waitFor();
  await shot("quiz-import-pending");
  await importButton().click();
  await dialog().getByText("已导入“Draft one”").waitFor();
  await dialog().getByRole("button", { name: "不要了" }).click();
  await dialog().getByText("没有需要处理的内容。").waitFor();

  const deck = (await listDecks()).find((d) => d.title === "Draft one");
  const { items } = await app.get(`/api/modules/quiz/decks/${deck.id}/items`);
  assert.equal(items[0].answer_canonical, "4");
  assert.ok(!(await listDecks()).some((d) => d.title === "Draft two"));
});

test("a source that is switched off leaves the window", async () => {
  page = await app.openTab("quiz");
  await openImport();
  await dialog().getByRole("button", { name: "管理来源" }).click();
  await dialog().getByRole("switch", { name: /JetPunk/ }).click();
  await shot("quiz-import-sources");
  await dialog().getByRole("button", { name: /^JetPunk/ }).waitFor({ state: "detached" });
  await dialog().getByRole("switch", { name: /JetPunk/ }).click();
  await dialog().getByRole("button", { name: /^JetPunk/ }).click();
  await dialog().getByLabel(/JetPunk URL/).waitFor();
  await shot("quiz-import-jetpunk");
});

test("a running wordbook import shows progress on the page and can be stopped", async () => {
  // A model that answers slowly keeps the import running long enough to stop it.
  const slowModel = createServer((_req, res) => {
    setTimeout(() => {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ choices: [{ message: { content: '{"entries": []}' } }] }));
    }, 1500);
  });
  await new Promise((resolve) => slowModel.listen(0, "127.0.0.1", resolve));
  try {
    await app.post("/api/global/llm-profiles", {
      name: "Slow",
      base_url: `http://127.0.0.1:${slowModel.address().port}/v1`,
      model: "slow",
      api_key: "test",
    });
    const sections = Array.from(
      { length: 12 },
      (_, i) => `# Unit ${i}\n\n${`- **word${i}** (n.) meaning ${i}\n`.repeat(20)}`
    );
    const file = await writeWordbook("long.md", sections.join("\n"));
    const decksBefore = (await listDecks()).length;

    page = await app.openTab("quiz");
    await startWordbookImport(file, /Slow/);
    await dialog().getByText(/抽取词条/).waitFor();
    await dialog().getByRole("button", { name: "关闭" }).click();

    const banner = page.locator(".job-banner");
    await banner.getByText(/\/12/).waitFor();
    await banner.getByRole("button", { name: "停止" }).click();
    await banner.waitFor({ state: "detached", timeout: 15_000 });

    const [job] = await app.get("/api/jobs?workspace_id=quiz-import");
    assert.equal(job.status, "cancelled");
    assert.equal((await listDecks()).length, decksBefore);
  } finally {
    slowModel.closeAllConnections();
    slowModel.close();
  }
});

test("saving one question keeps the tab and the other unsaved edits", async () => {
  const deck = await app.post("/api/modules/quiz/decks", { title: "Edits" });
  for (const answer of ["one", "two"]) {
    await app.post(`/api/modules/quiz/decks/${deck.id}/items`, {
      prompt: `prompt ${answer}`,
      answer_canonical: answer,
    });
  }
  page = await app.openTab("quiz");
  const card = page.locator(`[data-grid-item="${deck.id}"]`);
  await card.getByRole("button", { name: "设置与题目" }).click();
  await dialog().getByRole("tab", { name: /题目编辑/ }).click();

  const answers = dialog().getByLabel("答案", { exact: true });
  await answers.nth(0).fill("ONE");
  await answers.nth(1).fill("unsaved");
  await dialog().locator("tbody").getByRole("button", { name: "保存" }).first().click();
  await dialog().getByText("已保存「ONE」。").waitFor();
  await page.waitForTimeout(500);

  assert.equal(await answers.nth(1).inputValue(), "unsaved");
  assert.ok(await dialog().getByText("已保存「ONE」。").isVisible());
  const { items } = await app.get(`/api/modules/quiz/decks/${deck.id}/items`);
  assert.deepEqual(items.map((it) => it.answer_canonical), ["ONE", "two"]);
});

test("a deck is answered and left again from the shared page header", async () => {
  const deck = await app.post("/api/modules/quiz/decks", { title: "Answer me" });
  await app.post(`/api/modules/quiz/decks/${deck.id}/items`, {
    prompt: "capital of France",
    answer_canonical: "Paris",
  });
  page = await app.openTab("quiz");
  await page.locator(`[data-grid-item="${deck.id}"]`).dblclick({ position: { x: 60, y: 60 } });
  await page.getByRole("heading", { name: "Answer me" }).waitFor();
  await page.getByRole("button", { name: "逐题弹出" }).click();
  await page.getByPlaceholder(/输入答案/).fill("Paris");
  await page.keyboard.press("Enter");
  await page.getByText("回答正确").first().waitFor();
  await page.getByRole("button", { name: "返回卡组列表" }).click();
  await page.getByRole("heading", { name: "记忆测验" }).waitFor();
});
