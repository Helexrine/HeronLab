import { useCallback, useEffect, useState } from "react";

interface ListPrefs<V extends string> {
  view: V;
  /** Keys of the groups the user opened or closed against their default. */
  opened: string[];
  closed: string[];
}

function load<V extends string>(storageKey: string, views: readonly V[]): ListPrefs<V> {
  let stored: Partial<Record<keyof ListPrefs<V>, unknown>> = {};
  try {
    stored = JSON.parse(window.localStorage.getItem(storageKey) || "{}") || {};
  } catch {
    // start with the defaults
  }
  const keys = (value: unknown) => (Array.isArray(value) ? value.map(String) : []);
  return {
    view: views.find((v) => v === stored.view) ?? views[0],
    opened: keys(stored.opened),
    closed: keys(stored.closed),
  };
}

const without = (keys: string[], key: string) => keys.filter((k) => k !== key);

/** The chosen view and the folded groups of a sidebar's list, kept across visits. The first view is the default. */
export function useListPrefs<V extends string>(storageKey: string, views: readonly V[]) {
  const [prefs, setPrefs] = useState(() => load(storageKey, views));

  useEffect(() => {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(prefs));
    } catch {
      // ignore storage errors
    }
  }, [storageKey, prefs]);

  const isOpen = (key: string, byDefault = true) =>
    byDefault ? !prefs.closed.includes(key) : prefs.opened.includes(key);

  const setOpen = useCallback(
    (key: string, open: boolean) =>
      setPrefs((prev) => ({
        ...prev,
        opened: open ? [...without(prev.opened, key), key] : without(prev.opened, key),
        closed: open ? without(prev.closed, key) : [...without(prev.closed, key), key],
      })),
    []
  );

  /** Lets groups follow their default again. */
  const resetClosed = useCallback(
    (keys: string[]) =>
      setPrefs((prev) =>
        prev.closed.some((k) => keys.includes(k))
          ? { ...prev, closed: prev.closed.filter((k) => !keys.includes(k)) }
          : prev
      ),
    []
  );

  const setView = useCallback((view: V) => setPrefs((prev) => ({ ...prev, view })), []);

  return { view: prefs.view, setView, isOpen, setOpen, resetClosed };
}
