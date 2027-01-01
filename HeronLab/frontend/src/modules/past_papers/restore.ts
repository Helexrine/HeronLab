import { pastPapersApi } from "./api";
import { offerUndo } from "../../components/framework/undo";

const EVENT = "heron:workspace-mutated";

/** Tells an open question bank that sets or questions came or went. */
export function notifyBankChanged(): void {
  window.dispatchEvent(new CustomEvent(EVENT, { detail: { moduleType: "past_papers" } }));
}

export function onBankChanged(listener: () => void): () => void {
  const listen = (e: Event) => {
    if ((e as CustomEvent<{ moduleType?: string }>).detail?.moduleType === "past_papers") listener();
  };
  window.addEventListener(EVENT, listen);
  return () => window.removeEventListener(EVENT, listen);
}

/** Offers to take back a deletion, or with ``replace`` cutting a paper again. */
export function offerRestore(removed: string, message: string, replace = false): void {
  offerUndo({
    groupKey: `past-papers-${removed}`,
    message: () => message,
    undo: async () => {
      await pastPapersApi.restoreRemoved(removed, replace);
      notifyBankChanged();
    },
  });
}
