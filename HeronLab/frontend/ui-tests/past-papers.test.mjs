// Checking the transcription of a made-up question, against a scripted model: no network or real model.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createServer } from "node:http";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { findPython, startApp } from "./harness.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const doubt = (from, to, confident, reason) => ({ from, to, confident, reason });

// Found by the text the model is asked about.
const ANSWERS = [
  ["A curve has equation", [
    doubt("$y = x2 - 4x + 7$", "$y = x^2 - 4x + 7$", false, "平方的上标丢了"),
    doubt("decreasinq", "decreasing", true, "g 认成了 q"),
  ]],
  ["$\\frac{dy}{dx}", [
    doubt("set notaton", "set notation", false, "少了一个字母"),
    doubt("$x \\lt 2$", "$x < 2$", true, "小于号的写法"),
  ]],
];

let app;
let model;
let page;
let asked = 0;

before(async () => {
  model = createServer((req, res) => {
    let body = "";
    req.on("data", (d) => (body += d));
    req.on("end", () => {
      asked += 1;
      const user = JSON.parse(body).messages.at(-1).content.split("=== PDF text layer")[0];
      const found = ANSWERS.find(([needle]) => user.includes(needle));
      const content = JSON.stringify({ doubts: found?.[1] ?? [] });
      const chunk = { id: "1", object: "chat.completion.chunk", created: 1, model: "fake" };
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      for (const [delta, finish] of [[{ role: "assistant", content }, null], [{}, "stop"]]) {
        res.write(`data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`);
      }
      res.end("data: [DONE]\n\n");
    });
  });
  await new Promise((resolve) => model.listen(0, "127.0.0.1", resolve));
  app = await startApp();
  await app.post("/api/global/llm-profiles", {
    name: "本地模型",
    base_url: `http://127.0.0.1:${model.address().port}/v1`,
    model: "fake",
    api_key: "none",
  });
  execFileSync(findPython(), [path.join(HERE, "past-papers-seed.py")], {
    cwd: path.resolve(HERE, "../.."),
    env: {
      ...process.env,
      PYTHONPATH: path.resolve(HERE, "../.."),
      HERON_DATA_ROOT: path.join(app.dataRoot, "data"),
      HERON_POINTER_DIR: path.join(app.dataRoot, "pointer"),
      PYTHONDONTWRITEBYTECODE: "1",
    },
  });
});

