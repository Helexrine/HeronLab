import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type QuizAnswerCheckResult,
  type QuizDeckSummary,
  type QuizItemRecord,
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

export function resolveDimensionAnswer(
  item: Pick<QuizItemRecord, "answer_canonical" | "aliases" | "payload">,
  dimensionKey?: string
): { canonical: string; aliases: string[] } {
  if (dimensionKey) {
    const dims = item.payload?.answer_dimensions;
    if (dims && typeof dims === "object" && !Array.isArray(dims)) {
      const entry = (dims as Record<string, unknown>)[dimensionKey];
      if (entry && typeof entry === "object" && !Array.isArray(entry)) {
        const rec = entry as Record<string, unknown>;
        const ans = typeof rec.answer === "string" ? rec.answer.trim() : "";
        const rawAliases = Array.isArray(rec.aliases)
          ? rec.aliases
              .filter((a): a is string => typeof a === "string" && a.trim().length > 0)
              .map((a) => a.trim())
          : [];
        if (ans) {
          return { canonical: ans, aliases: rawAliases };
        }
      } else if (typeof entry === "string" && entry.trim()) {
        return { canonical: entry.trim(), aliases: [] };
      }
    }
  }
  return {
    canonical: item.answer_canonical,
    aliases: Array.isArray(item.aliases) ? item.aliases : [],
  };
}

export interface AnkiCardViewProps {
  deck: QuizDeckSummary;
  entry: QuizReviewQueueEntry;
  revealed: boolean;
  busy: boolean;
  shortcuts: QuizShortcutSettings;
  activeDimensionKey?: string;
  activeDimensionLabel?: string;
  onReveal: () => void;
  onRate: (rating: 1 | 2 | 3 | 4 | "again" | "hard" | "good" | "easy") => void;
  onRetire: (itemId: string) => void;
  onOpenCard: (cardId: string) => void;
}

const RATING_KEYS = ["again", "hard", "good", "easy"] as const;

