import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  quizApi,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
  type QuizPlayModeId,
  type QuizToolSettings,
} from "./api";
import { PageHeader } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import {
  loadAppSettings,
  type QuizShortcutSettings,
} from "../../settings/appSettings";
import { notifyQuizMutated } from "./quizEvents";
import { pauseReviewWithUndo } from "./quizUndo";
import { SideCardDrawer } from "./SideCardDrawer";
import { QuizManagerView } from "./components/QuizManagerView";
import {
  getAvailablePlayModes,
  isFlashOnly,
  resolveInitialPlayMode,
} from "./modes/registry";
import { FlashCardPlayer } from "./plugins/FlashCardPlayer";
import { ListFillPlayer } from "./plugins/ListFillPlayer";
import { SvgMapPlayer } from "./plugins/SvgMapPlayer";
import { TextRecallPlayer } from "./plugins/TextRecallPlayer";
import { VisualGridMatchPlayer } from "./plugins/VisualGridMatchPlayer";
import { VisualGridRecallPlayer } from "./plugins/VisualGridRecallPlayer";
import "./quiz.css";
import "./quizPlayer.css";
import {
  resolveDeckTitle,
  resolveDimensionLabel,
  resolveItemPrompt,
} from "./utils/quizI18n";
import { pickDimension, rememberDimension } from "./utils/quizDimensions";
import { getDeckKind, QUIZ_KIND_LABEL_KEYS } from "./utils/quizKind";

export type QuizPlayerMode = "quiz" | "manage";

