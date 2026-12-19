import React from "react";
import { useI18n } from "../i18n";

export interface CoverageProgressProps {
  total: number;
  covered: number;
  refined: number;
}

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

const swatchStyle = (background: string): React.CSSProperties => ({
  width: 10,
  height: 10,
  background,
  border: "1px solid var(--color-border)",
  display: "inline-block",
  flexShrink: 0,
});

const legendStyle: React.CSSProperties = {
  display: "inline-flex",
  flexWrap: "wrap",
  alignItems: "center",
  gap: 12,
};

const legendItemStyle: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 5,
};

// Fixed yellow so the coarse segment stays legible in both themes.
const COARSE_COLOR = "#fbbf24";

/** Refined (green) / TOC-level (yellow) / uncovered coverage bar shared by syllabus and textbook views. */
export const CoverageProgress: React.FC<CoverageProgressProps> = ({ total, covered, refined }) => {
  const { t } = useI18n();
  const safeTotal = Math.max(0, total);
  const safeCovered = clamp(covered, 0, safeTotal);
  const safeRefined = clamp(refined, 0, safeCovered);
  const coarse = safeCovered - safeRefined;
  const uncovered = safeTotal - safeCovered;
  const pct = safeTotal ? Math.round((safeCovered / safeTotal) * 100) : 0;
  const refinedPct = safeTotal ? (safeRefined / safeTotal) * 100 : 0;
  const coarsePct = safeTotal ? (coarse / safeTotal) * 100 : 0;

  return (
    <div>
      <div className="row" style={{ marginBottom: 8 }}>
        <strong>
          {t("textbook.library.covered")} {safeCovered}/{safeTotal} ({pct}%)
        </strong>
        <span className="muted" style={legendStyle}>
          <span style={legendItemStyle}>
            <span aria-hidden="true" style={swatchStyle("var(--color-success)")} />
            {t("textbook.library.refined")} {safeRefined}
          </span>
          <span style={legendItemStyle}>
            <span aria-hidden="true" style={swatchStyle(COARSE_COLOR)} />
            {t("textbook.library.coarse")} {coarse}
          </span>
          <span style={legendItemStyle}>
            <span aria-hidden="true" style={swatchStyle("var(--bg-surface-alt)")} />
            {t("textbook.library.uncovered")} {uncovered}
          </span>
        </span>
      </div>
      <div
        className="progress-track"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-label={`${t("textbook.library.covered")} ${safeCovered}/${safeTotal}`}
      >
        <div style={{ display: "flex", height: "100%" }}>
          <div
            className="progress-fill"
            style={{ width: `${refinedPct}%`, background: "var(--color-success)" }}
          />
          <div
            className="progress-fill"
            style={{ width: `${coarsePct}%`, background: COARSE_COLOR }}
          />
        </div>
      </div>
    </div>
  );
};
