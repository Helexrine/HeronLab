import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;
let alpha;
let beta;

before(async () => {
  app = await startApp();
  const create = (title) => app.post("/api/modules/textbook/workspaces", { title, subject: "" });
  alpha = await create("Alpha");
  beta = await create("Beta");
});
after(() => app?.stop());

const agentsMd = async (ws) =>
  (await app.get(`/api/agent/agents-md?module_type=textbook&workspace_id=${ws.id}`)).content;
const writeAgentsMd = (ws, content) =>
  fetch(`${app.base}/api/agent/agents-md`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ module_type: "textbook", workspace_id: ws.id, content }),
  });

const newSession = (ws, title) =>
  app.post("/api/agent/sessions", { module_type: "textbook", workspace_id: ws.id, title });
const listSessions = (ws, archived = false) =>
  app.get(
    `/api/agent/sessions?module_type=textbook&workspace_id=${ws.id}&include_archived=${archived}`
  );

const group = (title) => page.locator(".side-group", { hasText: title });
const row = (title) => page.locator(".side-row", { hasText: title });
const titles = () => page.locator(".side-row-title").allInnerTexts();
const groupByWorkspace = () => page.getByRole("button", { name: "按工作区" }).click();
const pickOption = async (select, option) => {
  await page.getByRole("button", { name: select }).click();
  await page.getByRole("option", { name: option }).click();
};
const editor = () => page.locator(".sessions-agents-textarea");
const save = () => page.getByRole("button", { name: "保存", exact: true });

async function waitForEditor(content) {
  await page.waitForFunction(
    (text) => document.querySelector(".sessions-agents-textarea")?.value === text,
    content
  );
}

beforeEach(async () => {
  await writeAgentsMd(alpha, "ALPHA RULES");
  await writeAgentsMd(beta, "BETA RULES");
  page = await app.openTab("sessions");
});
afterEach(() => page?.context().close());

async function openAgentsMd(title) {
  await groupByWorkspace();
  await group(title).getByRole("button", { name: "Agents.md" }).click();
}

test("unsaved Agents.md edits survive clicking around and can be discarded", async () => {
  await openAgentsMd("Alpha");
  await waitForEditor("ALPHA RULES");
  assert.equal(await save().isDisabled(), true);
  await editor().fill("MY EDIT");

  await openAgentsMd("Alpha");
  await waitForEditor("MY EDIT");
  await openAgentsMd("Beta");
  await waitForEditor("BETA RULES");
  await page.getByRole("tab", { name: "会话", exact: true }).click();
  await openAgentsMd("Alpha");
  await waitForEditor("MY EDIT");
  await page.getByText("未保存").waitFor();

  await page.getByRole("button", { name: "放弃修改" }).click();
  await waitForEditor("ALPHA RULES");
  assert.equal(await agentsMd(alpha), "ALPHA RULES");
});

test("a slow Agents.md response never lands in another workspace", async () => {
  await page.route(`**/api/agent/agents-md?*${alpha.id}*`, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 600));
    await route.continue().catch(() => {});
  });
  await openAgentsMd("Alpha");
  await openAgentsMd("Beta");
  await waitForEditor("BETA RULES");
  await page.waitForTimeout(900);
  await waitForEditor("BETA RULES");
  await editor().fill("BETA EDITED");
  await save().click();
  await page.getByText("Agents.md 已保存。").waitFor();
  assert.equal(await agentsMd(beta), "BETA EDITED");
  assert.equal(await agentsMd(alpha), "ALPHA RULES");
});

test("an Agents.md that could not be read cannot be overwritten", async () => {
  await page.route("**/api/agent/agents-md?*", (route) => route.fulfill({ status: 500, body: "" }));
  await openAgentsMd("Beta");
  await page.getByText("Agents.md 读取失败。").waitFor();
  assert.equal(await editor().count(), 0);
  assert.equal(await save().count(), 0);

  await page.unrouteAll();
  await page.locator(".sessions-agents-empty").getByRole("button", { name: "刷新" }).click();
  await waitForEditor("BETA RULES");
});

test("a failed save keeps the edit, and an outside change is pointed out", async () => {
  await openAgentsMd("Alpha");
  await waitForEditor("ALPHA RULES");
  await editor().fill("MY EDIT");
  await page.route("**/api/agent/agents-md", (route) => route.fulfill({ status: 500, body: "" }));
  await save().click();
  await page.getByText("保存失败，修改仍保留在这里。").waitFor();
  await waitForEditor("MY EDIT");
  await page.unrouteAll();

  await writeAgentsMd(alpha, "CHANGED ELSEWHERE");
  await openAgentsMd("Beta");
  await waitForEditor("BETA RULES");
  await openAgentsMd("Alpha");
  await waitForEditor("MY EDIT");
  await page.getByText("文件在你编辑期间已被更改").waitFor();
});