interface QuizPlayerViewProps {
  deck: QuizDeckSummary;
  initialMode: QuizPlayerMode;
  /** The question to scroll to when the manage view opens. */
  focusItemId?: string;
  /** A review module is switched on, so questions can be added to it. */
  reviewAvailable: boolean;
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
  sequential_max_retries: 3,
  allow_fuzzy_spelling: true,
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
  focusItemId,
  reviewAvailable,
  onBack,
  onDeckStatsChanged,
}) => {
  const { lang, t } = useI18n();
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
  const [shortcuts, setShortcuts] = useState<QuizShortcutSettings>(
    () => loadAppSettings().quizShortcuts
  );
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [feedbackMsg, setFeedbackMsg] = useState("");

  // Side card drawer state (strictly anti-spoiler)
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [activeCardId, setActiveCardId] = useState("");
  const [mapCardUnlocked, setMapCardUnlocked] = useState(false);
  const [gridCardUnlocked, setGridCardUnlocked] = useState(false);
  const [gridRecallFinished, setGridRecallFinished] = useState(false);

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
  const [currentWrongAttempts, setCurrentWrongAttempts] = useState(0);
  const [lastWrongResult, setLastWrongResult] =
    useState<QuizAnswerCheckResult | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [roundRecords, setRoundRecords] = useState<RoundRecord[]>([]);
  const [roundFinished, setRoundFinished] = useState(false);

  // F5: Lazy timer (starts only on first submitted answer, whether right or wrong)
  const roundStartRef = useRef<number | null>(null);
  const [timerRunning, setTimerRunning] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);

  const [reviewBusy, setReviewBusy] = useState(false);
  const reviewingIds = useMemo(
    () => new Set(items.filter((it) => it.review?.status === "active").map((it) => it.id)),
    [items]
  );

  // Keep quiz shortcuts in sync with global AppSettings updates
  useEffect(() => {
    const syncShortcuts = () => {
      setShortcuts(loadAppSettings().quizShortcuts);
    };
    window.addEventListener("storage", syncShortcuts);
    window.addEventListener("heron:settings-updated", syncShortcuts);
    return () => {
      window.removeEventListener("storage", syncShortcuts);
      window.removeEventListener("heron:settings-updated", syncShortcuts);
    };
  }, []);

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

  // A new round of the list also forgets which card it had opened.
  const resetRound = useCallback(() => {
    resetTimer();
    setGridCardUnlocked(false);
  }, [resetTimer]);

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

  const syncDimensions = useCallback(
    (nextDims: QuizDimensionSpec[]) => {
      setDimensions(nextDims);
      setActiveDimensionKey((prev) => {
        if (prev && nextDims.some((d) => d.key === prev)) return prev;
        return pickDimension(deck.id, nextDims, lang);
      });
    },
    [deck.id, lang]
  );

  const loadDeckItems = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setErrorMsg("");
      try {
        const [res, settingsRes, deckRes] = await Promise.all([
          quizApi.listQuizDeckItems(deck.id),
          silent
            ? Promise.resolve(null)
            : quizApi.getQuizSettings().catch(() => DEFAULT_QUIZ_SETTINGS),
          quizApi.getQuizDeck(deck.id).catch(() => null),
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
          setCurrentWrongAttempts(0);
          setLastWrongResult(null);
          setRoundRecords([]);
          setRoundFinished(false);
          resetTimer();
          setGridCardUnlocked(false);
          setGridRecallFinished(false);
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

  // Initial load for this deck (avoid re-running when shuffleOrder changes)
  const initialLoadRef = useRef<string>("");
  useEffect(() => {
    if (initialLoadRef.current === deck.id) return;
    initialLoadRef.current = deck.id;
    setActiveDimensionKey("");
    setPlayStyle("sequential_card");
    setMapCardUnlocked(false);
    setGridCardUnlocked(false);
    setGridRecallFinished(false);
    void loadDeckItems(false);
  }, [deck.id, loadDeckItems]);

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
        onDeckStatsChanged();
      }
    };
    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    return () => {
      window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
    };
  }, [deck.id, loadDeckItems, onDeckStatsChanged]);

  const currentQuizItem = roundItems[currentIndex] || null;
  const activeDimensionSpec = useMemo(
    () => dimensions.find((d) => d.key === activeDimensionKey) || null,
    [dimensions, activeDimensionKey]
  );
  const localizedDeckTitle = useMemo(
    () => resolveDeckTitle(activeDeck, lang),
    [activeDeck, lang]
  );
  const localizedActiveDimensionLabel = useMemo(
    () =>
      activeDimensionSpec
        ? resolveDimensionLabel(activeDimensionSpec, activeDeck.meta, lang)
        : undefined,
    [activeDimensionSpec, activeDeck.meta, lang]
  );
  const maxSequentialRetries = quizSettings.sequential_max_retries ?? 3;

  // Anti-spoiler lock: locked until the current item is answered or revealed
  const isCardLocked = useMemo(() => {
    if (mode === "quiz") {
      if (isMapDeck) return !mapCardUnlocked;
      if (playStyle === "visual_grid_recall") {
        if (gridRecallFinished) return false;
        return !gridCardUnlocked;
      }
      // These only offer a card for an answer that is already on screen.
      if (playStyle === "visual_grid_match" || playStyle === "list_fill" || playStyle === "flash") {
        return !gridCardUnlocked;
      }
      if (roundFinished) return false;
      return currentResult === null;
    }
    return false;
  }, [
    isMapDeck,
    mapCardUnlocked,
    playStyle,
    gridRecallFinished,
    gridCardUnlocked,
    mode,
    roundFinished,
    currentResult,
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
    }
  }, [mode, isMapDeck, playStyle, roundFinished, currentQuizItem]);

  const handleStartNewRound = (nextShuffle: boolean) => {
    setShuffleOrder(nextShuffle);
    setRoundItems(nextShuffle ? shuffleArray(items) : items);
    setCurrentIndex(0);
    setCurrentResult(null);
    setCurrentWrongAttempts(0);
    setLastWrongResult(null);
    setRoundRecords([]);
    setRoundFinished(false);
    resetTimer();
    setFeedbackMsg("");
  };

  const handleSwitchPlayStyle = (nextStyle: QuizPlayModeId) => {
    if (nextStyle === playStyle) return;
    setPlayStyle(nextStyle);
    setGridCardUnlocked(false);
    setGridRecallFinished(false);
    setCurrentResult(null);
    setCurrentWrongAttempts(0);
    setLastWrongResult(null);
    setRoundFinished(false);
    resetTimer();
  };

  const handleSubmitQuizAnswer = async (userInput: string) => {
    if (!currentQuizItem || currentResult) return;
    startTimerIfNeeded();
    setSubmitting(true);
    setErrorMsg("");
    try {
      const res = await quizApi.checkQuizAnswer(
        deck.id,
        currentQuizItem.id,
        userInput,
        activeDimensionKey || undefined
      );
      if (res.correct) {
        setCurrentResult(res);
        setRoundRecords((prev) => [...prev, { item: currentQuizItem, result: res }]);
        if (res.card_id) {
          setActiveCardId(res.card_id);
        }
      } else {
        const nextWrong = currentWrongAttempts + 1;
        setCurrentWrongAttempts(nextWrong);
        setLastWrongResult(res);
        if (maxSequentialRetries > 0 && nextWrong >= maxSequentialRetries) {
          setCurrentResult(res);
          setRoundRecords((prev) => [...prev, { item: currentQuizItem, result: res }]);
          if (res.card_id) {
            setActiveCardId(res.card_id);
          }
        }
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevealQuizAnswer = async () => {
    if (!currentQuizItem || currentResult || submitting) return;
    startTimerIfNeeded();
    setErrorMsg("");
    if (lastWrongResult && lastWrongResult.item_id === currentQuizItem.id) {
      const revealed: QuizAnswerCheckResult = { ...lastWrongResult, correct: false };
      setCurrentResult(revealed);
      setRoundRecords((prev) => [...prev, { item: currentQuizItem, result: revealed }]);
      if (revealed.card_id) {
        setActiveCardId(revealed.card_id);
      }
      return;
    }

    setSubmitting(true);
    try {
      const res = await quizApi.checkQuizAnswer(
        deck.id,
        currentQuizItem.id,
        "",
        activeDimensionKey || undefined
      );
      const revealed: QuizAnswerCheckResult = { ...res, correct: false };
      setCurrentResult(revealed);
      setRoundRecords((prev) => [...prev, { item: currentQuizItem, result: revealed }]);
      if (revealed.card_id) {
        setActiveCardId(revealed.card_id);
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
      setCurrentWrongAttempts(0);
      setLastWrongResult(null);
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
      await quizApi.createQuizAttempt(deck.id, {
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
      if (detail.sub_mode === "visual_grid_recall") {
        setGridRecallFinished(true);
        setGridCardUnlocked(true);
      }
      const durationSec =
        roundStartRef.current !== null
          ? Math.max(0.1, (Date.now() - roundStartRef.current) / 1000)
          : 0.1;
      try {
        await quizApi.createQuizAttempt(deck.id, {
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

  /** Adds, pauses or resumes; without ids the whole deck is meant. */
  const handleChangeReview = async (
    action: "add" | "pause" | "resume",
    itemIds?: string[]
  ) => {
    if (itemIds && itemIds.length === 0) return;
    setReviewBusy(true);
    setErrorMsg("");
    setFeedbackMsg("");
    const target = itemIds ? { item_ids: itemIds } : { deck_ids: [deck.id] };
    try {
      if (action === "pause") {
        await pauseReviewWithUndo(t, `quiz-pause:${deck.id}`, target);
      } else {
        const res = await quizApi.changeQuizReview(action, target);
        const changed = res.changed.length;
        setFeedbackMsg(
          changed > 0
            ? t("quiz.review.addedCount", { count: changed })
            : t("quiz.review.alreadyAdded")
        );
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      notifyQuizMutated(deck.id);
      setReviewBusy(false);
    }
  };
  const flashOnly = isFlashOnly(activeDeck);
  const addToReview = reviewAvailable && !flashOnly
    ? (itemIds: string[]) => void handleChangeReview("add", itemIds)
    : undefined;

  const handleRecordMapAttempt = useCallback(
    async (
      score: number,
      total: number,
      durationSec: number,
      detail: Record<string, unknown>
    ) => {
      await quizApi.createQuizAttempt(deck.id, {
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

  const handleGridActiveCardChange = useCallback(
    (cardId: string, unlocked: boolean) => {
      if (!unlocked) {
        setGridCardUnlocked(false);
        setGridRecallFinished(false);
        if (!cardId) {
          setActiveCardId("");
        }
        return;
      }
      if (cardId) {
        setActiveCardId(cardId);
      }
      setGridCardUnlocked(true);
    },
    []
  );

  const handleItemsChanged = useCallback(() => {
    void loadDeckItems(true);
    onDeckStatsChanged();
  }, [loadDeckItems, onDeckStatsChanged]);

  const wrongRecords = roundRecords.filter((r) => !r.result.correct);
  const correctCount = roundRecords.filter((r) => r.result.correct).length;

  return (
    <div className="quiz-player-shell">
      <PageHeader
        title={localizedDeckTitle}
        meta={[t(QUIZ_KIND_LABEL_KEYS[getDeckKind(activeDeck)])]}
        back={{ label: t("quiz.player.backToHub"), onClick: onBack }}
        actions={
          <>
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
                className={mode === "manage" ? "active" : ""}
                onClick={() => setMode("manage")}
              >
                {t("quiz.mode.manage")}
              </button>
            </div>
            {reviewAvailable && !flashOnly && items.length > reviewingIds.size && (
              <button
                type="button"
                disabled={reviewBusy}
                onClick={() => void handleChangeReview("add")}
              >
                {t("quiz.review.addDeck")} ({items.length - reviewingIds.size})
              </button>
            )}
            {reviewAvailable && reviewingIds.size > 0 && (
              <button
                type="button"
                disabled={reviewBusy}
                onClick={() => void handleChangeReview("pause")}
              >
                {t("quiz.review.pauseDeck")} ({reviewingIds.size})
              </button>
            )}
            {!flashOnly && (
              <button type="button" onClick={() => setDrawerOpen((v) => !v)}>
                {drawerOpen ? t("quiz.card.hideDrawer") : t("quiz.card.openDrawer")}
              </button>
            )}
          </>
        }
      />

      <div className="panel quiz-player-body">
      {/* Multi-dimension switcher & declarative PlayMode segmented bar */}
      {!isMapDeck &&
        (dimensions.length > 0 || (mode === "quiz" && hasMultiplePlayModes)) && (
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
                      onClick={() => {
                        rememberDimension(deck.id, dim.key);
                        setActiveDimensionKey(dim.key);
                      }}
                    >
                      {resolveDimensionLabel(dim, activeDeck.meta, lang)}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {mode === "quiz" && hasMultiplePlayModes && (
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
              <div className="muted">{t("quiz.player.noItems")}</div>
            ) : isMapDeck ? (
              <SvgMapPlayer
                deck={activeDeck}
                mode="quiz"
                items={items}
                enrolledItemIds={reviewingIds}
                defaultShuffle={quizSettings.default_shuffle}
                autoAdvanceOnLocateCorrect={
                  quizSettings.auto_advance_on_locate_correct
                }
                enrollBusy={reviewBusy}
                onEnrollItem={addToReview && ((itemId) => addToReview([itemId]))}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordMapAttempt}
                onItemsChanged={handleItemsChanged}
                onUnlockCard={setMapCardUnlocked}
              />
            ) : playStyle === "flash" ? (
              <FlashCardPlayer
                key={deck.id}
                deckId={deck.id}
                items={items}
                shortcuts={shortcuts}
                onActiveCardChange={handleGridActiveCardChange}
              />
            ) : playStyle === "list_fill" ? (
              <ListFillPlayer
                deckId={deck.id}
                items={items}
                shuffle={shuffleOrder}
                activeDimensionKey={activeDimensionKey || undefined}
                elapsedSec={elapsedSec}
                enrolledItemIds={reviewingIds}
                enrollBusy={reviewBusy}
                onFirstAnswer={startTimerIfNeeded}
                onResetRound={resetRound}
                onToggleShuffle={() => setShuffleOrder((v) => !v)}
                onEnrollItems={addToReview}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordGridAttempt}
              />
            ) : playStyle === "visual_grid_match" ? (
              <VisualGridMatchPlayer
                deckId={deck.id}
                items={items}
                shuffle={shuffleOrder}
                activeDimensionKey={activeDimensionKey || undefined}
                activeDimensionLabel={localizedActiveDimensionLabel}
                elapsedSec={elapsedSec}
                enrolledItemIds={reviewingIds}
                enrollBusy={reviewBusy}
                onFirstAnswer={startTimerIfNeeded}
                onResetRound={resetTimer}
                onToggleShuffle={() => setShuffleOrder((v) => !v)}
                onEnrollItems={addToReview}
                onOpenCard={handleOpenCard}
                onRecordAttempt={handleRecordGridAttempt}
              />
            ) : playStyle === "visual_grid_recall" ? (
              <VisualGridRecallPlayer
                deckId={deck.id}
                items={items}
                shuffle={shuffleOrder}
                activeDimensionKey={activeDimensionKey || undefined}
                activeDimensionLabel={localizedActiveDimensionLabel}
                elapsedSec={elapsedSec}
                enrolledItemIds={reviewingIds}
                enrollBusy={reviewBusy}
                onFirstAnswer={startTimerIfNeeded}
                onResetRound={resetTimer}
                onToggleShuffle={() => setShuffleOrder((v) => !v)}
                onEnrollItems={addToReview}
                onOpenCard={handleOpenCard}
                onActiveCardChange={handleGridActiveCardChange}
                onRecordAttempt={handleRecordGridAttempt}
              />
            ) : roundFinished ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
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
                    {addToReview && wrongRecords.length > 0 && (
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        disabled={reviewBusy}
                        onClick={() => addToReview(wrongRecords.map((r) => r.item.id))}
                      >
                        {t("quiz.review.addWrong")} ({wrongRecords.length})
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
                      const isEnrolled = reviewingIds.has(item.id);
                      return (
                        <div key={item.id} className="quiz-summary-row">
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ fontWeight: 600 }}>
                              {resolveItemPrompt(item, lang)}
                            </div>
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
                            {addToReview && (
                              <button
                                type="button"
                                className="quiz-compact-btn"
                                disabled={reviewBusy || isEnrolled}
                                onClick={() => addToReview([item.id])}
                              >
                                {t(isEnrolled ? "quiz.review.added" : "quiz.review.add")}
                              </button>
                            )}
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
                  dimensionLabel={localizedActiveDimensionLabel}
                  result={currentResult}
                  submitting={submitting}
                  maxRetries={maxSequentialRetries}
                  wrongAttempts={currentWrongAttempts}
                  shortcuts={shortcuts}
                  onSubmitAnswer={(val) => void handleSubmitQuizAnswer(val)}
                  onRevealAnswer={() => void handleRevealQuizAnswer()}
                  onNext={() => void handleNextQuizItem()}
                  isLast={currentIndex + 1 >= roundItems.length}
                />

                {currentResult && (
                  <div
                    className="row"
                    style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}
                  >
                    <div className="row" style={{ gap: 8 }}>
                      {addToReview && (
                        <button
                          type="button"
                          className="quiz-compact-btn"
                          disabled={reviewBusy || reviewingIds.has(currentQuizItem.id)}
                          onClick={() => addToReview([currentQuizItem.id])}
                        >
                          {t(
                            reviewingIds.has(currentQuizItem.id)
                              ? "quiz.review.added"
                              : "quiz.review.add"
                          )}
                        </button>
                      )}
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
          ) : (
            <QuizManagerView
              deck={
                activeDeck.dimensions && activeDeck.dimensions.length > 0
                  ? activeDeck
                  : { ...activeDeck, dimensions }
              }
              items={items}
              busy={reviewBusy}
              reviewAvailable={reviewAvailable}
              canAdd={!flashOnly}
              focusItemId={focusItemId}
              activeDimensionKey={activeDimensionKey || undefined}
              activeDimensionLabel={localizedActiveDimensionLabel}
              onChangeReview={(action, ids) => void handleChangeReview(action, ids)}
              onItemsChanged={handleItemsChanged}
              onOpenCard={handleOpenCard}
            />
          )}
        </div>

        <SideCardDrawer
          open={drawerOpen && (!flashOnly || mode === "manage")}
          locked={isCardLocked}
          cardId={activeCardId}
          deckId={deck.id}
          onClose={() => setDrawerOpen(false)}
        />
      </div>
      </div>
    </div>
  );
};
