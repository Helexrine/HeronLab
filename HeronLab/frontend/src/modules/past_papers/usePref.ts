import { useState } from "react";

/** A choice kept between visits. Storage may be unavailable; the choice then lasts the visit. */
export function usePref<T>(key: string, initial: T): [T, (value: T) => void] {
  const storageKey = `heron.papers.${key}`;
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = window.localStorage.getItem(storageKey);
      return saved === null ? initial : (JSON.parse(saved) as T);
    } catch {
      return initial;
    }
  });
  return [
    value,
    (next: T) => {
      setValue(next);
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(next));
      } catch {
        /* kept in memory only */
      }
    },
  ];
}
