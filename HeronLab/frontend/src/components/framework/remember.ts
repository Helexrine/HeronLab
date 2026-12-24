import { useLayoutEffect, useState } from "react";

/*
 * Where the user was, kept between visits to a module and between runs of the program.
 * Storage may be unavailable; a choice then lasts as long as the page.
 */

export function readPlace<T>(key: string, fallback: T): T {
  try {
    const saved = window.localStorage.getItem(key);
    return saved === null ? fallback : (JSON.parse(saved) as T);
  } catch {
    return fallback;
  }
}

/** Call this when the user chooses something, not when a default is filled in. */
export function writePlace(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* kept in memory only */
  }
}

/** A choice kept under a fixed key. */
export function usePref<T>(key: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => readPlace(key, initial));
  return [
    value,
    (next: T) => {
      setValue(next);
      writePlace(key, next);
    },
  ];
}

/** The page, and the box a document is read in. */
const PAGE = "main.container--workspace";
const READER = ".md-reader-body";

/**
 * Keeps the scroll position of what \`key\` names, and returns to it once \`ready\`.
 * Content that arrives late is waited for, unless the user starts scrolling first.
 */
export function useRememberedScroll(key: string, ready: boolean): void {
  useLayoutEffect(() => {
    const page = document.querySelector<HTMLElement>(PAGE);
    if (!page || !key || !ready) return;
    const saved = readPlace<{ page: number; reader: number } | null>(key, null);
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
      writePlace(key, { page: page.scrollTop, reader: reader?.scrollTop ?? 0 });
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
  }, [key, ready]);
}
