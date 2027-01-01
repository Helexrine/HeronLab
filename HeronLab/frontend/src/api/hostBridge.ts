// Framework-agnostic desktop host bridge (Tauri / Web fallback).

export interface DesktopHostApi {
  getBackendUrl(): Promise<string>;
  getCachedBackendUrl(): string;
  listSystemFonts(): Promise<string[]>;
  pickFolder(initialDir?: string): Promise<string | null>;
  isDesktop(): boolean;
  /** Closes the desktop app and opens it again. */
  restart(): Promise<void>;
  pickFile(opts: {
    title?: string;
    extensions?: string[];
    initialDir?: string;
  }): Promise<string | null>;
  sendNotification(opts: {
    title: string;
    body?: string;
    requestPermission?: boolean;
  }): Promise<boolean>;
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
  isDesktop(): boolean {
    return getTauriInvoke() !== null;
  },

  async restart(): Promise<void> {
    await getTauriInvoke()?.("restart_app");
  },

  getCachedBackendUrl(): string {
    return cachedBackendUrl ?? "";
  },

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

  async pickFolder(initialDir?: string): Promise<string | null> {
    const invoke = getTauriInvoke();
    if (invoke) {
      const picked = await invoke<string | null>("pick_folder", {
        initialDir: initialDir || null,
      });
      return picked && typeof picked === "string" && picked.trim() ? picked.trim() : null;
    }

    const base = await this.getBackendUrl();
    const res = await fetch(`${base}/api/global/pick-folder`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial_dir: initialDir || "" }),
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { path?: string | null };
    return data.path && data.path.trim() ? data.path.trim() : null;
  },

  async pickFile(opts: {
    title?: string;
    extensions?: string[];
    initialDir?: string;
  }): Promise<string | null> {
    const invoke = getTauriInvoke();
    if (!invoke) return null;
    const picked = await invoke<string | null>("pick_file", {
      title: opts.title || null,
      extensions: opts.extensions && opts.extensions.length > 0 ? opts.extensions : null,
      initialDir: opts.initialDir || null,
    });
    return picked && typeof picked === "string" && picked.trim() ? picked.trim() : null;
  },

  async sendNotification(opts: {
    title: string;
    body?: string;
    requestPermission?: boolean;
  }): Promise<boolean> {
    const title = opts.title.trim();
    const body = (opts.body || "").trim();
    if (!title) return false;

    const invoke = getTauriInvoke();
    if (invoke) {
      try {
        return Boolean(
          await invoke<boolean>("send_notification", {
            title,
            body: body || null,
          })
        );
      } catch {
        return false;
      }
    }

    if (typeof window !== "undefined" && "Notification" in window) {
      const Notif = window.Notification;
      if (Notif.permission === "granted") {
        new Notif(title, body ? { body } : undefined);
        return true;
      }
      if (
        opts.requestPermission &&
        Notif.permission === "default" &&
        typeof Notif.requestPermission === "function"
      ) {
        try {
          const perm = await Notif.requestPermission();
          if (perm === "granted") {
            new Notif(title, body ? { body } : undefined);
            return true;
          }
        } catch {
          return false;
        }
      }
    }

    return false;
  },
};
