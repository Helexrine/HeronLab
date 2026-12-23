import React, { useState } from "react";
import { useI18n, type TranslationKey } from "../../i18n";
import "./textDoubts.css";

export type DoubtDecision = "" | "accept" | "keep" | "custom";

/** One doubt about a text, as `backend/core/text_check.py` keeps it. */
export interface TextDoubt {
  id: string;
  from: string;
  /** Empty if nothing is suggested. */
  to: string;
  reason: string;
  confident: boolean;
  decision: DoubtDecision;
  custom: string;
  /** Its place in the text is lost: shown, but no longer to be decided. */
  history?: boolean;
}

/** What stands in the text now, decided or not. */
export const doubtValue = (d: TextDoubt): string => {
  if (d.decision === "custom") return d.custom || d.from;
  if (d.decision === "accept" || (!d.decision && d.confident)) return d.to || d.from;
  return d.from;
};

const STATE: Record<Exclude<DoubtDecision, "">, TranslationKey> = {
  accept: "doubt.accepted",
  keep: "doubt.kept",
  custom: "doubt.edited",
};

export interface TextDoubtListProps<T extends TextDoubt> {
  doubts: T[];
  busy?: boolean;
  /** The doubt that is also marked at its source. */
  focused: string;
  onFocus: (doubt: T) => void;
  onDecide: (doubt: T, decision: DoubtDecision, custom?: string) => void;
  onAcceptConfident: () => void;
  /** Where to see the original, such as a page number or a link to a moment. */
  renderSource: (doubt: T) => React.ReactNode;
  /** Shows the doubtful and suggested words, such as with formulas typeset; plain text if left out. */
  renderText?: (text: string) => React.ReactNode;
  /** Certain changes count as made: they can be taken back, but do not wait for the user. */
  confidentIsDone?: boolean;
  /** A remark under the heading of the certain changes. */
  confidentHint?: string;
}

/** Everything doubtful in a text, the unsure ones first, with the user's decision on each. */
export function TextDoubtList<T extends TextDoubt>(props: TextDoubtListProps<T>) {
  const { t } = useI18n();
  const { doubts, busy, confidentIsDone, confidentHint, onAcceptConfident } = props;
  const unsure = doubts.filter((d) => !d.confident);
  const sure = doubts.filter((d) => d.confident);
  const openUnsure = unsure.filter((d) => !d.decision).length;
  const openSure = sure.filter((d) => !d.decision).length;
  const row = (doubt: T) => <DoubtRow key={doubt.id} doubt={doubt} {...props} />;

  return (
    <div className="doubt-list">
      <h4>{t("doubt.unsureCount", { open: openUnsure, count: unsure.length })}</h4>
      {unsure.length === 0 && <p className="doubt-hint">{t("doubt.noUnsure")}</p>}
      {unsure.map(row)}
      <div className="doubt-head">
        <h4>{t("doubt.sureCount", { count: sure.length })}</h4>
        {openSure > 0 && (
          <button type="button" className="doubt-btn" disabled={busy} onClick={onAcceptConfident}>
            {t("doubt.acceptSure", { count: openSure })}
          </button>
        )}
      </div>
      {sure.length === 0 && <p className="doubt-hint">{t("doubt.noSure")}</p>}
      {sure.length > 0 && confidentIsDone && <p className="doubt-hint">{t("doubt.sureIsDone")}</p>}
      {sure.length > 0 && confidentHint && <p className="doubt-hint">{confidentHint}</p>}
      {sure.map(row)}
    </div>
  );
}

function DoubtRow<T extends TextDoubt>({
  doubt,
  busy,
  focused,
  onFocus,
  onDecide,
  renderSource,
  renderText = (text) => text,
  confidentIsDone,
}: TextDoubtListProps<T> & { doubt: T }) {
  const { t } = useI18n();
  const [text, setText] = useState<string | null>(null);
  const { decision, confident, history } = doubt;
  const replacement = decision === "custom" ? doubt.custom : doubt.to;
  const usesReplacement = replacement !== "" && doubtValue(doubt) === replacement;
  const other = decision || confident ? "doubt-out" : ""; // an open suggestion is not yet refused
  const waits = !decision && !(confident && confidentIsDone);
  const state = decision ? STATE[decision] : confident ? "doubt.sure" : "doubt.unsure";
  const source = renderSource(doubt);
  const gap = source ? " · " : ""; // nothing to separate from when a module names no place

  const choose = (next: DoubtDecision, custom?: string) => {
    setText(null);
    onDecide(doubt, next, custom);
  };
  const option = (value: DoubtDecision, label: TranslationKey, onClick: () => void) => (
    <button
      type="button"
      className="doubt-btn"
      aria-pressed={decision === value}
      disabled={busy}
      onClick={onClick}
    >
      {t(label)}
    </button>
  );

  return (
    <div data-doubt={doubt.id} className={`doubt-item${focused === doubt.id ? " is-focused" : ""}`}>
      <div className="doubt-row">
        <button type="button" className="doubt-word" onClick={() => onFocus(doubt)}>
          <span className={usesReplacement ? other : "doubt-in"}>{renderText(doubt.from)}</span>
          {replacement && (
            <>
              {" → "}
              <span className={usesReplacement ? "doubt-in" : other}>{renderText(replacement)}</span>
            </>
          )}
        </button>
        <span className={`badge ${waits ? (confident ? "done" : "running") : ""}`}>{t(state)}</span>
      </div>
      <div className="doubt-hint">
        {source}
        {doubt.reason && `${gap}${doubt.reason}`}
        {!doubt.to && `${source || doubt.reason ? " · " : ""}${t("doubt.noSuggestion")}`}
      </div>
      {history ? (
        <div className="doubt-hint">{t("doubt.history")}</div>
      ) : text === null ? (
        <div className="doubt-actions">
          {doubt.to && option("accept", "doubt.accept", () => choose("accept"))}
          {option("keep", "doubt.keep", () => choose("keep"))}
          {option("custom", "doubt.own", () => setText(doubt.custom || doubt.to || doubt.from))}
          {decision && (
            <button type="button" className="doubt-btn" disabled={busy} onClick={() => choose("")}>
              {t("doubt.undo")}
            </button>
          )}
        </div>
      ) : (
        <form
          className="doubt-actions"
          onSubmit={(e) => {
            e.preventDefault();
            choose("custom", text);
          }}
        >
          <input
            type="text"
            autoFocus
            aria-label={t("doubt.replacement", { text: doubt.from })}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button type="submit" className="doubt-btn" disabled={busy || !text.trim()}>
            {t("doubt.apply")}
          </button>
          <button type="button" className="doubt-btn" onClick={() => setText(null)}>
            {t("common.cancel")}
          </button>
        </form>
      )}
    </div>
  );
}
