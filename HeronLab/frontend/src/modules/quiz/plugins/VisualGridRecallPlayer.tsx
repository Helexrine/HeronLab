import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type QuizItemRecord } from "../../../api";
import { useI18n } from "../../../i18n";
import { QuizAssetViewer } from "../components/QuizAssetViewer";
import { isVisualAssetItem } from "../modes/registry";
import { getItemDimensionLabel } from "./VisualGridMatchPlayer";
import { VisualGridSummary } from "./VisualGridSummary";

export interface VisualGridRecallPlayerProps {
  deckId: string;
  items: QuizItemRecord[];
  shuffle: boolean;
  activeDimensionKey?: string;
  activeDimensionLabel?: string;
  elapsedSec: number;
  enrolledItemIds: Set<string>;
  ankiBusy: boolean;
  onFirstAnswer: () => void;
  onResetRound: () => void;
  onToggleShuffle: () => void;
  onEnrollItems: (itemIds: string[]) => void;
  onOpenCard: (cardId: string) => void;
  onRecordAttempt: (
    score: number,
    total: number,
    detail: Record<string, unknown>
  ) => Promise<void>;
}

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

export const VisualGridRecallPlayer: React.FC<VisualGridRecallPlayerProps> = ({
  deckId,
  items,
  shuffle,
  activeDimensionKey,
  activeDimensionLabel,
  elapsedSec,
  enrolledItemIds,
  ankiBusy,
  onFirstAnswer,
  onResetRound,
  onToggleShuffle,
  onEnrollItems,
  onOpenCard,
  onRecordAttempt,
}) => {
  const { t } = useI18n();

  const assetItems = useMemo(() => items.filter(isVisualAssetItem), [items]);
  const assetIdsSignature = useMemo(
    () => assetItems.map((it) => it.id).join("|"),
    [assetItems]
  );

  const [tileOrder, setTileOrder] = useState<QuizItemRecord[]>([]);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [solvedIds, setSolvedIds] = useState<Set<string>>(new Set());
  const [skippedIds, setSkippedIds] = useState<Set<string>>(new Set());
  const [wrongAttempts, setWrongAttempts] = useState<Record<string, number>>({});
  const [inputValue, setInputValue] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [wrongFlash, setWrongFlash] = useState(false);
  const [feedbackError, setFeedbackError] = useState("");
  const [finished, setFinished] = useState(false);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const wrongFlashTimerRef = useRef<number | null>(null);
  const attemptRecordedRef = useRef(false);

  const clearWrongFlashTimer = useCallback(() => {
    if (wrongFlashTimerRef.current !== null) {
      window.clearTimeout(wrongFlashTimerRef.current);
      wrongFlashTimerRef.current = null;
    }
  }, []);

  useEffect(() => clearWrongFlashTimer, [clearWrongFlashTimer]);

  const focusInput = useCallback(() => {
    window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }, []);

  const initRound = useCallback(
    (nextShuffle: boolean, sourceItems: QuizItemRecord[]) => {
      clearWrongFlashTimer();
      const ordered = nextShuffle ? shuffleArray(sourceItems) : [...sourceItems];
      setTileOrder(ordered);
      setSelectedItemId(ordered[0]?.id ?? null);
      setSolvedIds(new Set());
      setSkippedIds(new Set());
      setWrongAttempts({});
      setInputValue("");
      setSubmitting(false);
      setWrongFlash(false);
      setFeedbackError("");
      setFinished(false);
      attemptRecordedRef.current = false;
      onResetRound();
      focusInput();
    },
    [clearWrongFlashTimer, focusInput, onResetRound]
  );

  useEffect(() => {
    initRound(shuffle, assetItems);
    // Re-initialize only when deck, asset membership, or shuffle toggle changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deckId, assetIdsSignature, shuffle]);

  const itemsById = useMemo(() => {
    const map = new Map<string, QuizItemRecord>();
    for (const it of assetItems) map.set(it.id, it);
    return map;
  }, [assetItems]);

  const displayTiles = useMemo(
    () => tileOrder.map((it) => itemsById.get(it.id) || it),
    [tileOrder, itemsById]
  );

  const selectedItem = useMemo(
    () =>
      selectedItemId
        ? displayTiles.find((it) => it.id === selectedItemId) || null
        : null,
    [displayTiles, selectedItemId]
  );

  const findAdjacentUnanswered = useCallback(
    (
      fromId: string | null,
      nextSolved: Set<string>,
      nextSkipped: Set<string>,
      direction: 1 | -1 = 1
    ): string | null => {
      const len = displayTiles.length;
      if (len === 0) return null;
      const startIdx = fromId
        ? displayTiles.findIndex((it) => it.id === fromId)
        : -1;
      for (let step = 1; step <= len; step += 1) {
        const idx =
          startIdx < 0
            ? direction === 1
              ? step - 1
              : len - step
            : (startIdx + direction * step + len * 2) % len;
        const candidate = displayTiles[idx];
        if (!nextSolved.has(candidate.id) && !nextSkipped.has(candidate.id)) {
          return candidate.id;
        }
      }
      return null;
    },
    [displayTiles]
  );

  const finalizeRound = useCallback(
    (nextWrong: Record<string, number>, nextSkipped: Set<string>) => {
      setFinished(true);
      setSelectedItemId(null);
      setWrongFlash(false);
      setFeedbackError("");
      if (attemptRecordedRef.current) return;
      attemptRecordedRef.current = true;
      const total = displayTiles.length;
      const missedIds = displayTiles
        .filter((it) => (nextWrong[it.id] || 0) > 0 || nextSkipped.has(it.id))
        .map((it) => it.id);
      const firstTryCorrect = Math.max(0, total - missedIds.length);
      void onRecordAttempt(firstTryCorrect, total, {
        sub_mode: "visual_grid_recall",
        dimension_key: activeDimensionKey || null,
        wrong_item_ids: missedIds,
        skipped_item_ids: Array.from(nextSkipped),
      });
    },
    [activeDimensionKey, displayTiles, onRecordAttempt]
  );

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (finished || submitting || !selectedItem) return;
    const trimmed = inputValue.trim();
    if (!trimmed) {
      focusInput();
      return;
    }

    onFirstAnswer();
    setSubmitting(true);
    setFeedbackError("");
    try {
      const res = await api.checkQuizAnswer(
        deckId,
        selectedItem.id,
        trimmed,
        activeDimensionKey || undefined
      );

      if (res.correct) {
        const nextSolved = new Set(solvedIds);
        nextSolved.add(selectedItem.id);
        setSolvedIds(nextSolved);
        setInputValue("");
        setWrongFlash(false);

        const nextTarget = findAdjacentUnanswered(
          selectedItem.id,
          nextSolved,
          skippedIds,
          1
        );
        if (nextTarget) {
          setSelectedItemId(nextTarget);
          focusInput();
        } else {
          finalizeRound(wrongAttempts, skippedIds);
        }
      } else {
        const targetId = selectedItem.id;
        setWrongAttempts((prev) => ({
          ...prev,
          [targetId]: (prev[targetId] || 0) + 1,
        }));
        clearWrongFlashTimer();
        setWrongFlash(true);
        setFeedbackError(t("quiz.gridRecall.wrongRetry"));
        wrongFlashTimerRef.current = window.setTimeout(() => {
          wrongFlashTimerRef.current = null;
          setWrongFlash(false);
        }, 550);
        focusInput();
      }
    } catch (err: unknown) {
      setFeedbackError(err instanceof Error ? err.message : String(err));
      focusInput();
    } finally {
      setSubmitting(false);
    }
  };

  const handleSkipCurrent = () => {
    if (finished || submitting || !selectedItem) return;
    onFirstAnswer();
    const nextSkipped = new Set(skippedIds);
    nextSkipped.add(selectedItem.id);
    setSkippedIds(nextSkipped);
    setInputValue("");
    setWrongFlash(false);
    setFeedbackError("");

    const nextTarget = findAdjacentUnanswered(
      selectedItem.id,
      solvedIds,
      nextSkipped,
      1
    );
    if (nextTarget) {
      setSelectedItemId(nextTarget);
      focusInput();
    } else {
      finalizeRound(wrongAttempts, nextSkipped);
    }
  };

  const handleGiveUp = () => {
    if (finished || submitting) return;
    onFirstAnswer();
    const nextSkipped = new Set(skippedIds);
    for (const it of displayTiles) {
      if (!solvedIds.has(it.id)) {
        nextSkipped.add(it.id);
      }
    }
    setSkippedIds(nextSkipped);
    finalizeRound(wrongAttempts, nextSkipped);
  };

  const handleTileClick = (tile: QuizItemRecord) => {
    if (finished) return;
    if (solvedIds.has(tile.id) || skippedIds.has(tile.id)) {
      if (tile.card_id) {
        onOpenCard(tile.card_id);
      }
      return;
    }
    setSelectedItemId(tile.id);
    setWrongFlash(false);
    setFeedbackError("");
    focusInput();
  };

  const handleInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Tab") {
      e.preventDefault();
      const next = findAdjacentUnanswered(
        selectedItemId,
        solvedIds,
        skippedIds,
        e.shiftKey ? -1 : 1
      );
      if (next) {
        setSelectedItemId(next);
        setWrongFlash(false);
        setFeedbackError("");
      }
    } else if (
      (e.key === "ArrowRight" || e.key === "ArrowLeft") &&
      inputValue.length === 0
    ) {
      e.preventDefault();
      const next = findAdjacentUnanswered(
        selectedItemId,
        solvedIds,
        skippedIds,
        e.key === "ArrowRight" ? 1 : -1
      );
      if (next) {
        setSelectedItemId(next);
        setWrongFlash(false);
        setFeedbackError("");
      }
    }
  };

  if (assetItems.length === 0) {
    return (
      <div className="panel" style={{ padding: 24 }}>
        <div className="muted">{t("quiz.grid.noAssets")}</div>
      </div>
    );
  }

  if (finished) {
    const missedItems = displayTiles.filter(
      (it) => (wrongAttempts[it.id] || 0) > 0 || skippedIds.has(it.id)
    );
    return (
      <VisualGridSummary
        deckId={deckId}
        totalCount={displayTiles.length}
        missedItems={missedItems}
        wrongAttempts={wrongAttempts}
        skippedIds={skippedIds}
        activeDimensionKey={activeDimensionKey}
        elapsedSec={elapsedSec}
        enrolledItemIds={enrolledItemIds}
        ankiBusy={ankiBusy}
        onEnrollItems={onEnrollItems}
        onOpenCard={onOpenCard}
        onRestart={() => initRound(shuffle, assetItems)}
        getItemLabel={getItemDimensionLabel}
      />
    );
  }

  const completedCount = solvedIds.size + skippedIds.size;

  return (
    <div className="quiz-visual-match-shell">
      <div className="quiz-visual-match-header">
        <div
          className="row"
          style={{
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 8,
            fontSize: 12.5,
          }}
        >
          <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className="badge">
              {completedCount} / {displayTiles.length}
            </span>
            {activeDimensionLabel && (
              <span className="badge">
                {t("quiz.player.dimensionLabel")}: {activeDimensionLabel}
              </span>
            )}
            <span
              className="muted"
              style={{ fontVariantNumeric: "tabular-nums", fontWeight: 600 }}
            >
              {formatDuration(elapsedSec)}
            </span>
          </div>

          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
            <button
              type="button"
              className="quiz-compact-btn"
              onClick={onToggleShuffle}
            >
              {shuffle
                ? t("quiz.player.orderShuffle")
                : t("quiz.player.orderSequential")}
            </button>
            <button
              type="button"
              className="quiz-compact-btn"
              disabled={!selectedItem || submitting}
              onClick={handleSkipCurrent}
            >
              {t("quiz.gridRecall.skipTile")}
            </button>
            <button
              type="button"
              className="quiz-compact-btn"
              disabled={submitting}
              onClick={handleGiveUp}
            >
              {t("quiz.gridRecall.finishRound")}
            </button>
            <button
              type="button"
              className="quiz-compact-btn"
              onClick={() => initRound(shuffle, assetItems)}
            >
              {t("quiz.player.restartRound")}
            </button>
          </div>
        </div>

        <form className="quiz-grid-recall-form" onSubmit={(e) => void handleSubmit(e)}>
          <input
            ref={inputRef}
            type="text"
            className={`quiz-grid-recall-input${wrongFlash ? " is-wrong-flash" : ""}`}
            value={inputValue}
            disabled={!selectedItem || submitting}
            placeholder={
              activeDimensionLabel
                ? `${t("quiz.gridRecall.inputPlaceholder")} (${activeDimensionLabel})`
                : t("quiz.gridRecall.inputPlaceholder")
            }
            onChange={(e) => {
              setInputValue(e.target.value);
              if (feedbackError) setFeedbackError("");
            }}
            onKeyDown={handleInputKeyDown}
            autoFocus
          />
          <button
            type="submit"
            className="primary quiz-action-btn"
            disabled={!selectedItem || submitting || !inputValue.trim()}
          >
            {t("quiz.gridRecall.submit")}
          </button>
        </form>

        <div className="quiz-grid-recall-hint-row">
          {feedbackError ? (
            <span className="quiz-grid-recall-error">{feedbackError}</span>
          ) : (
            <span className="muted">{t("quiz.gridRecall.hint")}</span>
          )}
        </div>
      </div>

      <div className="quiz-visual-match-grid">
        {displayTiles.map((tileItem) => {
          const isSolved = solvedIds.has(tileItem.id);
          const isSkipped = skippedIds.has(tileItem.id);
          const isSelected = selectedItemId === tileItem.id;
          const tileClass = `quiz-visual-tile quiz-visual-recall-tile${
            isSelected ? " is-selected" : ""
          }${isSolved ? " is-solved" : ""}${isSkipped ? " is-skipped" : ""}`;
          const answerLabel =
            isSolved || isSkipped
              ? getItemDimensionLabel(tileItem, activeDimensionKey)
              : "";

          return (
            <button
              key={tileItem.id}
              type="button"
              className={tileClass}
              aria-label={answerLabel || t("quiz.asset.alt")}
              title={
                (isSolved || isSkipped) && tileItem.card_id
                  ? t("quiz.card.viewCard")
                  : undefined
              }
              onClick={() => handleTileClick(tileItem)}
            >
              <div className="quiz-visual-recall-asset">
                <QuizAssetViewer
                  assetRef={tileItem.asset_ref}
                  payload={tileItem.payload}
                  deckId={deckId}
                  alt={t("quiz.asset.alt")}
                  compact
                  hideErrorRef
                />
              </div>
              {(isSolved || isSkipped) && (
                <div
                  className={`quiz-visual-recall-caption${
                    isSkipped ? " is-skipped" : ""
                  }`}
                >
                  {answerLabel}
                </div>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
};
