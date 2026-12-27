// Module Manager > AI Tools, MessageCenter risk guard, ToolApprovalCard diff/deny reason, and composer sync.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;

before(async () => {
  app = await startApp();
});
after(() => app?.stop());

async function patchJson(url, body) {
  const res = await fetch(`${app.base}${url}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`PATCH ${url}: ${res.status} ${await res.text()}`);
  return res.json();
}

test("Module Manager AI Tools tab toggles Agent/MCP tools, previews config, and resets", async () => {
  const page = await app.openTab("modules", { viewport: { width: 1200, height: 800 } });
  try {
    // Open quiz module -> AI 工具 tab
    await page.locator(".mm-module-card", { hasText: "Quiz" }).click();
    await page.getByRole("tab", { name: "AI 工具" }).click();
    await page.getByRole("heading", { name: "模块内置 AI 工具" }).waitFor();
    await page.getByRole("heading", { name: "共享框架工具" }).waitFor();
    await page.getByRole("heading", { name: "对外 MCP 工具" }).waitFor();

    // Preview MCP client config JSON
    await page.getByRole("button", { name: "查看配置 JSON" }).click();
    const cfgPre = page.locator(".mm-ai-mcp-config");
    await cfgPre.waitFor();
    assert.match((await cfgPre.textContent()) || "", /mcpServers/);

    // Toggle one shared tool (write_file) off and one MCP tool off, then reload to verify persistence
    const writeRow = page.locator('[data-tool-name="write_file"]');
    const writeSwitch = writeRow.getByRole("switch");
    assert.equal(await writeSwitch.getAttribute("aria-checked"), "true");
    await writeSwitch.click();
    await page.waitForFunction(
      () => document.querySelector('[data-tool-name="write_file"] [role="switch"]')?.getAttribute("aria-checked") === "false"
    );

    const mcpRow = page.locator('[data-mcp-tool-name="quiz_upsert_deck"]');
    const mcpSwitch = mcpRow.getByRole("switch");
    assert.equal(await mcpSwitch.getAttribute("aria-checked"), "true");
    await mcpSwitch.click();
    await page.waitForFunction(
      () => document.querySelector('[data-mcp-tool-name="quiz_upsert_deck"] [role="switch"]')?.getAttribute("aria-checked") === "false"
    );

    // Reload and navigate back to Quiz > AI 工具 (backend SQLite must preserve both overrides)
    await page.reload();
    await page.locator('[data-rail-tab-id="modules"]').click();
    const quizCard = page.locator(".mm-module-card", { hasText: "Quiz" });
    if (await quizCard.count()) {
      await quizCard.click();
    }
    await page.getByRole("tab", { name: "AI 工具" }).click();
    await page.locator('[data-tool-name="write_file"]').waitFor();
    assert.equal(
      await page.locator('[data-tool-name="write_file"]').getByRole("switch").getAttribute("aria-checked"),
      "false"
    );
    assert.equal(
      await page.locator('[data-mcp-tool-name="quiz_upsert_deck"]').getByRole("switch").getAttribute("aria-checked"),
      "false"
    );

    // Reset restores both toggles to enabled
    await page.getByRole("button", { name: "恢复默认" }).click();
    await page.getByText("已恢复默认配置。").waitFor();
    assert.equal(
      await page.locator('[data-tool-name="write_file"]').getByRole("switch").getAttribute("aria-checked"),
      "true"
    );
    assert.equal(
      await page.locator('[data-mcp-tool-name="quiz_upsert_deck"]').getByRole("switch").getAttribute("aria-checked"),
      "true"
    );

    // past_papers has MCP tools and no shared file tools
    await page.getByRole("button", { name: "← 返回总览" }).click();
    await page.locator(".mm-module-card", { hasText: /题库|Question|Past/i }).first().click();
    await page.getByRole("tab", { name: "AI 工具" }).click();
    await page.getByRole("heading", { name: "对外 MCP 工具" }).waitFor();
    assert.equal(await page.getByRole("heading", { name: "共享框架工具" }).count(), 0);
    assert.equal(await page.locator('[data-mcp-tool-name="question_add_set"]').count(), 1);
  } finally {
    await page.close();
  }
});

test("MessageCenter hides Allow for non-normal risk levels and keeps Allow for normal", async () => {
  const page = await app.openTab("textbook", { viewport: { width: 1100, height: 760 } });
  try {
    const mkRun = (id, risk_level, title) => ({
      run_id: `run-${id}`,
      session_id: `ses-${id}`,
      module_type: "textbook",
      workspace_id: "ws",
      workspace_title: "测试区",
      session_title: `会话 ${id}`,
      status: "waiting_approval",
      started_at: "",
      finished_at: null,
      last_seq: 1,
      error: "",
      pending_approval: {
        approval_id: `apr-${id}`,
        tool_name: "test_op",
        title,
        summary: `摘要 ${id}`,
        risk_level,
      },
    });
    const runs = [
      mkRun("norm", "normal", "普通操作确认"),
      mkRun("cross", "cross_workspace", "跨区写入确认"),
      mkRun("dest", "destructive", "删除确认"),
      mkRun("lock", "locked_override", "修改锁定段落确认"),
    ];
    await page.route("**/api/agent/runs/active", (route) => route.fulfill({ json: runs }));
    await page.route("**/api/jobs", (route) => route.fulfill({ json: [] }));
    await page.route("**/api/modules-manager/attention", (route) => route.fulfill({ json: [] }));

    await page.locator(".message-trigger").click();
    const panel = page.getByRole("dialog", { name: "消息" });
    await panel.waitFor();

    const normCard = panel.locator(".message-approval", { hasText: "普通操作确认" });
    await normCard.waitFor();
    assert.equal(await normCard.getByRole("button", { name: "允许" }).count(), 1);

    for (const label of ["跨区写入确认", "删除确认", "修改锁定段落确认"]) {
      const card = panel.locator(".message-approval", { hasText: label });
      await card.waitFor();
      assert.equal(await card.getByRole("button", { name: "允许" }).count(), 0, `${label} must hide Allow`);
      assert.equal(await card.getByRole("button", { name: "拒绝" }).count(), 1);
      assert.equal(await card.getByRole("button", { name: "看详情" }).count(), 1);
    }
  } finally {
    await page.close();
  }
});

test("ToolApprovalCard displays risk banner, warnings, operations, diff, and deny with reason", async () => {
  const page = await app.openTab("sessions", { viewport: { width: 1200, height: 800 } });
  try {
    const approvalAnswers = [];
    const session = {
      id: "ses-diff-1",
      module_type: "textbook",
      workspace_id: "ws-1",
      title: "审批测试",
      model_profile_id: "p1",
      archived: false,
      kind: "chat",
      engine_id: "api",
      engine_model: "",
      reasoning_effort: "",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };
    const messages = [
      {
        id: "m-u1",
        session_id: session.id,
        role: "user",
        content: "请更新卡片",
        reasoning: "",
        tool_calls: [],
        status: "done",
        created_at: "2026-01-01T00:00:01Z",
      },
      {
        id: "m-a1",
        session_id: session.id,
        role: "assistant",
        content: "",
        reasoning: "",
        tool_calls: [
          {
            id: "tc-1",
            name: "edit_demo",
            arguments: { id: "c1" },
            status: "awaiting_approval",
          },
        ],
        status: "streaming",
        created_at: "2026-01-01T00:00:02Z",
      },
    ];
    const activeRuns = [
      {
        run_id: "run-1",
        session_id: session.id,
        module_type: "textbook",
        workspace_id: "ws-1",
        workspace_title: "测试工作区",
        session_title: session.title,
        status: "waiting_approval",
        started_at: "",
        finished_at: null,
        last_seq: 1,
        error: "",
        pending_approval: {
          approval_id: "apr-diff-1",
          tool_name: "edit_demo",
          title: "确认改写手写段落",
          summary: "将更新 1 段正文",
          risk_level: "locked_override",
          warnings: ["该操作会修改手写锁定内容"],
          operations: [{ action: "update", target: "card-alpha", risk: "locked_override" }],
          diffs: [{ title: "card-alpha", before: "旧内容 A\n保留行", after: "新内容 B\n保留行" }],
          message_id: "m-a1",
          tool_call: { id: "tc-1", name: "edit_demo", arguments: { id: "c1" }, status: "awaiting_approval" },
        },
      },
    ];

    await page.route("**/api/agent/tree**", (route) =>
      route.fulfill({
        json: [
          {
            module_type: "textbook",
            folders: [],
            ungrouped_workspaces: [
              { id: "ws-1", title: "测试工作区", subject: "", folder_id: "", has_agents_md: false, sessions: [session] },
            ],
          },
        ],
      })
    );
    await page.route(`**/api/agent/sessions/${session.id}/messages`, (route) =>
      route.fulfill({ json: messages })
    );
    await page.route("**/api/agent/runs/active", (route) =>
      route.fulfill({ json: activeRuns })
    );
    await page.route(`**/api/agent/sessions/${session.id}/stream**`, (route) =>
      route.fulfill({
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
        body: `data: ${JSON.stringify({
          type: "tool_approval_required",
          seq: 1,
          message_id: "m-a1",
          ...activeRuns[0].pending_approval,
        })}\n\n`,
      })
    );
    await page.route(`**/api/agent/sessions/${session.id}/approve-command`, (route) => {
      approvalAnswers.push(route.request().postDataJSON());
      return route.fulfill({ json: { ok: true } });
    });

    await page.locator(".sessions-refresh").click();
    await page.locator(".side-row", { hasText: "审批测试" }).click();
    const card = page.locator(".chat-approval-card");
    await card.waitFor();
    assert.equal(await card.getAttribute("data-risk-level"), "locked_override");
    await card.getByText("修改手写/锁定段落").first().waitFor();
    await card.getByText("该操作会修改手写锁定内容").waitFor();
    await card.getByText("update · card-alpha").waitFor();

    // Expand diff viewer and verify added/deleted lines
    await card.getByRole("button", { name: "查看变更对比 (1)" }).click();
    await card.locator(".chat-diff-line--del", { hasText: "旧内容 A" }).waitFor();
    await card.locator(".chat-diff-line--add", { hasText: "新内容 B" }).waitFor();

    // Deny with reason
    await card.getByRole("button", { name: "拒绝并附修改意见" }).click();
    await card.locator(".chat-approval-reason-input").fill("请保留原来的公式");
    await card.getByRole("button", { name: "发送并拒绝" }).click();
    await page.waitForTimeout(150);
    assert.deepEqual(approvalAnswers, [
      { approval_id: "apr-diff-1", approved: false, reason: "请保留原来的公式" },
    ]);
  } finally {
    await page.close();
  }
});

test("ChatComposer command policy syncs bidirectionally with Module Manager AI Tools", async () => {
  await patchJson("/api/modules-manager/modules/textbook/ai-tools?command_policy=ask", {
    kind: "agent",
    name: "run_command",
    enabled: false,
  });

  const tbAiPage = await app.openTab("modules", { viewport: { width: 1200, height: 800 } });
  try {
    await tbAiPage.locator(".mm-module-card", { hasText: /Textbook|教材/i }).first().click();
    await tbAiPage.getByRole("tab", { name: "AI 工具" }).click();
    assert.equal(
      await tbAiPage.locator('[data-tool-name="run_command"]').getByRole("switch").getAttribute("aria-checked"),
      "false"
    );

    const sessionsPage = await app.openTab("sessions", { viewport: { width: 1200, height: 800 } });
    try {
      const ws = {
        id: "ws-sync",
        title: "同步测试",
        subject: "",
        folder_id: "",
        has_agents_md: false,
        sessions: [
          {
            id: "ses-sync",
            module_type: "textbook",
            workspace_id: "ws-sync",
            title: "命令策略联动",
            model_profile_id: "p1",
            archived: false,
            kind: "chat",
            engine_id: "api",
            engine_model: "",
            reasoning_effort: "",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ],
      };
      await sessionsPage.route("**/api/agent/tree**", (route) =>
        route.fulfill({ json: [{ module_type: "textbook", folders: [], ungrouped_workspaces: [ws] }] })
      );
      await sessionsPage.route("**/api/agent/sessions/ses-sync/messages", (route) =>
        route.fulfill({ json: [] })
      );
      await sessionsPage.locator(".sessions-refresh").click();
      await sessionsPage.locator(".side-row", { hasText: "命令策略联动" }).click();

      const policyTrigger = sessionsPage.locator(".harness-compact-trigger--icon").first();
      await policyTrigger.waitFor();
      await policyTrigger.click();
      await sessionsPage.getByRole("menuitem", { name: "工作区自动执行" }).click();

      await sessionsPage.waitForTimeout(200);
      const after = await app.get("/api/modules-manager/modules/textbook/ai-tools?command_policy=disabled");
      assert.equal(after.effective_command_policy, "auto");
    } finally {
      await sessionsPage.close();
    }
  } finally {
    await tbAiPage.close();
  }
});