async function clearSessions() {
  const ids = [...(await listSessions(alpha, true)), ...(await listSessions(beta, true))].map((s) => s.id);
  await app.post("/api/agent/sessions/batch", { session_ids: ids, action: "delete" });
}

/** Creates chats one second apart, the first being the oldest, and reloads the list. */
async function seed(...chats) {
  await clearSessions();
  const created = [];
  for (const [ws, title] of chats) {
    if (created.length) await new Promise((resolve) => setTimeout(resolve, 1050));
    created.push(await newSession(ws, title));
  }
  await refresh();
  if (chats.length) await row(chats.at(-1)[1]).waitFor();
  return created;
}
const refresh = () => page.getByRole("button", { name: "刷新" }).click();

test("chats are listed by last use, searched, filtered and grouped", async () => {
  await seed([alpha, "Limits"], [beta, "Integrals"]);
  assert.deepEqual(await titles(), ["Integrals", "Limits"]);
  assert.match(await row("Limits").innerText(), /Alpha/);

  const search = page.getByRole("searchbox");
  await search.fill("alpha lim");
  assert.deepEqual(await titles(), ["Limits"]);
  await search.fill("nothing like this");
  await page.getByText("没有符合条件的会话。").waitFor();
  await search.fill("");

  await pickOption("模块", "考纲拆解");
  assert.deepEqual(await titles(), []);
  await pickOption("模块", "全部模块");

  await groupByWorkspace();
  assert.equal(await group("Alpha").locator(".side-row").count(), 1);
  await group("Alpha").getByRole("button", { name: /^Alpha/ }).click();
  assert.deepEqual(await titles(), ["Integrals"]);
  await page.reload();
  await page.locator('[data-rail-tab-id="sessions"]').click();
  await row("Integrals").waitFor();
  assert.deepEqual(await titles(), ["Integrals"]);
});

test("a chat is renamed, archived, restored and deleted in the list", async () => {
  await seed([alpha, "Old"], [alpha, "New"]);
  const act = async (title, name) => {
    await row(title).hover();
    await row(title).getByRole("button", { name }).click();
  };
  await act("Old", "重命名会话");
  await page.getByRole("textbox", { name: "重命名会话" }).fill("Renamed");
  await page.keyboard.press("Enter");
  await row("Renamed").waitFor();
  assert.deepEqual(await titles(), ["New", "Renamed"]);

  await act("Renamed", "归档会话");
  await row("Renamed").waitFor({ state: "detached" });
  await pickOption("会话类型", "已归档");
  await act("Renamed", "取消归档");
  await row("Renamed").waitFor({ state: "detached" });
  await pickOption("会话类型", "对话");

  await act("Renamed", "删除会话");
  await page.getByRole("dialog").getByRole("button", { name: "取消" }).click();
  assert.equal(await row("Renamed").count(), 1);
  await act("Renamed", "删除会话");
  await page.getByRole("dialog").getByRole("button", { name: "删除" }).click();
  await row("Renamed").waitFor({ state: "detached" });
  assert.deepEqual((await listSessions(alpha, true)).map((s) => s.title), ["New"]);
});

test("several chats are handled at once, never ones a filter hides", async () => {
  await seed([alpha, "Keep"], [alpha, "Draft 1"], [beta, "Draft 2"]);
  await page.getByRole("button", { name: "批量处理" }).click();
  await row("Keep").click();
  await page.getByText("已选 1 / 3").waitFor();
  await page.getByRole("searchbox").fill("draft");
  await page.getByText("已选 0 / 2").click();
  await page.getByText("已选 2 / 2").waitFor();
  await page.locator(".session-batch-bar").getByRole("button", { name: "删除" }).click();
  await page.getByText("确定永久删除选中的 2 条会话记录吗？").waitFor();
  await page.getByRole("dialog").getByRole("button", { name: "删除" }).click();
  await row("Draft 1").waitFor({ state: "detached" });
  await page.getByRole("searchbox").fill("");
  assert.deepEqual(await titles(), ["Keep"]);
  assert.equal((await listSessions(beta, true)).length, 0);
});

