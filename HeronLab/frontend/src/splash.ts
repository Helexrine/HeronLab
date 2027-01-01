import { translate, type TranslationKey } from "./i18n";
import type { AppLanguage } from "./settings/appSettings";

/*
 * The splash screen of the desktop app; its markup is in index.html, so that it shows before
 * this bundle is loaded. The bar moves by stage: nothing reports how far unpacking the backend
 * is, so within a stage it follows how long the stage took last time and never reaches its end.
 */

interface BackendStatus {
  stage: "boot" | "data" | "ready" | "failed";
  stage_ms: number;
  last_boot_ms: number;
  last_data_ms: number;
  detail: string;
}

type Invoke = (cmd: string) => Promise<unknown>;

const STAGES = {
  boot: { from: 0, to: 70, expected: 3000, text: "splash.boot" },
  data: { from: 70, to: 90, expected: 1500, text: "splash.data" },
} as const;

const SLOW_AFTER_MS = 45_000;

const part = <T extends HTMLElement>(name: string) => document.querySelector<T>(`#splash ${name}`);

function tauriInvoke(): Invoke | null {
  const internals = (window as unknown as { __TAURI_INTERNALS__?: { invoke?: Invoke } })
    .__TAURI_INTERNALS__;
  return internals?.invoke ?? null;
}

function show(lang: AppLanguage, percent: number, key: TranslationKey): void {
  const fill = part(".splash-fill");
  const step = part(".splash-step");
  const text = translate(lang, key);
  if (fill) fill.style.width = `${percent}%`;
  if (step && step.textContent !== text) step.textContent = text;
}

function offerRestart(lang: AppLanguage, invoke: Invoke): void {
  const button = part<HTMLButtonElement>(".splash-restart");
  if (!button || !button.hidden) return;
  button.textContent = translate(lang, "splash.restart");
  button.onclick = () => void invoke("restart_app");
  button.hidden = false;
}

/** Resolves once the backend answers. If it could not start, the splash says why and stays. */
export async function waitForBackend(lang: AppLanguage): Promise<void> {
  const invoke = tauriInvoke();
  if (!invoke) return;
  let waited = 0;
  let percent = 0;
  for (;;) {
    let status: BackendStatus;
    try {
      status = (await invoke("backend_status")) as BackendStatus;
    } catch (err) {
      console.error("The backend status could not be read", err);
      return;
    }
    if (status.stage === "ready") break;
    if (status.stage === "failed") {
      show(lang, percent, "splash.failed");
      const detail = part(".splash-detail");
      if (detail) {
        detail.textContent = status.detail;
        detail.hidden = false;
      }
      offerRestart(lang, invoke);
      return new Promise<never>(() => {});
    }
    const stage = STAGES[status.stage];
    const last = status.stage === "boot" ? status.last_boot_ms : status.last_data_ms;
    const share = 1 - Math.exp((-1.5 * status.stage_ms) / (last || stage.expected));
    percent = Math.max(percent, stage.from + (stage.to - stage.from) * share);
    const slow = waited > SLOW_AFTER_MS;
    show(lang, percent, slow ? "splash.slow" : stage.text);
    if (slow) offerRestart(lang, invoke);
    await new Promise((resolve) => window.setTimeout(resolve, 100));
    waited += 100;
  }
  const button = part(".splash-restart");
  if (button) button.hidden = true;
  show(lang, 92, "splash.ui");
}

export function closeSplash(): void {
  const splash = document.getElementById("splash");
  if (!splash) return;
  // In a browser there was nothing to wait for.
  if (!tauriInvoke()) {
    splash.remove();
    return;
  }
  const fill = part(".splash-fill");
  if (fill) fill.style.width = "100%";
  window.setTimeout(() => {
    splash.style.opacity = "0";
    splash.style.pointerEvents = "none";
    window.setTimeout(() => splash.remove(), 250);
  }, 200);
}
