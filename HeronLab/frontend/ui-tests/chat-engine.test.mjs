import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;
let workspace;

before(async () => {
  app = await startApp();
  workspace = await app.post("/api/modules/textbook/workspaces", { title: "Calc", subject: "" });
});
after(() => app?.stop());
afterEach(() => page?.context().close());

const claude = {
  id: "claude_code",
  name: "Claude Code",
  state: "ready",
  read_only: true,
  version: "9.0.0",
  min_version: "9.0.0",
  account: "pro",
  config_dir: "C:\\Users\\me\\.claude-heronlab",
  models: ["opus", "sonnet"],
  efforts: ["low", "medium", "high", "xhigh", "max"],
  settings: { enabled: true, model: "", effort: "" },
};

const sessions = () =>
  app.get(`/api/agent/sessions?module_type=textbook&workspace_id=${workspace.id}`);

/** Opens the chat dock. Engine status and replies are faked, so no real account is ever used. */
async function openChat(status = {}, settings = {}) {
  page = await app.openTab("textbook", { settings: { agentDockOpen: true, ...settings } });
  await page.route("**/api/agent/engines*", (route) =>
    route.fulfill({ json: [{ ...claude, id: "api", name: "API" }, { ...claude, ...status }] })
  );
  await page.route("**/api/agent/sessions/*/stream", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: 'data: {"type":"done","seq":1}\n\n' })
  );
  await page.getByText("Calc").first().click();
  return page.locator(".harness-composer-toolbar");
}

const option = () => page.getByRole("menuitem", { name: /Claude Code/ });

test("Claude Code can be picked without any API model and new chats use it", async () => {
  const toolbar = await openChat();
  const input = page.locator(".harness-input");
  await input.waitFor();
  assert.equal(await input.isDisabled(), true);

  await toolbar.getByRole("button", { name: /请先在设置/ }).click();
  assert.match(await option().innerText(), /pro · 9\.0\.0 · 只读/);
  await option().click();
  await toolbar.getByText("只读").waitFor();
  assert.equal(await toolbar.getByRole("button", { name: "命令需确认" }).count(), 0);

  await page.route("**/api/agent/sessions/*/messages", (route) =>
    route.fulfill({ json: [{ id: "m1", role: "assistant", content: "回答内容", tool_calls: [], status: "done" }] })
  );
  await input.fill("你好");
  await page.locator(".harness-send-btn").click();
  await page.locator(".session-card", { hasText: "你好" }).waitFor();
  await page.getByText("回答内容").waitFor();
  const [created] = await sessions();
  assert.equal(created.engine_id, "claude_code");
});

test("an empty chat switches in place", async () => {
  const session = await app.post("/api/agent/sessions", {
    module_type: "textbook",
    workspace_id: workspace.id,
    title: "空会话",
  });
  const count = (await sessions()).length;
  const toolbar = await openChat();
  await page.locator(".session-card", { hasText: "空会话" }).click();
  await toolbar.getByRole("button", { name: /请先在设置/ }).click();
  await option().click();
  await toolbar.getByText("只读").waitFor();
  const list = await sessions();
  assert.equal(list.length, count);
  assert.equal(list.find((s) => s.id === session.id).engine_id, "claude_code");
});

test("signing in is explained and the engine can't be picked before that", async () => {
  await openChat({ state: "signed_out" });
  await page.locator(".harness-composer-toolbar .harness-compact-trigger").first().click();
  assert.equal(await option().isDisabled(), true);
  assert.match(await option().innerText(), /未登录/);
  assert.match(
    await page.locator(".harness-engine-signin code").innerText(),
    /CLAUDE_CONFIG_DIR="C:\\Users\\me\\\.claude-heronlab"; claude auth login/
  );
});

