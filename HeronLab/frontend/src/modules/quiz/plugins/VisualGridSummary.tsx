import React from "react";
import type { QuizItemRecord } from "../../../api";
import { useI18n } from "../../../i18n";
import { QuizAssetViewer } from "../components/QuizAssetViewer";

export interface VisualGridSummaryProps {
  deckId: string;
  totalCount: number;
  missedItems: QuizItemRecord[];
  wrongAttempts: Record<string, number>;
  skippedIds: Set<string>;
  activeDimensionKey?: string;
  elapsedSec: number;
  enrolledItemIds: Set<string>;
  enrollBusy: boolean;
  /** Left out when nothing can be added to review. */
  onEnrollItems?: (itemIds: string[]) => void;
  onOpenCard: (cardId: string) => void;
  onRestart: () => void;
  getItemLabel: (item: QuizItemRecord, dimensionKey?: string) => string;
}

function formatDuration(sec: number): string {
  const clamped = Math.max(0, Math.floor(sec));
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export const VisualGridSummary: React.FC<VisualGridSummaryProps> = ({
  deckId,
  totalCount,
  missedItems,
  wrongAttempts,
  skippedIds,
  activeDimensionKey,
  elapsedSec,
  enrolledItemIds,
  enrollBusy,
  onEnrollItems,
  onOpenCard,
  onRestart,
  getItemLabel,
}) => {
  const { t } = useI18n();
  const firstTryCorrect = Math.max(0, totalCount - missedItems.length);
  const pct =
    totalCount > 0 ? Math.round((firstTryCorrect / totalCount) * 100) : 0;

  return (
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
            {t("quiz.grid.firstTryScore")}:{" "}
            <strong>
              {firstTryCorrect} / {totalCount}
            </strong>{" "}
            ({pct}%) · {t("quiz.player.timerLabel")}:{" "}
            <span style={{ fontVariantNumeric: "tabular-nums" }}>
              {formatDuration(elapsedSec)}
            </span>
          </div>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {onEnrollItems && missedItems.length > 0 && (
            <button
              type="button"
              className="quiz-compact-btn"
              disabled={enrollBusy}
              onClick={() => onEnrollItems(missedItems.map((it) => it.id))}
            >
              {t("quiz.review.addWrong")} ({missedItems.length})
            </button>
          )}
          <button
            type="button"
            className="primary quiz-action-btn"
            onClick={onRestart}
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
            const label = getItemLabel(item, activeDimensionKey);
            return (
              <div key={item.id} className="quiz-summary-row">
                <div className="quiz-summary-thumb">
                  <QuizAssetViewer
                    assetRef={item.asset_ref}
                    payload={item.payload}
                    deckId={deckId}
                    alt={t("quiz.asset.alt")}
                    compact
                    hideErrorRef
                  />
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div
                    className="row"
                    style={{ gap: 6, alignItems: "center", flexWrap: "wrap" }}
                  >
                    <strong>{label}</strong>
                    <span className="badge">
                      {isSkipped
                        ? t("quiz.grid.statusSkipped")
                        : `${t("quiz.grid.statusWrong")} ×${wrongs}`}
                    </span>
                  </div>
                  {activeDimensionKey && label !== item.answer_canonical && (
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
                  {onEnrollItems && (
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      disabled={enrollBusy || isEnrolled}
                      onClick={() => onEnrollItems([item.id])}
                    >
                      {isEnrolled ? t("quiz.review.added") : t("quiz.review.add")}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
