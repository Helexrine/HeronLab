// Knowledge Graph Agent Dock: engine restriction, transient ui_context, workspace_mutated
// draft conflict handling, inline undo_actions, Module Manager AI Tools, and guardrails settings.
import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;
let defaultWsId;

const fakeEngines = [
  {
    id: "api",
    name: "API",
    state: "ready",
    read_only: false,
    version: "",
    min_version: "",
    account: "",
    config_dir: "",
    models: [],
    efforts: [],
    settings: { enabled: true, model: "", effort: "" },
  },
  {
    id: "claude_code",
    name: "Claude Code",
    state: "signed_out",
    read_only: true,
    version: "9.0.0",
    min_version: "9.0.0",
    account: "pro",
    config_dir: "C:\\Users\\me\\.claude-heronlab",
    models: ["opus", "sonnet"],
    efforts: ["low", "medium", "high"],
    settings: { enabled: true, model: "", effort: "" },
  },
];

before(async () => {
  app = await startApp();
  await app.post("/api/global/llm-profiles", {
    name: "MockAPI",
    model: "mock-model",
    base_url: "http://127.0.0.1:9/v1",
    api_key: "sk-test-not-real",
  });
  const seed = await app.post("/api/knowledge/cards", { title: "中心卡" });
  defaultWsId = seed.cards[0].workspace_id;
});

after(() => app?.stop());
afterEach(() => page?.context().close());

async function del(url) {
  const res = await fetch(`${app.base}${url}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`DELETE ${url}: ${res.status} ${await res.text()}`);
  return res.json();
}

async function openKnowledgeDock(settings = {}, sseHandler, engines = fakeEngines) {
  page = await app.openTab("knowledge", {
    viewport: { width: 1440, height: 900 },
    settings: { agentDockOpen: true, ...settings },
  });
  await page.route("**/api/agent/engines*", (route) =>
    route.fulfill({ json: engines })
  );
  await page.route("**/api/agent/sessions/*/stream", async (route) => {
    if (sseHandler) {
      await sseHandler(route);
      return;
    }
    await route.fulfill({
      contentType: "text/event-stream",
      body: 'data: {"type":"done","seq":1}\n\n',
    });
  });
  await page.locator(".agent-dock-panel").waitFor();
  await page.getByRole("heading", { name: "中心卡", exact: true }).waitFor();
}

const sessions = () =>
  app.get(`/api/agent/sessions?module_type=knowledge&workspace_id=${encodeURIComponent(defaultWsId)}`);

test("dock supports Claude Code on knowledge workspace and creates claude_code session when ready", async () => {
  const readyEngines = fakeEngines.map((e) =>
    e.id === "claude_code" ? { ...e, state: "ready" } : e
  );
  await openKnowledgeDock({ agentDefaultEngineId: "claude_code" }, undefined, readyEngines);
  const toolbar = page.locator(".harness-composer-toolbar");
  await toolbar.waitFor();

  // Engine picker keeps Claude Code enabled (no unsupported-module hint)
  await toolbar.locator(".harness-compact-trigger").first().click();
  const claudeItem = page.getByRole("menuitem", { name: /Claude Code/ });
  await claudeItem.waitFor();
  assert.equal(await claudeItem.isDisabled(), false);
  assert.doesNotMatch(await claudeItem.innerText(), /当前模块暂不支持该引擎/);
  await page.keyboard.press("Escape");

  // Creating/sending a message uses claude_code when it is the ready default
  await page.locator(".harness-input").fill("你好知识图谱");
  await page.locator(".harness-send-btn").click();
  await page.locator(".session-card", { hasText: "你好知识图谱" }).waitFor();
  const list = await sessions();
  const created = list.find((s) => s.title.includes("你好知识图谱")) || list[0];
  assert.equal(created.engine_id, "claude_code");

  // Direct backend API also accepts claude_code for knowledge sessions
  const acceptRes = await fetch(`${app.base}/api/agent/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      module_type: "knowledge",
      workspace_id: defaultWsId,
      engine_id: "claude_code",
    }),
  });
  assert.equal(acceptRes.status, 200);
});

