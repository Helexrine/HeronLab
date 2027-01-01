// An application built without any business module, and the signed package of each one.
// Builds into a temporary copy, never into frontend/dist.
import { execFileSync } from "node:child_process";
import { cp, mkdtemp, readdir } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { findPython, REPO_DIR } from "./harness.mjs";

// Also a 0.2.0 of video notes with the same files, and one signed with a key nobody trusts.
const PACK = `
import json, sys, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from backend.core import module_package as mp
from backend.modules.builtin import BUILTIN_MODULE_IDS
from scripts.build_module import build_module, public_key
out, key = Path(sys.argv[1]), Ed25519PrivateKey.generate()
mp.TRUSTED_KEYS = (public_key(key),)
with ThreadPoolExecutor(3) as pool:
    for module_id, package in zip(BUILTIN_MODULE_IDS, pool.map(lambda i: build_module(i, key, out), BUILTIN_MODULE_IDS)):
        with zipfile.ZipFile(package) as archive:
            archive.extractall(out / "unpacked" / module_id)
        package.rename(out / f"{module_id}.heronmod")
files = {n: d for n, d in mp.read_package(out / "video_notes.heronmod")[1].items() if n not in (mp.FILES, mp.SIGNATURE)}
mp.write_package(out / "foreign.heronmod", files, Ed25519PrivateKey.generate())
files["module.json"] = json.dumps({**json.loads(files["module.json"]), "version": "0.2.0"}).encode()
mp.write_package(out / "video_notes-new.heronmod", files, key)
print(public_key(key))
`;

/** Returns the copy, its packages (also as ``unpacked/<id>/``) and the key they are signed with. */
export async function buildSplitApp() {
  const repoDir = await mkdtemp(path.join(os.tmpdir(), "heron-split-"));
  const packages = path.join(repoDir, "packages");
  const modules = path.join(REPO_DIR, "backend", "modules");
  await cp(path.join(REPO_DIR, "backend"), path.join(repoDir, "backend"), {
    recursive: true,
    filter: (src) =>
      path.basename(src) !== "__pycache__" && !(path.dirname(src) === modules && !src.endsWith(".py")),
  });
  const ids = (await readdir(modules, { withFileTypes: true }))
    .filter((entry) => entry.isDirectory() && entry.name !== "__pycache__")
    .map((entry) => entry.name);
  const frontend = path.join(REPO_DIR, "frontend");
  execFileSync(
    process.execPath,
    [path.join(frontend, "node_modules/vite/bin/vite.js"), "build", "--outDir", path.join(repoDir, "frontend/dist")],
    { cwd: frontend, env: { ...process.env, HERON_EXTERNAL_MODULES: ids.join(",") }, stdio: "pipe" }
  );
  const printed = execFileSync(findPython(), ["-c", PACK, packages], {
    cwd: REPO_DIR,
    env: { ...process.env, PYTHONPATH: REPO_DIR },
    stdio: "pipe",
  });
  return { repoDir, packages, ids, key: printed.toString().trim().split("\n").at(-1).trim() };
}

// ``node ui-tests/split-app.mjs`` prints what makes the other tests run against the packages.
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { repoDir, key } = await buildSplitApp();
  console.log(`HERON_UI_SPLIT=${repoDir} HERON_MODULE_TEST_KEY=${key}`);
}
