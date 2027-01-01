// Starts the real backend (serving frontend/dist) on a throwaway data root and
// opens it in an installed Chromium-family browser. Never touches user data.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { cp, mkdtemp, rm } from "node:fs/promises";
import { createServer as createHttpServer } from "node:http";
import { createServer } from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const FRONTEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const REPO_DIR = path.resolve(FRONTEND_DIR, "..");

export function findPython() {
  if (process.env.HERON_PYTHON) return process.env.HERON_PYTHON;
  const candidates = [
    path.join(REPO_DIR, ".venv", "Scripts", "python.exe"),
    path.join(REPO_DIR, ".venv", "bin", "python"),
  ];
  return (
    candidates.find((p) => existsSync(p)) ||
    (process.platform === "win32" ? "python" : "python3")
  );
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

/** A scripted model: answers with the first entry whose words are in the system prompt. */
export async function startFakeModel(answers) {
  const server = createHttpServer((req, res) => {
    let body = "";
    req.on("data", (d) => (body += d));
    req.on("end", () => {
      const system = JSON.parse(body).messages[0].content;
      const found = answers.find(([needle]) => system.includes(needle));
      const content = JSON.stringify(found?.[1] ?? {});
      const chunk = { id: "1", object: "chat.completion.chunk", created: 1, model: "fake" };
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      for (const [delta, finish] of [[{ role: "assistant", content }, null], [{}, "stop"]]) {
        res.write(`data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`);
      }
      res.end("data: [DONE]\n\n");
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    profile: {
      name: "本地模型",
      base_url: `http://127.0.0.1:${server.address().port}/v1`,
      model: "fake",
      api_key: "none",
    },
    close: () => server.close(),
  };
}

async function launchBrowser() {
  const explicit = process.env.HERON_UI_BROWSER;
  if (explicit) return chromium.launch({ executablePath: explicit });
  const errors = [];
  for (const channel of ["msedge", "chrome"]) {
    try {
      return await chromium.launch({ channel });
    } catch (err) {
      errors.push(`${channel}: ${String(err).split("\n")[0]}`);
    }
  }
  throw new Error(
    `No browser found. Install Edge/Chrome or set HERON_UI_BROWSER.\n${errors.join("\n")}`
  );
}

// Set by hand to run the tests against separately installed modules (``split-app.mjs``).
const SPLIT = process.env.HERON_UI_SPLIT;

/** ``repoDir``: another copy of the application. */
export async function startApp({ repoDir = SPLIT || REPO_DIR } = {}) {
  if (!existsSync(path.join(repoDir, "frontend", "dist", "index.html"))) {
    throw new Error("frontend/dist is missing. Run `npm run build` first.");
  }
  const dataRoot = await mkdtemp(path.join(os.tmpdir(), "heron-ui-"));
  if (SPLIT && repoDir === SPLIT) {
    await cp(path.join(SPLIT, "packages/unpacked"), path.join(dataRoot, "pointer/modules"), { recursive: true });
  }
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  let log = "";
  let server;
  const launch = () => {
    server = spawn(
      findPython(),
      ["-m", "backend.sidecar_entry", "--port", String(port)],
      {
        cwd: repoDir,
        env: {
          ...process.env,
          HERON_DATA_ROOT: path.join(dataRoot, "data"),
          HERON_POINTER_DIR: path.join(dataRoot, "pointer"),
          PYTHONDONTWRITEBYTECODE: "1",
        },
        stdio: ["ignore", "pipe", "pipe"],
      }
    );
    server.stdout.on("data", (d) => (log += d));
    server.stderr.on("data", (d) => (log += d));
  };

  let browser = null;
  const quit = async () => {
    if (server.exitCode !== null) return;
    const exited = new Promise((resolve) => server.once("exit", resolve));
    server.kill();
    await exited;
  };
  const stop = async () => {
    await browser?.close();
    await quit();
    await rm(dataRoot, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  };

  const begin = async () => {
    launch();
    for (let i = 0; ; i++) {
      if (server.exitCode !== null) throw new Error(`Backend exited early:\n${log}`);
      try {
        if ((await fetch(`${base}/api/health`)).ok) break;
      } catch {
        // backend still starting
      }
      if (i > 150) throw new Error(`Backend did not start:\n${log}`);
      await new Promise((r) => setTimeout(r, 200));
    }
  };

  try {
    await begin();
    browser = await launchBrowser();
  } catch (err) {
    await stop();
    throw err;
  }

  const call = async (method, url, body) => {
    const res = await fetch(`${base}${url}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) throw new Error(`${method} ${url}: ${res.status} ${await res.text()}`);
    return res.json();
  };

  return {
    base,
    dataRoot,
    browser,
    stop,
    /** Closes and opens the application again on the same data. */
    restart: async () => {
      await quit();
      await begin();
    },
    get: (url) => call("GET", url),
    post: (url, body) => call("POST", url, body),
    put: (url, body) => call("PUT", url, body),
    async openTab(tabId, { settings = {}, viewport = { width: 1440, height: 900 }, deviceScaleFactor = 1 } = {}) {
      const context = await browser.newContext({ viewport, deviceScaleFactor });
      await context.addInitScript(
        ([key, value]) => {
          if (!window.localStorage.getItem(key)) window.localStorage.setItem(key, value);
        },
        ["heron.appSettings.v1", JSON.stringify({ language: "zh", theme: "day", ...settings })]
      );
      const page = await context.newPage();
      page.setDefaultTimeout(10_000);
      await page.goto(base);
      await page.locator(`[data-rail-tab-id="${tabId}"]`).click();
      // The hovered rail is wide; leave it and let it collapse before measuring.
      await page.mouse.move(viewport.width / 2, viewport.height - 5);
      await page.waitForTimeout(500);
      return page;
    },
  };
}
