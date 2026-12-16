// Framework-agnostic desktop host bridge (Tauri / Web fallback).

export interface DesktopHostApi {
  getBackendUrl(): Promise<string>;
  listSystemFonts(): Promise<string[]>;
}

interface TauriInternals {
  invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

function getTauriInvoke(): TauriInternals["invoke"] | null {
  const internals = (window as unknown as { __TAURI_INTERNALS__?: TauriInternals })
    .__TAURI_INTERNALS__;
  return internals && typeof internals.invoke === "function" ? internals.invoke : null;
}

let cachedBackendUrl: string | null = null;
let pendingBackendUrl: Promise<string> | null = null;
let cachedSystemFonts: string[] | null = null;

export const hostBridge: DesktopHostApi = {
  async getBackendUrl(): Promise<string> {
    if (cachedBackendUrl !== null) return cachedBackendUrl;
    if (pendingBackendUrl) return pendingBackendUrl;

    pendingBackendUrl = (async () => {
      const invoke = getTauriInvoke();
      if (invoke) {
        try {
          const base = await invoke<string>("get_backend_url");
          if (base && typeof base === "string") {
            cachedBackendUrl = base.replace(/\/+$/, "");
            return cachedBackendUrl;
          }
        } catch {
          // fallback to relative URL
        }
      }
      cachedBackendUrl = "";
      return cachedBackendUrl;
    })();

    return pendingBackendUrl;
  },

  async listSystemFonts(): Promise<string[]> {
    if (cachedSystemFonts && cachedSystemFonts.length > 0) {
      return cachedSystemFonts;
    }

    const invoke = getTauriInvoke();
    if (invoke) {
      try {
        const fonts = await invoke<string[]>("list_system_fonts");
        if (Array.isArray(fonts) && fonts.length > 0) {
          cachedSystemFonts = fonts;
          return fonts;
        }
      } catch {
        // do not cache error results
      }
    }

    const queryLocalFonts = (
      window as unknown as { queryLocalFonts?: () => Promise<Array<{ family: string }>> }
    ).queryLocalFonts;
    if (typeof queryLocalFonts === "function") {
      try {
        const entries = await queryLocalFonts();
        const unique = Array.from(new Set(entries.map((e) => e.family).filter(Boolean))).sort();
        if (unique.length > 0) {
          cachedSystemFonts = unique;
          return unique;
        }
      } catch {
        // user denied or unsupported
      }
    }

    return [];
  },
};
