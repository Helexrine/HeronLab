import React, { useState } from "react";
import type { CoverageHit, MappingStatus, SyllabusCoveragePoint } from "../../api";
import { useI18n } from "../../i18n";
import { formatPointCode, pointCoverageStatusClass } from "./SyllabusShared";

export interface SyllabusCoverageEvidenceTableProps {
  points: SyllabusCoveragePoint[];
  multiPart: boolean;
  compact?: boolean;
  busyMappingId?: string;
  onUpdateStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
}

function mappingStatusBadgeClass(status?: MappingStatus): string {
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

function formatEvidenceDetail(hit: CoverageHit): { primary: string; meta: string; note: string } {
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

export const SyllabusCoverageEvidenceTable: React.FC<SyllabusCoverageEvidenceTableProps> = ({
  points,
  multiPart,
  compact = false,
  busyMappingId = "",
  onUpdateStatus,
  onRecomputeChapter,
}) => {
  const { t } = useI18n();
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});

  const togglePoint = (key: string) => {
    setExpandedKeys((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const covStatusLabel = (s: "refined" | "coarse" | "uncovered") =>
    s === "refined"
      ? t("textbook.library.refined")
      : s === "coarse"
        ? t("textbook.library.coarse")
        : t("textbook.library.uncovered");

  return (
    <div className={`syl-table-scroll ${compact ? "syl-table-scroll--compact" : ""}`}>
      <table>
        <thead>
          <tr>
            <th style={{ width: 112 }}>{t("textbook.library.col.code")}</th>
            <th>{t("textbook.library.col.title")}</th>
            <th style={{ width: 112 }}>{t("textbook.library.col.status")}</th>
            <th>{t("textbook.library.col.books")}</th>
          </tr>
        </thead>
        <tbody>
          {points.map((p) => {
            const rowKey = p.point_id || `${p.part_code || ""}:${p.code}`;
            const allEvidence = p.books_evidence ?? p.covered_by ?? [];
            const isExpanded = Boolean(expandedKeys[rowKey]);
            const staleCount = p.stale_count ?? 0;

            // Group evidence per textbook workspace
            const byBook = new Map<string, { title: string; items: CoverageHit[] }>();
            for (const item of allEvidence) {
              const bKey = item.workspace_id || item.book_title;
              if (!byBook.has(bKey)) {
                byBook.set(bKey, { title: item.book_title || bKey, items: [] });
              }
              byBook.get(bKey)!.items.push(item);
            }
            const bookGroups = Array.from(byBook.entries());

            return (
              <React.Fragment key={rowKey}>
                <tr
                  className={`syl-cov-point-row ${isExpanded ? "is-expanded" : ""}`}
                  onClick={() => togglePoint(rowKey)}
                >
                  <td className="syl-mono-code">
                    <span
                      className={`syl-row-tri ${isExpanded ? "is-open" : ""}`}
                      aria-hidden="true"
                    />
                    {formatPointCode(p, multiPart)}
                  </td>
                  <td>{p.title}</td>
                  <td>
                    <div className="syl-cov-status-cell">
                      <span className={pointCoverageStatusClass(p.status)}>
                        {covStatusLabel(p.status)}
                      </span>
                      {staleCount > 0 && (
                        <span className="badge syl-badge-stale">
                          {t("syllabus.mapping.status.stale")} {staleCount}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="muted">
                    {bookGroups.length === 0 ? (
                      "-"
                    ) : (
                      <div className="syl-cov-book-pills">
                        {bookGroups.map(([bKey, grp]) => {
                          const activeCount = grp.items.filter((i) => i.status !== "rejected").length;
                          const hasStale = grp.items.some((i) => i.status === "stale");
                          const hasConfirmed = grp.items.some((i) => i.status === "confirmed");
                          return (
                            <span
                              key={bKey}
                              className={`syl-book-pill ${hasStale ? "is-stale" : hasConfirmed ? "is-confirmed" : ""}`}
                            >
                              {grp.title} ({activeCount}/{grp.items.length})
                            </span>
                          );
                        })}
                      </div>
                    )}
                  </td>
                </tr>

                {isExpanded && (
                  <tr className="syl-evidence-row">
                    <td colSpan={4}>
                      {bookGroups.length === 0 ? (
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
                                  const role = hit.role || "primary";
                                  const detail = formatEvidenceDetail(hit);
                                  const chNo = hit.chapter_no || (hit.chapters && hit.chapters[0]) || "";
                                  const isBusy = Boolean(mid && busyMappingId === mid);

                                  return (
                                    <div
                                      key={mid || `${bKey}-${idx}`}
                                      className={`syl-evidence-item ${st === "rejected" ? "is-rejected" : ""}`}
                                    >
                                      <div className="syl-evidence-main">
                                        <div className="syl-evidence-badges">
                                          <span className="badge">
                                            {t(`syllabus.mapping.level.${ml}`)}
                                          </span>
                                          <span className={mappingStatusBadgeClass(st)}>
                                            {t(`syllabus.mapping.status.${st}`)}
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
                                          <div className="syl-evidence-title">{detail.primary}</div>
                                        )}
                                        {detail.note && (
                                          <div className="muted syl-evidence-note">{detail.note}</div>
                                        )}
                                      </div>

                                      {mid && (
                                        <div className="syl-evidence-actions">
                                          {st !== "confirmed" && (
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
                                          {st !== "rejected" && (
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
                      )}
                    </td>
                  </tr>
                )}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};
