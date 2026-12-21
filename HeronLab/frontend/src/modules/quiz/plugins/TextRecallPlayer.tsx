import React, { useEffect, useRef, useState } from "react";
import type { QuizAnswerCheckResult, QuizItemRecord } from "../../../api";
import { useI18n } from "../../../i18n";
import {
  DEFAULT_QUIZ_SHORTCUTS,
  matchesShortcut,
  type QuizShortcutSettings,
} from "../../../settings/appSettings";
import { QuizAssetViewer } from "../components/QuizAssetViewer";
import {
  resolveItemExplanation,
  resolveItemPrompt,
  resolveItemPromptSub,
  resolveItemSectionTitle,
} from "../utils/quizI18n";

interface TextRecallPlayerProps {
  deckId?: string;
  item: QuizItemRecord;
  dimensionLabel?: string;
  result: QuizAnswerCheckResult | null;
  submitting: boolean;
  maxRetries?: number;
  wrongAttempts?: number;
  shortcuts?: QuizShortcutSettings;
  onSubmitAnswer: (userInput: string) => void;
  onRevealAnswer?: () => void;
  onNext: () => void;
  isLast: boolean;
}

export const TextRecallPlayer: React.FC<TextRecallPlayerProps> = ({
  deckId,
  item,
  dimensionLabel,
  result,
  submitting,
  maxRetries = 3,
  wrongAttempts = 0,
  shortcuts = DEFAULT_QUIZ_SHORTCUTS,
  onSubmitAnswer,
  onRevealAnswer,
  onNext,
  isLast,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";
  const [input, setInput] = useState("");
  const [showHint, setShowHint] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const prevSubmittingRef = useRef(false);
  const prevResultRef = useRef<QuizAnswerCheckResult | null>(null);
  const justFinalizedRef = useRef(false);

  useEffect(() => {
    setInput("");
    setShowHint(false);
    justFinalizedRef.current = false;
    window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
  }, [item.id]);

  // Keep input focused & selected after a retryable wrong attempt finishes submitting
  useEffect(() => {
    if (prevSubmittingRef.current && !submitting && !result) {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      });
    }
    prevSubmittingRef.current = submitting;
  }, [submitting, result]);

  // Guard against the same Enter key event that finalized the item skipping feedback
  useEffect(() => {
    let timer: number | null = null;
    if (!prevResultRef.current && result) {
      justFinalizedRef.current = true;
      timer = window.setTimeout(() => {
        justFinalizedRef.current = false;
      }, 160);
    } else if (!result) {
      justFinalizedRef.current = false;
    }
    prevResultRef.current = result;
    return () => {
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [result]);

  // Global keyboard shortcuts: sequentialReveal (before result) & Enter/sequentialNext (after result)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      const inDrawer = Boolean(target?.closest?.(".quiz-side-card-drawer"));
      if (inDrawer) return;

      const isEditable = Boolean(
        target &&
          (target.tagName === "INPUT" ||
            target.tagName === "TEXTAREA" ||
            target.tagName === "SELECT" ||
            target.isContentEditable)
      );

      if (!result) {
        if (onRevealAnswer && !submitting && matchesShortcut(e, shortcuts.sequentialReveal)) {
          if (isEditable && shortcuts.sequentialReveal === "Space" && input.length > 0) {
            return;
          }
          e.preventDefault();
          onRevealAnswer();
        }
        return;
      }

      // Finalized: press Enter or configured sequentialNext shortcut to advance
      if (justFinalizedRef.current || isEditable) return;
      if (
        e.key === "Enter" ||
        e.code === "NumpadEnter" ||
        matchesShortcut(e, shortcuts.sequentialNext)
      ) {
        e.preventDefault();
        onNext();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [input.length, onNext, onRevealAnswer, result, shortcuts, submitting]);

  const hint = typeof item.payload?.hint === "string" ? item.payload.hint : "";
  const sectionTitle = resolveItemSectionTitle(item, lang);
  const promptText = resolveItemPrompt(item, lang);
  const promptSub = resolveItemPromptSub(item, lang);
  const localizedExplanation = resolveItemExplanation(item, lang);
  const remainingRetries = maxRetries > 0 ? Math.max(0, maxRetries - wrongAttempts) : 0;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (result) {
      if (!justFinalizedRef.current) {
        onNext();
      }
      return;
    }
    if (!input.trim() || submitting) return;
    onSubmitAnswer(input);
  };

  return (
    <div className="quiz-question-card">
      {(sectionTitle || dimensionLabel) && (
        <div
          className="row"
          style={{ gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 6 }}
        >
          {sectionTitle && (
            <span className="muted" style={{ fontSize: 12 }}>
              {sectionTitle}
            </span>
          )}
          {dimensionLabel && (
            <span className="badge">
              {t("quiz.player.dimensionLabel")}: {dimensionLabel}
            </span>
          )}
        </div>
      )}

      <div className="quiz-prompt-text">{promptText}</div>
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
          alt={promptText}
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
          <>
            {onRevealAnswer && (
              <button
                type="button"
                className="quiz-reveal-btn"
                disabled={submitting}
                onClick={onRevealAnswer}
              >
                <span>{isZh ? "揭示答案" : "Reveal Answer"}</span>
                {shortcuts.sequentialReveal && (
                  <span className="quiz-shortcut-kbd">{shortcuts.sequentialReveal}</span>
                )}
              </button>
            )}
            <button
              type="submit"
              className="primary quiz-action-btn"
              disabled={submitting || !input.trim()}
            >
              {t("quiz.player.submitAnswer")}
            </button>
          </>
        ) : (
          <button type="submit" className="primary quiz-action-btn">
            <span>{isLast ? t("quiz.player.finishRound") : t("quiz.player.nextItem")}</span>
            {shortcuts.sequentialNext && (
              <span className="quiz-shortcut-kbd" style={{ marginLeft: 6 }}>
                {shortcuts.sequentialNext}
              </span>
            )}
          </button>
        )}
      </form>

      {!result && wrongAttempts > 0 && (
        <div className="quiz-retry-error">
          {maxRetries === 0
            ? isZh
              ? "回答错误，请重试"
              : "Incorrect, please try again"
            : isZh
              ? `回答错误，请重试（剩余 ${remainingRetries} 次）`
              : `Incorrect, please try again (${remainingRetries} left)`}
        </div>
      )}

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

          {(localizedExplanation || result.explanation) && (
            <div style={{ fontSize: 13, marginTop: 6 }}>
              {localizedExplanation || result.explanation}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