test("typing in CardReader does not reload sessions and sending sends transient ui_context", async () => {
  let streamBody = null;
  let sessionListGets = 0;
  await openKnowledgeDock({}, async (route) => {
    streamBody = route.request().postDataJSON();
    await route.fulfill({
      contentType: "text/event-stream",
      body: 'data: {"type":"done","seq":1}\n\n',
    });
  });

  // Open center card and enter edit mode
  await page.locator('[data-kg-node="中心卡"] .kg-node-name').click();
  const reader = page.getByRole("region", { name: "中心卡" });
  await reader.waitFor();
  await reader.getByRole("tab", { name: "编辑" }).click();
  const editor = reader.getByRole("textbox");
  await editor.waitFor();

  // Wait for initial session list requests to settle, then count during typing
  await page.waitForTimeout(250);
  page.on("request", (req) => {
    if (req.method() === "GET" && req.url().includes("/api/agent/sessions?")) {
      sessionListGets += 1;
    }
  });
  await editor.pressSequentially("编辑测试文字", { delay: 15 });
  await page.waitForTimeout(250);
  assert.equal(sessionListGets, 0, "typing in card editor must not reload sessions");

  // Send a message and inspect ui_context in /stream payload
  await page.locator(".harness-input").fill("查看当前焦点");
  await page.locator(".harness-send-btn").click();
  await page.waitForFunction(() => true);
  for (let i = 0; i < 20 && !streamBody; i++) {
    await page.waitForTimeout(50);
  }
  assert.ok(streamBody, "expected /stream POST body");
  assert.equal(streamBody.ui_context?.view, "map");
  const graph = await app.get("/api/knowledge/graph");
  const centerCard = graph.cards.find((c) => c.title === "中心卡");
  assert.equal(streamBody.ui_context?.center_card_id, centerCard.id);
  assert.ok(streamBody.ui_context?.open_card_ids?.includes(centerCard.id));
});

