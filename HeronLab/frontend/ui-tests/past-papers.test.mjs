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
  await button("导入").first().click();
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

  // A box drawn from the empty part of a row ticks every row it crosses.
  await dialog.getByRole("button", { name: "OCR H432" }).click();
  await dialog.getByText("Paper 2 Gears").first().waitFor();
  assert.equal(await dialog.getByText("Paper 31: Statistics").count(), 0);
  const rows = dialog.locator(".pp-catalog li");
  const [first, second] = [await rows.nth(0).boundingBox(), await rows.nth(1).boundingBox()];
  await page.mouse.move(first.x + first.width - 200, first.y + 6);
  await page.mouse.down();
  await page.mouse.move(second.x + second.width - 60, second.y + second.height - 6, { steps: 6 });
  await shot("8-drag");
  await page.mouse.up();
  await dialog.getByText("已选 2 套").waitFor();
  await shot("9-ticked");
  await page.unroute("**/api/modules/past_papers/papers");
});

test("a download is followed in the window up to what the checks found", async () => {
  const dialog = page.getByRole("dialog");
  const job = {
    id: "job-1", kind: "past_papers", workspace_id: "ocr-h432", title: "下载 OCR H432 2 套试卷",
    status: "running", progress: 0.4, message: "第 1/2 套 · 切题", logs: [], result: {},
  };
  // The made-up paper that is already stored stands for the one that came in.
  const { papers } = await app.get("/api/modules/past_papers/papers");
  const stored = papers.find((p) => p.spec === "9ma0");
  let state = job;
  await page.route("**/api/jobs*", (route) => route.fulfill({ json: [state] }));
  await page.route("**/api/modules/past_papers/papers", async (route) => {
    if (route.request().method() === "POST") return route.fulfill({ json: { job } });
    const response = await route.fetch();
    const body = await response.json();
    for (const paper of body.papers) {
      if (paper.id === stored.id) Object.assign(paper, { flagged_count: 1, warnings: ["整卷应为 8 分，各题合计 6 分"] });
    }
    await route.fulfill({ json: body });
  });
  await button("下载所选", dialog).click();
  await dialog.getByText("第 1/2 套 · 切题").waitFor();
  assert.equal(await dialog.locator("[aria-current=step]").innerText(), "2 检查");
  await shot("10-running");
  state = { ...job, status: "done", progress: 1, result: { paper_ids: [stored.id], note: "" } };
  await dialog.getByText("已导入 1 套").waitFor();
  assert.equal(await dialog.locator("[aria-current=step]").innerText(), "3 完成");
  await dialog.getByText("1 题需要看一下").waitFor();
  await shot("11-done");

  await button("待处理（1）", dialog).click();
  await button("知道了", dialog).waitFor();
  await shot("12-pending");
  await button("查看", dialog).click();
  await dialog.waitFor({ state: "detached" });
  await page.getByLabel(/^只看可疑的/).waitFor();
  assert.equal(await page.getByLabel(/^只看可疑的/).isChecked(), true);
  await page.unroute("**/api/jobs*");
  await page.unroute("**/api/modules/past_papers/papers");
});

test("a source switched off leaves the window, and the module settings show the same", async () => {
  await button("导入").first().click();
  const dialog = page.getByRole("dialog");
  const nav = dialog.locator(".import-nav");
  await nav.getByText("OCR H556").waitFor();
  await button("管理来源", dialog).click();
  await dialog.getByRole("switch", { name: "OCR H556 · 物理 A" }).click();
  await nav.getByText("OCR H556").waitFor({ state: "detached" });
  await dialog.locator("tr.is-off").waitFor();
  await shot("13-manage");
  await page.keyboard.press("Escape");

  await page.locator('[data-rail-tab-id="modules"]').click();
  await page.locator("main").getByText("题库", { exact: true }).click();
  const off = page.getByRole("switch", { name: "OCR H556 · 物理 A" });
  await off.waitFor();
  assert.equal(await off.getAttribute("aria-checked"), "false");
  await shot("14-settings");
  await off.click();
  await page.waitForFunction(() => !document.querySelector("tr.is-off"));
});

