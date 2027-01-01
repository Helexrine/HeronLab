import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { quizApi, type QuizItemRecord, type QuizMatchInputResult } from "../api";
import { useI18n } from "../../../i18n";
import { resolveDimensionAnswer } from "../utils/quizDimensions";
import { resolveItemPrompt, resolveItemSectionTitle } from "../utils/quizI18n";

interface ListFillPlayerProps {
  deckId: string;
  items: QuizItemRecord[];
  shuffle: boolean;
  activeDimensionKey?: string;
  elapsedSec: number;
  enrolledItemIds: Set<string>;
  enrollBusy: boolean;
  onFirstAnswer: () => void;
  onResetRound: () => void;
  onToggleShuffle: () => void;
  /** Left out when nothing can be added to review. */
  onEnrollItems?: (itemIds: string[]) => void;
  onOpenCard: (cardId: string) => void;
  onRecordAttempt: (score: number, total: number, detail: Record<string, unknown>) => void;
}

/** How a filled row was answered. */
type Filled = "exact" | "fuzzy";

function shuffled<T>(list: T[]): T[] {
  const copy = [...list];
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

const formatTime = (sec: number) =>
  `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;

/**
 * The whole deck on one screen: type into one box and every row the answer fits
 * is filled in, or click a row to answer that one.
 */
export const ListFillPlayer: React.FC<ListFillPlayerProps> = ({
  deckId,
  items,
  shuffle,
  activeDimensionKey,
  elapsedSec,
  enrolledItemIds,
  enrollBusy,
  onFirstAnswer,
  onResetRound,
  onToggleShuffle,
  onEnrollItems,
  onOpenCard,
  onRecordAttempt,
}) => {
  const { lang, t } = useI18n();
  const [filled, setFilled] = useState<Map<string, Filled>>(new Map());
  const [gaveUp, setGaveUp] = useState(false);
  const [text, setText] = useState("");
  const [note, setNote] = useState<"" | "noMatch" | "hasLonger">("");
  const [rowId, setRowId] = useState("");
  const [rowText, setRowText] = useState("");
  const [rowWrong, setRowWrong] = useState(false);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const composingRef = useRef(false);
  const filledRef = useRef(filled);
  const recordedRef = useRef(false);
  // Answers still on their way when a new round starts must not land in it.
  const roundRef = useRef(0);

  // Positions only change when the round, the order or the set of items does.
  const idList = items.map((it) => it.id).join("|");
  const order = useMemo(() => {
    const ids = idList ? idList.split("|") : [];
    return shuffle ? shuffled(ids) : ids;
  }, [idList, shuffle, round]);
  const byId = new Map(items.map((it) => [it.id, it]));
  const rows = order.map((id) => byId.get(id)).filter((it): it is QuizItemRecord => !!it);

  const filledCount = rows.filter((it) => filled.has(it.id)).length;
  const finished = gaveUp || (rows.length > 0 && filledCount === rows.length);
  const missedIds = finished
    ? rows.filter((it) => !filled.has(it.id)).map((it) => it.id)
    : [];

  const restart = useCallback(() => {
    roundRef.current += 1;
    filledRef.current = new Map();
    recordedRef.current = false;
    setFilled(filledRef.current);
    setGaveUp(false);
    setText("");
    setNote("");
    setRowId("");
    setError("");
    setRound((n) => n + 1);
    onResetRound();
    window.requestAnimationFrame(() => inputRef.current?.focus());
  }, [onResetRound]);

  // A new answer dimension is a new round.
  useEffect(() => {
    restart();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deckId, activeDimensionKey]);

  useEffect(() => {
    if (!finished || recordedRef.current) return;
    recordedRef.current = true;
    onRecordAttempt(filledCount, rows.length, {
      sub_mode: "list_fill",
      dimension_key: activeDimensionKey || null,
      wrong_item_ids: missedIds,
    });
  });

  const fill = (ids: string[], how: Filled) => {
    const next = new Map(filledRef.current);
    for (const id of ids) if (!next.has(id)) next.set(id, how);
    filledRef.current = next;
    setFilled(next);
  };

  /** ``submitted`` is Enter; otherwise the player is still typing. */
  const tryMatch = async (value: string, submitted: boolean) => {
    setNote("");
    if (!value.trim() || finished) return;
    onFirstAnswer();
    const asked = roundRef.current;
    let res: QuizMatchInputResult;
    try {
      res = await quizApi.matchQuizDeckInput(deckId, value, [...filledRef.current.keys()], {
        dimension_key: activeDimensionKey,
        exact_only: !submitted,
      });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
      return;
    }
    if (asked !== roundRef.current) return;
    setError("");
    const hits = (res.matches || []).filter((m) => m.item_id && !filledRef.current.has(m.item_id));
    const unchanged = inputRef.current?.value === value;
    if (hits.length === 0) {
      if (!submitted || !unchanged) return;
      // Enter on an answer that already filled its row just clears the box.
      const typed = value.trim().toLowerCase();
      const already = rows.some(
        (it) =>
          filledRef.current.has(it.id) &&
          resolveDimensionAnswer(it, activeDimensionKey).canonical.toLowerCase() === typed
      );
      if (already) {
        setText("");
      } else {
        setNote("noMatch");
        inputRef.current?.select();
      }
      return;
    }
    fill(
      hits.map((m) => String(m.item_id)),
      hits[0].match_type === "fuzzy" ? "fuzzy" : "exact"
    );
    if (!unchanged) return;
    if (res.has_longer && !submitted) setNote("hasLonger");
    else setText("");
  };

  const submitRow = async (item: QuizItemRecord) => {
    if (!rowText.trim()) return;
    onFirstAnswer();
    const asked = roundRef.current;
    try {
      const res = await quizApi.checkQuizAnswer(
        deckId,
        item.id,
        rowText,
        activeDimensionKey || undefined
      );
      if (asked !== roundRef.current) return;
      setError("");
      if (!res.correct) {
        setRowWrong(true);
        return;
      }
      fill([item.id], res.match_type === "fuzzy" ? "fuzzy" : "exact");
      setRowId("");
      inputRef.current?.focus();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const openRow = (id: string) => {
    setRowId(id);
    setRowText("");
    setRowWrong(false);
  };

  const notYetEnrolled = missedIds.filter((id) => !enrolledItemIds.has(id));
  let lastSection = "";

  return (
    <div className="quiz-list-fill">
      <div className="quiz-list-fill-bar">
        <input
          ref={inputRef}
          type="text"
          className="quiz-list-fill-input"
          value={text}
          disabled={finished}
          autoComplete="off"
          spellCheck={false}
          placeholder={t("quiz.list.placeholder")}
          aria-label={t("quiz.list.placeholder")}
          onChange={(e) => {
            setText(e.target.value);
            if (!composingRef.current) void tryMatch(e.target.value, false);
          }}
          onCompositionStart={() => {
            composingRef.current = true;
          }}
          onCompositionEnd={(e) => {
            composingRef.current = false;
            void tryMatch(e.currentTarget.value, false);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
            e.preventDefault();
            void tryMatch(e.currentTarget.value, true);
          }}
        />
        <strong className="quiz-list-fill-score">
          {filledCount} / {rows.length}
        </strong>
        <span className="muted quiz-list-fill-time">{formatTime(elapsedSec)}</span>
        <button
          type="button"
          className="quiz-compact-btn"
          disabled={filledCount > 0 && !finished}
          onClick={() => {
            onToggleShuffle();
            restart();
          }}
        >
          {shuffle ? t("quiz.player.orderShuffle") : t("quiz.player.orderSequential")}
        </button>
        {finished ? (
          <button type="button" className="primary quiz-compact-btn" onClick={restart}>
            {t("quiz.player.restartRound")}
          </button>
        ) : (
          <button
            type="button"
            className="quiz-compact-btn"
            onClick={() => {
              setRowId("");
              setGaveUp(true);
            }}
          >
            {t("quiz.list.giveUp")}
          </button>
        )}
      </div>

      <div className="quiz-list-fill-note muted" aria-live="polite">
        {note === "noMatch" && t("quiz.list.noMatch")}
        {note === "hasLonger" && t("quiz.list.hasLonger")}
      </div>
      {error && <div className="status-inline status-inline--error">{error}</div>}

      {onEnrollItems && finished && missedIds.length > 0 && (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className="quiz-compact-btn"
            disabled={enrollBusy || notYetEnrolled.length === 0}
            onClick={() => onEnrollItems(notYetEnrolled)}
          >
            {t("quiz.review.addWrong")} ({notYetEnrolled.length})
          </button>
        </div>
      )}

      <ol className="quiz-list-fill-rows">
        {rows.map((item, index) => {
          const how = filled.get(item.id);
          const missed = finished && !how;
          const shown = Boolean(how) || missed;
          const section = shuffle ? "" : resolveItemSectionTitle(item, lang);
          const heading = section !== lastSection ? section : "";
          lastSection = section;
          const prompt = resolveItemPrompt(item, lang);
          return (
            <React.Fragment key={item.id}>
              {heading && <li className="quiz-list-fill-section">{heading}</li>}
              <li
                className={`quiz-list-fill-row${how ? " is-filled" : ""}${missed ? " is-missed" : ""}`}
                data-item-id={item.id}
              >
                <span className="quiz-list-fill-index muted">{index + 1}</span>
                <span className="quiz-list-fill-prompt">{prompt}</span>
                {shown ? (
                  <span className="quiz-list-fill-answer">
                    {resolveDimensionAnswer(item, activeDimensionKey).canonical}
                    {how === "fuzzy" && (
                      <span className="muted quiz-list-fill-fuzzy">
                        {t("quiz.list.fuzzy")}
                      </span>
                    )}
                    {item.card_id && (
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        onClick={() => onOpenCard(item.card_id)}
                      >
                        {t("quiz.manage.card")}
                      </button>
                    )}
                  </span>
                ) : rowId === item.id ? (
                  <input
                    type="text"
                    autoFocus
                    autoComplete="off"
                    spellCheck={false}
                    className={`quiz-list-fill-row-input${rowWrong ? " is-wrong" : ""}`}
                    aria-label={prompt}
                    value={rowText}
                    onChange={(e) => {
                      setRowText(e.target.value);
                      setRowWrong(false);
                    }}
                    onKeyDown={(e) => {
                      if (e.nativeEvent.isComposing) return;
                      if (e.key === "Escape") setRowId("");
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void submitRow(item);
                      }
                    }}
                    onBlur={() => {
                      if (!rowText.trim()) setRowId("");
                    }}
                  />
                ) : (
                  <button
                    type="button"
                    className="quiz-list-fill-blank"
                    aria-label={t("quiz.list.answerRow", { n: index + 1 })}
                    onClick={() => openRow(item.id)}
                  />
                )}
              </li>
            </React.Fragment>
          );
        })}
      </ol>
    </div>
  );
};
