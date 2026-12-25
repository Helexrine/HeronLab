import React from "react";
import { useI18n } from "../../i18n";

/** Shown beside a card whose text is behind its material. */
export const ChangeMark: React.FC = () => {
  const { t } = useI18n();
  const label = t("knowledge.material.changed");
  return (
    <svg className="kg-change-mark" viewBox="0 0 16 16" width="13" height="13" role="img" aria-label={label}>
      <title>{label}</title>
      <circle cx="8" cy="8" r="6.5" />
      <path d="M8 4.2v4.6M8 11.4v.6" />
    </svg>
  );
};