const importFrom = async (source) => {
  await page.locator('[data-rail-tab-id="past_papers"]').click();
  await button("导入").first().click();
  const dialog = page.getByRole("dialog");
  await dialog.locator(".import-nav").getByRole("button", { name: source }).click();
  return dialog;
};

test("a question file is refused with its problems, then stored", async () => {
  const dialog = await importFrom(/题目文件/);
  const set = {
    collection: { id: "made-up", title: "自编练习", kind: "exercise" },
    set: { title: "第 1 章" },
    questions: [{ label: "1", markdown: "写出 $E=mc^2$ 里 $c$ 的含义。", answer: { markdown: "光速" } }],
  };
  await dialog.getByLabel("或者直接粘贴内容").fill(JSON.stringify({ ...set, set: {} }));
  await button("导入", dialog).click();
  await dialog.getByText(/set\.title/).waitFor();
  await shot("15-file");
  await dialog.getByLabel("或者直接粘贴内容").fill(JSON.stringify(set));
  await button("导入", dialog).click();
  await dialog.getByText("自编练习 · 第 1 章").waitFor();
  await page.keyboard.press("Escape");
});

test("the window shows how to connect an AI, and what one sent", async () => {
  const dialog = await importFrom(/外部 AI 推送/);
  const config = JSON.parse(await dialog.locator("pre", { hasText: "mcpServers" }).innerText());
  assert.deepEqual(config.mcpServers["heron-questions"].args.slice(-2), ["mcp", "past_papers"]);
  await dialog.getByText("第 12 章 电极电势").waitFor();
  await shot("16-mcp");
  await page.keyboard.press("Escape");
});

test("an own PDF is recognised by its cover, cut, and can be opened again", async () => {
  const pdf = path.join(app.dataRoot, "my-paper.pdf");
  execFileSync(findPython(), ["-c", `
import sys, pymupdf
doc = pymupdf.open()
cover = doc.new_page()
for y, line in ((100, "Thursday 8 October 2020"), (130, "H556/02 Made up physics"), (160, "The total mark for this paper is 3.")):
    cover.insert_text((60, y), line, fontsize=11)
page = doc.new_page()
for x, y, text, font in ((43, 100, "1", "hebo"), (61, 100, "How many made up gears are there?", "helv"), (530, 130, "[1]", "helv"),
                         (43, 170, "2", "hebo"), (61, 170, "Describe one gear.", "helv"), (530, 200, "[2]", "helv")):
    page.insert_text((x, y), text, fontsize=11, fontname=font)
doc.save(sys.argv[1])
`, pdf]);
  const dialog = await importFrom(/试卷 PDF/);
  await dialog.getByLabel("试卷 PDF", { exact: true }).fill(pdf);
  await dialog.getByText("已按封面填好").waitFor();
  assert.equal(await dialog.getByLabel("年份").inputValue(), "2020");
  await shot("17-pdf");
  await button("导入", dialog).click();
  await dialog.getByText("已导入 1 套").waitFor();
  await button("查看", dialog).click();
  await page.getByText("How many made up gears").first().click();

  let opened = "";
  await page.route("**/open/paper.pdf", (route) => {
    opened = route.request().url();
    return route.fulfill({ json: { ok: true } });
  });
  await page.getByRole("button", { name: "更多操作" }).click();
  await shot("18-open-pdf");
  await page.getByRole("menuitem", { name: "打开试卷 PDF" }).click();
  await page.waitForTimeout(200);
  assert.match(opened, /ocr-h556-2020-11-p02/);
});

const group = (words) => page.locator(".pp-group", { hasText: words });
const choose = async (scope, name) => {
  await scope.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name }).click();
};

