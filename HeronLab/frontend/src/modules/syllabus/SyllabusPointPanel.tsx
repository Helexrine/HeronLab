import React, { useLayoutEffect, useRef } from "react";
import type { MappingStatus, SyllabusCoveragePoint, SyllabusPoint } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { PointEvidence } from "./PointEvidence";
import { useReviewText } from "./reviewText";

interface SyllabusPointPanelProps {
  point: SyllabusPoint;
  /** Missing until the coverage is loaded. */
  coverage?: SyllabusCoveragePoint;
  title: string;
  busyMappingId: string;
  onEnter?: () => void;
  /** Given while the point has mappings waiting for review. */
  onReview?: () => void;
  onClose: () => void;
  onHeightChange: (height: number) => void;
  onPreviewPage: (page: number) => void;
  onUpdateMappingStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
}

/** A point opened inside the map: what it asks for, and what the textbooks offer. */
export const SyllabusPointPanel: React.FC<SyllabusPointPanelProps> = ({
  point,
  coverage,
  title,
  busyMappingId,
  onEnter,
  onReview,
  onClose,
  onHeightChange,
  onPreviewPage,
  onUpdateMappingStatus,
  onRecomputeChapter,
}) => {
  const { t } = useI18n();
  const rt = useReviewText();
  const frameRef = useRef<HTMLDivElement | null>(null);
  const heightRef = useRef(onHeightChange);
  heightRef.current = onHeightChange;

  useLayoutEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const report = () => heightRef.current(el.offsetHeight);
    report();
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      className="kg-reader"
      ref={frameRef}
      role="region"
      aria-label={title}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div className="kg-reader-bar">
        <strong className="kg-reader-title" title={title}>
          {title}
        </strong>
        {onReview && (
          <button type="button" className="kg-reader-btn" onClick={onReview}>
            {rt("goReview")}
          </button>
        )}
        {onEnter && (
          <button type="button" className="kg-reader-btn" onClick={onEnter}>
            {t("syllabus.map.enter")}
          </button>
        )}
        <button
          type="button"
          className="kg-reader-btn"
          autoFocus
          aria-label={t("common.close")}
          title={t("common.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      <div className="kg-reader-body syl-point-panel">
        {point.description && <MarkdownBody className="md-inline" markdown={point.description} />}
        {point.guidance && (
          <MarkdownBody
            className="md-inline muted"
            markdown={`${t("syllabus.map.guidance")}: ${point.guidance}`}
          />
        )}
        {point.pdf_pages && point.pdf_pages.length > 0 && (
          <div className="syl-point-pages">
            <span className="muted">{t("syllabus.map.pages")}:</span>
            {point.pdf_pages.map((page) => (
              <button key={page} type="button" className="syl-ev-btn" onClick={() => onPreviewPage(page)}>
                {page}
              </button>
            ))}
          </div>
        )}
        {coverage && (
          <>
            <strong>{t("syllabus.map.evidence")}</strong>
            <PointEvidence
              point={coverage}
              busyMappingId={busyMappingId}
              onUpdateStatus={onUpdateMappingStatus}
              onRecomputeChapter={onRecomputeChapter}
            />
          </>
        )}
      </div>
    </div>
  );
};
