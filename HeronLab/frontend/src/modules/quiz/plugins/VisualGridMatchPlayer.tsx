import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { QuizItemRecord } from "../../../api";
import { useI18n } from "../../../i18n";
import { QuizAssetViewer } from "../components/QuizAssetViewer";

export interface VisualGridMatchPlayerProps {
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

interface FlashState {
  itemId: string;
  kind: "correct" | "wrong";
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

export function getItemDimensionLabel(
  item: QuizItemRecord,
  dimensionKey?: string
): string {
  if (dimensionKey && item.payload && typeof item.payload === "object") {
    const dims = (item.payload as Record<string, unknown>).answer_dimensions;
    if (dims && typeof dims === "object" && !Array.isArray(dims)) {
      const spec = (dims as Record<string, unknown>)[dimensionKey];
      if (spec && typeof spec === "object" && !Array.isArray(spec)) {
        const ans = (spec as Record<string, unknown>).answer;
        if (typeof ans === "string" && ans.trim()) {
          return ans.trim();
        }
      }
    }
  }
  return item.answer_canonical || item.prompt;
}

export const VisualGridMatchPlayer: React.FC<VisualGridMatchPlayerProps> = ({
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

  const assetItems = useMemo(
    () =>
      items.filter((it) =>
        Boolean(
          (it.asset_ref && it.asset_ref.trim()) ||
            (it.payload && (it.payload.chem || it.payload.smiles))
        )
      ),
    [items]
  );
  const assetIdsSignature = useMemo(
    () => assetItems.map((it) => it.id).join("|"),
    [assetItems]
  );

  // Tile order is shuffled independently from question order so spatial memorization cannot leak answers.
  const [tileOrder, setTileOrder] = useState<QuizItemRecord[]>([]);
  const [questionOrder, setQuestionOrder] = useState<QuizItemRecord[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [flash, setFlash] = useState<FlashState | null>(null);
  const [advancing, setAdvancing] = useState(false);
  const [wrongAttempts, setWrongAttempts] = useState<Record<string, number>>({});
  const [skippedIds, setSkippedIds] = useState<Set<string>>(new Set());
  const [finished, setFinished] = useState(false);

  const flashTimerRef = useRef<number | null>(null);
  const attemptRecordedRef = useRef(false);

  const clearFlashTimer = useCallback(() => {
    if (flashTimerRef.current !== null) {
      window.clearTimeout(flashTimerRef.current);
      flashTimerRef.current = null;
    }
  }, []);

  useEffect(() => clearFlashTimer, [clearFlashTimer]);

  const initRound = useCallback(
    (nextShuffle: boolean, sourceItems: QuizItemRecord[]) => {
      clearFlashTimer();
      setTileOrder(shuffleArray(sourceItems));
      setQuestionOrder(nextShuffle ? shuffleArray(sourceItems) : [...sourceItems]);
      setCurrentIndex(0);
      setFlash(null);
      setAdvancing(false);
      setWrongAttempts({});
      setSkippedIds(new Set());
      setFinished(false);
      attemptRecordedRef.current = false;
      onResetRound();
    },
    [clearFlashTimer, onResetRound]
  );

  useEffect(() => {
    initRound(shuffle, assetItems);
    // Re-initialize only when deck, asset membership, or shuffle toggle changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deckId, assetIdsSignature, shuffle]);

  // Keep tile/question objects in sync when item metadata updates silently.
  const itemsById = useMemo(() => {
    const map = new Map<string, QuizItemRecord>();
    for (const it of assetItems) map.set(it.id, it);
    return map;
  }, [assetItems]);

  const displayTiles = useMemo(
    () => tileOrder.map((it) => itemsById.get(it.id) || it),
    [tileOrder, itemsById]
  );

  const currentItemRaw = questionOrder[currentIndex] || null;
  const currentItem = currentItemRaw
    ? itemsById.get(currentItemRaw.id) || currentItemRaw
    : null;

  const finalizeRound = useCallback(
    (nextWrong: Record<string, number>, nextSkipped: Set<string>) => {
      setFinished(true);
      setFlash(null);
      setAdvancing(false);
      if (attemptRecordedRef.current) return;
      attemptRecordedRef.current = true;
      const total = questionOrder.length;
      const missedIds = questionOrder
        .filter((it) => (nextWrong[it.id] || 0) > 0 || nextSkipped.has(it.id))
        .map((it) => it.id);
      const firstTryCorrect = Math.max(0, total - missedIds.length);
      void onRecordAttempt(firstTryCorrect, total, {
        sub_mode: "visual_grid_match",
        dimension_key: activeDimensionKey || null,
        wrong_item_ids: missedIds,
        skipped_item_ids: Array.from(nextSkipped),
      });
    },
    [activeDimensionKey, onRecordAttempt, questionOrder]
  );

  const handleTileClick = (clickedItem: QuizItemRecord) => {
    if (finished || advancing || !currentItem) return;
    onFirstAnswer();

    if (clickedItem.id === currentItem.id) {
      clearFlashTimer();
      setFlash({ itemId: clickedItem.id, kind: "correct" });
      setAdvancing(true);
      flashTimerRef.current = window.setTimeout(() => {
        flashTimerRef.current = null;
        setFlash(null);
        setAdvancing(false);
        if (currentIndex + 1 < questionOrder.length) {
          setCurrentIndex((i) => i + 1);
        } else {
          finalizeRound(wrongAttempts, skippedIds);
        }
      }, 450);
    } else {
      const targetId = currentItem.id;
      setWrongAttempts((prev) => ({
        ...prev,
        [targetId]: (prev[targetId] || 0) + 1,
      }));
      clearFlashTimer();
      setFlash({ itemId: clickedItem.id, kind: "wrong" });
      flashTimerRef.current = window.setTimeout(() => {
        flashTimerRef.current = null;
        setFlash((prev) =>
          prev && prev.itemId === clickedItem.id && prev.kind === "wrong"
            ? null
            : prev
        );
      }, 500);
    }
  };

  const handleSkip = () => {
    if (finished || advancing || !currentItem) return;
    onFirstAnswer();
    clearFlashTimer();
    const nextSkipped = new Set(skippedIds);
    nextSkipped.add(currentItem.id);
    setSkippedIds(nextSkipped);
    setFlash(null);
    if (currentIndex + 1 < questionOrder.length) {
      setCurrentIndex((i) => i + 1);
    } else {
      finalizeRound(wrongAttempts, nextSkipped);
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
    const missedItems = questionOrder
      .map((it) => itemsById.get(it.id) || it)
      .filter((it) => (wrongAttempts[it.id] || 0) > 0 || skippedIds.has(it.id));
    const firstTryCorrect = Math.max(0, questionOrder.length - missedItems.length);
    const pct =
      questionOrder.length > 0
        ? Math.round((firstTryCorrect / questionOrder.length) * 100)
        : 0;

    return (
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
              {t("quiz.grid.firstTryScore")}:{" "}
              <strong>
                {firstTryCorrect} / {questionOrder.length}
              </strong>{" "}
              ({pct}%) · {t("quiz.player.timerLabel")}:{" "}
              <span style={{ fontVariantNumeric: "tabular-nums" }}>
                {formatDuration(elapsedSec)}
              </span>
            </div>
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {missedItems.length > 0 && (
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={ankiBusy}
                onClick={() => onEnrollItems(missedItems.map((it) => it.id))}
              >
                {t("quiz.anki.enqueueAllWrong")} ({missedItems.length})
              </button>
            )}
            <button
              type="button"
              className="primary quiz-action-btn"
              onClick={() => initRound(shuffle, assetItems)}
            >
              {t("quiz.player.restartRound")}
            </button>
          </div>
        </div>

        {missedItems.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ fontWeight: 600, fontSize: 13.5 }}>
              {t("quiz.player.missedList")}
            </div>
            {missedItems.map((item) => {
              const isEnrolled = enrolledItemIds.has(item.id);
              const isSkipped = skippedIds.has(item.id);
              const wrongs = wrongAttempts[item.id] || 0;
              return (
                <div key={item.id} className="quiz-summary-row">
                  <div className="quiz-summary-thumb">
                    <QuizAssetViewer
                      assetRef={item.asset_ref}
                      deckId={deckId}
                      alt={t("quiz.asset.alt")}
                      compact
                      hideErrorRef
                    />
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="row" style={{ gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                      <strong>{getItemDimensionLabel(item, activeDimensionKey)}</strong>
                      <span className="badge">
                        {isSkipped
                          ? t("quiz.grid.statusSkipped")
                          : `${t("quiz.grid.statusWrong")} ×${wrongs}`}
                      </span>
                    </div>
                    {activeDimensionKey &&
                      getItemDimensionLabel(item, activeDimensionKey) !==
                        item.answer_canonical && (
                        <div className="muted" style={{ fontSize: 12.5 }}>
                          {t("quiz.player.canonicalAnswer")}: {item.answer_canonical}
                        </div>
                      )}
                  </div>
                  <div className="row" style={{ gap: 6 }}>
                    {item.card_id && (
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        onClick={() => onOpenCard(item.card_id)}
                      >
                        {t("quiz.card.viewCard")}
                      </button>
                    )}
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={ankiBusy || isEnrolled}
                      onClick={() => onEnrollItems([item.id])}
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
    );
  }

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
              {currentIndex + 1} / {questionOrder.length}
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
              disabled={advancing}
              onClick={handleSkip}
            >
              {t("quiz.grid.skipBtn")}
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

        <div className="quiz-visual-match-target">
          {currentItem ? getItemDimensionLabel(currentItem, activeDimensionKey) : ""}
        </div>

        <div
          className="muted"
          style={{ fontSize: 12, textAlign: "center" }}
        >
          {t("quiz.grid.promptHint")}
        </div>
      </div>

      {/* Zero-elimination visual grid: every tile stays identical after advancing */}
      <div className="quiz-visual-match-grid">
        {displayTiles.map((tileItem) => {
          const isFlashCorrect =
            flash?.itemId === tileItem.id && flash.kind === "correct";
          const isFlashWrong =
            flash?.itemId === tileItem.id && flash.kind === "wrong";
          const tileClass = `quiz-visual-tile${
            isFlashCorrect ? " is-flash-correct" : ""
          }${isFlashWrong ? " is-flash-wrong" : ""}`;

          return (
            <button
              key={tileItem.id}
              type="button"
              className={tileClass}
              disabled={advancing}
              aria-label={t("quiz.asset.alt")}
              onClick={() => handleTileClick(tileItem)}
            >
              <QuizAssetViewer
                assetRef={tileItem.asset_ref}
                payload={tileItem.payload}
                deckId={deckId}
                alt={t("quiz.asset.alt")}
                compact
                hideErrorRef
              />
            </button>
          );
        })}
      </div>
    </div>
  );
};
