import React, { useRef, useState } from "react";
import { picked, useDragPick } from "../../../components/framework/useDragPick";
import { useI18n } from "../../../i18n";

interface SectionPickerProps {
  chapters: { name: string; count: number }[];
  selected: string[];
  onChange: (next: string[]) => void;
}

/** Searchable chapter list; "select all" and "clear" act on what the search shows. */
export const SectionPicker: React.FC<SectionPickerProps> = ({ chapters, selected, onChange }) => {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = needle ? chapters.filter((c) => c.name.toLowerCase().includes(needle)) : chapters;
  const chosen = new Set(selected);
  /** Where a Shift range starts: the row ticked last. */
  const anchor = useRef<string | null>(null);
  const listRef = useDragPick((ids, checked) => onChange([...picked(chosen, ids, checked)]));

  const toggle = (name: string, range: boolean) => {
    const names = shown.map((c) => c.name);
    const from = anchor.current === null ? -1 : names.indexOf(anchor.current);
    const to = names.indexOf(name);
    const ids =
      range && from >= 0 ? names.slice(Math.min(from, to), Math.max(from, to) + 1) : [name];
    anchor.current = name;
    onChange([...picked(chosen, ids, !chosen.has(name))]);
  };

  return (
    <div className="quiz-section-picker">
      <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <input
          type="search"
          value={query}
          placeholder={t("quiz.flash.searchSection")}
          aria-label={t("quiz.flash.searchSection")}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button
          type="button"
          className="quiz-compact-btn"
          onClick={() => onChange([...picked(chosen, shown.map((c) => c.name), true)])}
        >
          {t("quiz.flash.selectAll")}
        </button>
        <button
          type="button"
          className="quiz-compact-btn"
          onClick={() => onChange([...picked(chosen, shown.map((c) => c.name), false)])}
        >
          {t("quiz.flash.clear")}
        </button>
      </div>
      <div className="quiz-section-list" ref={listRef}>
        {shown.map(({ name, count }) => (
          <label key={name} className="quiz-section-row" data-pick-id={name}>
            <input
              type="checkbox"
              data-tick="row"
              checked={chosen.has(name)}
              onChange={(e) => toggle(name, (e.nativeEvent as MouseEvent).shiftKey)}
            />
            <span className="quiz-section-name">{name}</span>
            <span className="muted">{t("quiz.flash.cardCount", { count })}</span>
          </label>
        ))}
      </div>
    </div>
  );
};
