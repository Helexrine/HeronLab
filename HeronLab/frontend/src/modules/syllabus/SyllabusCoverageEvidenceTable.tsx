import React, { useState } from "react";
import type { MappingStatus, SyllabusCoveragePoint } from "../../api";
import { useI18n } from "../../i18n";
import { groupByBook, PointEvidence } from "./PointEvidence";
import { formatPointCode, pointCoverageStatusClass } from "./SyllabusShared";

export interface SyllabusCoverageEvidenceTableProps {
  points: SyllabusCoveragePoint[];
  multiPart: boolean;
  compact?: boolean;
  busyMappingId?: string;
  onUpdateStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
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
            const isExpanded = Boolean(expandedKeys[rowKey]);
            const staleCount = p.stale_count ?? 0;

            const bookGroups = groupByBook(p);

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
                      <PointEvidence
                        point={p}
                        busyMappingId={busyMappingId}
                        onUpdateStatus={onUpdateStatus}
                        onRecomputeChapter={onRecomputeChapter}
                      />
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