export const AnkiCardView: React.FC<AnkiCardViewProps> = ({
  deck,
  entry,
  revealed,
  busy,
  shortcuts,
  activeDimensionKey,
  activeDimensionLabel,
  onReveal,
  onRate,
  onRetire,
  onOpenCard,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";
  const { item, review_card: reviewCard, rating_previews: ratingPreviews } = entry;

  const [inputValue, setInputValue] = useState("");
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState<QuizAnswerCheckResult | null>(null);
  const [checkError, setCheckError] = useState("");

  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setInputValue("");
    setChecking(false);
    setCheckResult(null);
    setCheckError("");
    if (!revealed) {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus();
      });
    }
    // Reset local input state only when moving to a different review card.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.id]);

  // Clear stale grading result whenever the active answer dimension changes
  useEffect(() => {
    setCheckResult(null);
    setCheckError("");
  }, [activeDimensionKey]);

  const isVisual = Boolean(
    item.asset_ref || (item.payload && (item.payload.chem || item.payload.smiles))
  );

  const deckTitle = resolveDeckTitle(deck, lang);
  const sectionTitle = resolveItemSectionTitle(item, lang);
  const promptText = resolveItemPrompt(item, lang);
  const promptSub = resolveItemPromptSub(item, lang);
  const explanationText = resolveItemExplanation(item, lang);
  const dimResolved = resolveDimensionAnswer(item, activeDimensionKey);

  const getRateShortcut = useCallback(
    (key: (typeof RATING_KEYS)[number]): string => {
      if (key === "again") return shortcuts.ankiRateAgain;
      if (key === "hard") return shortcuts.ankiRateHard;
      if (key === "good") return shortcuts.ankiRateGood;
      return shortcuts.ankiRateEasy;
    },
    [shortcuts]
  );

  const handleCheckAndReveal = useCallback(
    async (e?: React.FormEvent) => {
      if (e) e.preventDefault();
      if (revealed || checking || busy) return;
      const trimmed = inputValue.trim();
      setCheckError("");

      if (!trimmed) {
        onReveal();
        inputRef.current?.blur();
        return;
      }

      setChecking(true);
      try {
        const res = await api.checkQuizAnswer(
          deck.id,
          item.id,
          trimmed,
          activeDimensionKey || undefined
        );
        setCheckResult(res);
      } catch (err: unknown) {
        setCheckError(err instanceof Error ? err.message : String(err));
      } finally {
        setChecking(false);
        onReveal();
        inputRef.current?.blur();
      }
    },
    [activeDimensionKey, busy, checking, deck.id, inputValue, item.id, onReveal, revealed]
  );

  // Keyboard shortcuts: ankiReveal before reveal, ankiRate* after reveal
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

      if (!revealed) {
        if (matchesShortcut(e, shortcuts.ankiReveal)) {
          if (isEditable) {
            const isSpace = shortcuts.ankiReveal === "Space";
            const inputHasText = inputValue.length > 0;
            if (isSpace && inputHasText) {
              return;
            }
          }
          e.preventDefault();
          onReveal();
          inputRef.current?.blur();
        }
        return;
      }

      if (isEditable || busy) return;
      if (matchesShortcut(e, shortcuts.ankiRateAgain)) {
        e.preventDefault();
        onRate("again");
      } else if (matchesShortcut(e, shortcuts.ankiRateHard)) {
        e.preventDefault();
        onRate("hard");
      } else if (matchesShortcut(e, shortcuts.ankiRateGood)) {
        e.preventDefault();
        onRate("good");
      } else if (matchesShortcut(e, shortcuts.ankiRateEasy)) {
        e.preventDefault();
        onRate("easy");
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, inputValue, onRate, onReveal, revealed, shortcuts]);

  const matchLabel = checkResult
    ? checkResult.correct
      ? checkResult.match_type === "fuzzy"
        ? t("quiz.player.correctFuzzy")
        : checkResult.match_type === "alias"
          ? t("quiz.player.correctAlias")
          : t("quiz.player.correctExact")
      : t("quiz.player.incorrect")
    : "";

  const metaBar = (
    <div className="quiz-anki-card-meta">
      <div className="quiz-anki-meta-left">
        <span className="muted" style={{ fontSize: 12 }}>
          {sectionTitle || deckTitle} · {reviewCard.state} · reps {reviewCard.reps}
        </span>
        {activeDimensionLabel && (
          <span className="quiz-anki-dim-badge">
            {t("quiz.player.dimensionLabel")}: {activeDimensionLabel}
          </span>
        )}
      </div>
      <button
        type="button"
        className="quiz-compact-btn"
        disabled={busy}
        onClick={() => onRetire(item.id)}
      >
        {t("quiz.anki.retireBtn")}
      </button>
    </div>
  );

  const inputRow = (
    <form
      className="quiz-anki-input-row"
      onSubmit={(e) => void handleCheckAndReveal(e)}
    >
      <input
        ref={inputRef}
        type="text"
        value={inputValue}
        disabled={revealed || checking || busy}
        placeholder={
          isZh
            ? "输入答案后按 Enter 核对，或留空按空格直接翻面"
            : "Type answer + Enter to check, or leave empty to reveal"
        }
        onChange={(e) => setInputValue(e.target.value)}
      />
      {!revealed && (
        <button
          type="submit"
          className="primary quiz-action-btn"
          disabled={checking || busy}
        >
          <span>
            {inputValue.trim()
              ? isZh
                ? "核对 / 查看答案"
                : "Check / Reveal"
              : t("quiz.anki.revealBtn")}
          </span>
          {!inputValue.trim() && (
            <span className="quiz-shortcut-kbd">{shortcuts.ankiReveal}</span>
          )}
        </button>
      )}
    </form>
  );

  const revealDetails = revealed && (
    <>
      {checkError && (
        <div className="quiz-retry-error" style={{ marginTop: 0 }}>
          {checkError}
        </div>
      )}

      {checkResult && (
        <div
          className={`quiz-anki-check-banner ${
            checkResult.correct
              ? "quiz-anki-check-banner--ok"
              : "quiz-anki-check-banner--wrong"
          }`}
        >
          <span>{matchLabel}</span>
          {checkResult.normalized_input && (
            <span style={{ fontWeight: 400, fontSize: 12.5 }}>
              {isZh ? "你的作答" : "Your input"}: {inputValue.trim()}
            </span>
          )}
        </div>
      )}

      <div className="quiz-anki-answer-box">
        <div style={{ fontSize: 20, fontWeight: 700 }}>
          {checkResult?.expected_canonical || dimResolved.canonical}
        </div>
        {dimResolved.aliases.length > 0 && (
          <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
            {t("quiz.player.aliasesLabel")}: {dimResolved.aliases.join(", ")}
          </div>
        )}
        {explanationText && (
          <div style={{ fontSize: 13, marginTop: 8 }}>{explanationText}</div>
        )}
      </div>

      {item.card_id && (
        <div>
          <button
            type="button"
            className="quiz-compact-btn"
            onClick={() => onOpenCard(item.card_id)}
          >
            {t("quiz.card.viewCard")}
          </button>
        </div>
      )}
    </>
  );

  if (isVisual) {
    return (
      <div className="quiz-question-card">
        <div className="quiz-anki-split">
          <div className="quiz-anki-split-left">
            {metaBar}
            <div className="quiz-prompt-text">{promptText}</div>
            {promptSub && (
              <div className="muted" style={{ fontSize: 13.5 }}>
                {promptSub}
              </div>
            )}
            <QuizAssetViewer
              assetRef={item.asset_ref}
              payload={item.payload}
              deckId={deck.id}
              alt={promptText}
            />
          </div>

          <div className="quiz-anki-split-right">
            {inputRow}
            {revealDetails}
            {revealed && (
              <div className="quiz-anki-rating-col">
                {RATING_KEYS.map((key) => {
                  const preview = ratingPreviews[key];
                  const binding = getRateShortcut(key);
                  return (
                    <button
                      key={key}
                      type="button"
                      disabled={busy}
                      className={`quiz-fsrs-btn quiz-anki-fsrs-hover quiz-fsrs-btn--${key}`}
                      onClick={() => onRate(key)}
                    >
                      <span className="quiz-anki-rating-label">
                        <span>{t(`quiz.anki.rate.${key}`)}</span>
                        <span className="quiz-shortcut-kbd">{binding}</span>
                      </span>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {preview?.interval_label ?? ""}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="quiz-question-card">
      <div className="quiz-anki-card-text-wrap">
        {metaBar}
        <div className="quiz-prompt-text">{promptText}</div>
        {promptSub && (
          <div className="muted" style={{ fontSize: 13.5, marginTop: 4 }}>
            {promptSub}
          </div>
        )}

        <div
          style={{
            marginTop: 18,
            display: "flex",
            flexDirection: "column",
            gap: 14,
          }}
        >
          {inputRow}
          {revealDetails}
          {revealed && (
            <div className="quiz-fsrs-rating-bar">
              {RATING_KEYS.map((key) => {
                const preview = ratingPreviews[key];
                const binding = getRateShortcut(key);
                return (
                  <button
                    key={key}
                    type="button"
                    disabled={busy}
                    className={`quiz-fsrs-btn quiz-anki-fsrs-hover quiz-fsrs-btn--${key}`}
                    onClick={() => onRate(key)}
                  >
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        fontWeight: 600,
                      }}
                    >
                      <span>{t(`quiz.anki.rate.${key}`)}</span>
                      <span className="quiz-shortcut-kbd">{binding}</span>
                    </span>
                    <span className="muted" style={{ fontSize: 12 }}>
                      {preview?.interval_label ?? ""}
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
