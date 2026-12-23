import React, { useMemo } from "react";
import { useI18n } from "../../i18n";
import { doubtValue, type TextDoubt } from "./TextDoubtList";
import "./textDoubts.css";

/** Where a doubt stands in the text shown. Offsets count characters as Python does, by code point. */
export interface TextMark {
  id: string;
  from: number;
  to: number;
}

/** A text with its doubtful and changed words marked; a click finds the entry in the list. */
export const MarkedText: React.FC<{
  text: string;
  marks: TextMark[];
  doubts: TextDoubt[];
  focused: string;
  onPick: (id: string) => void;
}> = ({ text, marks, doubts, focused, onPick }) => {
  const { t } = useI18n();
  const chars = useMemo(() => Array.from(text), [text]);
  const byId = useMemo(() => new Map(doubts.map((d) => [d.id, d])), [doubts]);
  const parts: React.ReactNode[] = [];
  let done = 0;
  for (const mark of marks) {
    const doubt = byId.get(mark.id);
    if (!doubt || mark.from < done) continue;
    const changed = doubtValue(doubt) !== doubt.from;
    const open = !doubt.confident && !doubt.decision;
    const title = open
      ? doubt.to
        ? t("doubt.guess", { text: doubt.to })
        : t("doubt.pleaseCheck")
      : changed
        ? t("doubt.was", { text: doubt.from })
        : t("doubt.keptMark");
    parts.push(
      chars.slice(done, mark.from).join(""),
      <mark
        key={`${mark.id}-${mark.from}`}
        data-mark={mark.id}
        className={`doubt-mark doubt-mark--${open ? "open" : changed ? "changed" : "kept"}${
          focused === mark.id ? " is-focused" : ""
        }`}
        title={title}
        onClick={() => onPick(mark.id)}
      >
        {chars.slice(mark.from, mark.to).join("")}
      </mark>
    );
    done = mark.to;
  }
  parts.push(chars.slice(done).join(""));
  return <>{parts}</>;
};
