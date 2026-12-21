import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
  type QuizPlayModeId,
  type QuizReviewQueueResponse,
  type QuizToolSettings,
} from "../../api";
import { useI18n } from "../../i18n";
import { SideCardDrawer } from "./SideCardDrawer";
import { QuizAssetViewer } from "./components/QuizAssetViewer";
import {
  getAvailablePlayModes,
  resolveInitialPlayMode,
} from "./modes/registry";
import { SvgMapPlayer } from "./plugins/SvgMapPlayer";
import { TextRecallPlayer } from "./plugins/TextRecallPlayer";
import { VisualGridMatchPlayer } from "./plugins/VisualGridMatchPlayer";
import { VisualGridRecallPlayer } from "./plugins/VisualGridRecallPlayer";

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

const DEFAULT_QUIZ_SETTINGS: QuizToolSettings = {
  default_shuffle: true,
  auto_advance_on_locate_correct: true,
  default_visual_play_mode: "sequential_card",
};

function shuffleArray<T>(arr: T[]): T[] {
  const copy = [...arr];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

function formatDuration(sec: number): string {
  const clamped = Math.max(0, Math.floor(sec));
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export const QuizPlayerView: React.FC<QuizPlayerViewProps> = ({
  deck,
  initialMode,
  onBack,
  onDeckStatsChanged,
}) => {
  const { t } = useI18n();
  const [activeDeck, setActiveDeck] = useState<QuizDeckSummary>(deck);
  const [mode, setMode] = useState<QuizPlayerMode>(initialMode);
  const [playStyle, setPlayStyle] = useState<QuizPlayModeId>("sequential_card");
  const [items, setItems] = useState<QuizItemRecord[]>([]);
  const [dimensions, setDimensions] = useState<QuizDimensionSpec[]>(
    deck.dimensions || []
  );
  const [activeDimensionKey, setActiveDimensionKey] = useState<string>("");
  const [quizSettings, setQuizSettings] = useState<QuizToolSettings>(
    DEFAULT_QUIZ_SETTINGS
  );
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [feedbackMsg, setFeedbackMsg] = useState("");

  // Side card drawer state (strictly anti-spoiler)
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [activeCardId, setActiveCardId] = useState("");
  const [mapCardUnlocked, setMapCardUnlocked] = useState(false);
  const [gridCardUnlocked, setGridCardUnlocked] = useState(false);

  const isMapDeck = activeDeck.question_type === "svg_map_click";
  const availablePlayModes = useMemo(
    () => getAvailablePlayModes(activeDeck, items),
    [activeDeck, items]
  );
  const hasMultiplePlayModes = availablePlayModes.length > 1;

  // Normal Quiz mode state
  const [shuffleOrder, setShuffleOrder] = useState<boolean>(
    DEFAULT_QUIZ_SETTINGS.default_shuffle
  );
  const [roundItems, setRoundItems] = useState<QuizItemRecord[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [currentResult, setCurrentResult] =
    useState<QuizAnswerCheckResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [roundRecords, setRoundRecords] = useState<RoundRecord[]>([]);
  const [roundFinished, setRoundFinished] = useState(false);
  const [enrolledItemIds, setEnrolledItemIds] = useState<Set<string>>(new Set());

  // F5: Lazy timer (starts only on first submitted answer, whether right or wrong)
  const roundStartRef = useRef<number | null>(null);
  const [timerRunning, setTimerRunning] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);

  // Anki / FSRS-5 mode state
  const [queueData, setQueueData] = useState<QuizReviewQueueResponse | null>(null);
  const [ankiRevealed, setAnkiRevealed] = useState(false);
  const [ankiBusy, setAnkiBusy] = useState(false);

  useEffect(() => {
    setActiveDeck(deck);
    if (deck.dimensions && deck.dimensions.length > 0) {
      setDimensions(deck.dimensions);
    }
  }, [deck]);

  const startTimerIfNeeded = useCallback(() => {
    if (roundStartRef.current === null) {
      roundStartRef.current = Date.now();
      setTimerRunning(true);
    }
  }, []);

  const resetTimer = useCallback(() => {
    roundStartRef.current = null;
    setTimerRunning(false);
    setElapsedSec(0);
  }, []);

  const stopTimer = useCallback(() => {
    if (roundStartRef.current !== null) {
      setElapsedSec(Math.floor((Date.now() - roundStartRef.current) / 1000));
    }
    setTimerRunning(false);
  }, []);

  useEffect(() => {
    if (!timerRunning || mode !== "quiz" || isMapDeck) return;
    if (playStyle === "sequential_card" && roundFinished) return;
    const timer = window.setInterval(() => {
      if (roundStartRef.current !== null) {
        setElapsedSec(Math.floor((Date.now() - roundStartRef.current) / 1000));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [timerRunning, mode, isMapDeck, playStyle, roundFinished]);

  const syncDimensions = useCallback((nextDims: QuizDimensionSpec[]) => {
    setDimensions(nextDims);
    setActiveDimensionKey((prev) => {
      if (nextDims.length === 0) return "";
      if (prev && nextDims.some((d) => d.key === prev)) return prev;
      return nextDims[0].key;
    });
  }, []);

  const loadDeckItems = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setErrorMsg("");
      try {
        const [res, settingsRes, deckRes] = await Promise.all([
          api.listQuizDeckItems(deck.id),
          silent
            ? Promise.resolve(null)
            : api.getQuizSettings().catch(() => DEFAULT_QUIZ_SETTINGS),
          api.getQuizDeck(deck.id).catch(() => null),
        ]);

        const effectiveDeck = deckRes || activeDeck;
        if (deckRes) {
          setActiveDeck(deckRes);
        }

        const effectiveSettings = settingsRes || quizSettings;
        if (settingsRes) {
          setQuizSettings(settingsRes);
          setShuffleOrder(settingsRes.default_shuffle);
        }

        setItems(res.items);
        const enrolled = new Set<string>();
        for (const it of res.items) {
          if (it.review_card && it.review_card.status === "active") {
            enrolled.add(it.id);
          }
        }
        setEnrolledItemIds(enrolled);

        const nextDims =
          (Array.isArray(res.dimensions) && res.dimensions) ||
          deckRes?.dimensions ||
          deck.dimensions ||
          [];
        syncDimensions(nextDims);

        if (!silent) {
          setPlayStyle(
            resolveInitialPlayMode(effectiveDeck, res.items, effectiveSettings)
          );
          setRoundItems(
            effectiveSettings.default_shuffle
              ? shuffleArray(res.items)
              : res.items
          );
          setCurrentIndex(0);
          setCurrentResult(null);
          setRoundRecords([]);
          setRoundFinished(false);
          resetTimer();
          setGridCardUnlocked(false);
        } else {
          // Silently update existing round items without wiping active progress
          const byId = new Map<string, QuizItemRecord>();
          for (const it of res.items) byId.set(it.id, it);
          setRoundItems((prev) => {
            if (prev.length === 0) {
              return shuffleOrder ? shuffleArray(res.items) : res.items;
            }
            const updated = prev
              .map((it) => byId.get(it.id))
              .filter((it): it is QuizItemRecord => Boolean(it));
            const seen = new Set(updated.map((it) => it.id));
            for (const it of res.items) {
              if (!seen.has(it.id)) updated.push(it);
            }
            return updated;
          });
        }
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [deck.id, deck.dimensions, quizSettings, resetTimer, shuffleOrder, syncDimensions]
  );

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

  // Initial load for this deck (avoid re-running when shuffleOrder changes)
  const initialLoadRef = useRef<string>("");
  useEffect(() => {
    if (initialLoadRef.current === deck.id) return;
    initialLoadRef.current = deck.id;
    setPlayStyle("sequential_card");
    setMapCardUnlocked(false);
    setGridCardUnlocked(false);
    void loadDeckItems(false);
    void loadReviewQueue();
  }, [deck.id, loadDeckItems, loadReviewQueue]);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  // Reset playStyle if current playStyle is no longer available for this deck
  useEffect(() => {
    if (
      availablePlayModes.length > 0 &&
      !availablePlayModes.some((m) => m.id === playStyle)
    ) {
      setPlayStyle(availablePlayModes[0].id);
    }
  }, [playStyle, availablePlayModes]);

  // N5: Listen for workspace mutation events targeting this quiz deck
  useEffect(() => {
    const onWorkspaceMutated = (e: Event) => {
      const detail = (e as CustomEvent<{ moduleType?: string; workspaceId?: string }>)
        .detail;
      if (detail?.moduleType === "quiz" && detail?.workspaceId === deck.id) {
        void loadDeckItems(true);
        void loadReviewQueue();
        onDeckStatsChanged();
      }
    };
    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    return () => {
      window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
    };
  }, [deck.id, loadDeckItems, loadReviewQueue, onDeckStatsChanged]);

  const currentQuizItem = roundItems[currentIndex] || null;
  const currentDueEntry = queueData?.due_cards[0] || null;
  const activeDimensionSpec = useMemo(
    () => dimensions.find((d) => d.key === activeDimensionKey) || null,
    [dimensions, activeDimensionKey]
  );

  // Anti-spoiler lock: locked until current Quiz item is answered/revealed OR current Anki card is revealed
  const isCardLocked = useMemo(() => {
    if (mode === "quiz") {
      if (isMapDeck) return !mapCardUnlocked;
      if (playStyle === "visual_grid_match" || playStyle === "visual_grid_recall") {
        return !gridCardUnlocked;
      }
      if (roundFinished) return false;
      return currentResult === null;
    }
    if (mode === "anki") {
      if (!currentDueEntry) return false;
      return !ankiRevealed;
    }
    return false;
  }, [
    isMapDeck,
    mapCardUnlocked,
    playStyle,
    gridCardUnlocked,
    mode,
    roundFinished,
    currentResult,
    currentDueEntry,
    ankiRevealed,
  ]);

  // Sync activeCardId when switching current item
  useEffect(() => {
    if (
      mode === "quiz" &&
      !isMapDeck &&
      playStyle === "sequential_card" &&
      !roundFinished &&
      currentQuizItem
    ) {
      setActiveCardId(currentQuizItem.card_id || "");
    } else if (mode === "anki" && currentDueEntry) {
      setActiveCardId(currentDueEntry.item.card_id || "");
    }
  }, [mode, isMapDeck, playStyle, roundFinished, currentQuizItem, currentDueEntry]);

  const handleStartNewRound = (nextShuffle: boolean) => {
    setShuffleOrder(nextShuffle);
    setRoundItems(nextShuffle ? shuffleArray(items) : items);
    setCurrentIndex(0);
    setCurrentResult(null);
    setRoundRecords([]);
    setRoundFinished(false);
    resetTimer();
    setFeedbackMsg("");
  };

  const handleSwitchPlayStyle = (nextStyle: QuizPlayModeId) => {
    if (nextStyle === playStyle) return;
    setPlayStyle(nextStyle);
    setGridCardUnlocked(false);
    setCurrentResult(null);
    setRoundFinished(false);
    resetTimer();
  };

  const handleSubmitQuizAnswer = async (userInput: string) => {
    if (!currentQuizItem) return;
    startTimerIfNeeded();
    setSubmitting(true);
    setErrorMsg("");
    try {
      const res = await api.checkQuizAnswer(
        deck.id,
        currentQuizItem.id,
        userInput,
        activeDimensionKey || undefined
      );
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
    stopTimer();
    const correctCount = roundRecords.filter((r) => r.result.correct).length;
    const durationSec =
      roundStartRef.current !== null
        ? Math.max(0.1, (Date.now() - roundStartRef.current) / 1000)
        : 0.1;
    try {
      await api.createQuizAttempt(deck.id, {
        mode: shuffleOrder ? "quiz_shuffle" : "quiz",
        score: correctCount,
        total: roundItems.length,
        duration_sec: Math.round(durationSec * 10) / 10,
        detail: {
          dimension_key: activeDimensionKey || null,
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

  const handleRecordGridAttempt = useCallback(
    async (score: number, total: number, detail: Record<string, unknown>) => {
      stopTimer();
      const durationSec =
        roundStartRef.current !== null
          ? Math.max(0.1, (Date.now() - roundStartRef.current) / 1000)
          : 0.1;
      try {
        await api.createQuizAttempt(deck.id, {
          mode: String(detail.sub_mode || playStyle),
          score,
          total,
          duration_sec: Math.round(durationSec * 10) / 10,
          detail,
        });
        onDeckStatsChanged();
      } catch {
        // Non-blocking: round summary still displays
      }
    },
    [deck.id, onDeckStatsChanged, playStyle, stopTimer]
  );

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
    setGridCardUnlocked(true);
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
          <strong
            style={{
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
              color: "var(--text-primary)",
            }}
          >
            {activeDeck.title}
          </strong>
          <span className="badge">{activeDeck.question_type}</span>
          {mode === "quiz" && !isMapDeck && (
            <span
              className="badge"
              style={{ fontVariantNumeric: "tabular-nums" }}
              title={t("quiz.player.timerLabel")}
            >
              {formatDuration(elapsedSec)}
            </span>
          )}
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

      {/* Multi-dimension switcher & declarative PlayMode segmented bar */}
      {mode === "quiz" && !isMapDeck && (dimensions.length > 0 || hasMultiplePlayModes) && (
        <div className="quiz-dimension-bar">
          {dimensions.length > 0 && (
            <div className="row" style={{ gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <span className="muted">{t("quiz.player.dimensionLabel")}:</span>
              <div className="quiz-segmented-bar">
                {dimensions.map((dim) => (
                  <button
                    key={dim.key}
                    type="button"
                    className={activeDimensionKey === dim.key ? "active" : ""}
                    onClick={() => setActiveDimensionKey(dim.key)}
                  >
                    {dim.label || dim.key}
                  </button>
                ))}
              </div>
            </div>
          )}

          {hasMultiplePlayModes && (
            <div className="quiz-segmented-bar" style={{ marginLeft: "auto" }}>
              {availablePlayModes.map((pm) => (
                <button
                  key={pm.id}
                  type="button"
                  className={playStyle === pm.id ? "active" : ""}
                  onClick={() => handleSwitchPlayStyle(pm.id)}
                >
                  {t(pm.labelKey)}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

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
                deck={activeDeck}
                mode="quiz"
                items={items}
                enrolledItemIds={enrolledItemIds}
                defaultShuffle={quizSettings.default_shuffle}
                autoAdvanceOnLocateCorrect={
                  quizSettings.auto_advance_on_locate_correct
                }
                onEnrollItem={(itemId) => void handleEnqueueItems([itemId])}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordMapAttempt}
                onItemsChanged={handleMapItemsChanged}
                onUnlockCard={setMapCardUnlocked}
              />
            ) : playStyle === "visual_grid_match" && hasMultiplePlayModes ? (
              <VisualGridMatchPlayer
                deckId={deck.id}
                items={items}
                shuffle={shuffleOrder}
                activeDimensionKey={activeDimensionKey || undefined}
                activeDimensionLabel={activeDimensionSpec?.label || undefined}
                elapsedSec={elapsedSec}
                enrolledItemIds={enrolledItemIds}
                ankiBusy={ankiBusy}
                onFirstAnswer={startTimerIfNeeded}
                onResetRound={resetTimer}
                onToggleShuffle={() => setShuffleOrder((v) => !v)}
                onEnrollItems={(ids) => void handleEnqueueItems(ids)}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordGridAttempt}
              />
            ) : playStyle === "visual_grid_recall" && hasMultiplePlayModes ? (
              <VisualGridRecallPlayer
                deckId={deck.id}
                items={items}
                shuffle={shuffleOrder}
                activeDimensionKey={activeDimensionKey || undefined}
                activeDimensionLabel={activeDimensionSpec?.label || undefined}
                elapsedSec={elapsedSec}
                enrolledItemIds={enrolledItemIds}
                ankiBusy={ankiBusy}
                onFirstAnswer={startTimerIfNeeded}
                onResetRound={resetTimer}
                onToggleShuffle={() => setShuffleOrder((v) => !v)}
                onEnrollItems={(ids) => void handleEnqueueItems(ids)}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordGridAttempt}
              />
            ) : roundFinished ? (
              <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div
                  className="row"
                  style={{
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <div>
                    <h3 style={{ margin: 0 }}>{t("quiz.player.roundSummary")}</h3>
                    <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                      {t("quiz.player.scoreLabel")}:{" "}
                      <strong>
                        {correctCount} / {roundItems.length}
                      </strong>{" "}
                      (
                      {roundItems.length > 0
                        ? Math.round((correctCount / roundItems.length) * 100)
                        : 0}
                      %) · {t("quiz.player.timerLabel")}:{" "}
                      <span style={{ fontVariantNumeric: "tabular-nums" }}>
                        {formatDuration(elapsedSec)}
                      </span>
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
                              {t("quiz.player.canonicalAnswer")}:{" "}
                              <strong>{result.expected_canonical}</strong>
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
                <div className="quiz-player-status-bar">
                  <div className="row" style={{ gap: 12, alignItems: "center" }}>
                    <span style={{ fontWeight: 600 }}>
                      {currentIndex + 1} / {roundItems.length}
                    </span>
                    <span className="muted">
                      {t("quiz.player.scoreLabel")}: {correctCount}
                    </span>
                    <span
                      className="muted"
                      style={{ fontVariantNumeric: "tabular-nums" }}
                    >
                      {formatDuration(elapsedSec)}
                    </span>
                  </div>
                  <div className="row" style={{ gap: 8 }}>
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      onClick={() => handleStartNewRound(!shuffleOrder)}
                    >
                      {shuffleOrder
                        ? t("quiz.player.orderShuffle")
                        : t("quiz.player.orderSequential")}
                    </button>
                  </div>
                </div>

                <TextRecallPlayer
                  deckId={deck.id}
                  item={currentQuizItem}
                  dimensionLabel={activeDimensionSpec?.label || undefined}
                  result={currentResult}
                  submitting={submitting}
                  onSubmitAnswer={(val) => void handleSubmitQuizAnswer(val)}
                  onNext={() => void handleNextQuizItem()}
                  isLast={currentIndex + 1 >= roundItems.length}
                />

                {currentResult && (
                  <div
                    className="row"
                    style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}
                  >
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
                <div
                  className="row"
                  style={{ gap: 10, flexWrap: "wrap", fontSize: 13 }}
                >
                  <span className="badge">
                    {t("quiz.anki.dueLabel")}: {stats.due_count}
                  </span>
                  <span className="badge">
                    {t("quiz.anki.activeLabel")}: {stats.active_count}
                  </span>
                  <span className="badge">
                    {t("quiz.anki.retiredLabel")}: {stats.retired_count}
                  </span>
                  {stats.enrolled_count < stats.total_items && (
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={ankiBusy}
                      onClick={() => void handleEnqueueItems(null)}
                    >
                      {t("quiz.anki.enrollWholeDeck")} (
                      {stats.total_items - stats.enrolled_count})
                    </button>
                  )}
                </div>
              )}

              {!stats || stats.active_count === 0 ? (
                <div
                  className="panel"
                  style={{
                    padding: 24,
                    display: "flex",
                    flexDirection: "column",
                    gap: 12,
                    alignItems: "flex-start",
                  }}
                >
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
                  deck={activeDeck}
                  mode="anki"
                  items={items}
                  enrolledItemIds={enrolledItemIds}
                  currentDueEntry={currentDueEntry}
                  ankiRevealed={ankiRevealed}
                  ankiBusy={ankiBusy}
                  defaultShuffle={quizSettings.default_shuffle}
                  autoAdvanceOnLocateCorrect={
                    quizSettings.auto_advance_on_locate_correct
                  }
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
                  <div
                    className="row"
                    style={{
                      justifyContent: "space-between",
                      alignItems: "center",
                      marginBottom: 8,
                    }}
                  >
                    <span className="muted" style={{ fontSize: 12 }}>
                      {currentDueEntry.item.section_title || activeDeck.title} ·{" "}
                      {currentDueEntry.review_card.state} · reps{" "}
                      {currentDueEntry.review_card.reps}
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

                  <div className="quiz-prompt-text">
                    {currentDueEntry.item.prompt}
                  </div>

                  {Boolean(
                    currentDueEntry.item.asset_ref ||
                      (currentDueEntry.item.payload &&
                        (currentDueEntry.item.payload.chem ||
                          currentDueEntry.item.payload.smiles))
                  ) && (
                    <QuizAssetViewer
                      assetRef={currentDueEntry.item.asset_ref}
                      payload={currentDueEntry.item.payload}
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
                    <div
                      style={{
                        marginTop: 20,
                        display: "flex",
                        flexDirection: "column",
                        gap: 14,
                      }}
                    >
                      <div className="quiz-anki-answer-box">
                        <div style={{ fontSize: 20, fontWeight: 700 }}>
                          {currentDueEntry.item.answer_canonical}
                        </div>
                        {currentDueEntry.item.aliases.length > 0 && (
                          <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                            {t("quiz.player.aliasesLabel")}:{" "}
                            {currentDueEntry.item.aliases.join(", ")}
                          </div>
                        )}
                        {typeof currentDueEntry.item.payload?.explanation ===
                          "string" &&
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
                        {(["again", "hard", "good", "easy"] as const).map(
                          (key, idx) => {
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
                          }
                        )}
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
                      <div style={{ fontWeight: 600 }}>
                        {entry.item.answer_canonical}
                      </div>
                      <div className="muted" style={{ fontSize: 12.5 }}>
                        {entry.item.prompt} · reps {entry.review_card.reps} · S=
                        {entry.review_card.stability.toFixed(1)}d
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
