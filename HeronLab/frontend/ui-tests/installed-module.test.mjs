// An application built without video notes: the module's package brings them, and its absence
// leaves the rest working. Builds into a temporary copy, never into frontend/dist.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { findPython, REPO_DIR, startApp } from "./harness.mjs";

let copy;
let packageFile;
let app;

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
  execFileSync(
    findPython(),
    ["-c", "import sys; from pathlib import Path; from scripts.build_module import build_module; build_module('video_notes', Path(sys.argv[1]))", path.join(copy, "packages")],
    { cwd: REPO_DIR, env: { ...process.env, PYTHONPATH: REPO_DIR }, stdio: "pipe" }
  );
  const [name] = await readdir(path.join(copy, "packages"));
  packageFile = path.join(copy, "packages", name);
});
after(async () => {
  await app?.stop();
  await rm(copy, { recursive: true, force: true });
});

const moduleCommand = (dataRoot, ...args) =>
  execFileSync(findPython(), ["-m", "backend.sidecar_entry", "module", ...args], {
    cwd: copy,
    env: { ...process.env, HERON_POINTER_DIR: path.join(dataRoot, "pointer") },
    stdio: "pipe",
  });

test("without the package there is no video notes tab and the rest works", async () => {
  app = await startApp({ repoDir: copy });
  const page = await app.openTab("modules");
  await page.getByRole("heading", { name: "业务模块" }).waitFor();
  assert.equal(await page.locator('[data-rail-tab-id="video_notes"]').count(), 0);
  assert.equal(await page.getByRole("heading", { name: "单独安装的模块" }).count(), 0);
  await app.stop();
});

test("the installed package adds its tab, texts, styles and tools", async () => {
  app = await startApp({ repoDir: copy, prepare: (root) => moduleCommand(root, "install", packageFile) });
  const page = await app.openTab("video_notes");
  await page.getByRole("button", { name: "添加视频" }).first().waitFor();
  assert.equal(await page.locator('link[href*="/api/installed-modules/video_notes/ui/module.css"]').count(), 1);
  await page.locator('[data-rail-tab-id="modules"]').click();
  const row = page.locator(".mm-installed li");
  await row.getByText("正在使用").waitFor();
  assert.match(await row.innerText(), /视频笔记\s+\d/);
  if (process.env.HERON_UI_SHOTS) {
    await page.screenshot({ path: `${process.env.HERON_UI_SHOTS}/installed-module.png` });
  }
  await app.stop();
});

test("a package whose page fails is left out and says why", async () => {
  app = await startApp({
    repoDir: copy,
    prepare: async (root) => {
      moduleCommand(root, "install", packageFile);
      await writeFile(path.join(root, "pointer/modules/video_notes/ui/module.js"), 'throw new Error("boom");');
    },
  });
  const page = await app.openTab("modules");
  await page.locator(".mm-installed").getByText(/未能加载.*boom/).waitFor();
  assert.equal(await page.locator('[data-rail-tab-id="video_notes"]').count(), 0);
});
