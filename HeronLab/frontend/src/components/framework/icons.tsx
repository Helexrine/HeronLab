import React from "react";

export const NewFolderIcon: React.FC = () => (
  <svg
    width="15"
    height="15"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.2"
    strokeLinecap="square"
    strokeLinejoin="miter"
    aria-hidden="true"
  >
    <path d="M3 6h7l2 2h9v11H3V6z" />
    <path d="M12 11v5M9.5 13.5h5" />
  </svg>
);

export const PencilIcon: React.FC = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path
      d="M11.6 2.1a1.5 1.5 0 0 1 2.1 2.1L5.4 12.5 2 13.5l1-3.4 8.6-8Z"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="square"
      strokeLinejoin="miter"
    />
  </svg>
);

export const ArchiveIcon: React.FC = () => (
  <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <rect x="2" y="3" width="12" height="3" rx="0.6" />
    <path d="M3 6v7h10V6" />
    <path d="M6.5 9h3" strokeLinecap="round" />
  </svg>
);

export const TrashIcon: React.FC = () => (
  <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <path d="M3 4.5h10M6 4.5V3h4v1.5M5 4.5l.5 8.5h5l.5-8.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/** The solid triangle of collapsible areas. */
export const CaretIcon: React.FC<{ direction: "down" | "left" | "right"; size?: number }> = ({
  direction,
  size = 14,
}) => (
  <svg viewBox="0 0 24 24" width={size} height={size} fill="currentColor" aria-hidden="true">
    <polygon
      points={{ down: "4,7 20,7 12,18", left: "17,4 6,12 17,20", right: "7,4 18,12 7,20" }[direction]}
    />
  </svg>
);