after(async () => {
  await page?.context().close();
  await app?.stop();
  model?.close();
});

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/${label}.png`, fullPage: true });
  }
}

test("checking is asked for, marks formulas and cells, and hides the scheme until opened", async () => {
  page = await app.openTab("past_papers", { deviceScaleFactor: process.env.HERON_UI_SHOTS ? 2 : 1 });
  await button("检查整卷", page.locator(".pp-group", { hasText: "Paper 1" })).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("检查 2 道题，大约调用 4 次模型。").waitFor();
  await shot("4-confirm");
  assert.equal(asked, 0); // opening pages and the dialog asks no model
  await button("开始检查", dialog).click();
  await page.getByText("待核对 2", { exact: true }).waitFor();
  assert.equal(asked, 4);
  await page.getByLabel("文字待核对（1）").waitFor();
  await shot("3-list");

  await page.locator("button.pp-row").first().click();
  const text = page.locator(".pp-text").first();
  // The whole formula is marked and still typeset.
  await text.locator("mark.doubt-mark--open .katex").waitFor();
  await text.locator("mark.doubt-mark--changed", { hasText: "decreasing" }).waitFor();
  assert.equal((await text.innerText()).includes("$"), false);
  assert.equal(await page.locator(".pp-both img.pp-page").count(), 1); // the page stands beside it
  await page.getByText("评分标准还有 1 处待核对").waitFor();
  const hidden = await page.locator("#root").innerHTML();
  assert.equal(/notaton/.test(hidden), false, "the closed mark scheme must not show its doubts");
  await shot("1-question");

  const entry = (words) => page.locator("[data-doubt]", { has: page.locator(".doubt-word, .doubt-hint", { hasText: words }) });
  // The words in the list are typeset, and a suggestion that is still open is not struck through.
  await entry("平方").locator(".doubt-word .katex").first().waitFor();
  assert.equal(await entry("平方").locator(".doubt-out").count(), 0);
  await button("采用", entry("平方")).click();
  await entry("平方").getByText("已采用").waitFor();
  await text.locator("mark.doubt-mark--changed .msupsub").first().waitFor();

  await button("看评分标准").click();
  const scheme = page.locator(".pp-text").nth(1);
  await scheme.locator("td mark.doubt-mark--open", { hasText: "set notaton" }).waitFor();
  await scheme.locator("td mark.doubt-mark .katex").waitFor();
  assert.equal(await scheme.locator("tbody tr").count(), 3); // the table is still a table
  await shot("2-scheme");
  await button("采用", entry("set notaton")).click();
  await scheme.locator("td mark.doubt-mark--changed", { hasText: "set notation" }).waitFor();

  // The ticked ones are accepted or taken back together.
  const questionList = page.locator('[data-doubts="markdown"]');
  await questionList.getByLabel("全选").check();
  await questionList.getByRole("button", { name: /^撤回所选/ }).click();
  await entry("平方").getByText("没把握").first().waitFor();
  await questionList.getByRole("button", { name: /^采用所选/ }).click();
  await entry("平方").getByText("已采用").waitFor();

  // Checking again says that the decisions are lost, before asking the model.
  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByText("重新检查", { exact: true }).click();
  const again = page.getByRole("dialog");
  await again.getByText("决定会丢掉").waitFor();
  const before = asked;
  await button("开始检查", again).click();
  await entry("平方").getByText("没把握").first().waitFor();
  assert.equal(asked, before + 2);

  // Leaving the module and coming back opens the same question.
  const title = await page.locator("main h1, main h2").first().innerText();
  await page.locator('[data-rail-tab-id="textbook"]').click();
  await page.locator('[data-rail-tab-id="past_papers"]').click();
  await page.getByRole("button", { name: "更多操作" }).waitFor();
  // The button can be there a moment before the question it belongs to is back.
  await page.locator("main h1, main h2").first().filter({ hasText: title }).waitFor();
  assert.equal(await page.locator("main h1, main h2").first().innerText(), title);
});

test("questions handed in by an AI are shown without a page or marks", async () => {
  await page?.context().close();
  page = await app.openTab("past_papers", { deviceScaleFactor: process.env.HERON_UI_SHOTS ? 2 : 1 });
  await page.locator(".ws-card", { hasText: "化学练习册" }).click();
  await page.getByText("第 12 章 电极电势").waitFor();
  await page.getByText("AI 推送", { exact: true }).waitFor();
  await shot("5-pushed-list");
  const row = page.locator("button.pp-row", { hasText: "第 12.2 题" });
  assert.equal(await row.locator(".pp-marks").count(), 0);

  await page.locator("button.pp-row", { hasText: "第 12.1 题" }).click();
  await page.locator(".pp-text .katex").first().waitFor();
  assert.equal(await button("原卷").count(), 0);
  await button("看答案").click();
  await page.locator(".pp-text").nth(1).waitFor();
  await shot("6-pushed-question");
  await button("下一题").click();
  await page.getByText("这道题没有答案").waitFor();
});

test("the sidebar switches subjects, and ticked papers go out in one request", async () => {
  // Coming from an opened question, the other subject's list is shown.
  await page.locator(".ws-card", { hasText: "Edexcel 9MA0" }).click();
  await page.getByText("Paper 1", { exact: false }).first().waitFor();
  assert.equal(await page.getByText("第 12 章 电极电势").count(), 0);

  let sent;
  await page.route("**/api/modules/past_papers/papers", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    sent = route.request().postDataJSON();
    await route.fulfill({ status: 409, json: { detail: "测试到此为止" } });
  });
  await button("添加试卷").first().click();
  const dialog = page.getByRole("dialog");
  const boxes = dialog.locator(".pp-catalog input[type=checkbox]");
  await boxes.first().waitFor();
  assert.equal(await dialog.locator(".pp-catalog input:disabled").count(), 1); // already stored
  await dialog.getByLabel("全选").check();
  await dialog.getByText("已选 8 套").waitFor();
  await dialog.getByLabel("全选").uncheck();
  for (const index of [0, 1, 3]) await boxes.nth(index).check();
  await dialog.getByText("已选 3 套").waitFor();
  await shot("7-batch");
  await button("下载所选", dialog).click();
  await dialog.getByText("测试到此为止").waitFor();
  assert.equal(sent.collection, "9ma0");
  assert.deepEqual(sent.papers.map((p) => `${p.series} ${p.paper_code}`), ["2025-06 01", "2025-06 02", "2024-06 01"]);

  await dialog.getByRole("button", { name: "来源" }).click();
  await page.getByRole("option", { name: "OCR H432 · 化学 A" }).click();
  await dialog.getByText("Paper 2 Gears").first().waitFor();
  await dialog.getByRole("button", { name: "来源" }).click();
  await page.getByRole("option", { name: "OCR H556 · 物理 A" }).waitFor();
  await shot("8-sources");
  await page.getByRole("option", { name: "OCR H432 · 化学 A" }).click();
  assert.equal(await dialog.getByText("Paper 31: Statistics").count(), 0);
  sent = undefined;
  await boxes.first().check();
  await shot("9-ocr-batch");
  await button("下载所选", dialog).click();
  await dialog.getByText("测试到此为止").waitFor();
  assert.deepEqual([sent.collection, sent.papers.length], ["ocr-h432", 1]);
});
