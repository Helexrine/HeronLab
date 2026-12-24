import React from "react";
import type { QuizDeckSummary } from "../../api";
import { useI18n } from "../../i18n";
import type { QuizPlayerMode } from "./QuizPlayerView";
import { resolveDeckDescription, resolveDeckTitle } from "./utils/quizI18n";
import { getDeckKind, QUIZ_KIND_LABEL_KEYS } from "./utils/quizKind";

type OpenDeck = (deckId: string, mode: QuizPlayerMode) => void;

export const QuizTags: React.FC<{ tags: string[] }> = ({ tags }) =>
  tags.length > 0 ? (
    <div className="quiz-tags">
      {tags.map((tag) => (
        <span key={tag} className="quiz-tag-chip">
          #{tag}
        </span>
      ))}
    </div>
  ) : null;

/** "4 questions · In review 2 · Paused 1" */
export const QuizDeckCounts: React.FC<{ deck: QuizDeckSummary }> = ({ deck }) => {
  const { t } = useI18n();
  const reviewing = deck.review_count ?? 0;
  const paused = deck.paused_count ?? 0;
  return (
    <>
      {deck.item_count} {t("quiz.itemsUnit")}
      {reviewing > 0 && ` · ${t("quiz.review.inReview")} ${reviewing}`}
      {paused > 0 && ` · ${t("quiz.review.pausedLabel")} ${paused}`}
    </>
  );
};

export const QuizOverviewPanel: React.FC<{
  decks: QuizDeckSummary[];
  folderCount: number;
  selected: QuizDeckSummary | null;
  onOpenDeck: OpenDeck;
  onOpenSettings: (deckId: string) => void;
}> = ({ decks, folderCount, selected, onOpenDeck, onOpenSettings }) => {
  const { lang, t } = useI18n();
  const sum = (pick: (d: QuizDeckSummary) => number | undefined) =>
    decks.reduce((acc, d) => acc + (pick(d) ?? 0), 0);

  if (!selected) {
    const stats: Array<[string, number]> = [
      [t("quiz.home.statDecks"), decks.length],
      [t("quiz.home.statItems"), sum((d) => d.item_count)],
      [t("quiz.review.inReview"), sum((d) => d.review_count)],
      [t("gridNav.folders"), folderCount],
    ];
    return (
      <section className="panel quiz-side-panel">
        <div className="panel-header-bar">
          <h3>{t("quiz.home.overview")}</h3>
        </div>
        <div className="quiz-side-panel-body quiz-stats">
          {stats.map(([label, value]) => (
            <div key={label} className="quiz-stat">
              <strong>{value}</strong>
              <span className="muted">{label}</span>
            </div>
          ))}
        </div>
      </section>
    );
  }

  const description = resolveDeckDescription(selected, lang);
  return (
    <section className="panel quiz-side-panel">
      <div className="panel-header-bar">
        <h3>{resolveDeckTitle(selected, lang)}</h3>
        <span className="badge">{t(QUIZ_KIND_LABEL_KEYS[getDeckKind(selected)])}</span>
      </div>
      <div className="quiz-side-panel-body">
        {description && <div className="muted">{description}</div>}
        <QuizTags tags={selected.tags ?? []} />
        <div className="muted">
          <QuizDeckCounts deck={selected} />
        </div>
        <div className="row">
          <button
            type="button"
            className="primary"
            onClick={() => onOpenDeck(selected.id, "quiz")}
          >
            {t("quiz.home.startQuiz")}
          </button>
          <button type="button" onClick={() => onOpenSettings(selected.id)}>
            {t("quiz.home.deckSettings")}
          </button>
        </div>
      </div>
    </section>
  );
};
