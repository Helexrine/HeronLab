import { quizApi } from "./api";
import { offerUndo } from "../../components/framework/undo";
import type { Translate } from "../../i18n";
import { notifyQuizMutated } from "./quizEvents";

/** Deletes one item and offers to bring it back, review schedule included. */
export async function deleteItemWithUndo(t: Translate, deckId: string, itemId: string) {
  const { undo_token } = await quizApi.deleteQuizDeckItem(deckId, itemId);
  offerUndo({
    groupKey: `quiz-delete:${deckId}`,
    message: (count) => t("quiz.undo.deleted", { count }),
    undo: async () => {
      await quizApi.restoreQuizDeckItem(deckId, undo_token);
      notifyQuizMutated(deckId);
    },
  });
}

/** Pauses review for decks or items and offers to carry on where they were. */
export async function pauseReviewWithUndo(
  t: Translate,
  groupKey: string,
  target: { deck_ids?: string[]; item_ids?: string[] }
) {
  const { changed } = await quizApi.changeQuizReview("pause", target);
  if (changed.length === 0) return;
  offerUndo({
    groupKey,
    count: changed.length,
    message: (count) => t("quiz.undo.paused", { count }),
    undo: async () => {
      await quizApi.changeQuizReview("resume", { item_ids: changed });
      notifyQuizMutated(groupKey.split(":")[1]);
    },
  });
}
