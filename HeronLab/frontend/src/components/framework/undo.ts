/**
 * "Undo" for any module: call offerUndo() after a change has been made, and
 * <UndoToastHost /> (mounted once in App) shows it. The offer outlives the page
 * that made it, so ``undo`` must not depend on that page still being open.
 */
export interface UndoOffer {
  /** Offers with the same key pile up in one toast and are undone together. */
  groupKey: string;
  /** How many things this change touched. */
  count?: number;
  /** Text for the toast, given the total count in the group. */
  message: (count: number) => string;
  undo: () => Promise<void>;
}

export interface UndoEntry {
  groupKey: string;
  count: number;
  message: (count: number) => string;
  steps: Array<{ count: number; undo: () => Promise<void> }>;
  /** Changes whenever something is added, to restart the countdown. */
  stamp: number;
  busy: boolean;
  error: string;
}

let entries: UndoEntry[] = [];
let stamp = 0;
const listeners = new Set<() => void>();

function emit(next: UndoEntry[]) {
  entries = next;
  for (const listener of listeners) listener();
}

const patch = (groupKey: string, change: Partial<UndoEntry>) =>
  emit(entries.map((e) => (e.groupKey === groupKey ? { ...e, ...change } : e)));

export function subscribeUndo(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export const getUndoEntries = () => entries;

export function offerUndo({ groupKey, count = 1, message, undo }: UndoOffer): void {
  const previous = entries.find((e) => e.groupKey === groupKey);
  const steps = [...(previous?.steps ?? []), { count, undo }];
  const entry: UndoEntry = {
    groupKey,
    count: (previous?.count ?? 0) + count,
    message,
    steps,
    stamp: ++stamp,
    busy: previous?.busy ?? false,
    error: "",
  };
  emit([...entries.filter((e) => e.groupKey !== groupKey), entry]);
}

export function dismissUndo(groupKey: string): void {
  emit(entries.filter((e) => e.groupKey !== groupKey));
}

/** Undoes the newest change first. A step that fails stays on offer. */
export async function runUndo(groupKey: string): Promise<void> {
  if (entries.find((e) => e.groupKey === groupKey)?.busy) return;
  patch(groupKey, { busy: true, error: "" });
  for (;;) {
    const entry = entries.find((e) => e.groupKey === groupKey);
    const step = entry?.steps[entry.steps.length - 1];
    if (!entry || !step) break;
    try {
      await step.undo();
    } catch (err: unknown) {
      patch(groupKey, {
        busy: false,
        error: err instanceof Error ? err.message : String(err),
      });
      return;
    }
    const current = entries.find((e) => e.groupKey === groupKey);
    if (!current) return;
    patch(groupKey, {
      steps: current.steps.filter((s) => s !== step),
      count: current.count - step.count,
    });
  }
  dismissUndo(groupKey);
}