test("workspace_mutated refreshes clean cards and preserves unsaved draft with conflict banner", async () => {
  const rClean = await app.post("/api/knowledge/cards", { title: "干净卡", workspace_id: defaultWsId });
  const rDirty = await app.post("/api/knowledge/cards", { title: "草稿卡", workspace_id: defaultWsId });
  const cleanId = rClean.cards.find((c) => c.title === "干净卡").id;
  const dirtyId = rDirty.cards.find((c) => c.title === "草稿卡").id;
  await app.put(`/api/knowledge/cards/${cleanId}/body`, { body: "干净旧文" });
  await app.put(`/api/knowledge/cards/${dirtyId}/body`, { body: "草稿旧文" });
  const graph0 = await app.get("/api/knowledge/graph");
  const centerId = graph0.cards.find((c) => c.title === "中心卡").id;
  await app.post("/api/knowledge/placements", {
    owner_id: centerId,
    card_id: cleanId,
    branch_title: "测试分支",
    kind: "child",
  });
  await app.post("/api/knowledge/placements", {
    owner_id: centerId,
    card_id: dirtyId,
    branch_title: "测试分支",
    kind: "child",
  });

  await openKnowledgeDock({}, async (route) => {
    const ev = {
      type: "workspace_mutated",
      module_type: "knowledge",
      workspace_id: defaultWsId,
      seq: 1,
    };
    await route.fulfill({
      contentType: "text/event-stream",
      body: `data: ${JSON.stringify(ev)}\n\ndata: {"type":"done","seq":2}\n\n`,
    });
  });

  // Expand branch and open both cards
  await page.locator('[data-kg-node="测试分支"] .kg-node-name').click();
  await page.locator('[data-kg-node="干净卡"] .kg-node-name').click();
  await page.locator('[data-kg-node="草稿卡"] .kg-node-name').click();
  const cleanReader = page.getByRole("region", { name: "干净卡" });
  const dirtyReader = page.getByRole("region", { name: "草稿卡" });
  await cleanReader.getByText("干净旧文").waitFor();
  await dirtyReader.getByText("草稿旧文").waitFor();

  // Dirty card enters edit mode and holds an unsaved draft
  await dirtyReader.getByRole("tab", { name: "编辑" }).click();
  const editor = dirtyReader.getByRole("textbox");
  await editor.fill("我的本地草稿");

  // External updates happen on backend, followed immediately by SSE workspace_mutated
  await app.put(`/api/knowledge/cards/${cleanId}/body`, { body: "外部新干净文" });
  await app.put(`/api/knowledge/cards/${dirtyId}/body`, { body: "外部新草稿文" });
  await page.locator(".harness-input").fill("触发刷新");
  await page.locator(".harness-send-btn").click();

  // Clean card refreshes automatically; dirty card keeps draft & shows conflict banner
  await cleanReader.getByText("外部新干净文").waitFor();
  const banner = dirtyReader.locator(".kg-reader-conflict");
  await banner.waitFor();
  assert.equal(await editor.inputValue(), "我的本地草稿");

  // 1) Discard draft and reload
  await banner.getByRole("button", { name: "放弃草稿并重载" }).click();
  await banner.waitFor({ state: "detached" });
  assert.equal(await editor.inputValue(), "外部新草稿文");

  // 2) Repeat conflict and overwrite with user draft
  await editor.fill("确认覆盖草稿");
  await app.put(`/api/knowledge/cards/${dirtyId}/body`, { body: "再次外部修改" });
  await page.locator(".harness-input").fill("再次触发刷新");
  await page.locator(".harness-send-btn").click();
  await banner.waitFor();
  assert.equal(await editor.inputValue(), "确认覆盖草稿");
  await banner.getByRole("button", { name: "用我的草稿覆盖" }).click();
  await banner.waitFor({ state: "detached" });
  const savedAfter = await app.get(`/api/knowledge/cards/${dirtyId}/body`);
  assert.equal(savedAfter.body, "确认覆盖草稿");
});

test("in-chat undo_actions button restores a deleted card", async () => {
  const created = await app.post("/api/knowledge/cards", {
    title: "可撤销卡片",
    workspace_id: defaultWsId,
  });
  const targetId = created.cards.find((c) => c.title === "可撤销卡片").id;
  const deleted = await del(`/api/knowledge/cards/${targetId}`);
  const token = deleted.undo_token;
  assert.ok(token, "expected undo_token from DELETE");

  const ses = await app.post("/api/agent/sessions", {
    module_type: "knowledge",
    workspace_id: defaultWsId,
    title: "撤销测试会话",
    engine_id: "api",
  });
  await app.post("/api/agent/sessions", {
    module_type: "knowledge",
    workspace_id: defaultWsId,
    title: "占位会话",
    engine_id: "api",
  });
  const messages = [
    {
      id: "m-u1",
      session_id: ses.id,
      role: "user",
      content: "删掉可撤销卡片",
      reasoning: "",
      tool_calls: [],
      status: "done",
      created_at: "2026-01-01T00:00:01Z",
    },
    {
      id: "m-a1",
      session_id: ses.id,
      role: "assistant",
      content: "已删除，可点击下方按钮撤销。",
      reasoning: "",
      tool_calls: [
        {
          id: "tc-del-1",
          name: "kg_delete_card",
          arguments: { card_id: targetId },
          status: "done",
          output: JSON.stringify({
            ok: true,
            undo_token: token,
            undo_actions: [
              {
                id: token,
                label: "撤销删除「可撤销卡片」",
                method: "POST",
                endpoint: "/api/knowledge/cards/restore",
                body: { undo_token: token },
              },
            ],
          }),
        },
      ],
      status: "done",
      created_at: "2026-01-01T00:00:02Z",
    },
  ];

  await openKnowledgeDock();
  await page.route(`**/api/agent/sessions/${ses.id}/messages`, (route) =>
    route.fulfill({ json: messages })
  );
  await page.locator(".session-card", { hasText: "占位会话" }).click();
  await page.locator(".session-card", { hasText: "撤销测试会话" }).click();
  await page.getByText("已删除，可点击下方按钮撤销。").waitFor();

  const undoBtn = page.locator(".chat-tool-undo-btn", { hasText: "撤销删除「可撤销卡片」" });
  await undoBtn.waitFor();
  await undoBtn.click();
  await page.locator(".chat-tool-undo-done", { hasText: "已撤销" }).waitFor();

  const graph = await app.get("/api/knowledge/graph");
  assert.ok(
    graph.cards.some((c) => c.id === targetId && c.title === "可撤销卡片"),
    "expected restored card in graph"
  );
});

