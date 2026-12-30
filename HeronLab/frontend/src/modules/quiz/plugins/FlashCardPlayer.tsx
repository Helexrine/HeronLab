import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type QuizFlagReason,
  type QuizFlashState,
  type QuizItemRecord,
  type QuizPrivateCard,
} from "../../../api";
import { offerUndo } from "../../../components/framework/undo";
import { useI18n } from "../../../i18n";
import {
  DEFAULT_QUIZ_SHORTCUTS,
  matchesShortcut,
  type QuizShortcutSettings,
} from "../../../settings/appSettings";
import { CardImages, getCardImages, type CardImage } from "../components/CardImages";
import { FlaggedCardsDialog } from "../components/FlaggedCardsDialog";
import { QuizAssetViewer } from "../components/QuizAssetViewer";
import { SectionPicker } from "../components/SectionPicker";
import { notifyQuizMutated } from "../quizEvents";
import { resolveItemPrompt, resolveItemSectionTitle } from "../utils/quizI18n";

const FLAG_REASONS: QuizFlagReason[] = [
  "name_visible",
  "mechanism",
  "bad_crop",
  "wrong_reaction",
  "other",
];

type Scope = "all" | "sections" | "unknown";
type Result = "known" | "unknown";

interface FlashCardPlayerProps {
  deckId: string;
  items: QuizItemRecord[];
  shortcuts?: QuizShortcutSettings;
  /** Lets the card drawer open only once the answer is on screen. */
  onActiveCardChange: (cardId: string, unlocked: boolean) => void;
}

function shuffle(ids: string[], notFirst?: string): string[] {
  const out = [...ids];
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  if (out.length > 1 && out[0] === notFirst) out.push(out.shift()!);
  return out;
}

const textOf = (value: unknown) => (typeof value === "string" && value.trim() ? value : "");

const isOverview = (image: CardImage) => image.kind === "overview";

