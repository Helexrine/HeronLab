import { api } from "../../api";
import { offerUndo } from "../../components/framework/undo";
import type { Translate } from "../../i18n";
import { notifyQuizMutated } from "./quizEvents";

/** Deletes one item and offers to bring it back, Anki record included. */
export async function deleteItemWithUndo(t: Translate, deckId: string, itemId: string) {
  const { undo_token } = await api.deleteQuizDeckItem(deckId, itemId);
  offerUndo({
    groupKey: `quiz-delete:${deckId}`,
    message: (count) => t("quiz.undo.deleted", { count }),
    undo: async () => {
      await api.restoreQuizDeckItem(deckId, undo_token);
      notifyQuizMutated(deckId);
    },
  });
}

/** Takes items out of Anki review and offers to put them back. */
export async function retireWithUndo(t: Translate, deckId: string, itemIds: string[]) {
  const done: string[] = [];
  try {
    for (const id of itemIds) {
      await api.retireQuizReview(id);
      done.push(id);
    }
  } finally {
    // Whatever did move out can be moved back, even if a later one failed.
    if (done.length > 0) {
      offerUndo({
        groupKey: `quiz-retire:${deckId}`,
        count: done.length,
        message: (count) => t("quiz.undo.retired", { count }),
        undo: async () => {
          for (const id of done) await api.restoreQuizReview(id);
          notifyQuizMutated(deckId);
        },
      });
    }
  }
}
