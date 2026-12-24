import React from "react";
import { useI18n } from "../../i18n";

/** Shown beside a card that is under review. */
export const ReviewMark: React.FC = () => {
  const { t } = useI18n();
  const label = t("knowledge.review.marked");
  return (
    <svg
      className="kg-review-mark"
      viewBox="0 0 16 16"
      width="13"
      height="13"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      role="img"
      aria-label={label}
    >
      <title>{label}</title>
      <path d="M3 6a5.3 5.3 0 1 1-.3 2" />
      <path d="M2.5 2.5v3.8h3.8" />
      <path d="M8 5.5V8l2 1.3" />
    </svg>
  );
};
