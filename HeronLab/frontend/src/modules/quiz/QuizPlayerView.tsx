import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizItemRecord,
  type QuizReviewQueueResponse,
} from "../../api";
import { useI18n } from "../../i18n";
import { SideCardDrawer } from "./SideCardDrawer";
import { QuizAssetViewer } from "./components/QuizAssetViewer";
import { SvgMapPlayer } from "./plugins/SvgMapPlayer";
import { TextRecallPlayer } from "./plugins/TextRecallPlayer";

export type QuizPlayerMode = "quiz" | "anki" | "retired";

interface QuizPlayerViewProps {
  deck: QuizDeckSummary;
  initialMode: QuizPlayerMode;
  onBack: () => void;
  onDeckStatsChanged: () => void;
}

interface RoundRecord {
  item: QuizItemRecord;
  result: QuizAnswerCheckResult;
}

function shuffleArray<T>(arr: T[]): T[] {
  const copy = [...arr];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

export const QuizPlayerView: React.FC<QuizPlayerViewProps> = ({
  deck,
  initialMode,
  onBack,
  onDeckStatsChanged,
}) => {
  const { t } = useI18n();
  const [mode, setMode] = useState<QuizPlayerMode>(initialMode);
  const [items, setItems] = useState<QuizItemRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [feedbackMsg, setFeedbackMsg] = useState("");

  // Side card drawer state (strictly anti-spoiler)
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [activeCardId, setActiveCardId] = useState("");
  const [mapCardUnlocked, setMapCardUnlocked] = useState(false);

  const isMapDeck = deck.question_type === "svg_map_click";

  // Normal Quiz mode state
  const [shuffleOrder, setShuffleOrder] = useState(false);
  const [roundItems, setRoundItems] = useState<QuizItemRecord[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [currentResult, setCurrentResult] = useState<QuizAnswerCheckResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [roundRecords, setRoundRecords] = useState<RoundRecord[]>([]);
  const [roundFinished, setRoundFinished] = useState(false);
  const roundStartRef = useRef<number>(Date.now());
  const [enrolledItemIds, setEnrolledItemIds] = useState<Set<string>>(new Set());

  // Anki / FSRS-5 mode state
  const [queueData, setQueueData] = useState<QuizReviewQueueResponse | null>(null);
  const [ankiRevealed, setAnkiRevealed] = useState(false);
  const [ankiBusy, setAnkiBusy] = useState(false);

  const loadDeckItems = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setErrorMsg("");
    try {
      const res = await api.listQuizDeckItems(deck.id);
      setItems(res.items);
      const enrolled = new Set<string>();
      for (const it of res.items) {
        if (it.review_card && it.review_card.status === "active") {
          enrolled.add(it.id);
        }
      }
      setEnrolledItemIds(enrolled);
      if (!silent) {
        setRoundItems(shuffleOrder ? shuffleArray(res.items) : res.items);
        setCurrentIndex(0);
        setCurrentResult(null);
        setRoundRecords([]);
        setRoundFinished(false);
        roundStartRef.current = Date.now();
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, [deck.id, shuffleOrder]);

  const loadReviewQueue = useCallback(async () => {
    setErrorMsg("");
    try {
      const q = await api.getQuizReviewQueue(deck.id, false);
      setQueueData(q);
      setAnkiRevealed(false);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, [deck.id]);

  useEffect(() => {
    void loadDeckItems();
    void loadReviewQueue();
  }, [loadDeckItems, loadReviewQueue]);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    setMapCardUnlocked(false);
  }, [deck.id]);

  const currentQuizItem = roundItems[currentIndex] || null;
  const currentDueEntry = queueData?.due_cards[0] || null;

  // Anti-spoiler lock: locked until current Quiz item is answered/revealed OR current Anki card is revealed
  const isCardLocked = useMemo(() => {
    if (mode === "quiz") {
      if (isMapDeck) return !mapCardUnlocked;
      if (roundFinished) return false;
      return currentResult === null;
    }
    if (mode === "anki") {
      if (!currentDueEntry) return false;
      return !ankiRevealed;
    }
    return false;
  }, [isMapDeck, mapCardUnlocked, mode, roundFinished, currentResult, currentDueEntry, ankiRevealed]);

  // Sync activeCardId when switching current item
  useEffect(() => {
    if (mode === "quiz" && !isMapDeck && !roundFinished && currentQuizItem) {
      setActiveCardId(currentQuizItem.card_id || "");
    } else if (mode === "anki" && currentDueEntry) {
      setActiveCardId(currentDueEntry.item.card_id || "");
    }
  }, [mode, isMapDeck, roundFinished, currentQuizItem, currentDueEntry]);

  const handleStartNewRound = (nextShuffle: boolean) => {
    setShuffleOrder(nextShuffle);
    setRoundItems(nextShuffle ? shuffleArray(items) : items);
    setCurrentIndex(0);
    setCurrentResult(null);
    setRoundRecords([]);
    setRoundFinished(false);
    roundStartRef.current = Date.now();
    setFeedbackMsg("");
  };

  const handleSubmitQuizAnswer = async (userInput: string) => {
    if (!currentQuizItem) return;
    setSubmitting(true);
    setErrorMsg("");
    try {
      const res = await api.checkQuizAnswer(deck.id, currentQuizItem.id, userInput);
      setCurrentResult(res);
      setRoundRecords((prev) => [...prev, { item: currentQuizItem, result: res }]);
      if (res.card_id) {
        setActiveCardId(res.card_id);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleNextQuizItem = async () => {
    if (currentIndex + 1 < roundItems.length) {
      setCurrentIndex((i) => i + 1);
      setCurrentResult(null);
      return;
    }
    setRoundFinished(true);
    const correctCount = roundRecords.filter((r) => r.result.correct).length;
    const durationSec = Math.max(0.1, (Date.now() - roundStartRef.current) / 1000);
    try {
      await api.createQuizAttempt(deck.id, {
        mode: shuffleOrder ? "quiz_shuffle" : "quiz",
        score: correctCount,
        total: roundItems.length,
        duration_sec: Math.round(durationSec * 10) / 10,
        detail: {
          wrong_item_ids: roundRecords
            .filter((r) => !r.result.correct)
            .map((r) => r.item.id),
        },
      });
      onDeckStatsChanged();
    } catch {
      // Non-blocking: round summary still displays
    }
  };

  const handleEnqueueItems = async (itemIds: string[] | null) => {
    setAnkiBusy(true);
    setErrorMsg("");
    setFeedbackMsg("");
    try {
      const res = await api.enqueueQuizReviews(deck.id, {
        item_ids: itemIds,
        reactivate_retired: false,
      });
      setEnrolledItemIds((prev) => {
        const next = new Set(prev);
        for (const rc of res.review_cards) {
          if (rc.status === "active") next.add(rc.item_id);
        }
        return next;
      });
      setFeedbackMsg(
        res.enrolled > 0
          ? `${t("quiz.anki.enqueuedMsg")} (${res.enrolled})`
          : t("quiz.anki.alreadyEnqueued")
      );
      await loadReviewQueue();
      onDeckStatsChanged();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setAnkiBusy(false);
    }
  };

  const handleRateAnki = useCallback(
    async (rating: 1 | 2 | 3 | 4 | "again" | "hard" | "good" | "easy") => {
      if (!currentDueEntry || ankiBusy) return;
      setAnkiBusy(true);
      setErrorMsg("");
      try {
        await api.rateQuizReview(currentDueEntry.item.id, rating);
        await loadReviewQueue();
        onDeckStatsChanged();
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        setAnkiBusy(false);
      }
    },
    [currentDueEntry, ankiBusy, loadReviewQueue, onDeckStatsChanged]
  );

  const handleRecordMapAttempt = useCallback(
    async (
      score: number,
      total: number,
      durationSec: number,
      detail: Record<string, unknown>
    ) => {
      await api.createQuizAttempt(deck.id, {
        mode: String(detail.sub_mode || "svg_map_click"),
        score,
        total,
        duration_sec: durationSec,
        detail,
      });
      onDeckStatsChanged();
    },
    [deck.id, onDeckStatsChanged]
  );

  const handleOpenCard = useCallback((cardId: string) => {
    setActiveCardId(cardId);
    setDrawerOpen(true);
  }, []);

  const handleMapItemsChanged = useCallback(() => {
    void loadDeckItems(true);
    void loadReviewQueue();
    onDeckStatsChanged();
  }, [loadDeckItems, loadReviewQueue, onDeckStatsChanged]);

  const handleRetireAnki = async (itemId: string) => {
    setAnkiBusy(true);
    setErrorMsg("");
    try {
      await api.retireQuizReview(itemId);
      setEnrolledItemIds((prev) => {
        const next = new Set(prev);
        next.delete(itemId);
        return next;
      });
      await loadReviewQueue();
      onDeckStatsChanged();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setAnkiBusy(false);
    }
  };

  const handleRestoreRetired = async (itemId: string) => {
    setAnkiBusy(true);
    setErrorMsg("");
    try {
      await api.restoreQuizReview(itemId);
      setEnrolledItemIds((prev) => new Set(prev).add(itemId));
      await loadReviewQueue();
      onDeckStatsChanged();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setAnkiBusy(false);
    }
  };

  // Keyboard shortcuts for Anki mode: Space to reveal, 1/2/3/4 to rate
  useEffect(() => {
    if (mode !== "anki" || !currentDueEntry) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT")
      ) {
        return;
      }
      if (!ankiRevealed && e.code === "Space") {
        e.preventDefault();
        setAnkiRevealed(true);
      } else if (ankiRevealed && !ankiBusy) {
        if (e.key === "1") void handleRateAnki("again");
        else if (e.key === "2") void handleRateAnki("hard");
        else if (e.key === "3") void handleRateAnki("good");
        else if (e.key === "4") void handleRateAnki("easy");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mode, currentDueEntry, ankiRevealed, ankiBusy, handleRateAnki]);

  const wrongRecords = roundRecords.filter((r) => !r.result.correct);
  const correctCount = roundRecords.filter((r) => r.result.correct).length;
  const stats = queueData?.stats;

  return (
    <div className="quiz-player-shell">
      <div className="quiz-player-topbar">
        <div className="row" style={{ gap: 10, alignItems: "center", minWidth: 0 }}>
          <button type="button" className="quiz-compact-btn" onClick={onBack}>
            ← {t("quiz.player.backToHub")}
          </button>
          <strong style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
            {deck.title}
          </strong>
          <span className="badge">{deck.question_type}</span>
        </div>

        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <div className="quiz-segmented-bar">
            <button
              type="button"
              className={mode === "quiz" ? "active" : ""}
              onClick={() => setMode("quiz")}
            >
              {t("quiz.mode.quiz")}
            </button>
            <button
              type="button"
              className={mode === "anki" ? "active" : ""}
              onClick={() => {
                setMode("anki");
                void loadReviewQueue();
              }}
            >
              {t("quiz.mode.anki")}
              {stats && stats.due_count > 0 ? ` (${stats.due_count})` : ""}
            </button>
            <button
              type="button"
              className={mode === "retired" ? "active" : ""}
              onClick={() => {
                setMode("retired");
                void loadReviewQueue();
              }}
            >
              {t("quiz.mode.retired")}
              {stats && stats.retired_count > 0 ? ` (${stats.retired_count})` : ""}
            </button>
          </div>

          <button
            type="button"
            className="quiz-compact-btn"
            onClick={() => setDrawerOpen((v) => !v)}
          >
            {drawerOpen ? t("quiz.card.hideDrawer") : t("quiz.card.openDrawer")}
          </button>
        </div>
      </div>

      {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}
      {feedbackMsg && <div className="status-inline status-inline--success">{feedbackMsg}</div>}

      <div className="quiz-player-workspace">
        <div className="quiz-player-main">
          {loading ? (
            <div className="muted">{t("common.loading")}</div>
          ) : mode === "quiz" ? (
            items.length === 0 ? (
              <div className="panel" style={{ padding: 24 }}>
                <div className="muted">{t("quiz.player.noItems")}</div>
              </div>
            ) : isMapDeck ? (
              <SvgMapPlayer
                deck={deck}
                mode="quiz"
                items={items}
                enrolledItemIds={enrolledItemIds}
                onEnrollItem={(itemId) => void handleEnqueueItems([itemId])}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordMapAttempt}
                onItemsChanged={handleMapItemsChanged}
                onUnlockCard={setMapCardUnlocked}
              />
            ) : roundFinished ? (
              <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                  <div>
                    <h3 style={{ margin: 0 }}>{t("quiz.player.roundSummary")}</h3>
                    <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                      {t("quiz.player.scoreLabel")}: <strong>{correctCount} / {roundItems.length}</strong> (
                      {roundItems.length > 0 ? Math.round((correctCount / roundItems.length) * 100) : 0}%)
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    {wrongRecords.length > 0 && (
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        disabled={ankiBusy}
                        onClick={() =>
                          void handleEnqueueItems(wrongRecords.map((r) => r.item.id))
                        }
                      >
                        {t("quiz.anki.enqueueAllWrong")} ({wrongRecords.length})
                      </button>
                    )}
                    <button
                      type="button"
                      className="primary quiz-action-btn"
                      onClick={() => handleStartNewRound(shuffleOrder)}
                    >
                      {t("quiz.player.restartRound")}
                    </button>
                  </div>
                </div>

                {wrongRecords.length > 0 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                      {t("quiz.player.missedList")}
                    </div>
                    {wrongRecords.map(({ item, result }) => {
                      const isEnrolled = enrolledItemIds.has(item.id);
                      return (
                        <div key={item.id} className="quiz-summary-row">
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ fontWeight: 600 }}>{item.prompt}</div>
                            <div className="muted" style={{ fontSize: 12.5 }}>
                              {t("quiz.player.canonicalAnswer")}: <strong>{result.expected_canonical}</strong>
                            </div>
                          </div>
                          <div className="row" style={{ gap: 6 }}>
                            {item.card_id && (
                              <button
                                type="button"
                                className="quiz-compact-btn"
                                onClick={() => {
                                  setActiveCardId(item.card_id);
                                  setDrawerOpen(true);
                                }}
                              >
                                {t("quiz.card.viewCard")}
                              </button>
                            )}
                            <button
                              type="button"
                              className="quiz-compact-btn"
                              disabled={ankiBusy || isEnrolled}
                              onClick={() => void handleEnqueueItems([item.id])}
                            >
                              {isEnrolled ? t("quiz.anki.inQueue") : t("quiz.anki.addOne")}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            ) : currentQuizItem ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center", fontSize: 13 }}>
                  <div className="row" style={{ gap: 12 }}>
                    <span>
                      {currentIndex + 1} / {roundItems.length}
                    </span>
                    <span className="muted">
                      {t("quiz.player.scoreLabel")}: {correctCount}
                    </span>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      onClick={() => handleStartNewRound(!shuffleOrder)}
                    >
                      {shuffleOrder ? t("quiz.player.orderShuffle") : t("quiz.player.orderSequential")}
                    </button>
                  </div>
                </div>

                <TextRecallPlayer
                  deckId={deck.id}
                  item={currentQuizItem}
                  result={currentResult}
                  submitting={submitting}
                  onSubmitAnswer={(val) => void handleSubmitQuizAnswer(val)}
                  onNext={() => void handleNextQuizItem()}
                  isLast={currentIndex + 1 >= roundItems.length}
                />

                {currentResult && (
                  <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                    <div className="row" style={{ gap: 8 }}>
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        disabled={ankiBusy || enrolledItemIds.has(currentQuizItem.id)}
                        onClick={() => void handleEnqueueItems([currentQuizItem.id])}
                      >
                        {enrolledItemIds.has(currentQuizItem.id)
                          ? t("quiz.anki.inQueue")
                          : t("quiz.anki.addOne")}
                      </button>
                      {currentQuizItem.card_id && (
                        <button
                          type="button"
                          className="quiz-compact-btn"
                          onClick={() => {
                            setActiveCardId(currentQuizItem.card_id);
                            setDrawerOpen(true);
                          }}
                        >
                          {t("quiz.card.viewCard")}
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            ) : null
          ) : mode === "anki" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {stats && (
                <div className="row" style={{ gap: 10, flexWrap: "wrap", fontSize: 13 }}>
                  <span className="badge">{t("quiz.anki.dueLabel")}: {stats.due_count}</span>
                  <span className="badge">{t("quiz.anki.activeLabel")}: {stats.active_count}</span>
                  <span className="badge">{t("quiz.anki.retiredLabel")}: {stats.retired_count}</span>
                  {stats.enrolled_count < stats.total_items && (
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={ankiBusy}
                      onClick={() => void handleEnqueueItems(null)}
                    >
                      {t("quiz.anki.enrollWholeDeck")} ({stats.total_items - stats.enrolled_count})
                    </button>
                  )}
                </div>
              )}

              {!stats || stats.active_count === 0 ? (
                <div className="panel" style={{ padding: 24, display: "flex", flexDirection: "column", gap: 12, alignItems: "flex-start" }}>
                  <div className="muted">{t("quiz.anki.emptyQueue")}</div>
                  {items.length > 0 && (
                    <button
                      type="button"
                      className="primary quiz-action-btn"
                      disabled={ankiBusy}
                      onClick={() => void handleEnqueueItems(null)}
                    >
                      {t("quiz.anki.enrollWholeDeck")} ({items.length})
                    </button>
                  )}
                </div>
              ) : !currentDueEntry ? (
                <div className="panel" style={{ padding: 24 }}>
                  <div style={{ fontWeight: 600 }}>{t("quiz.anki.allDoneTitle")}</div>
                  <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                    {t("quiz.anki.allDoneDesc")}
                  </div>
                </div>
              ) : isMapDeck ? (
                <SvgMapPlayer
                  deck={deck}
                  mode="anki"
                  items={items}
                  enrolledItemIds={enrolledItemIds}
                  currentDueEntry={currentDueEntry}
                  ankiRevealed={ankiRevealed}
                  ankiBusy={ankiBusy}
                  onRevealAnki={() => setAnkiRevealed(true)}
                  onRateAnki={(rating) =>
                    void handleRateAnki(rating as 1 | 2 | 3 | 4)
                  }
                  onRetireAnki={() => void handleRetireAnki(currentDueEntry.item.id)}
                  onEnrollItem={(itemId) => void handleEnqueueItems([itemId])}
                  onOpenCard={handleOpenCard}
                  onRecordAttempt={handleRecordMapAttempt}
                  onItemsChanged={handleMapItemsChanged}
                  onUnlockCard={setMapCardUnlocked}
                />
              ) : (
                <div className="quiz-question-card">
                  <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {currentDueEntry.item.section_title || deck.title} · {currentDueEntry.review_card.state} · reps {currentDueEntry.review_card.reps}
                    </span>
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={ankiBusy}
                      onClick={() => void handleRetireAnki(currentDueEntry.item.id)}
                    >
                      {t("quiz.anki.retireBtn")}
                    </button>
                  </div>

                  <div className="quiz-prompt-text">{currentDueEntry.item.prompt}</div>

                  {currentDueEntry.item.asset_ref && (
                    <QuizAssetViewer
                      assetRef={currentDueEntry.item.asset_ref}
                      deckId={deck.id}
                      alt={currentDueEntry.item.prompt}
                    />
                  )}

                  {!ankiRevealed ? (
                    <div style={{ marginTop: 24 }}>
                      <button
                        type="button"
                        className="primary quiz-action-btn"
                        onClick={() => setAnkiRevealed(true)}
                      >
                        {t("quiz.anki.revealBtn")} (Space)
                      </button>
                    </div>
                  ) : (
                    <div style={{ marginTop: 20, display: "flex", flexDirection: "column", gap: 14 }}>
                      <div className="quiz-anki-answer-box">
                        <div style={{ fontSize: 20, fontWeight: 700 }}>
                          {currentDueEntry.item.answer_canonical}
                        </div>
                        {currentDueEntry.item.aliases.length > 0 && (
                          <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                            {t("quiz.player.aliasesLabel")}: {currentDueEntry.item.aliases.join(", ")}
                          </div>
                        )}
                        {typeof currentDueEntry.item.payload?.explanation === "string" &&
                          currentDueEntry.item.payload.explanation && (
                            <div style={{ fontSize: 13, marginTop: 8 }}>
                              {currentDueEntry.item.payload.explanation}
                            </div>
                          )}
                      </div>

                      {currentDueEntry.item.card_id && (
                        <div>
                          <button
                            type="button"
                            className="quiz-compact-btn"
                            onClick={() => {
                              setActiveCardId(currentDueEntry.item.card_id);
                              setDrawerOpen(true);
                            }}
                          >
                            {t("quiz.card.viewCard")}
                          </button>
                        </div>
                      )}

                      <div className="quiz-fsrs-rating-bar">
                        {(["again", "hard", "good", "easy"] as const).map((key, idx) => {
                          const preview = currentDueEntry.rating_previews[key];
                          return (
                            <button
                              key={key}
                              type="button"
                              disabled={ankiBusy}
                              className={`quiz-fsrs-btn quiz-fsrs-btn--${key}`}
                              onClick={() => void handleRateAnki(key)}
                            >
                              <span style={{ fontWeight: 600 }}>
                                {t(`quiz.anki.rate.${key}`)} ({idx + 1})
                              </span>
                              <span className="muted" style={{ fontSize: 12 }}>
                                {preview?.interval_label ?? ""}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : (
            /* Retired management tab */
            <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <h4 style={{ margin: 0 }}>{t("quiz.anki.retiredListTitle")}</h4>
              {!queueData || queueData.retired_cards.length === 0 ? (
                <div className="muted" style={{ fontSize: 13 }}>
                  {t("quiz.anki.retiredEmpty")}
                </div>
              ) : (
                queueData.retired_cards.map((entry) => (
                  <div key={entry.item.id} className="quiz-summary-row">
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>{entry.item.answer_canonical}</div>
                      <div className="muted" style={{ fontSize: 12.5 }}>
                        {entry.item.prompt} · reps {entry.review_card.reps} · S={entry.review_card.stability.toFixed(1)}d
                      </div>
                    </div>
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={ankiBusy}
                      onClick={() => void handleRestoreRetired(entry.item.id)}
                    >
                      {t("quiz.anki.restoreBtn")}
                    </button>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        <SideCardDrawer
          open={drawerOpen}
          locked={isCardLocked}
          cardId={activeCardId}
          deckId={deck.id}
          onClose={() => setDrawerOpen(false)}
        />
      </div>
    </div>
  );
};
