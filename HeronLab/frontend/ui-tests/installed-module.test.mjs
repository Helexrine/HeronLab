// An application built without video notes: its package is imported, upgraded, taken back and
// removed from the module manager. Builds into a temporary copy, never into frontend/dist.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, REPO_DIR, startApp } from "./harness.mjs";

// Signs version 0.1.0 and a 0.2.0 of the same files, and one with a key nobody trusts.
const PACK = `
import json, sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from backend.core import module_package as mp
from scripts.build_module import build_module, public_key
out, key = Path(sys.argv[1]), Ed25519PrivateKey.generate()
mp.TRUSTED_KEYS = (public_key(key),)
package = build_module("video_notes", key, out)
files = {n: d for n, d in mp.read_package(package)[1].items() if n not in (mp.FILES, mp.SIGNATURE)}
mp.write_package(out / "foreign.heronmod", files, Ed25519PrivateKey.generate())
package.rename(out / "old.heronmod")
files["module.json"] = json.dumps({**json.loads(files["module.json"]), "version": "0.2.0"}).encode()
mp.write_package(out / "new.heronmod", files, key)
print(public_key(key))
`;

let copy;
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
  await page.evaluate((picked) => (window.__picked = picked), path.join(copy, "packages", `${file}.heronmod`));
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
  copy = await mkdtemp(path.join(os.tmpdir(), "heron-split-"));
  await cp(path.join(REPO_DIR, "backend"), path.join(copy, "backend"), {
    recursive: true,
    filter: (src) => path.basename(src) !== "__pycache__" && !src.endsWith(path.join("modules", "video_notes")),
  });
  const frontend = path.join(REPO_DIR, "frontend");
  execFileSync(
    process.execPath,
    [path.join(frontend, "node_modules/vite/bin/vite.js"), "build", "--outDir", path.join(copy, "frontend/dist")],
    { cwd: frontend, env: { ...process.env, HERON_EXTERNAL_MODULES: "video_notes" }, stdio: "pipe" }
  );
  const printed = execFileSync(findPython(), ["-c", PACK, path.join(copy, "packages")], {
    cwd: REPO_DIR,
    env: { ...process.env, PYTHONPATH: REPO_DIR },
    stdio: "pipe",
  });
  process.env.HERON_MODULE_TEST_KEY = printed.toString().trim().split("\n").at(-1).trim();
  app = await startApp({ repoDir: copy });
  await open();
});
after(async () => {
  await app?.stop();
  await rm(copy, { recursive: true, force: true });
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
  await importPackage("old", "立即重启");
  assert.equal(await page.evaluate(() => window.__restarts), 1);
  await card().getByText("重启 HeronLab 后可用").waitFor();
  await shot("new");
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
  await choose("new");
  await page.getByText("现在是 0.1.0，重启 HeronLab 后换成 0.2.0").waitFor();
  await button("取消").click();
  await importPackage("new");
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
  await importPackage("old");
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
