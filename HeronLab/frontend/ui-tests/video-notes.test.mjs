import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import path from "node:path";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

const TEXTS = [
  "呃弦理论里说到，我们其实生活在一个十一位空间。😀这个十一维听起来很抽象。",
  "他后来进了监域，说实话我讲得好抽象。",
  "然后那个半圆叫的事情，差不多就这样。",
];
const paragraphs = TEXTS.map((text, i) => ({
  id: `p000${i + 1}`,
  start: i * 75,
  end: i * 75 + 70,
  text,
}));
const blocks = [
  "弦理论里说到，我们其实生活在一个十一维空间。😀这个十一维听起来很抽象。",
  "他后来进了监狱，说实话我讲得好抽象。",
  "然后那个半圆叫的事情，差不多就这样。",
].map((text, i) => ({ refs: [paragraphs[i].id], text }));
const corrections = [{ from: "十一位", to: "十一维" }];
const unclear = [{ ref: "p0003", text: "半圆叫", guess: "半圆角", reason: "读不通" }];

/** Answers like an OpenAI-compatible model, by the kind of request. */
function answer(system) {
  if (system.includes("写中文摘要")) {
    return {
      thesis: "十一维空间只是一个比喻。",
      points: [{ section: "s001", title: "维度", text: "先分清**十一维**和三维。" }],
      quotes: [{ section: "s001", text: "差不多就这样。" }],
    };
  }
  const lecture = system.includes("知识笔记。");
  return {
    sections: [
      { title: "十一维空间", digest: "公式：$r = l / \\theta$", blocks: blocks.slice(0, 1) },
      { title: "关于监狱", digest: "- 一个例子", blocks: blocks.slice(1) },
    ].map(({ digest, ...section }) => (lecture ? { ...section, digest } : section)),
    dropped: [],
    unclear,
    corrections,
  };
}

let app;
let page;
let model;
const requests = [];

