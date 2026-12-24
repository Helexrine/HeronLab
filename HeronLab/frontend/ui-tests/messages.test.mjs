// "Messages" in the topbar: permission cards, replies, jobs and due work in one list.
import assert from "node:assert/strict";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

const SHOTS = process.env.HERON_UI_SHOTS;
let app;
let page;
let runs = [];
let jobs = [];
const answers = [];

const run = (id, status, extra = {}) => ({
  run_id: `run-${id}`, session_id: `ses-${id}`, module_type: "textbook", workspace_id: "ws",
  workspace_title: "化学教材", session_title: "整理第 3 章", status, started_at: "", finished_at: null,
  last_seq: 1, error: "", pending_approval: null, ...extra,
});
const job = (id, status, extra = {}) => ({
  id, kind: "book_ingest", workspace_id: "ws", title: id, status, progress: 0, message: "", logs: ["log line"],
  run_seconds: 12, wait_seconds: 0, wait_reason: "", cancellable: true, ...extra,
});
const shot = async (name) => {
  if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
};
const panel = () => page.getByRole("dialog", { name: "消息" });
const badge = () => page.locator(".message-count");

before(async () => {
  app = await startApp();
  page = await app.openTab("textbook", { viewport: { width: 1100, height: 760 }, deviceScaleFactor: SHOTS ? 2 : 1 });
  await page.route("**/api/agent/runs/active", (route) => route.fulfill({ json: runs }));
  await page.route("**/api/jobs", (route) => route.fulfill({ json: jobs }));
  await page.route("**/api/agent/sessions/*/approve-command", (route) => {
    answers.push(route.request().postDataJSON());
    runs = runs.filter((r) => r.status !== "waiting_approval");
    return route.fulfill({ json: { ok: true } });
  });
  await page.route("**/api/modules-manager/attention", (route) =>
    route.fulfill({ json: [{ module_id: "review", count: 32, remind: true }] })
  );
});
after(() => app?.stop());

test("a permission request pops up with the whole command and is answered there", async () => {
  const command = "python scripts/update_cards.py --chapter 3 --cards 12,13,14 --backup";
  runs = [run("ask", "waiting_approval", {
    pending_approval: { approval_id: "apr-1", tool_name: "run_command", title: "确认执行命令", summary: command, command, cwd: "D:\\HeronLabData\\textbook" },
  })];
  const card = page.locator(".message-popup");
  await card.getByText(command).waitFor();
  assert.equal(await badge().textContent(), "1");
  await shot("1-popup");
  await card.getByRole("button", { name: "允许" }).click();
  await card.waitFor({ state: "detached" });
  assert.deepEqual(answers, [{ approval_id: "apr-1", approved: true }]);
});

test("replies, jobs and due cards are grouped; closing lowers the count", async () => {
  runs = [
    run("ask", "waiting_approval", {
      pending_approval: { approval_id: "apr-2", title: "确认编辑当前 Quiz", summary: "改 3 张卡片，改前会自动备份" },
    }),
    run("bad", "error", { session_title: "考点映射", workspace_title: "9MA0 考纲" }),
    run("ok", "done", { session_title: "力学总结", workspace_title: "物理教材" }),
  ];
  jobs = [
    job("识别扫描页", "running", { progress: 0.6, progress_current: 12, progress_total: 20 }),
    job("识别第 4 章", "queued", { wait_seconds: 75, wait_reason: "ocr" }),
    job("整理目录", "failed", { error: "x", message: "模型没有返回内容" }),
    job("精炼第 2 章", "done", { progress: 1, run_seconds: 135 }),
  ];
  await badge().filter({ hasText: "3" }).waitFor();
  await page.locator(".message-trigger").click();
  await panel().getByText("已等 1m 15s · 等另一个识别完成").waitFor();
  await panel().getByText("「力学总结」回复好了").waitFor();
  await panel().getByText("32").first().waitFor();
  assert.deepEqual(await panel().locator("h3").allTextContents(), ["等你处理", "正在运行", "今天", "已完成"]);
  assert.equal(await page.locator(".message-trigger-bar").getAttribute("aria-valuenow"), "60");
  await shot("2-panel");

  const failed = panel().locator(".job-row", { hasText: "整理目录" });
  await failed.getByRole("button", { name: "日志" }).click();
  await failed.getByText("log line").waitFor();

  const checkStopBtn = async (btn, { square = false, matchBtn = null, expectedColor = "rgb(159, 18, 57)" } = {}) => {
    const info = await btn.evaluate((el) => {
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return {
        radius: s.borderRadius,
        borderWidth: [s.borderTopWidth, s.borderRightWidth, s.borderBottomWidth, s.borderLeftWidth],
        shadow: s.boxShadow,
        transform: s.transform,
        color: s.color,
        borderColor: s.borderTopColor,
        w: Math.round(r.width),
        h: Math.round(r.height),
      };
    });
    assert.equal(info.radius, "0px");
    assert.deepEqual(info.borderWidth, ["2px", "2px", "2px", "2px"]);
    assert.equal(info.shadow, "none");
    assert.equal(info.transform, "none");
    assert.equal(info.color, expectedColor);
    assert.equal(info.borderColor, "rgb(159, 18, 57)");
    if (square) assert.equal(info.w, info.h, `close button should be square: ${info.w}x${info.h}`);
    if (matchBtn) {
      const mr = await matchBtn.boundingBox();
      assert.equal(info.h, Math.round(mr.height), `height should match adjacent button: ${info.h} vs ${mr.height}`);
    }
  };
  await checkStopBtn(panel().locator(".job-row", { hasText: "识别扫描页" }).getByRole("button", { name: "终止" }), {
    matchBtn: panel().locator(".job-row", { hasText: "识别扫描页" }).getByRole("button", { name: "日志" }),
  });
  await checkStopBtn(failed.getByRole("button", { name: "关闭" }), {
    square: true,
    matchBtn: failed.getByRole("button", { name: "收起日志" }),
  });
  const replyRow = panel().locator(".message-row", { hasText: "力学总结" });
  await checkStopBtn(replyRow.getByRole("button", { name: "关闭" }), {
    square: true,
    matchBtn: replyRow.getByRole("button", { name: "查看" }),
  });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "night"));
  await checkStopBtn(panel().locator(".job-row", { hasText: "识别扫描页" }).getByRole("button", { name: "终止" }), {
    matchBtn: panel().locator(".job-row", { hasText: "识别扫描页" }).getByRole("button", { name: "日志" }),
    expectedColor: "rgb(244, 63, 94)",
  });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "day"));

  await failed.getByRole("button", { name: "关闭" }).click();
  await badge().filter({ hasText: "2" }).waitFor();

  // What was closed or not yet looked at is remembered across a reload.
  runs = [];
  await page.reload();
  await page.locator(".message-trigger").click();
  await panel().getByText("「考点映射」回复出错").waitFor();
  await panel().getByText("「力学总结」回复好了").waitFor();
  assert.equal(await panel().locator(".job-row", { hasText: "整理目录" }).count(), 0);
});
