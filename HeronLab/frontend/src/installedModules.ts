import { api, hostBridge, type InstalledModule } from "./api";
import { offerToModules } from "./moduleHost";
import { addTab, HERON_TABS, type HeronTabModule } from "./moduleRegistry";

/** Why the page of an installed module could not be loaded, by module id. */
export const pageErrors = new Map<string, string>();

function addStylesheet(href: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.onload = () => resolve();
    link.onerror = () => reject(new Error("The stylesheet could not be loaded"));
    document.head.append(link);
  });
}

async function load(base: string, { id, script, style }: InstalledModule): Promise<void> {
  const tab = (await import(/* @vite-ignore */ `${base}${script}`)).default as HeronTabModule;
  if (tab?.id !== id) throw new Error(`The page belongs to another module: ${tab?.id}`);
  if (HERON_TABS.some((other) => other.id === id)) throw new Error("The module is already built in");
  if (style) await addStylesheet(`${base}${style}`);
  addTab(tab);
}

/** Adds the pages of separately installed modules; one that fails is left out. */
export async function loadInstalledModules(): Promise<void> {
  let modules: InstalledModule[];
  try {
    modules = (await api.listInstalledModules()).filter((m) => m.state === "ready");
  } catch (err) {
    console.error("The installed modules could not be read", err);
    return;
  }
  if (modules.length === 0) return;
  offerToModules();
  const base = await hostBridge.getBackendUrl();
  for (const module of modules) {
    try {
      await load(base, module);
    } catch (err) {
      pageErrors.set(module.id, err instanceof Error ? err.message : String(err));
      console.error(`The page of module ${module.id} could not be loaded`, err);
    }
  }
}
