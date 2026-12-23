import { useMemo, useRef } from "react";

/** Time to read "confirm?" before a second click counts. */
const CONFIRM_DELAY_MS = 400;
/** Time for rows to stop moving after one is removed. */
const SETTLE_MS = 800;

/**
 * For two-click delete buttons in lists. A double click, or clicking on in the
 * same spot while the next row slides under the pointer, must not delete.
 */
export function useGuardedConfirm() {
  const armedAt = useRef(0);
  const doneAt = useRef(0);
  return useMemo(
    () => ({
      /** Call on the first click; false means ignore it. */
      arm(e: { detail: number }): boolean {
        if (e.detail > 1 || Date.now() - doneAt.current < SETTLE_MS) return false;
        armedAt.current = Date.now();
        return true;
      },
      /** Call on the confirming click; false means ignore it. */
      confirm(e: { detail: number }): boolean {
        return e.detail <= 1 && Date.now() - armedAt.current >= CONFIRM_DELAY_MS;
      },
      /** Call once the row is gone. */
      done(): void {
        doneAt.current = Date.now();
      },
    }),
    []
  );
}
