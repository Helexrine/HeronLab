// An application built without business modules: the package of video notes is imported, upgraded,
// taken back and removed from the module manager, and every module is opened from its package.
import assert from "node:assert/strict";
import { cp, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { startApp } from "./harness.mjs";
import { buildSplitApp } from "./split-app.mjs";

let split;
let app;
let page;

// As in the desktop app: the file dialog gives a path, and the page can ask for a restart.
const open = async () => {
  page = await app.openTab("modules");
  await page.evaluate(() => {
    window.__restarts = 0;
    window.__TAURI_INTERNALS__ = {
      invoke: async (cmd) => {
        if (cmd === "restart_app") window.__restarts += 1;
        return cmd === "pick_file" ? window.__picked : null;
      },
    };
  });
};
const restart = async () => {
  await page.context().close();
  await app.restart();
  await open();
};
const button = (name) => page.getByRole("button", { name, exact: true });
const answer = async (name) => {
  await page.getByText("现在重启吗").waitFor();
  await shot(`restart-${name}`);
  await button(name).click();
  await page.getByRole("dialog").waitFor({ state: "detached" });
};
const card = () => page.locator(".mm-module-card", { hasText: "视频笔记" });
const tab = () => page.locator('[data-rail-tab-id="video_notes"]');
const shot = async (name) => {
  if (process.env.HERON_UI_SHOTS) await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/module-${name}.png` });
};
const choose = async (file) => {
  await page.getByRole("button", { name: "导入模块" }).click();
  await page.evaluate((picked) => (window.__picked = picked), path.join(split.packages, `${file}.heronmod`));
  await button("选择文件").click();
};
const importPackage = async (file, then = "以后再说") => {
  await choose(file);
  await page.getByText("重启 HeronLab 后", { exact: false }).first().waitFor();
  await shot(`import-${file}`);
  await button("导入").click();
  await answer(then);
};

before(async () => {
  split = await buildSplitApp();
  process.env.HERON_MODULE_TEST_KEY = split.key;
  app = await startApp({ repoDir: split.repoDir });
  await open();
});
after(async () => {
  await app?.stop();
  if (split) await rm(split.repoDir, { recursive: true, force: true });
});

test("a package that HeronLab did not sign cannot be imported", async () => {
  assert.equal(await tab().count(), 0);
  await choose("foreign");
  await page.getByText("签名不符").waitFor();
  assert.ok(await page.getByRole("button", { name: "导入", exact: true }).isDisabled());
  await page.getByRole("button", { name: "取消" }).click();
  assert.equal(await card().count(), 0);
});

test("an imported module is there after a restart, with its page, texts and styles", async () => {
  await importPackage("video_notes", "立即重启");
  assert.equal(await page.evaluate(() => window.__restarts), 1);
  await card().getByText("重启 HeronLab 后可用").waitFor();
  await shot("video_notes-new");
  await restart();
  await card().getByText("0.1.0").waitFor();
  await shot("ready");
  await card().getByText("管理").click();
  await page.getByText("还没有可以换回的版本").waitFor();
  await shot("no-previous");
  await page.getByText("返回总览").click();
  await tab().click();
  await page.getByRole("button", { name: "添加视频" }).first().waitFor();
  assert.equal(await page.locator('link[href*="/api/installed-modules/video_notes/ui/module.css"]').count(), 1);
});

test("a module is upgraded, taken back and removed from its card", async () => {
  await page.locator('[data-rail-tab-id="modules"]').click();
  await choose("video_notes-new");
  await page.getByText("现在是 0.1.0，重启 HeronLab 后换成 0.2.0").waitFor();
  await button("取消").click();
  await importPackage("video_notes-new");
  await card().getByText("重启 HeronLab 后换成 0.2.0").waitFor();
  await restart();
  await card().getByText("0.2.0").waitFor();
  await shot("upgraded");

  // Both are only on the module's own page, after a second question.
  assert.equal(await card().getByRole("button", { name: /换回|卸载/ }).count(), 0);
  await card().getByText("管理").click();
  await shot("manage");
  await button("换回 0.1.0").click();
  await page.getByText("从 0.2.0 换回 0.1.0 吗").waitFor();
  await shot("rollback");
  await page.getByRole("dialog").getByRole("button", { name: "换回 0.1.0" }).click();
  await answer("以后再说");
  await page.getByText("重启 HeronLab 后换回 0.1.0").waitFor();
  await restart();
  await card().getByText("0.1.0", { exact: true }).waitFor();

  await card().getByText("管理").click();
  await button("换回 0.2.0").waitFor();
  const uninstall = page.locator(".mm-package").getByRole("button", { name: "卸载" });
  await uninstall.click();
  await page.getByText("确定要卸载“视频笔记”吗").waitFor();
  await shot("confirm");
  await button("取消").click();
  assert.equal(await page.getByText("重启 HeronLab 后卸载").count(), 0);
  for (const again of [true, false]) {
    await uninstall.click();
    await page.getByRole("dialog").getByRole("button", { name: "卸载" }).click();
    await answer("以后再说");
    await page.getByText("重启 HeronLab 后卸载").waitFor();
    if (again) await button("撤销").click();
  }
  await shot("removing");
  await restart();
  assert.equal(await tab().count(), 0);
  assert.equal(await card().count(), 0);
});

test("a module whose files were changed keeps a card that says why", async () => {
  await importPackage("video_notes");
  await restart();
  await writeFile(path.join(app.dataRoot, "pointer/modules/video_notes/ui/module.js"), 'throw new Error("boom");');
  await restart();
  await card().getByText("模块文件被改动过").waitFor();
  await shot("failed");
  assert.equal(await tab().count(), 0);
  await card().getByText("管理").click();
  await page.getByRole("heading", { name: "视频笔记" }).waitFor();
  await shot("failed-manage");
  await page.locator(".mm-package").getByRole("button", { name: "卸载" }).click();
  await page.getByText("确定要卸载").waitFor();
});

test("every module opens from its package, in the usual order, alone or with the others", async () => {
  const installed = path.join(app.dataRoot, "pointer/modules");
  const rail = () =>
    page.locator("[data-rail-tab-id]").evaluateAll((tabs) => tabs.map((t) => t.dataset.railTabId));
  const openEach = async (ids) => {
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    page.on("console", (msg) => msg.type() === "error" && errors.push(msg.text()));
    for (const id of ids) {
      await page.locator(`[data-rail-tab-id="${id}"]`).click();
      await page.waitForLoadState("networkidle");
      assert.ok((await page.locator("main").innerText()).trim(), `${id} shows nothing`);
      await shot(`page-${ids.length}-${id}`);
    }
    assert.deepEqual(errors, []);
  };

  for (const id of ["syllabus", "review"]) {
    await rm(installed, { recursive: true, force: true });
    await cp(path.join(split.packages, "unpacked", id), path.join(installed, id), { recursive: true });
    await restart();
    assert.deepEqual(await rail(), [id, "sessions", "modules"]);
    await openEach([id]);
  }

  await cp(path.join(split.packages, "unpacked"), installed, { recursive: true });
  await restart();
  const all = ["syllabus", "textbook", "video_notes", "quiz", "review", "past_papers", "knowledge"];
  assert.deepEqual([...split.ids].sort(), [...all].sort());
  assert.deepEqual(await rail(), [...all, "sessions", "modules"]);
  await openEach(all);
});
