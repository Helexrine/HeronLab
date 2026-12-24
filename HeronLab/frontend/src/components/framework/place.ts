import { useLayoutEffect, useState } from "react";

/*
 * Where the user was in a module, kept between visits and between runs of the program.
 * A module lists what it keeps in the \`remembers\` field of its registry entry and gets a
 * \`ModulePlace\` for exactly those fields. See \`agents_documents/frameworks/place.md\`.
 */

export interface ModulePlace {
  /** \`scope\` keeps one value for each of something, such as each book. */
  read<T>(field: string, fallback: T, scope?: string): T;
  /** Call this when the user chooses or moves, not when a default is filled in. */
  write(field: string, value: unknown, scope?: string): void;
}

const places = new Map<string, ModulePlace>();

export function modulePlace(moduleId: string, fields: readonly string[] | "nothing"): ModulePlace {
  const made = places.get(moduleId);
  if (made) return made;
  const keyOf = (field: string, scope?: string) => {
    if (fields === "nothing" || !fields.includes(field)) {
      throw new Error(`${moduleId} does not list "${field}" in its registry entry's remembers`);
    }
    return `heron.place.${moduleId}.${field}${scope ? `.${scope}` : ""}`;
  };
  const place: ModulePlace = {
    read<T>(field: string, fallback: T, scope?: string): T {
      const key = keyOf(field, scope);
      // Storage may be unavailable; the place is then forgotten with the page.
      try {
        const saved = window.localStorage.getItem(key);
        return saved === null ? fallback : (JSON.parse(saved) as T);
      } catch {
        return fallback;
      }
    },
    write(field, value, scope) {
      const key = keyOf(field, scope);
      try {
        window.localStorage.setItem(key, JSON.stringify(value));
      } catch {
        /* not kept */
      }
    },
  };
  places.set(moduleId, place);
  return place;
}

/** A value kept before this framework, to start from once. */
export function formerPlace(key: string): string {
  try {
    return window.localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

/**
 * Which item to show: the first candidate that is still there, else the first item.
 * Candidates go from what another page asked for to what was left open.
 */
export function resume(items: readonly { id: string }[], ...candidates: (string | undefined)[]): string {
  const found = candidates.find((id) => id && items.some((item) => item.id === id));
  return found || (items[0]?.id ?? "");
}

/** A choice such as a tab, kept as it is made. */
export function usePlaceState<T>(place: ModulePlace, field: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => place.read(field, initial));
  return [
    value,
    (next: T) => {
      setValue(next);
      place.write(field, next);
    },
  ];
}

/** The page, and the box a document is read in. */
const PAGE = "main.container--workspace";
const READER = ".md-reader-body";

/**
 * Keeps the scroll position of what \`scope\` names, and returns to it once \`ready\`; an empty
 * scope keeps nothing. Content that arrives late is waited for, unless the user acts first.
 * The module lists \`scroll\` in \`remembers\`.
 */
export function useRememberedScroll(place: ModulePlace, scope: string, ready: boolean): void {
  useLayoutEffect(() => {
    const page = document.querySelector<HTMLElement>(PAGE);
    if (!page || !scope || !ready) return;
    const saved = place.read<{ page: number; reader: number } | null>("scroll", null, scope);
    let restoring = Boolean(saved);
    let timer = 0;
    const stop = () => {
      restoring = false;
      window.clearInterval(timer);
    };
    const apply = () => {
      if (!saved) return;
      const reader = page.querySelector<HTMLElement>(READER);
      page.scrollTop = saved.page;
      if (reader) reader.scrollTop = saved.reader;
      const there = (el: HTMLElement | null, top: number) => (el ? Math.abs(el.scrollTop - top) < 2 : top === 0);
      if (there(page, saved.page) && there(reader, saved.reader)) stop();
    };
    const save = () => {
      if (restoring) return;
      const reader = page.querySelector<HTMLElement>(READER);
      place.write("scroll", { page: page.scrollTop, reader: reader?.scrollTop ?? 0 }, scope);
    };
    if (restoring) {
      let left = 30;
      timer = window.setInterval(() => (--left > 0 ? apply() : stop()), 100);
      apply();
    }
    const byUser = ["wheel", "pointerdown", "keydown"] as const;
    byUser.forEach((type) => page.addEventListener(type, stop, { passive: true }));
    // Scroll events do not bubble; capturing also hears the reader box.
    page.addEventListener("scroll", save, { capture: true, passive: true });
    return () => {
      window.clearInterval(timer);
      byUser.forEach((type) => page.removeEventListener(type, stop));
      page.removeEventListener("scroll", save, { capture: true });
    };
  }, [place, scope, ready]);
}
