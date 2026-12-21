import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizReviewQueueEntry,
} from "../../../api";
import { useI18n } from "../../../i18n";
import {
  matchesShortcut,
  type QuizShortcutSettings,
} from "../../../settings/appSettings";
import {
  resolveDeckTitle,
  resolveItemExplanation,
  resolveItemPrompt,
  resolveItemPromptSub,
  resolveItemSectionTitle,
} from "../utils/quizI18n";
import { QuizAssetViewer } from "./QuizAssetViewer";
import { resolveDimensionAnswer } from "./AnkiCardView";

export interface AnkiListViewProps {
  deck: QuizDeckSummary;
  dueCards: QuizReviewQueueEntry[];
  busy: boolean;
  shortcuts: QuizShortcutSettings;
  activeDimensionKey?: string;
  activeDimensionLabel?: string;
  onRateItem: (
    itemId: string,
    rating: 1 | 2 | 3 | 4 | "again" | "hard" | "good" | "easy"
  ) => void;
  onRetireItem: (itemId: string) => void;
  onOpenCard: (cardId: string) => void;
}

const RATING_KEYS = ["again", "hard", "good", "easy"] as const;

export const AnkiListView: React.FC<AnkiListViewProps> = ({
  deck,
  dueCards,
  busy,
  shortcuts,
  activeDimensionKey,
  activeDimensionLabel,
  onRateItem,
  onRetireItem,
  onOpenCard,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";

  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [revealedIds, setRevealedIds] = useState<Set<string>>(new Set());
  const [checkResults, setCheckResults] = useState<
    Record<string, QuizAnswerCheckResult>
  >({});
  const [checkingIds, setCheckingIds] = useState<Set<string>>(new Set());
  const [activeRevealedItemId, setActiveRevealedItemId] = useState<string | null>(
    null
  );

  const inputRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const pendingFocusIdRef = useRef<string | null>(null);

  const deckTitle = resolveDeckTitle(deck, lang);

  // Clear stale grading results whenever the active answer dimension changes
  useEffect(() => {
    setCheckResults({});
  }, [activeDimensionKey]);

  // Clear stale focus target / active item when dueCards change after rating
  useEffect(() => {
    const present = new Set(dueCards.map((d) => d.item.id));
    if (activeRevealedItemId && !present.has(activeRevealedItemId)) {
      setActiveRevealedItemId(null);
    }

    const pendingId = pendingFocusIdRef.current;
    if (pendingId && present.has(pendingId)) {
      pendingFocusIdRef.current = null;
      if (!revealedIds.has(pendingId)) {
        window.requestAnimationFrame(() => {
          inputRefs.current[pendingId]?.focus();
        });
      } else {
        setActiveRevealedItemId(pendingId);
      }
    }
  }, [dueCards, activeRevealedItemId, revealedIds]);

  const getRateShortcut = useCallback(
    (key: (typeof RATING_KEYS)[number]): string => {
      if (key === "again") return shortcuts.ankiRateAgain;
      if (key === "hard") return shortcuts.ankiRateHard;
      if (key === "good") return shortcuts.ankiRateGood;
      return shortcuts.ankiRateEasy;
    },
    [shortcuts]
  );

  const revealRowDirect = useCallback((itemId: string) => {
    setRevealedIds((prev) => {
      const next = new Set(prev);
      next.add(itemId);
      return next;
    });
    setActiveRevealedItemId(itemId);
    inputRefs.current[itemId]?.blur();
  }, []);

  const checkAndRevealRow = useCallback(
    async (entry: QuizReviewQueueEntry) => {
      const itemId = entry.item.id;
      if (revealedIds.has(itemId) || checkingIds.has(itemId) || busy) return;
      const raw = (inputs[itemId] || "").trim();
      if (!raw) {
        revealRowDirect(itemId);
        return;
      }

      setCheckingIds((prev) => {
        const next = new Set(prev);
        next.add(itemId);
        return next;
      });
      try {
        const res = await api.checkQuizAnswer(
          deck.id,
          itemId,
          raw,
          activeDimensionKey || undefined
        );
        setCheckResults((prev) => ({ ...prev, [itemId]: res }));
      } catch {
        // Still reveal the answer even if check endpoint errors transiently
      } finally {
        setCheckingIds((prev) => {
          const next = new Set(prev);
          next.delete(itemId);
          return next;
        });
        revealRowDirect(itemId);
      }
    },
    [
      activeDimensionKey,
      busy,
      checkingIds,
      deck.id,
      inputs,
      revealRowDirect,
      revealedIds,
    ]
  );

  const triggerRate = useCallback(
    (
      itemId: string,
      rating: 1 | 2 | 3 | 4 | "again" | "hard" | "good" | "easy"
    ) => {
      if (busy) return;
      const idx = dueCards.findIndex((d) => d.item.id === itemId);
      let nextTarget: string | null = null;
      if (idx >= 0) {
        if (idx + 1 < dueCards.length) {
          nextTarget = dueCards[idx + 1].item.id;
        } else if (idx - 1 >= 0) {
          nextTarget = dueCards[idx - 1].item.id;
        }
      }
      pendingFocusIdRef.current = nextTarget;
      setRevealedIds((prev) => {
        const next = new Set(prev);
        next.delete(itemId);
        return next;
      });
      setCheckResults((prev) => {
        if (!(itemId in prev)) return prev;
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
      setInputs((prev) => {
        if (!(itemId in prev)) return prev;
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
      if (activeRevealedItemId === itemId) {
        setActiveRevealedItemId(null);
      }
      onRateItem(itemId, rating);
    },
    [activeRevealedItemId, busy, dueCards, onRateItem]
  );

  // Global keyboard shortcuts for rating active revealed row or revealing first unrevealed row
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      const isEditable =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);

      if (isEditable) return;

      if (activeRevealedItemId && revealedIds.has(activeRevealedItemId) && !busy) {
        if (matchesShortcut(e, shortcuts.ankiRateAgain)) {
          e.preventDefault();
          triggerRate(activeRevealedItemId, "again");
          return;
        }
        if (matchesShortcut(e, shortcuts.ankiRateHard)) {
          e.preventDefault();
          triggerRate(activeRevealedItemId, "hard");
          return;
        }
        if (matchesShortcut(e, shortcuts.ankiRateGood)) {
          e.preventDefault();
          triggerRate(activeRevealedItemId, "good");
          return;
        }
        if (matchesShortcut(e, shortcuts.ankiRateEasy)) {
          e.preventDefault();
          triggerRate(activeRevealedItemId, "easy");
          return;
        }
      }

      if (matchesShortcut(e, shortcuts.ankiReveal)) {
        const nextUnrevealed = dueCards.find((d) => !revealedIds.has(d.item.id));
        if (nextUnrevealed) {
          e.preventDefault();
          revealRowDirect(nextUnrevealed.item.id);
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    activeRevealedItemId,
    busy,
    dueCards,
    revealRowDirect,
    revealedIds,
    shortcuts,
    triggerRate,
  ]);

  return (
    <div className="quiz-anki-list">
      {dueCards.map((entry) => {
        const { item, review_card: reviewCard, rating_previews: ratingPreviews } =
          entry;
        const itemId = item.id;
        const isRevealed = revealedIds.has(itemId);
        const isChecking = checkingIds.has(itemId);
        const isActive = activeRevealedItemId === itemId;
        const checkResult = checkResults[itemId];
        const value = inputs[itemId] || "";
        const isVisual = Boolean(
          item.asset_ref ||
            (item.payload && (item.payload.chem || item.payload.smiles))
        );

        const promptText = resolveItemPrompt(item, lang);
        const promptSub = resolveItemPromptSub(item, lang);
        const sectionTitle = resolveItemSectionTitle(item, lang);
        const explanationText = resolveItemExplanation(item, lang);
        const dimResolved = resolveDimensionAnswer(item, activeDimensionKey);

        const matchLabel = checkResult
          ? checkResult.correct
            ? checkResult.match_type === "fuzzy"
              ? t("quiz.player.correctFuzzy")
              : checkResult.match_type === "alias"
                ? t("quiz.player.correctAlias")
                : t("quiz.player.correctExact")
            : t("quiz.player.incorrect")
          : "";

        return (
          <div
            key={itemId}
            className={`quiz-anki-list-row${isRevealed ? " is-revealed" : ""}${
              isActive ? " is-active" : ""
            }`}
            onClick={() => {
              if (isRevealed) setActiveRevealedItemId(itemId);
            }}
          >
            <div className="quiz-anki-list-prompt-cell">
              {isVisual && (
                <div className="quiz-anki-list-thumb">
                  <QuizAssetViewer
                    assetRef={item.asset_ref}
                    payload={item.payload}
                    deckId={deck.id}
                    alt={promptText}
                    compact
                    hideErrorRef
                  />
                </div>
              )}
              <div className="quiz-anki-list-prompt">
                <div className="quiz-anki-list-prompt-title">{promptText}</div>
                {promptSub && (
                  <div className="quiz-anki-list-subinfo">{promptSub}</div>
                )}
                <div className="quiz-anki-list-prompt-meta">
                  <span>
                    {sectionTitle || deckTitle} · {reviewCard.state} · reps{" "}
                    {reviewCard.reps}
                  </span>
                  {activeDimensionLabel && (
                    <span className="quiz-anki-dim-badge quiz-anki-dim-badge--inline">
                      {activeDimensionLabel}
                    </span>
                  )}
                </div>
              </div>
            </div>

            <div className="quiz-anki-list-input-wrap">
              <input
                ref={(el) => {
                  inputRefs.current[itemId] = el;
                }}
                type="text"
                className="quiz-anki-list-input"
                value={value}
                disabled={isRevealed || isChecking || busy}
                placeholder={
                  isZh ? "输入答案后按 Enter..." : "Type answer + Enter..."
                }
                onChange={(e) => {
                  const nextVal = e.target.value;
                  setInputs((prev) => ({ ...prev, [itemId]: nextVal }));
                }}
                onKeyDown={(e) => {
                  if (e.nativeEvent.isComposing) return;
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void checkAndRevealRow(entry);
                  } else if (
                    !isRevealed &&
                    matchesShortcut(e.nativeEvent, shortcuts.ankiReveal)
                  ) {
                    if (shortcuts.ankiReveal === "Space" && value.length > 0) {
                      return;
                    }
                    e.preventDefault();
                    revealRowDirect(itemId);
                  }
                }}
              />
            </div>

            <div className="quiz-anki-list-actions">
              {!isRevealed ? (
                <div className="quiz-anki-list-prereveal">
                  <button
                    type="button"
                    className="quiz-anki-list-btn primary"
                    disabled={isChecking || busy}
                    onClick={() => void checkAndRevealRow(entry)}
                  >
                    <span>
                      {value.trim()
                        ? isZh
                          ? "核对"
                          : "Check"
                        : t("quiz.anki.revealBtn")}
                    </span>
                    {!value.trim() && (
                      <span className="quiz-shortcut-kbd">
                        {shortcuts.ankiReveal}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    className="quiz-anki-list-btn"
                    disabled={busy}
                    onClick={() => onRetireItem(itemId)}
                  >
                    {t("quiz.anki.retireBtn")}
                  </button>
                </div>
              ) : (
                <>
                  <div className="quiz-anki-list-answer-bar">
                    {checkResult && (
                      <span
                        className={`quiz-anki-list-badge ${
                          checkResult.correct
                            ? "quiz-anki-list-badge--ok"
                            : "quiz-anki-list-badge--wrong"
                        }`}
                      >
                        {matchLabel}
                      </span>
                    )}
                    <span className="quiz-anki-list-canonical">
                      {checkResult?.expected_canonical || dimResolved.canonical}
                    </span>
                    {dimResolved.aliases.length > 0 && (
                      <span className="quiz-anki-list-hint">
                        ({dimResolved.aliases.join(", ")})
                      </span>
                    )}
                  </div>
                  {explanationText && (
                    <div className="quiz-anki-list-subinfo">{explanationText}</div>
                  )}
                  <div className="quiz-anki-list-ratings">
                    {RATING_KEYS.map((key) => {
                      const preview = ratingPreviews[key];
                      const binding = getRateShortcut(key);
                      return (
                        <button
                          key={key}
                          type="button"
                          disabled={busy}
                          className={`quiz-anki-list-rate-btn quiz-anki-list-rate-btn--${key}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            triggerRate(itemId, key);
                          }}
                        >
                          <span>{t(`quiz.anki.rate.${key}`)}</span>
                          {isActive && (
                            <span className="quiz-shortcut-kbd">{binding}</span>
                          )}
                          <span className="quiz-anki-list-hint">
                            {preview?.interval_label ?? ""}
                          </span>
                        </button>
                      );
                    })}
                    {item.card_id && (
                      <button
                        type="button"
                        className="quiz-anki-list-btn quiz-anki-list-btn--compact"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenCard(item.card_id);
                        }}
                      >
                        {t("quiz.card.viewCard")}
                      </button>
                    )}
                    <button
                      type="button"
                      className="quiz-anki-list-btn quiz-anki-list-btn--compact"
                      disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation();
                        onRetireItem(itemId);
                      }}
                    >
                      {t("quiz.anki.retireBtn")}
                    </button>
                  </div>
                </>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
};