export const FlashCardPlayer: React.FC<FlashCardPlayerProps> = ({
  deckId,
  items,
  shortcuts = DEFAULT_QUIZ_SHORTCUTS,
  onActiveCardChange,
}) => {
  const { lang, t } = useI18n();
  const [states, setStates] = useState<Map<string, QuizFlashState> | null>(null);
  const [scope, setScope] = useState<Scope>("all");
  const [sections, setSections] = useState<string[]>([]);
  const [round, setRound] = useState<{ ids: string[]; pos: number; no: number }>({
    ids: [],
    pos: 0,
    no: 1,
  });
  const [tally, setTally] = useState({ known: 0, unknown: 0 });
  const [revealed, setRevealed] = useState(false);
  const [card, setCard] = useState<QuizPrivateCard | null>(null);
  const [flagOpen, setFlagOpen] = useState(false);
  const [reasons, setReasons] = useState<QuizFlagReason[]>([]);
  const [note, setNote] = useState("");
  const [listOpen, setListOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [input, setInput] = useState("");
  const [verdict, setVerdict] = useState<{ correct: boolean; input: string } | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [ambiguous, setAmbiguous] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const currentIdRef = useRef<string | undefined>(undefined);
  /** So that a doubled Enter cannot skip past the answer it has just opened. */
  const revealedAtRef = useRef(0);
  const statesRef = useRef(states);
  const rootRef = useRef<HTMLDivElement | null>(null);

  const byId = useMemo(() => new Map(items.map((item) => [item.id, item])), [items]);
  /** Chapters in book order, with how many cards each has. */
  const chapters = useMemo(() => {
    const counts = new Map<string, number>();
    items.forEach((item) => {
      if (item.section_title) {
        counts.set(item.section_title, (counts.get(item.section_title) ?? 0) + 1);
      }
    });
    return [...counts].map(([name, count]) => ({ name, count }));
  }, [items]);
  const flaggedCount = items.filter((item) => states?.get(item.id)?.flagged).length;

  const eligible = useCallback(
    (map: Map<string, QuizFlashState>) =>
      items
        .filter((item) => {
          const state = map.get(item.id);
          if (state?.flagged) return false;
          if (scope === "sections") return sections.includes(item.section_title);
          return scope === "all" || state?.last_result === "unknown";
        })
        .map((item) => item.id),
    [items, scope, sections]
  );

  const hideAnswer = useCallback(() => {
    setRevealed(false);
    setCard(null);
    setFlagOpen(false);
    setReasons([]);
    setNote("");
    setInput("");
    setVerdict(null);
    setAmbiguous(false);
  }, []);

  const startRound = useCallback(
    (map: Map<string, QuizFlashState>, no: number, notFirst?: string) => {
      setRound({ ids: shuffle(eligible(map), notFirst), pos: 0, no });
      setTally({ known: 0, unknown: 0 });
      hideAnswer();
    },
    [eligible, hideAnswer]
  );

  const applyStates = useCallback((next: Map<string, QuizFlashState>) => {
    statesRef.current = next;
    setStates(next);
  }, []);

  // Items are reloaded after every change to the deck, fixes and undos included.
  useEffect(() => {
    let cancelled = false;
    api
      .listQuizFlashStates(deckId)
      .then((res) => {
        if (cancelled) return;
        applyStates(new Map(res.states.map((s) => [s.item_id, s])));
      })
      .catch((err: unknown) => {
        if (!cancelled) setErrorMsg(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [deckId, items, applyStates]);

  // A new round when the states first arrive and whenever the scope changes.
  const loaded = states !== null;
  useEffect(() => {
    if (statesRef.current) startRound(statesRef.current, 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, scope, sections]);

  // Cards that stop being flagged come back at once; flagged or deleted ones drop out.
  const prevStatesRef = useRef<Map<string, QuizFlashState> | null>(null);
  useEffect(() => {
    const before = prevStatesRef.current;
    prevStatesRef.current = states;
    if (!states || !before) return;
    const allowed = new Set(eligible(states));
    setRound((r) => {
      const back = [...allowed].filter((id) => before.get(id)?.flagged && !r.ids.includes(id));
      const done = r.ids.slice(0, r.pos);
      const rest = r.ids.slice(r.pos).filter((id) => byId.has(id) && !states.get(id)?.flagged);
      return { ...r, ids: [...done, ...back, ...rest] };
    });
  }, [states, byId, eligible]);

  const currentId = round.ids[round.pos];
  const item = currentId ? byId.get(currentId) : undefined;

  useEffect(() => {
    onActiveCardChange(item?.card_id ?? "", revealed);
  }, [item?.card_id, revealed, onActiveCardChange]);

  // The next card starts at its top, however far down the last answer was read.
  useEffect(() => {
    hideAnswer();
    const root = rootRef.current;
    if (root && root.getBoundingClientRect().top < 0) root.scrollIntoView();
  }, [currentId, hideAnswer]);

  currentIdRef.current = currentId;
  useEffect(() => {
    if (!revealed && !flagOpen && !listOpen && !pickerOpen) {
      inputRef.current?.focus({ preventScroll: true });
    }
  }, [currentId, revealed, flagOpen, listOpen, pickerOpen]);

  const reveal = useCallback(() => {
    if (!item) return;
    revealedAtRef.current = Date.now();
    setRevealed(true);
    if (!item.card_id) return;
    api
      .getQuizCard(item.card_id)
      .then(setCard)
      .catch((err: unknown) => setErrorMsg(err instanceof Error ? err.message : String(err)));
  }, [item]);

  const grade = useCallback(
    async (result: Result) => {
      if (!item || !states || busy) return;
      setBusy(true);
      setErrorMsg("");
      try {
        const state = await api.recordQuizFlashResult(deckId, item.id, result);
        const next = new Map(states).set(item.id, state);
        applyStates(next);
        if (round.pos + 1 < round.ids.length) {
          setTally((v) => ({ ...v, [result]: v[result] + 1 }));
          setRound((r) => ({ ...r, pos: r.pos + 1 }));
          hideAnswer();
        } else {
          startRound(next, round.no + 1, item.id);
        }
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
    },
    [item, states, busy, deckId, round, applyStates, hideAnswer, startRound]
  );

  /** An empty box only turns the card over; an answer is checked first. */
  const submitAnswer = async () => {
    if (!item || busy) return;
    const answer = input.trim();
    if (!answer) {
      reveal();
      return;
    }
    const itemId = item.id;
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await api.checkQuizAnswer(deckId, itemId, answer);
      if (currentIdRef.current !== itemId) return;
      // It could be another reaction too: keep the card and let the name be finished.
      if (res.match_type === "ambiguous") {
        setAmbiguous(true);
        return;
      }
      setVerdict({ correct: res.correct, input: answer });
      reveal();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const picked: Result | null = verdict ? (verdict.correct ? "known" : "unknown") : null;

  const submitFlag = async () => {
    if (!item || !states || busy) return;
    const itemId = item.id;
    setBusy(true);
    setErrorMsg("");
    try {
      const state = await api.flagQuizFlashItem(deckId, itemId, reasons, note);
      applyStates(new Map(states).set(itemId, state));
      hideAnswer();
      offerUndo({
        groupKey: `quiz-flag:${deckId}`,
        message: (count) => t("quiz.flash.flagged", { count }),
        undo: async () => {
          await api.unflagQuizFlashItem(deckId, itemId);
          notifyQuizMutated(deckId);
        },
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const unflag = async (itemId: string) => {
    const state = await api.unflagQuizFlashItem(deckId, itemId);
    applyStates(new Map(statesRef.current ?? []).set(itemId, state));
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      if (!item || listOpen || flagOpen || pickerOpen) return;
      if (document.querySelector(".modal-backdrop")) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest?.(".quiz-side-card-drawer, input, textarea, select")) return;
      if (target?.isContentEditable) return;
      if (!revealed) {
        if (matchesShortcut(e, shortcuts.sequentialReveal)) {
          e.preventDefault();
          reveal();
        }
      } else if (e.key === "1" || e.key === "2") {
        e.preventDefault();
        void grade(e.key === "1" ? "known" : "unknown");
      } else if (
        picked &&
        (e.key === "Enter" || matchesShortcut(e, shortcuts.sequentialNext)) &&
        !target?.closest?.("button, summary") &&
        Date.now() - revealedAtRef.current > 300
      ) {
        e.preventDefault();
        void grade(picked);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [item, listOpen, flagOpen, pickerOpen, revealed, picked, shortcuts, reveal, grade]);

  const toggle = <T,>(list: T[], value: T) =>
    list.includes(value) ? list.filter((v) => v !== value) : [...list, value];

  const page = (item?.payload?.source as { book_page?: unknown } | undefined)?.book_page;
  const aliases = item?.aliases ?? [];
  const explanation = textOf(item?.payload?.explanation);
  const rawCrops = item?.payload?.explanation_images;
  const crops = Array.isArray(rawCrops) ? rawCrops.map(textOf).filter(Boolean) : [];
  const overview = textOf(card?.structured?.overview);
  const hasOverview = Boolean(overview) || getCardImages(card).some(isOverview);
  // Cards with their own explanations read them before the pictures; older ones keep theirs.
  const textFirst = Boolean(explanation || crops.length || hasOverview);
  const images = <CardImages card={card} deckId={deckId} show={(image) => !isOverview(image)} />;
  const body = card?.body_md && <div className="quiz-card-body-md">{card.body_md}</div>;

  return (
    <div className="quiz-flash" ref={rootRef}>
      <div className="quiz-player-status-bar">
        <div className="quiz-segmented-bar">
          {(["all", "sections", "unknown"] as Scope[]).map((value) => (
            <button
              key={value}
              type="button"
              className={scope === value ? "active" : ""}
              onClick={() => {
                setScope(value);
                setPickerOpen(value === "sections" && sections.length === 0);
              }}
            >
              {t(`quiz.flash.scope.${value}`)}
            </button>
          ))}
        </div>
        {item && (
          <span className="muted" style={{ fontVariantNumeric: "tabular-nums" }}>
            {t("quiz.flash.progress", {
              round: round.no,
              index: round.pos + 1,
              total: round.ids.length,
              known: tally.known,
              unknown: tally.unknown,
            })}
          </span>
        )}
        <button type="button" className="quiz-compact-btn" onClick={() => setListOpen(true)}>
          {t("quiz.flash.flaggedTitle")} ({flaggedCount})
        </button>
      </div>

      {scope === "sections" && (
        <div className="row" style={{ gap: 8 }}>
          <button
            type="button"
            className="quiz-compact-btn"
            aria-expanded={pickerOpen}
            onClick={() => setPickerOpen((v) => !v)}
          >
            {t(pickerOpen ? "quiz.flash.pickerDone" : "quiz.flash.pickSections", {
              count: sections.length,
            })}
          </button>
        </div>
      )}
      {scope === "sections" && pickerOpen && (
        <SectionPicker chapters={chapters} selected={sections} onChange={setSections} />
      )}

      {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}

      {scope === "sections" && pickerOpen ? null : !states ? (
        <div className="muted">{t("common.loading")}</div>
      ) : !item ? (
        <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span className="muted">{t("quiz.flash.empty")}</span>
          {eligible(states).length > 0 && (
            <button type="button" onClick={() => startRound(states, 1)}>
              {t("quiz.player.restartRound")}
            </button>
          )}
        </div>
      ) : (
        <div className="quiz-question-card quiz-flash-card" data-item-id={item.id}>
          <div className="quiz-prompt-text">{resolveItemPrompt(item, lang)}</div>
          {item.asset_ref && (
            <div className="quiz-card-image">
              <QuizAssetViewer
                key={item.id}
                assetRef={item.asset_ref}
                payload={item.payload}
                deckId={deckId}
                alt={resolveItemPrompt(item, lang)}
                hideErrorRef
              />
            </div>
          )}

          {!revealed && (
            <input
              key={item.id}
              ref={inputRef}
              type="text"
              className="quiz-flash-input"
              value={input}
              autoComplete="off"
              spellCheck={false}
              placeholder={t("quiz.flash.answer")}
              aria-label={t("quiz.flash.answer")}
              onChange={(e) => {
                setInput(e.target.value);
                setAmbiguous(false);
              }}
              onKeyDown={(e) => {
                // An Enter that only picks a word in an input method is not an answer.
                if (e.nativeEvent.isComposing || e.keyCode === 229 || e.repeat) return;
                if (e.key === "Enter") {
                  e.preventDefault();
                  void submitAnswer();
                } else if (!input && matchesShortcut(e.nativeEvent, shortcuts.sequentialReveal)) {
                  e.preventDefault();
                  reveal();
                }
              }}
            />
          )}

          {!revealed && ambiguous && (
            <div className="status-inline status-inline--warning" data-ambiguous="">
              {t("quiz.flash.ambiguous")}
            </div>
          )}

          {revealed && verdict && (
            <div
              className={`status-inline status-inline--${verdict.correct ? "success" : "error"}`}
              data-verdict={verdict.correct ? "right" : "wrong"}
            >
              {t(verdict.correct ? "quiz.flash.right" : "quiz.flash.wrong", { input: verdict.input })}
            </div>
          )}

          {revealed && (
            <div className="quiz-flash-back">
              <div>
                <div className="quiz-prompt-text">{item.answer_canonical}</div>
                {aliases.length > 0 && <div className="muted">{aliases.join(" / ")}</div>}
                <div className="muted" style={{ fontSize: 12.5 }}>
                  {[
                    resolveItemSectionTitle(item, lang) !== item.answer_canonical
                      ? resolveItemSectionTitle(item, lang)
                      : "",
                    page != null ? t("quiz.flash.bookPage", { page: String(page) }) : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              {explanation && (
                <div className="quiz-card-body-md" data-explanation="">
                  {explanation}
                </div>
              )}
              {crops.map((ref) => (
                <div key={ref} className="quiz-card-image" data-explanation-image="">
                  <QuizAssetViewer assetRef={ref} deckId={deckId} alt={item.answer_canonical} />
                </div>
              ))}
              {textFirst ? body : images}
              {textFirst ? images : body}
              {hasOverview && (
                <details key={item.id} className="quiz-flash-overview">
                  <summary>{t("quiz.flash.overview")}</summary>
                  {overview && <div className="quiz-card-body-md">{overview}</div>}
                  <CardImages card={card} deckId={deckId} show={isOverview} />
                </details>
              )}
            </div>
          )}

          <div className="quiz-flash-actions">
            {revealed ? (
              <>
                <button
                  type="button"
                  className={`quiz-action-btn${picked !== "unknown" ? " primary" : ""}`}
                  aria-pressed={picked === "known"}
                  disabled={busy}
                  onClick={() => void grade("known")}
                >
                  {t("quiz.flash.known")} <kbd>1</kbd>
                </button>
                <button
                  type="button"
                  className={`quiz-action-btn${picked === "unknown" ? " primary" : ""}`}
                  aria-pressed={picked === "unknown"}
                  disabled={busy}
                  onClick={() => void grade("unknown")}
                >
                  {t("quiz.flash.unknown")} <kbd>2</kbd>
                </button>
              </>
            ) : (
              <button
                type="button"
                className="primary quiz-action-btn"
                disabled={busy}
                onClick={() => void submitAnswer()}
              >
                {t("quiz.player.revealAnswer")}
              </button>
            )}
            <button
              type="button"
              className="quiz-compact-btn quiz-flash-flag-btn"
              aria-expanded={flagOpen}
              onClick={() => setFlagOpen((v) => !v)}
            >
              {t("quiz.flash.flag")}
            </button>
          </div>

          {flagOpen && (
            <div className="quiz-flash-flag-panel">
              <div className="quiz-flash-chips">
                {FLAG_REASONS.map((reason) => (
                  <label key={reason} className="row" style={{ gap: 4, alignItems: "center" }}>
                    <input
                      type="checkbox"
                      data-tick="single"
                      checked={reasons.includes(reason)}
                      onChange={() => setReasons((v) => toggle(v, reason))}
                    />
                    {t(`quiz.flash.reason.${reason}`)}
                  </label>
                ))}
              </div>
              <input
                type="text"
                value={note}
                maxLength={2000}
                placeholder={t("quiz.flash.note")}
                aria-label={t("quiz.flash.note")}
                onChange={(e) => setNote(e.target.value)}
              />
              <div className="row" style={{ gap: 8, justifyContent: "flex-end" }}>
                <button type="button" className="quiz-compact-btn" onClick={() => setFlagOpen(false)}>
                  {t("common.cancel")}
                </button>
                <button
                  type="button"
                  className="primary quiz-compact-btn"
                  disabled={busy}
                  onClick={() => void submitFlag()}
                >
                  {t("common.confirm")}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {listOpen && states && (
        <FlaggedCardsDialog
          deckId={deckId}
          items={items}
          states={states}
          onUnflag={unflag}
          onClose={() => setListOpen(false)}
        />
      )}
    </div>
  );
};