test("settings show the sign-in state, pick a model and turn Claude Code off", async () => {
  await openChat({}, { agentDefaultEngineId: "claude_code" });
  const saved = [];
  await page.route("**/api/agent/engines/claude_code/settings", async (route) => {
    saved.push(route.request().postDataJSON());
    await route.fulfill({ json: saved.at(-1) });
  });
  await page.getByRole("button", { name: /设置/ }).first().click();
  await page.getByRole("tab", { name: "模型" }).click();
  await page.getByRole("tab", { name: "Claude Code" }).click();
  await page.getByText("已登录（pro）").waitFor();

  await page.getByRole("button", { name: "默认模型" }).click();
  await page.getByText("Opus", { exact: true }).click();
  await page.getByRole("button", { name: "默认模型" }).getByText("Opus").waitFor();
  await page.getByRole("button", { name: "思考强度", exact: true }).click();
  await page.getByText("高", { exact: true }).click();
  await page.getByRole("button", { name: "思考强度", exact: true }).getByText("高").waitFor();
  await page.getByLabel("在对话中启用 Claude Code").uncheck();
  await page.waitForFunction(
    () =>
      JSON.parse(localStorage.getItem("heron.appSettings.v1")).agentDefaultEngineId === "api"
  );
  assert.deepEqual(saved, [
    { enabled: true, model: "opus", effort: "" },
    { enabled: true, model: "opus", effort: "high" },
    { enabled: false, model: "opus", effort: "high" },
  ]);
});

test("the Claude Code page shows its content while the sign-in state is still being checked", async () => {
  await openChat();
  let finishCheck;
  const checked = new Promise((resolve) => (finishCheck = resolve));
  await page.route("**/api/agent/engines?*", async (route) => {
    const known = route.request().url().includes("probe=false");
    if (!known) await checked;
    await route.fulfill({
      json: [known ? { ...claude, state: "checking", version: "", account: "" } : claude],
    });
  });
  await page.getByRole("button", { name: /设置/ }).first().click();
  await page.getByRole("tab", { name: "模型" }).click();
  await page.getByRole("tab", { name: "Claude Code" }).click();
  await page.getByRole("button", { name: "默认模型" }).waitFor();
  await page.getByRole("cell", { name: /正在检查/ }).waitFor();
  const panel = page.locator(".claude-panel-model").last();
  const before = await panel.boundingBox();
  finishCheck();
  await page.getByText("已登录（pro）").waitFor();
  assert.deepEqual(await panel.boundingBox(), before);
});

test("a chat can use its own thinking level, and only the levels its model has", async () => {
  const profile = (name, model) =>
    app.post("/api/global/llm-profiles", {
      name,
      model,
      base_url: "https://api.deepseek.com/v1",
      api_key: "sk-test-not-real",
    });
  await profile("DS", "deepseek-flash");
  await profile("Plain", "some-model");
  const toolbar = await openChat();
  await page.getByRole("button", { name: /设置/ }).first().click();
  await page.getByRole("tab", { name: "模型" }).click();
  await page.getByRole("button", { name: "DS 思考强度" }).click();
  await page.getByText("低", { exact: true }).click();
  await page.getByRole("row", { name: /DS/ }).getByRole("button", { name: "保存" }).click();
  await page.getByText("已更新 LLM 模型配置。").waitFor();
  assert.equal(await page.getByRole("button", { name: "Plain 思考强度" }).count(), 0);
  await page.keyboard.press("Escape");

  const pickModel = async (name) => {
    await toolbar.locator(".harness-compact-trigger").first().click();
    await page.getByRole("menuitem", { name }).click();
  };
  const effort = toolbar.getByRole("button", { name: /^思考强度/ });
  await pickModel(/DS/);
  await toolbar.getByText("思考：低").waitFor();
  await effort.click();
  assert.deepEqual(await toolbar.getByRole("menuitem").allInnerTexts(), [
    "跟随设置（低）",
    "关闭",
    "低",
    "高",
    "最高",
  ]);
  // The menu shows the choice before it is stored.
  const stored = page.waitForResponse((res) => res.request().method() === "PATCH");
  await toolbar.getByRole("menuitem", { name: "最高" }).click();
  await stored;
  await toolbar.getByText("思考：最高").waitFor();
  const saved = (await sessions()).filter((s) => s.reasoning_effort === "max");
  assert.equal(saved.length, 1);

  await pickModel(/Plain/);
  await effort.waitFor({ state: "detached" });
});
