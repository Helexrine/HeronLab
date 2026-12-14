export type ThemePreference = "system" | "day" | "night";
export type ResolvedTheme = "day" | "night";

const STORAGE_KEY = "heron.theme";

type ThemeListener = (pref: ThemePreference, resolved: ResolvedTheme) => void;
const listeners = new Set<ThemeListener>();

function getSystemTheme(): ResolvedTheme {
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "night" : "day";
  }
  return "day";
}

export function getThemePreference(): ThemePreference {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === "day" || raw === "night" || raw === "system") {
      return raw;
    }
  } catch {
    // ignore storage errors
  }
  return "system";
}

export function resolveTheme(pref: ThemePreference): ResolvedTheme {
  return pref === "system" ? getSystemTheme() : pref;
}

export function applyTheme(pref: ThemePreference): ResolvedTheme {
  const resolved = resolveTheme(pref);
  document.documentElement.dataset.theme = resolved;
  document.documentElement.style.colorScheme = resolved === "night" ? "dark" : "light";
  listeners.forEach((fn) => fn(pref, resolved));
  return resolved;
}

export function setThemePreference(pref: ThemePreference): ResolvedTheme {
  try {
    window.localStorage.setItem(STORAGE_KEY, pref);
  } catch {
    // ignore storage errors
  }
  return applyTheme(pref);
}

export function subscribeTheme(listener: ThemeListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

let initialized = false;

export function initTheme(): ResolvedTheme {
  const pref = getThemePreference();
  const resolved = applyTheme(pref);
  if (!initialized && typeof window !== "undefined" && window.matchMedia) {
    initialized = true;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      const current = getThemePreference();
      if (current === "system") {
        applyTheme("system");
      }
    };
    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", onChange);
    } else if (typeof mq.addListener === "function") {
      mq.addListener(onChange);
    }
  }
  return resolved;
}
