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

const row = (title) => page.locator(".sessions-tree-ws-row", { hasText: title });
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
  await row(title).click();
  await page.getByRole("tab", { name: "Agents.md" }).click();
}

test("unsaved Agents.md edits survive clicking around and can be discarded", async () => {
  await openAgentsMd("Alpha");
  await waitForEditor("ALPHA RULES");
  assert.equal(await save().isDisabled(), true);
  await editor().fill("MY EDIT");

  await row("Alpha").click();
  await waitForEditor("MY EDIT");
  await row("Beta").click();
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
  await row("Beta").click();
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
  await row("Beta").click();
  await waitForEditor("BETA RULES");
  await row("Alpha").click();
  await waitForEditor("MY EDIT");
  await page.getByText("文件在你编辑期间已被更改").waitFor();
});

const newSession = (ws, title) =>
  app.post("/api/agent/sessions", { module_type: "textbook", workspace_id: ws.id, title });

test("processing records are hidden until asked for", async () => {
  await newSession(alpha, "My chat");
  const withTrace = async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const trace = { ...(await newSessionShape()), id: "ses-trace", title: "Mapping 1/12", kind: "pipeline_trace" };
    if (route.request().url().includes("/tree")) {
      for (const mod of body)
        for (const ws of mod.ungrouped_workspaces) if (ws.id === alpha.id) ws.sessions.unshift(trace);
    } else body.unshift(trace);
    await route.fulfill({ json: body });
  };
  const newSessionShape = async () =>
    (await app.get(`/api/agent/sessions?module_type=textbook&workspace_id=${alpha.id}`))[0];
  await page.route("**/api/agent/tree*", withTrace);
  await page.route("**/api/agent/sessions?*", withTrace);
  await page.getByRole("button", { name: "刷新" }).click();
  await row("Alpha").click();
  await page.locator(".session-card.is-selected", { hasText: "My chat" }).waitFor();
  assert.equal(await page.getByText("Mapping 1/12").count(), 0);

  await page.getByLabel("显示自动处理记录").check();
  await page.locator(".session-card", { hasText: "Mapping 1/12" }).waitFor();
  assert.equal(await page.locator(".sessions-tree-session-item", { hasText: "Mapping" }).count(), 1);
});

test("failures are shown instead of an empty list", async () => {
  await newSession(beta, "Keep me");
  await page.getByRole("button", { name: "刷新" }).click();
  await row("Beta").click();
  const card = page.locator(".session-card", { hasText: "Keep me" });
  await card.waitFor();

  await page.route("**/api/agent/sessions/*", (route) => route.fulfill({ status: 500, body: "" }));
  await card.hover();
  await card.getByRole("button", { name: "归档会话" }).click();
  await page.getByText("操作没有成功，请重试。").waitFor();
  assert.equal(await card.count(), 1);

  await page.route("**/api/agent/tree*", (route) => route.fulfill({ status: 500, body: "" }));
  await page.getByRole("button", { name: "刷新" }).click();
  await page.getByText("会话列表读取失败").waitFor();
  assert.equal(await row("Beta").count(), 1);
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
    assert.equal(await dock.evaluate(() => localStorage.getItem("heron.sessionStrip.rows")), null);

    await dock.locator(".agent-dock-panel .session-card", { hasText: "Chat 5" }).click();
    await dock.locator(".agent-dock-panel .session-card.is-selected", { hasText: "Chat 5" }).waitFor();
  } finally {
    await dock.context().close();
  }
});