before(async () => {
  model = createServer((req, res) => {
    let body = "";
    req.on("data", (d) => (body += d));
    req.on("end", () => {
      const { messages } = JSON.parse(body);
      requests.push(messages);
      const content = JSON.stringify(answer(messages[0].content));
      const chunk = { id: "1", object: "chat.completion.chunk", created: 1, model: "fake" };
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      for (const [delta, finish] of [[{ role: "assistant", content }, null], [{}, "stop"]]) {
        const choices = [{ index: 0, delta, finish_reason: finish }];
        res.write(`data: ${JSON.stringify({ ...chunk, choices })}\n\n`);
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
  // Restoring an archive gives a transcribed video without yt-dlp or Whisper.
  await addTranscribed("bilibili-BV1test-p1", "关于十一维和监狱", {
    platform: "bilibili",
    url: "https://www.bilibili.com/video/BV1test?p=1",
    author: "某人",
    duration: 220,
  });
});
after(async () => {
  await app?.stop();
  model?.closeAllConnections();
  model?.close();
});
afterEach(() => page?.context().close());

async function addTranscribed(key, title, info) {
  const video = {
    key, title, url: "", local_path: "", author: "", duration: 0, published: "", language: "",
    subtitle_lang: "", subtitle_kind: "", ...info,
  };
  const dir = path.join(app.dataRoot, "data", "workspaces", "video_notes", "ARCHIVED", key);
  await mkdir(path.join(dir, "raw"), { recursive: true });
  await mkdir(path.join(dir, "parsed"), { recursive: true });
  const write = (name, data) => writeFile(path.join(dir, name), JSON.stringify(data));
  await write("raw/meta.json", video);
  await write("parsed/transcript.json", { key, source: "asr", language: "zh", model: "large-v3", paragraphs });
  await write(".heron_archive.json", { title, slug: key, status: "transcribed", meta: { video } });
  await app.post(`/api/modules-manager/modules/video_notes/archives/${key}/restore`, { strategy: "direct" });
}

async function shot(label) {
  if (process.env.HERON_UI_SHOTS) {
    await page.waitForTimeout(450);
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/video-${label}.png` });
  }
}

const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const mark = (text) => page.locator("mark", { hasText: text });
const review = () => page.getByRole("complementary", { name: "核对" });

async function writeNotes(template) {
  await button("整理笔记").click();
  const dialog = page.getByRole("dialog", { name: "处理视频" });
  await button("整理成", dialog).click();
  await page.getByRole("option", { name: template }).click();
  await shot(`run-${template}`);
  await button("开始", dialog).click();
  await page.getByRole("tab", { name: template }).waitFor();
}

test("every decision on a doubtful word changes the text and can be taken back", async () => {
  page = await app.openTab("video_notes");
  await page.locator(".vn-article").getByText("呃弦理论里说到").waitFor();
  await shot("transcript");
  await writeNotes("随想稿");

  // The emoji before it must not shift the marks, nor the words that were already right.
  await mark("监狱").waitFor();
  assert.deepEqual(await page.locator("mark").allTextContents(), ["十一维", "了监狱", "半圆叫"]);
  assert.equal(
    await page.locator(".vn-article a", { hasText: "1:15" }).getAttribute("href"),
    "https://www.bilibili.com/video/BV1test?p=1&t=75"
  );
  await shot("musing");

  // Changes to ordinary words are already made; taking one back leaves it to the user.
  const entry = (text) => review().locator("[data-doubt]", { has: page.locator(".doubt-word, .doubt-hint", { hasText: text }) });
  await button("保留原样", entry("十一位")).click();
  await mark("十一位").waitFor();
  assert.equal(await mark("十一位").getAttribute("title"), "已保留原样");
  await button("撤回", entry("十一位")).click();
  await page.getByText("没把握（2，待核对 2）").waitFor();
  assert.equal(await mark("十一位").getAttribute("title"), "可能是“十一维”");
  await button("采用", entry("十一位")).click();
  await mark("十一维").waitFor();
  await entry("十一位").getByText("已采用").waitFor();
  await entry("监狱").getByText("自动确认").waitFor();

  await button("采用", entry("半圆叫")).click();
  await page.locator(".vn-article").getByText("然后那个半圆角的事情").waitFor();
  await button("自己填", entry("半圆叫")).click();
  await page.getByLabel("“半圆叫”改成").fill("半圆脚");
  await button("确定", entry("半圆叫")).click();
  await page.locator(".vn-article").getByText("然后那个半圆脚的事情").waitFor();
  await page.getByText("没把握（2，待核对 0）").waitFor();
  await shot("musing-decided");
  await button("撤回", entry("半圆叫")).click();
  await page.getByText("没把握（2，待核对 1）").waitFor();
  assert.equal(await mark("半圆叫").getAttribute("title"), "可能是“半圆角”");

  // Ticked entries are decided together, and stay ticked so that this can be undone at once.
  assert.ok(await button("采用所选的建议（0）", review()).isDisabled());
  await page.getByLabel("选择“半圆叫”").check();
  await button("采用所选的建议（1）", review()).click();
  await page.locator(".vn-article").getByText("然后那个半圆角的事情").waitFor();
  await shot("musing-ticked");
  await button("撤回所选（1）", review()).click();
  await page.locator(".vn-article").getByText("然后那个半圆叫的事情").waitFor();
  await page.getByText("已选 1 条").click();
  await page.getByText("已选 3 条").waitFor();
  await button("撤回所选（2）", review()).click();
  await button("撤回所选（0）", review()).waitFor();
});

test("study notes have a summary, sections and the full text", async () => {
  page = await app.openTab("video_notes", { settings: { theme: "night" } });
  await writeNotes("知识笔记");
  await page.getByText("十一维空间只是一个比喻。").waitFor();
  await page.locator(".vn-article strong", { hasText: "十一维" }).waitFor();
  await page.locator(".vn-article .katex").waitFor();
  await shot("lecture");
  await button("十一位 → 十一维", review()).click();
  await mark("十一维").waitFor();
  await shot("lecture-full-text");
  assert.ok(await mark("十一维").isVisible(), "the full text opens to show the word");
});

test("bad links are explained and the settings keep edited instructions", async () => {
  page = await app.openTab("video_notes", { viewport: { width: 1100, height: 800 } });
  await page.locator(".vn-review").waitFor();
  await shot("narrow");
  await button("更多操作").click();
  await page.getByRole("menuitem", { name: "视频笔记设置" }).click();
  const box = page.getByRole("textbox", { name: "整理要求" });
  await box.fill("只写三句话");
  await button("保存").click();
  await page.getByText("设置已保存。").waitFor();
  await shot("settings");
  await button("恢复默认").click();
  assert.match(await box.inputValue(), /^你负责把讲解/);
  await button("关闭").click();

  await page.locator('[data-directory-create], button[title="添加视频"]').first().click();
  await page.getByLabel("视频链接或本地路径").fill("https://example.com/v");
  await button("开始").click();
  await page.getByText("只支持 B 站和 YouTube 链接。").waitFor();
  await page.getByLabel("视频链接或本地路径").fill("D:\\录像\\没有.mp4");
  await button("开始").click();
  await page.getByText("找不到文件：").waitFor();
  await shot("add");
});

test("speech recognition can be set up from the video notes page", async () => {
  const windows = process.platform === "win32";
  const root = path.join(app.dataRoot, "speech");
  const models = path.join(root, "models");
  for (const file of [
    windows ? "venv/Scripts/python.exe" : "venv/bin/python",
    windows ? "bin/ffmpeg.exe" : "bin/ffmpeg",
    "models/large-v3.pt",
    "models/small.pt",
  ]) {
    await mkdir(path.dirname(path.join(root, file)), { recursive: true });
    await writeFile(path.join(root, file), "x");
  }
  await app.put("/api/global/speech", { root: path.join(root, "none"), model_dir: path.join(root, "none") });

  page = await app.openTab("video_notes");
  await page.getByText("呃弦理论里说到").or(page.locator(".vn-article")).first().waitFor();
  await page.locator('[data-directory-create], button[title="添加视频"]').first().click();
  await page.getByText("语音识别还不能用").waitFor();
  await shot("speech-run");
  await button("语音识别设置").click();

  const settings = page.getByRole("dialog", { name: "设置" });
  await settings.getByText("模型文件 large-v3.pt").waitFor();
  await shot("speech-missing");
  await page.getByLabel("运行环境文件夹").fill(root);
  await page.getByLabel("运行环境文件夹").press("Enter");
  await settings.getByText("Whisper 运行环境，应在").waitFor({ state: "detached" });
  await page.getByLabel("模型文件夹").fill(models);
  await page.getByLabel("模型文件夹").press("Enter");
  await settings.getByText("还不能使用").waitFor({ state: "detached" });

  await button("Whisper 模型", settings).click();
  await page.getByRole("option", { name: "small" }).click();
  await button("运行设备", settings).click();
  await page.getByRole("option", { name: "处理器" }).click();
  await button("默认语言", settings).click();
  await page.getByRole("option", { name: "英语" }).click();
  await page.route("**/api/global/speech/check", (route) =>
    route.fulfill({ json: { ok: true, gpu: "RTX", error: "" } })
  );
  await button("测试能不能用", settings).click();
  await settings.getByText("可以使用，会用处理器运行。").waitFor();
  await shot("speech-ready");
  await button("关闭", settings).click();

  await page.locator('[data-directory-create], button[title="添加视频"]').first().click();
  await page.getByText("没有字幕时用 small · 处理器 转写。").waitFor();
  assert.match(await button("视频语言").textContent(), /英语/);
  await shot("speech-run-ready");
  await button("取消").click();
  await button("更多操作").click();
  await page.getByRole("menuitem", { name: "视频笔记设置" }).click();
  await page.getByText("small · 处理器").waitFor();
  await shot("speech-video-settings");
});

test("another speech service and Claude Code can be chosen", async () => {
  page = await app.openTab("video_notes");
  const claude = {
    id: "claude_code", name: "Claude Code", state: "ready", read_only: true, version: "2.1.355",
    min_version: "2.1.355", account: "pro", config_dir: "", models: ["sonnet"], efforts: [],
    settings: { enabled: true, model: "sonnet", effort: "" },
  };
  await page.route("**/api/agent/engines?*", (route) => route.fulfill({ json: [claude] }));
  await page.getByRole("button", { name: /设置/ }).first().click();
  await page.getByRole("tab", { name: "模型" }).click();
  await page.getByRole("tab", { name: "语音识别" }).click();
  const settings = page.getByRole("dialog", { name: "设置" });
  await button("识别方式", settings).click();
  await page.getByRole("option", { name: "其他模型（通过接口）" }).click();
  await settings.getByText("接口地址和模型 ID 要填好").waitFor();
  const fill = async (label, value) => {
    await settings.getByLabel(label).fill(value);
    await settings.getByLabel(label).press("Enter");
  };
  await fill("接口地址", "https://asr.example.com/v1");
  await settings.getByText("视频的声音会上传到 asr.example.com").waitFor();
  await fill("模型 ID", "some-asr");
  await settings.getByText("还不能使用").waitFor({ state: "detached" });
  await fill("API Key", "sk-test-not-real");
  await settings.getByPlaceholder("已保存，输入新的可以替换").waitFor();
  await shot("speech-api");
  await button("关闭", settings).click();

  await page.locator('[data-directory-create], button[title="添加视频"]').first().click();
  await page.getByText("没有字幕时用 some-asr · asr.example.com 转写。").waitFor();
  await page.getByLabel("视频链接或本地路径").fill("D:\\录像\\课.mp4");
  await button("模型", page.getByRole("dialog", { name: "添加视频" })).click();
  await page.getByRole("option", { name: "Claude Code (sonnet)" }).click();
  await page.getByText("会消耗你的 Claude 订阅额度").waitFor();
  assert.ok(await button("开始").isDisabled(), "the sound may not be uploaded yet");
  await page.getByLabel("允许把这个视频的声音上传到 asr.example.com").check();
  assert.ok(await button("开始").isEnabled());
  await shot("speech-api-run");
});
