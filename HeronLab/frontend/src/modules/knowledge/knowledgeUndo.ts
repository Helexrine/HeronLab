import { knowledgeApi } from "./api";
import { offerUndo } from "../../components/framework/undo";
import type { Translate } from "../../i18n";

const RESTORED_EVENT = "heron:knowledge-restored";

/** Lets the open map know that a card came back; the offer to undo outlives the page. */
export function onCardRestored(listener: () => void): () => void {
  window.addEventListener(RESTORED_EVENT, listener);
  return () => window.removeEventListener(RESTORED_EVENT, listener);
}

/** Deletes a card and offers to bring it back: places, mappings and review schedule included. */
export async function deleteCardWithUndo(t: Translate, cardId: string) {
  const result = await knowledgeApi.deleteKnowledgeCard(cardId);
  offerUndo({
    groupKey: "knowledge-delete",
    message: (count) => t("knowledge.undo.deleted", { count }),
    undo: async () => {
      try {
        await knowledgeApi.restoreKnowledgeCard(result.undo_token);
      } catch (err) {
        const code = err instanceof Error ? err.message : String(err);
        if (code.startsWith("name_taken:")) {
          throw new Error(t("knowledge.undo.nameTaken", { name: code.slice("name_taken:".length) }));
        }
        if (code === "rearranged") throw new Error(t("knowledge.undo.rearranged"));
        throw err;
      }
      window.dispatchEvent(new CustomEvent(RESTORED_EVENT));
    },
  });
  return result;
}