test("a new chat is stored with its first message and stays open", async () => {
  await seed();
  await page.context().close();
  page = await app.openTab("sessions", { settings: { agentDefaultEngineId: "claude_code" } });
  await page.route("**/api/agent/sessions/*/stream", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: 'data: {"type":"done","seq":1}\n\n' })
  );
  await page.route("**/api/agent/sessions/*/messages", (route) =>
    route.fulfill({ json: [{ id: "m1", role: "assistant", content: "回答内容", tool_calls: [], status: "done" }] })
  );
  await groupByWorkspace();
  await page.getByRole("button", { name: "新建会话: Beta" }).click();
  assert.equal((await listSessions(beta)).length, 0);
  await page.locator(".harness-input").fill("First question");
  await page.locator(".harness-send-btn").click();
  await page.getByText("回答内容").waitFor();
  await page.locator(".side-row.is-selected", { hasText: "First question" }).waitFor();
  assert.equal((await listSessions(beta)).length, 1);
});

test("processing records are kept apart and can only be read", async () => {
  const [chat] = await seed([alpha, "My chat"]);
  await page.route("**/api/agent/tree*", async (route) => {
    const body = await (await route.fetch()).json();
    for (const ws of body.flatMap((mod) => mod.ungrouped_workspaces)) {
      if (ws.id !== alpha.id) continue;
      ws.sessions.push({ ...chat, id: "ses-trace", title: "Mapping 1/12", kind: "pipeline_trace" });
    }
    await route.fulfill({ json: body });
  });
  await refresh();
  await page.waitForTimeout(300);
  assert.deepEqual(await titles(), ["My chat"]);
  await pickOption("会话类型", "自动处理记录");
  await row("Mapping 1/12").waitFor();
  assert.deepEqual(await titles(), ["Mapping 1/12"]);
  await row("Mapping 1/12").click();
  await page.getByText("这是自动处理时留下的记录").waitFor();
  assert.equal(await page.locator(".harness-input").count(), 0);
});

test("a permission card opens its chat on this page", async () => {
  const [first] = await seed([alpha, "Waiting"], [beta, "Other"]);
  await row("Other").click();
  await page.route("**/api/agent/runs/active", (route) =>
    route.fulfill({
      json: [
        {
          run_id: "run-1", session_id: first.id, module_type: "textbook", workspace_id: alpha.id,
          workspace_title: "Alpha", session_title: "Waiting", status: "waiting_approval",
          started_at: "", finished_at: null, last_seq: 1, step_limit_reached: false, error: "",
          pending_approval: null,
        },
      ],
    })
  );
  await page.locator(".message-popup").getByRole("button", { name: "看详情" }).click();
  await page.locator(".side-row.is-selected", { hasText: "Waiting" }).waitFor();
  await page.locator(".side-row .status-waiting_approval").waitFor();
  assert.equal(await page.locator(".dir-sidebar").count(), 1);
});

test("failures are shown instead of an empty list", async () => {
  await seed([beta, "Keep me"]);
  await page.route("**/api/agent/sessions/batch", (route) => route.fulfill({ status: 500, body: "" }));
  await row("Keep me").hover();
  await row("Keep me").getByRole("button", { name: "归档会话" }).click();
  await page.getByText("操作没有成功，请重试。").waitFor();
  assert.equal(await row("Keep me").count(), 1);

  await page.route("**/api/agent/tree*", (route) => route.fulfill({ status: 500, body: "" }));
  await refresh();
  await page.getByText("会话列表读取失败").waitFor();
  assert.equal(await row("Keep me").count(), 1);
});

test("the chat dock's session bar can be dragged open and remembers its size", async () => {
  for (let i = 1; i <= 8; i++) await newSession(alpha, `Chat ${i}`);
  const dock = await app.openTab("textbook", { settings: { agentDockOpen: true } });
  try {
    await dock.getByText("Alpha").first().click();
    const strip = dock.locator(".agent-dock-panel .session-card-strip");
    const handle = dock.locator(".agent-dock-panel .session-strip-drag-handle");
    await dock.locator(".agent-dock-panel .session-card", { hasText: "Chat 1" }).waitFor();
    const before = (await strip.boundingBox()).height;
    const box = await handle.boundingBox();
    await dock.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await dock.mouse.down();
    await dock.mouse.move(box.x + box.width / 2, box.y + 110, { steps: 5 });
    await dock.mouse.up();
    await dock.waitForTimeout(200);
    const after = (await strip.boundingBox()).height;
    assert.ok(after > before + 60, `${before} -> ${after}`);
    if (process.env.HERON_UI_SHOT) await dock.screenshot({ path: process.env.HERON_UI_SHOT });
    assert.equal(await dock.evaluate(() => localStorage.getItem("heron.agentDock.sessionRows")), "2");

    await dock.locator(".agent-dock-panel .session-card", { hasText: "Chat 5" }).click();
    await dock.locator(".agent-dock-panel .session-card.is-selected", { hasText: "Chat 5" }).waitFor();
  } finally {
    await dock.context().close();
  }
});
