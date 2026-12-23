// Starts the real backend (serving frontend/dist) on a throwaway data root and
// opens it in an installed Chromium-family browser. Never touches user data.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer } from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const FRONTEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO_DIR = path.resolve(FRONTEND_DIR, "..");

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

export async function startApp() {
  if (!existsSync(path.join(FRONTEND_DIR, "dist", "index.html"))) {
    throw new Error("frontend/dist is missing. Run `npm run build` first.");
  }
  const dataRoot = await mkdtemp(path.join(os.tmpdir(), "heron-ui-"));
  const port = await freePort();
  const base = `http://127.0.0.1:${port}`;
  let log = "";
  const server = spawn(
    findPython(),
    ["-m", "backend.sidecar_entry", "--port", String(port)],
    {
      cwd: REPO_DIR,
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

  let browser = null;
  const stop = async () => {
    await browser?.close();
    if (server.exitCode === null) {
      const exited = new Promise((resolve) => server.once("exit", resolve));
      server.kill();
      await exited;
    }
    await rm(dataRoot, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  };

  try {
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
    get: (url) => call("GET", url),
    post: (url, body) => call("POST", url, body),
    put: (url, body) => call("PUT", url, body),
    async openTab(tabId, { settings = {}, viewport = { width: 1440, height: 900 } } = {}) {
      const context = await browser.newContext({ viewport });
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
