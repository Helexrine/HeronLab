import { hostBridge } from "./hostBridge";

/** A request the backend refused; ``code`` is set where the reason has one. */
export class RequestError extends Error {
  constructor(
    message: string,
    readonly code = "",
    /** The other fields the backend sent with the error. */
    readonly detail: Record<string, unknown> = {}
  ) {
    super(message);
  }
}

export async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const base = await hostBridge.getBackendUrl();
  const targetUrl = url.startsWith("http://") || url.startsWith("https://") ? url : `${base}${url}`;
  const res = await fetch(targetUrl, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    let code = "";
    let detail: Record<string, unknown> = {};
    try {
      const err = await res.json();
      msg = err.detail?.message || err.detail || JSON.stringify(err);
      code = err.detail?.code || "";
      if (err.detail && typeof err.detail === "object") detail = err.detail;
    } catch {
      msg = await res.text();
    }
    throw new RequestError(msg, code, detail);
  }
  return res.json();
}

export const jsonBody = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export { hostBridge };
