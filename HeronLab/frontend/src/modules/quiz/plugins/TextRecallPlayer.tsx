import React, { useEffect, useRef, useState } from "react";
import type { QuizAnswerCheckResult, QuizItemRecord } from "../../../api";
import { useI18n } from "../../../i18n";
import { QuizAssetViewer } from "../components/QuizAssetViewer";

interface TextRecallPlayerProps {
  deckId?: string;
  item: QuizItemRecord;
  dimensionLabel?: string;
  result: QuizAnswerCheckResult | null;
  submitting: boolean;
  onSubmitAnswer: (userInput: string) => void;
  onNext: () => void;
  isLast: boolean;
}

export const TextRecallPlayer: React.FC<TextRecallPlayerProps> = ({
  deckId,
  item,
  dimensionLabel,
  result,
  submitting,
  onSubmitAnswer,
  onNext,
  isLast,
}) => {
  const { t } = useI18n();
  const [input, setInput] = useState("");
  const [showHint, setShowHint] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setInput("");
    setShowHint(false);
    inputRef.current?.focus();
  }, [item.id]);

  const hint = typeof item.payload?.hint === "string" ? item.payload.hint : "";
  const promptSub =
    typeof item.payload?.prompt_sub === "string" ? item.payload.prompt_sub : "";

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (result) {
      onNext();
      return;
    }
    if (!input.trim() || submitting) return;
    onSubmitAnswer(input);
  };

  return (
    <div className="quiz-question-card">
      {(item.section_title || dimensionLabel) && (
        <div
          className="row"
          style={{ gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 6 }}
        >
          {item.section_title && (
            <span className="muted" style={{ fontSize: 12 }}>
              {item.section_title}
            </span>
          )}
          {dimensionLabel && (
            <span className="badge">
              {t("quiz.player.dimensionLabel")}: {dimensionLabel}
            </span>
          )}
        </div>
      )}

      <div className="quiz-prompt-text">{item.prompt}</div>
      {promptSub && (
        <div className="muted" style={{ fontSize: 13.5, marginTop: 4 }}>
          {promptSub}
        </div>
      )}

      {Boolean(item.asset_ref || (item.payload && (item.payload.chem || item.payload.smiles))) && (
        <QuizAssetViewer
          assetRef={item.asset_ref}
          payload={item.payload}
          deckId={deckId}
          alt={item.prompt}
        />
      )}

      {hint && !result && (
        <div style={{ marginTop: 10 }}>
          {showHint ? (
            <div className="muted" style={{ fontSize: 13 }}>
              {t("quiz.player.hintPrefix")}: {hint}
            </div>
          ) : (
            <button
              type="button"
              className="quiz-compact-btn"
              onClick={() => setShowHint(true)}
            >
              {t("quiz.player.showHint")}
            </button>
          )}
        </div>
      )}

      <form onSubmit={handleSubmit} className="row" style={{ gap: 8, marginTop: 18, alignItems: "center" }}>
        <input
          ref={inputRef}
          type="text"
          value={input}
          disabled={Boolean(result) || submitting}
          placeholder={t("quiz.player.inputPlaceholder")}
          onChange={(e) => setInput(e.target.value)}
          style={{ flex: 1, height: 36, boxSizing: "border-box", margin: 0 }}
        />
        {!result ? (
          <button
            type="submit"
            className="primary quiz-action-btn"
            disabled={submitting || !input.trim()}
          >
            {t("quiz.player.submitAnswer")}
          </button>
        ) : (
          <button type="submit" className="primary quiz-action-btn">
            {isLast ? t("quiz.player.finishRound") : t("quiz.player.nextItem")}
          </button>
        )}
      </form>

      {result && (
        <div
          className={`quiz-answer-feedback ${
            result.correct ? "quiz-answer-feedback--ok" : "quiz-answer-feedback--wrong"
          }`}
        >
          <div className="row" style={{ justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <strong>
              {result.correct
                ? result.match_type === "fuzzy"
                  ? t("quiz.player.correctFuzzy")
                  : result.match_type === "alias"
                    ? t("quiz.player.correctAlias")
                    : t("quiz.player.correctExact")
                : t("quiz.player.incorrect")}
            </strong>
            <span className="muted" style={{ fontSize: 12 }}>
              {t("quiz.player.canonicalAnswer")}: <strong>{result.expected_canonical}</strong>
            </span>
          </div>

          {result.aliases.length > 0 && (
            <div className="muted" style={{ fontSize: 12.5, marginTop: 4 }}>
              {t("quiz.player.aliasesLabel")}: {result.aliases.join(", ")}
            </div>
          )}

          {result.explanation && (
            <div style={{ fontSize: 13, marginTop: 6 }}>{result.explanation}</div>
          )}
        </div>
      )}
    </div>
  );
};
