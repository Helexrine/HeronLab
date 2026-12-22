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