test("Module Manager lists 17 kg tools and Knowledge guardrails settings persist and reset", async () => {
  page = await app.openTab("modules", { viewport: { width: 1280, height: 860 } });
  await page.locator(".mm-module-card", { hasText: "知识图谱" }).click();
  await page.getByRole("tab", { name: "AI 工具" }).click();
  await page.getByRole("heading", { name: "模块内置 AI 工具" }).waitFor();

  const expectedKgTools = [
    "kg_list_workspaces",
    "kg_search_cards",
    "kg_get_card_neighborhood",
    "kg_read_card",
    "kg_get_card_materials",
    "kg_list_card_versions",
    "kg_create_card",
    "kg_update_card_meta",
    "kg_manage_branch",
    "kg_move_card_workspace",
    "kg_write_card_body",
    "kg_apply_changes",
    "kg_split_card",
    "kg_transfer_materials",
    "kg_delete_card",
    "kg_delete_branch",
    "kg_merge_cards",
  ];
  for (const name of expectedKgTools) {
    assert.equal(await page.locator(`[data-tool-name="${name}"]`).count(), 1, `missing ${name}`);
  }
  for (const offByDefault of ["write_file", "edit_file", "run_command"]) {
    assert.equal(
      await page.locator(`[data-tool-name="${offByDefault}"]`).getByRole("switch").getAttribute("aria-checked"),
      "false",
      `${offByDefault} should default off for knowledge`
    );
  }
  for (const matTool of ["materials_list_sources", "materials_search_items", "materials_read_item"]) {
    assert.equal(
      await page.locator(`[data-tool-name="${matTool}"]`).getByRole("switch").getAttribute("aria-checked"),
      "true",
      `${matTool} should default on for knowledge`
    );
  }

  // Open Knowledge settings -> AI 对话与跨区护栏 tab
  await page.getByRole("tab", { name: "设置" }).click();
  await page.getByRole("button", { name: /AI 对话与跨区护栏/ }).click();
  await page.locator(".kg-guardrails-form").waitFor();

  await page.getByLabel("跨区搜索单次上限").fill("15");
  await page.getByRole("button", { name: "跨工作区写入", exact: true }).click();
  await page.getByRole("option", { name: "禁用跨区写入", exact: true }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByText("已保存 ✓").waitFor();

  const saved = await app.get("/api/knowledge/mapping/settings");
  assert.equal(saved.settings.agent_guardrails.cross_workspace_search_limit, 15);
  assert.equal(saved.settings.agent_guardrails.cross_workspace_write_mode, "disabled");

  // Restore defaults and persist
  await page.getByRole("button", { name: "恢复默认", exact: true }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByText("已保存 ✓").waitFor();

  const reset = await app.get("/api/knowledge/mapping/settings");
  assert.equal(reset.settings.agent_guardrails.cross_workspace_search_limit, 10);
  assert.equal(reset.settings.agent_guardrails.cross_workspace_write_mode, "ask");
});
