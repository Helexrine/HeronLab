// In-app toast alerts and background desktop system notifications via MessageCenter.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";

let app;
let page;
let runs = [];
let jobs = [];

const run = (id, status, extra = {}) => ({
  run_id: `run-${id}`,
  session_id: `ses-${id}`,
  module_type: "textbook",
  workspace_id: "ws-1",
  workspace_title: "化学教材",
  session_title: `会话 ${id}`,
  status,
  started_at: "",
  finished_at: status === "done" || status === "error" ? "2026-12-25T12:00:00Z" : null,
  last_seq: 1,
  error: "",
  pending_approval: null,
  ...extra,
});

const job = (id, status, extra = {}) => ({
  id,
  kind: "book_ingest",
  workspace_id: "ws-1",
  title: `任务 ${id}`,
  status,
  progress: status === "done" ? 1 : 0.4,
  message: extra.message ?? "",
  logs: [],
  run_seconds: 12,
  wait_seconds: 0,
  wait_reason: "",
  cancellable: true,
  ...extra,
});

const resetEnv = async ({ backgrounded = false, settingsPatch = null } = {}) => {
  await page.evaluate(
    ({ bg, patch }) => {
      window.__sentNotifications = [];
      window.__TAURI_INTERNALS__ = {
        invoke: async (cmd, args) => {
          if (cmd === "send_notification") {
            window.__sentNotifications.push(args);
            return true;
          }
          return null;
        },
      };
      Object.defineProperty(document, "hidden", { configurable: true, get: () => bg });
      document.hasFocus = () => !bg;
      if (patch) {
        const key = "heron.appSettings.v1";
        const cur = JSON.parse(window.localStorage.getItem(key) || "{}");
        window.localStorage.setItem(key, JSON.stringify({ ...cur, ...patch }));
      }
    },
    { bg: backgrounded, patch: settingsPatch }
  );
};

before(async () => {
  app = await startApp();
  page = await app.openTab("textbook", { viewport: { width: 1200, height: 800 } });
  await page.route("**/api/agent/runs/active", (route) => route.fulfill({ json: runs }));
  await page.route("**/api/jobs", (route) => route.fulfill({ json: jobs }));
  await page.route("**/api/modules-manager/attention", (route) => route.fulfill({ json: [] }));
  await resetEnv();
});

after(() => app?.stop());

test("foreground finished/failed jobs show toast, cancelled stays silent, toast closes cleanly", async () => {
  jobs = [job("j1", "running"), job("j2", "running"), job("j3", "running")];
  await page.reload();
  await resetEnv({ backgrounded: false });
  await page.waitForSelector(".message-trigger");

  // Wait briefly so initial poll registers running jobs.
  await page.waitForTimeout(300);

  jobs = [
    job("j1", "done", { message: "全部解析完成" }),
    job("j2", "failed", { message: "网络超时" }),
    job("j3", "cancelled"),
  ];

  const host = page.locator(".notification-toast-host");
  await host.getByText("「任务 j1」已完成").waitFor({ timeout: 5000 });
  await host.getByText("「任务 j2」失败").waitFor({ timeout: 5000 });
  assert.equal(await host.getByText("「任务 j3」").count(), 0);
  assert.equal(await page.evaluate(() => window.__sentNotifications.length), 0);

  await host
    .locator(".notification-toast", { hasText: "任务 j1" })
    .getByRole("button", { name: "关闭" })
    .click();
  await host.getByText("「任务 j1」已完成").waitFor({ state: "detached" });
});

test("foreground non-focused AI reply shows toast and clicking View navigates to chat dock", async () => {
  runs = [];
  jobs = [];
  await page.reload();
  await resetEnv({ backgrounded: false });
  await page.waitForSelector(".message-trigger");
  await page.waitForTimeout(300);

  runs = [run("reply1", "done")];
  const toast = page.locator(".notification-toast", { hasText: "「会话 reply1」回复好了" });
  await toast.waitFor({ timeout: 5000 });
  await toast.getByRole("button", { name: "查看" }).click();
  await toast.waitFor({ state: "detached" });
  // Clicking View opens the module's chat dock.
  await page.locator(".agent-dock-panel").waitFor({ timeout: 5000 });
});

test("inAppToast toggle off suppresses foreground toasts", async () => {
  runs = [];
  jobs = [job("j-off", "running")];
  await resetEnv({ backgrounded: false, settingsPatch: { notifications: { inAppToast: false, desktopSystem: true } } });
  await page.reload();
  await page.waitForSelector(".message-trigger");
  await page.waitForTimeout(300);

  jobs = [job("j-off", "done")];
  runs = [run("off1", "done")];
  await page.waitForTimeout(3000);
  assert.equal(await page.locator(".notification-toast").count(), 0);
});

test("backgrounded window sends desktop system notifications for job, reply, and approval", async () => {
  runs = [];
  jobs = [job("j-bg", "running")];
  await resetEnv({ backgrounded: true, settingsPatch: { notifications: { inAppToast: true, desktopSystem: true } } });
  await page.reload();
  await resetEnv({ backgrounded: true });
  await page.waitForSelector(".message-trigger");
  await page.waitForTimeout(300);

  jobs = [job("j-bg", "failed", { message: "OCR 失败" })];
  runs = [
    run("bg-reply", "done"),
    run("bg-apr", "waiting_approval", {
      pending_approval: { approval_id: "apr-bg", title: "确认执行命令", summary: "ls -la" },
    }),
  ];

  await page.waitForFunction(() => window.__sentNotifications.length >= 3, { timeout: 6000 });
  const sent = await page.evaluate(() => window.__sentNotifications);
  const titles = sent.map((n) => n.title);
  assert.ok(titles.some((t) => t.includes("任务 j-bg") && t.includes("失败")), `titles: ${titles}`);
  assert.ok(titles.some((t) => t.includes("会话 bg-reply") && t.includes("回复好了")), `titles: ${titles}`);
  assert.ok(titles.some((t) => t.includes("确认执行命令")), `titles: ${titles}`);
  assert.equal(await page.locator(".notification-toast").count(), 0);
});

test("desktopSystem toggle off suppresses background notifications, and Settings test button works", async () => {
  runs = [];
  jobs = [job("j-bg-off", "running")];
  await resetEnv({ backgrounded: true, settingsPatch: { notifications: { inAppToast: true, desktopSystem: false } } });
  await page.reload();
  await resetEnv({ backgrounded: true });
  await page.waitForSelector(".message-trigger");
  await page.waitForTimeout(300);

  jobs = [job("j-bg-off", "done")];
  runs = [run("bg-off-reply", "done")];
  await page.waitForTimeout(3000);
  assert.equal(await page.evaluate(() => window.__sentNotifications.length), 0);

  // Settings test button sends directly via hostBridge.sendNotification.
  await page.locator(".settings-trigger-btn").click();
  const dialog = page.getByRole("dialog", { name: "设置" });
  await dialog.getByRole("button", { name: "发送测试通知" }).click();
  await dialog.getByText("已发送测试系统通知。").waitFor();
  const sent = await page.evaluate(() => window.__sentNotifications);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].title, "HeronLab 通知测试");
});
