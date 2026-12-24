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

/** How a mark looks and what it says, also for texts that are rendered and cannot use `MarkedText`. */
export function useMarkLook() {
  const { t } = useI18n();
  return (doubt: TextDoubt, focused: boolean): { className: string; title: string } => {
    const changed = doubtValue(doubt) !== doubt.from;
    const open = !doubt.confident && !doubt.decision;
    const title = open
      ? doubt.to
        ? t("doubt.guess", { text: doubt.to })
        : t("doubt.pleaseCheck")
      : changed
        ? t("doubt.was", { text: doubt.from })
        : t("doubt.keptMark");
    const state = open ? "open" : changed ? "changed" : "kept";
    return { className: `doubt-mark doubt-mark--${state}${focused ? " is-focused" : ""}`, title };
  };
}

/** A text with its doubtful and changed words marked; a click finds the entry in the list. */
export const MarkedText: React.FC<{
  text: string;
  marks: TextMark[];
  doubts: TextDoubt[];
  focused: string;
  onPick: (id: string) => void;
}> = ({ text, marks, doubts, focused, onPick }) => {
  const look = useMarkLook();
  const chars = useMemo(() => Array.from(text), [text]);
  const byId = useMemo(() => new Map(doubts.map((d) => [d.id, d])), [doubts]);
  const parts: React.ReactNode[] = [];
  let done = 0;
  for (const mark of marks) {
    const doubt = byId.get(mark.id);
    if (!doubt || mark.from < done) continue;
    parts.push(
      chars.slice(done, mark.from).join(""),
      <mark
        key={`${mark.id}-${mark.from}`}
        data-mark={mark.id}
        {...look(doubt, focused === mark.id)}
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