test("questions are typed in one after the other, with a pasted picture", async () => {
  // A question is still open: the sidebar's "+" must open the window there too.
  const dialog = await importFrom(/手动录入/);
  await dialog.getByLabel("题目集（例如一本练习册）").fill("自编练习");
  await dialog.getByLabel("章节或套题").fill("第 2 章");
  const text = dialog.getByRole("textbox", { name: "题目（公式为 LaTeX）", exact: true });
  await text.fill("求 $x^2 = 4$ 的解。\n\n");
  await text.evaluate((area) => {
    const bytes = Uint8Array.from(
      atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="),
      (c) => c.charCodeAt(0),
    );
    const data = new DataTransfer();
    data.items.add(new File([bytes], "x.png", { type: "image/png" }));
    area.setSelectionRange(area.value.length, area.value.length);
    area.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
  });
  await dialog.locator('.pp-preview-box img[src^="data:image/png"]').waitFor();
  await dialog.locator(".pp-preview-box .katex").first().waitFor();
  await shot("19-manual");
  await button("加入题库", dialog).click();
  await dialog.getByText("已加入“第 2 章”第 1 题").waitFor();
  assert.equal(await dialog.getByLabel("题号").inputValue(), "2");
  assert.equal(await text.inputValue(), "");
  await text.fill("再求 $x^2 = 9$ 的解。");
  await button("加入题库", dialog).click();
  await dialog.getByText("已加入“第 2 章”第 2 题").waitFor();
  await button("查看", dialog).click();
  await group("第 2 章").locator("button.pp-row").nth(1).waitFor();
});

test("deleting says what is lost, and undoing or restoring brings it back", async () => {
  await group("第 2 章").locator("button.pp-row").nth(1).click();
  await choose(page, "删除这道题");
  await shot("20-delete-question");
  await button("删除", page.getByRole("dialog")).click();
  await page.locator(".undo-toast").getByText("已删除").waitFor();
  await group("第 2 章").locator("button.pp-row").nth(1).waitFor({ state: "detached" });
  await group("第 2 章").locator("button.pp-row").first().waitFor();
  await button("撤销", page.locator(".undo-toast")).click();
  await group("第 2 章").locator("button.pp-row").nth(1).waitFor();

  await page.locator(".ws-card", { hasText: "9MA0" }).click();
  await page.locator("button.pp-row").first().click();
  await button("采用").first().click();
  await page.getByText("已采用").first().waitFor();
  await page.locator(".ws-card", { hasText: "9MA0" }).click();
  await choose(group("Paper 1"), "删除整套");
  const dialog = page.getByRole("dialog");
  await dialog.getByText(/题校对过或改过/).waitFor();
  await shot("21-delete-set");
  await button("删除", dialog).click();
  await page.locator(".undo-toast").getByText("已删除").waitFor();
  await group("Paper 1").waitFor({ state: "detached" });
  await shot("22-undo");
  await page.locator(".undo-toast").getByLabel("关闭").click();

  await page.locator('[data-rail-tab-id="modules"]').click();
  // The module may still be unfolded from the test on switched-off sources.
  const heading = page.getByRole("heading", { name: "最近删除" });
  if (!(await heading.isVisible())) await page.locator("main").getByText("题库", { exact: true }).click();
  await heading.scrollIntoViewIfNeeded();
  await shot("23-removed");
  await button("恢复").first().click();
  await page.getByText("没有内容。").waitFor();
  await page.locator('[data-rail-tab-id="past_papers"]').click();
  await page.locator(".ws-card", { hasText: "9MA0" }).click();
  await group("Paper 1").getByText(/待核对/).first().waitFor();
  await page.locator("button.pp-row").first().click();
  await page.getByText("已采用").first().waitFor(); // the decision came back too
});

test("a paper is cut again and can be taken back", async () => {
  await page.locator(".ws-card", { hasText: "物理" }).click();
  await choose(group("How many made up gears"), "重新切题");
  await page.getByRole("dialog").getByText("用原始 PDF").waitFor();
  await shot("24-cut-again");
  await button("重新切题", page.getByRole("dialog")).click();
  await page.locator(".undo-toast").getByText("重新切题完成").waitFor();
  await button("撤销", page.locator(".undo-toast")).click();
  await page.locator(".undo-toast").waitFor({ state: "detached" });
  await page.getByText("How many made up gears").first().waitFor();
});
