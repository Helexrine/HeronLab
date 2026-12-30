import React, { useState } from "react";
import { useI18n } from "../../../i18n";

interface SectionPickerProps {
  names: string[];
  selected: string[];
  onChange: (next: string[]) => void;
}

/** Searchable chapter list; "select all" and "clear" act on what the search shows. */
export const SectionPicker: React.FC<SectionPickerProps> = ({ names, selected, onChange }) => {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const needle = query.trim().toLowerCase();
  const shown = needle ? names.filter((n) => n.toLowerCase().includes(needle)) : names;
  const chosen = new Set(selected);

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
          onClick={() => onChange([...new Set([...selected, ...shown])])}
        >
          {t("quiz.flash.selectAll")}
        </button>
        <button
          type="button"
          className="quiz-compact-btn"
          onClick={() => onChange(selected.filter((n) => !shown.includes(n)))}
        >
          {t("quiz.flash.clear")}
        </button>
      </div>
      <div className="quiz-section-list">
        {shown.map((name) => (
          <button
            key={name}
            type="button"
            aria-pressed={chosen.has(name)}
            className={`quiz-compact-btn${chosen.has(name) ? " active" : ""}`}
            onClick={() =>
              onChange(chosen.has(name) ? selected.filter((n) => n !== name) : [...selected, name])
            }
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  );
};
