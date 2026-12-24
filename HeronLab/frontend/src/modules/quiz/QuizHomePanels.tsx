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

/** "4 questions · Due 2 · Retired 1" */
export const QuizDeckCounts: React.FC<{ deck: QuizDeckSummary }> = ({ deck }) => {
  const { t } = useI18n();
  const due = deck.due_count ?? 0;
  const retired = deck.retired_count ?? 0;
  return (
    <>
      {deck.item_count} {t("quiz.itemsUnit")} · <QuizDueText count={due} />
      {retired > 0 && ` · ${t("quiz.anki.retiredLabel")} ${retired}`}
    </>
  );
};

export const QuizDueText: React.FC<{ count: number }> = ({ count }) => {
  const { t } = useI18n();
  return (
    <span className={count > 0 ? "quiz-due-text" : undefined}>
      {t("quiz.anki.dueLabel")} {count}
    </span>
  );
};

export const PendingAnkiPanel: React.FC<{
  decks: QuizDeckSummary[];
  onOpenDeck: OpenDeck;
}> = ({ decks, onOpenDeck }) => {
  const { lang, t } = useI18n();
  const dueDecks = decks
    .filter((d) => (d.due_count ?? 0) > 0)
    .sort((a, b) => (b.due_count ?? 0) - (a.due_count ?? 0));

  return (
    <section className="panel quiz-side-panel">
      <div className="panel-header-bar">
        <h3>{t("quiz.home.pendingAnki")}</h3>
        <span className="badge">
          {dueDecks.reduce((sum, d) => sum + (d.due_count ?? 0), 0)}
        </span>
      </div>
      <div className="quiz-side-panel-body">
        {dueDecks.length === 0 && (
          <div className="muted">{t("quiz.home.noPendingAnki")}</div>
        )}
        {dueDecks.map((deck) => (
          <button
            key={deck.id}
            type="button"
            className="quiz-pending-row"
            onClick={() => onOpenDeck(deck.id, "anki")}
          >
            <span>{resolveDeckTitle(deck, lang)}</span>
            <span className="quiz-due-text">{deck.due_count}</span>
          </button>
        ))}
      </div>
    </section>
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
      [t("quiz.home.pendingAnki"), sum((d) => d.due_count)],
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
          <button type="button" onClick={() => onOpenDeck(selected.id, "anki")}>
            {t("quiz.mode.anki")}
          </button>
          <button type="button" onClick={() => onOpenSettings(selected.id)}>
            {t("quiz.home.deckSettings")}
          </button>
        </div>
      </div>
    </section>
  );
};
