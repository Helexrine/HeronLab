import React from "react";
import type { SyllabusPoint } from "../../api";
import type { TranslationKey } from "../../i18n";

export const CollapseHeading: React.FC<{
  collapsed: boolean;
  title: string;
  onToggle: () => void;
  suffix?: React.ReactNode;
}> = ({ collapsed, title, onToggle, suffix }) => (
  <button
    type="button"
    className="panel-collapse-heading"
    aria-expanded={!collapsed}
    onClick={onToggle}
  >
    <svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">
      {collapsed ? <polygon points="7,4 18,12 7,20" /> : <polygon points="4,7 20,7 12,18" />}
    </svg>
    <h3>{title}</h3>
    {suffix}
  </button>
);

export function formatPointCode(p: Pick<SyllabusPoint, "part_code" | "code">, multiPart: boolean): string {
  if (multiPart && p.part_code) {
    return `${p.part_code}:${p.code}`;
  }
  return p.code;
}

export function requirementLabelKey(req?: string): TranslationKey {
  if (req === "optional") return "syllabus.part.req.optional";
  if (req === "shared_meta") return "syllabus.part.req.shared_meta";
  return "syllabus.part.req.compulsory";
}

export function roleLabelKey(role?: string): TranslationKey {
  if (role === "glossary") return "syllabus.part.role.glossary";
  if (role === "reference") return "syllabus.part.role.reference";
  return "syllabus.part.role.content";
}

export function partStatusBadgeClass(status?: string): string {
  if (status === "done" || status === "ready") return "badge done";
  if (status === "running") return "badge running";
  if (status === "failed") return "badge failed";
  return "badge";
}

export function pointCoverageStatusClass(status: "refined" | "coarse" | "uncovered"): string {
  if (status === "refined") return "badge done";
  if (status === "coarse") return "badge running";
  return "badge";
}
