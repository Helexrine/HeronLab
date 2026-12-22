import React from "react";
import type { ReasoningEffort } from "../../api";
import { useI18n, type TranslationKey } from "../../i18n";

export function effortLabel(effort: ReasoningEffort): TranslationKey {
  return `effort.${effort}` as TranslationKey;
}

interface EffortMenuProps {
  /** Levels the current model accepts, from weakest to strongest. */
  efforts: ReasoningEffort[];
  /** This chat's own level; empty follows the settings. */
  value: ReasoningEffort | "";
  /** The level from the settings; empty leaves it to the model. */
  fallback: ReasoningEffort | "";
  open: boolean;
  disabled: boolean;
  anchorRef: React.RefObject<HTMLDivElement | null>;
  onToggle: () => void;
  onSelect: (effort: ReasoningEffort | "") => void;
}

/** Thinking level of the current chat, next to the model menu. */
export const EffortMenu: React.FC<EffortMenuProps> = ({
  efforts,
  value,
  fallback,
  open,
  disabled,
  anchorRef,
  onToggle,
  onSelect,
}) => {
  const { t } = useI18n();
  const fallbackLabel = t(fallback ? effortLabel(fallback) : "effort.modelDefault");
  const label = value ? t(effortLabel(value)) : fallbackLabel;
  return (
    <div className="harness-popover-anchor" ref={anchorRef}>
      <button
        type="button"
        className="harness-compact-trigger"
        disabled={disabled}
        aria-expanded={open}
        aria-label={`${t("effort.title")}: ${label}`}
        title={t("effort.title")}
        onClick={onToggle}
      >
        <span className="harness-trigger-text">{t("effort.trigger", { level: label })}</span>
        <svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true">
          <polygon points="4,7 20,7 12,18" />
        </svg>
      </button>
      {open && (
        <div className="harness-popover-menu harness-popover-menu--narrow" role="menu">
          {(["", ...efforts] as const).map((effort) => (
            <button
              key={effort}
              type="button"
              role="menuitem"
              className={`harness-policy-option ${effort === value ? "is-selected" : ""}`}
              onClick={() => onSelect(effort)}
            >
              {effort
                ? t(effortLabel(effort))
                : t("effort.followSettings", { level: fallbackLabel })}
            </button>
          ))}
          <div className="harness-popover-empty muted">{t("effort.hint")}</div>
        </div>
      )}
    </div>
  );
};
