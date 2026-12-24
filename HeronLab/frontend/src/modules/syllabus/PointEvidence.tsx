import React from "react";
import type { CoverageHit, MappingStatus, SyllabusCoveragePoint } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { evidenceOf } from "./syllabusMap";

export function mappingStatusBadgeClass(status?: MappingStatus): string {
  switch (status) {
    case "confirmed":
      return "badge done";
    case "stale":
      return "badge syl-badge-stale";
    case "rejected":
      return "badge syl-badge-rejected";
    default:
      return "badge";
  }
}

export function formatEvidenceDetail(hit: CoverageHit): { primary: string; meta: string; note: string } {
  const ev = hit.evidence || {};
  const chNo = hit.chapter_no || (hit.chapters && hit.chapters[0]) || String(ev.chapter_no || "");
  const chPrefix = chNo ? `Ch.${chNo}` : "";
  const ver = hit.source_version ? ` · ${hit.source_version}` : "";
  const pagesStr =
    typeof ev.pages_str === "string" && ev.pages_str
      ? ev.pages_str
      : Array.isArray(ev.pages) && ev.pages.length > 0
        ? `pp. ${ev.pages[0]}${ev.pages.length > 1 ? `–${ev.pages[ev.pages.length - 1]}` : ""}`
        : "";

  const isRefined = (hit.match_level || hit.level) === "refined";
  const primary = isRefined
    ? String(ev.kp_title || ev.section_label || hit.source_id || "")
    : String(ev.section_label || ev.chapter_title || (chPrefix ? `Chapter ${chNo}` : hit.source_id || ""));

  const metaChunks = [chPrefix + ver, pagesStr].filter(Boolean);
  const note = typeof ev.note === "string" ? ev.note.trim() : "";
  return {
    primary,
    meta: metaChunks.join(" · "),
    note,
  };
}

/** A point's evidence, one group per textbook. */
export function groupByBook(point: SyllabusCoveragePoint): [string, { title: string; items: CoverageHit[] }][] {
  const byBook = new Map<string, { title: string; items: CoverageHit[] }>();
  for (const item of evidenceOf(point)) {
    const bKey = item.workspace_id || item.book_title;
    if (!byBook.has(bKey)) {
      byBook.set(bKey, { title: item.book_title || bKey, items: [] });
    }
    byBook.get(bKey)!.items.push(item);
  }
  return Array.from(byBook.entries());
}

export interface PointEvidenceProps {
  point: SyllabusCoveragePoint;
  busyMappingId?: string;
  onUpdateStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
  /** The mapping whose content is open, and what opens another one. */
  selectedId?: string;
  onSelect: (hit: CoverageHit) => void;
}

/** What each textbook offers for a point, with the buttons to confirm or reject it. */
export const PointEvidence: React.FC<PointEvidenceProps> = ({
  point,
  busyMappingId = "",
  onUpdateStatus,
  onRecomputeChapter,
  selectedId,
  onSelect,
}) => {
  const { t } = useI18n();
  const bookGroups = groupByBook(point);
  return bookGroups.length === 0 ? (
      <div className="muted syl-evidence-empty">
        {t("syllabus.mapping.noEvidence")}
      </div>
    ) : (
      <div className="syl-evidence-books">
        {bookGroups.map(([bKey, grp]) => (
          <div key={bKey} className="syl-evidence-book-card">
            <div className="syl-evidence-book-header">
              <strong>{grp.title}</strong>
              <span className="muted" style={{ fontSize: 11.5 }}>
                {grp.items.length} {t("syllabus.mapping.evidenceCount")}
              </span>
            </div>
            <div className="syl-evidence-list">
              {grp.items.map((hit, idx) => {
                const mid = hit.mapping_id || "";
                const ml = hit.match_level || hit.level || "coarse";
                const st = (hit.status || "suggested") as MappingStatus;
                const isAuto = st === "confirmed" && hit.evidence?.confirmed_by === "auto";
                const role = hit.role || "primary";
                const detail = formatEvidenceDetail(hit);
                const chNo = hit.chapter_no || (hit.chapters && hit.chapters[0]) || "";
                const isBusy = Boolean(mid && busyMappingId === mid);

                return (
                  <div
                    key={mid || `${bKey}-${idx}`}
                    className={`syl-evidence-item ${st === "rejected" ? "is-rejected" : ""}${
                      mid && mid === selectedId ? " is-selected" : ""
                    }`}
                    onClick={() => onSelect(hit)}
                  >
                    <div className="syl-evidence-main">
                      <div className="syl-evidence-badges">
                        <span className="badge">
                          {t(`syllabus.mapping.level.${ml}`)}
                        </span>
                        <span className={mappingStatusBadgeClass(st)}>
                          {t(`syllabus.mapping.status.${isAuto ? "auto" : st}`)}
                        </span>
                        <span className="badge">
                          {t(`syllabus.mapping.role.${role}`)}
                        </span>
                        {detail.meta && (
                          <span className="muted syl-mono-code">
                            {detail.meta}
                          </span>
                        )}
                      </div>
                      {detail.primary && (
                        // The click is the row's; this is its way in from the keyboard.
                        <div
                          role="button"
                          tabIndex={0}
                          className="syl-evidence-open"
                          aria-expanded={mid === selectedId}
                          onKeyDown={(e) => {
                            if (e.key !== "Enter" && e.key !== " ") return;
                            e.preventDefault();
                            onSelect(hit);
                          }}
                        >
                          <MarkdownBody className="md-inline syl-evidence-title" markdown={detail.primary} />
                          <span aria-hidden="true">›</span>
                        </div>
                      )}
                      {detail.note && (
                        <MarkdownBody className="md-inline muted syl-evidence-note" markdown={detail.note} />
                      )}
                    </div>

                    {mid && (
                      <div className="syl-evidence-actions">
                        {(st === "suggested" || st === "stale" || isAuto) && (
                          <button
                            type="button"
                            className="syl-ev-btn"
                            disabled={isBusy}
                            onClick={(e) => {
                              e.stopPropagation();
                              onUpdateStatus(mid, "confirmed");
                            }}
                          >
                            {t("syllabus.mapping.action.confirm")}
                          </button>
                        )}
                        {(st === "suggested" || st === "stale") && (
                          <button
                            type="button"
                            className="syl-ev-btn syl-ev-btn--danger"
                            disabled={isBusy}
                            onClick={(e) => {
                              e.stopPropagation();
                              onUpdateStatus(mid, "rejected");
                            }}
                          >
                            {t("syllabus.mapping.action.reject")}
                          </button>
                        )}
                        {(st === "confirmed" || st === "rejected") && (
                          <button
                            type="button"
                            className="syl-ev-btn"
                            disabled={isBusy}
                            onClick={(e) => {
                              e.stopPropagation();
                              onUpdateStatus(mid, "suggested");
                            }}
                          >
                            {t("syllabus.mapping.action.restore")}
                          </button>
                        )}
                        {chNo && (st === "stale" || ml === "refined") && (
                          <button
                            type="button"
                            className="syl-ev-btn"
                            disabled={isBusy}
                            onClick={(e) => {
                              e.stopPropagation();
                              onRecomputeChapter(hit.workspace_id, chNo);
                            }}
                          >
                            {t("syllabus.mapping.action.recompute")}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    );
};
