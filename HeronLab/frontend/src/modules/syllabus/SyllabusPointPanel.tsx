import React, { useCallback, useLayoutEffect, useRef, useState } from "react";
import { api } from "../../api";
import {
  syllabusApi,
  type CoverageHit,
  type MappingStatus,
  type SyllabusCoveragePoint,
  type SyllabusPoint,
} from "./api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { ResizeCorner } from "../../components/framework/ResizeCorner";
import { SidecarPageCard } from "../../components/framework/SidecarPageCard";
import { useI18n } from "../../i18n";
import { MappingCard, type MaterialPageOpenRef } from "./MappingDetail";
import { PointEvidence } from "./PointEvidence";
import { useReviewText } from "./reviewText";

interface SyllabusPointPanelProps {
  syllabusId: string;
  syllabusTitle?: string;
  expandSide?: "left" | "right";
  point: SyllabusPoint;
  /** Missing until the coverage is loaded. */
  coverage?: SyllabusCoveragePoint;
  title: string;
  busyMappingId: string;
  onEnter?: () => void;
  /** Given while the point has mappings waiting for review. */
  onReview?: () => void;
  onClose: () => void;
  onHeightChange: (height: number, width?: number) => void;
  /** The mapping opened beside the point. */
  selectedHit?: CoverageHit;
  onCloseDetail?: () => void;
  onOpenSource?: (moduleId: string, containerId: string) => void;
  selectedId?: string;
  onSelect: (hit: CoverageHit) => void;
  onPreviewPage: (page: number) => void;
  onUpdateMappingStatus: (mappingId: string, status: MappingStatus) => void;
  onRecomputeChapter: (workspaceId: string, chapterNo: string) => void;
}

type SidecarEntry =
  | {
      id: string;
      kind: "syllabus";
      page: number;
      find?: string;
      pinned: boolean;
      size?: { width: number; height: number };
    }
  | {
      id: string;
      kind: "material";
      workspaceId: string;
      title: string;
      page: number;
      find?: string;
      pinned: boolean;
      size?: { width: number; height: number };
    };

/** A point opened inside the map: what it asks for, its textbook evidence, and sidecar PDF page cards. */
export const SyllabusPointPanel: React.FC<SyllabusPointPanelProps> = ({
  syllabusId,
  syllabusTitle,
  expandSide = "right",
  point,
  coverage,
  title,
  busyMappingId,
  onEnter,
  onReview,
  onClose,
  onHeightChange,
  selectedHit,
  onCloseDetail,
  onOpenSource,
  onPreviewPage,
  onUpdateMappingStatus,
  onRecomputeChapter,
  selectedId,
  onSelect,
}) => {
  const { t } = useI18n();
  const rt = useReviewText();
  const groupRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<HTMLDivElement | null>(null);
  const heightRef = useRef(onHeightChange);
  heightRef.current = onHeightChange;

  const [mainSize, setMainSize] = useState<{ width: number; height: number } | null>(null);
  const [sidecarPages, setSidecarPages] = useState<SidecarEntry[]>([]);
  const unpinnedSizeRef = useRef<{ width: number; height: number } | null>(null);

  useLayoutEffect(() => {
    const el = groupRef.current;
    if (!el) return;
    const report = () => heightRef.current(el.offsetHeight, el.offsetWidth);
    report();
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
  }, [Boolean(selectedHit), sidecarPages.length, mainSize]);

  const upsertUnpinned = useCallback((entry: SidecarEntry) => {
    setSidecarPages((prev) => {
      const idx = prev.findIndex((p) => !p.pinned);
      if (idx >= 0) {
        const cur = prev[idx];
        const next = [...prev];
        next[idx] = { ...entry, id: cur.id, size: cur.size || unpinnedSizeRef.current || undefined };
        return next;
      }
      return [...prev, { ...entry, size: unpinnedSizeRef.current || undefined }];
    });
  }, []);

  const openSyllabusPage = (page: number) => {
    upsertUnpinned({
      id: `syl_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      kind: "syllabus",
      page,
      pinned: false,
    });
  };

  const openMaterialPage = useCallback(
    (ref: MaterialPageOpenRef) => {
      upsertUnpinned({
        id: `mat_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        kind: "material",
        workspaceId: ref.workspaceId,
        title: ref.title,
        page: ref.page,
        find: ref.find,
        pinned: false,
      });
    },
    [upsertUnpinned]
  );

  const handleTogglePin = (pageId: string) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        const nextPinned = !p.pinned;
        if (!nextPinned && p.size) unpinnedSizeRef.current = p.size;
        return { ...p, pinned: nextPinned };
      })
    );
  };

  const handlePageChange = (pageId: string, nextPage: number) => {
    setSidecarPages((prev) =>
      prev.map((p) => (p.id === pageId ? { ...p, page: nextPage } : p))
    );
  };

  const handleResizeSidecar = (pageId: string, nextSize: { width: number; height: number }) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        if (!p.pinned) unpinnedSizeRef.current = nextSize;
        return { ...p, size: nextSize };
      })
    );
  };

  const handleResetSidecarSize = (pageId: string) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        if (!p.pinned) unpinnedSizeRef.current = null;
        return { ...p, size: undefined };
      })
    );
  };

  const handleCloseSidecar = (pageId: string) => {
    setSidecarPages((prev) => prev.filter((p) => p.id !== pageId));
  };

  const mainStyle: React.CSSProperties | undefined = mainSize
    ? { width: `${mainSize.width}px`, height: `${mainSize.height}px` }
    : undefined;

  return (
    <div
      className={`kg-reader-group syl-map-pair ${expandSide === "left" ? "kg-reader-group--left" : ""}`}
      ref={groupRef}
    >
      <div
        className={`kg-reader kg-reader--main ${mainSize ? "is-resized" : ""}`}
        ref={frameRef}
        style={mainStyle}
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
            aria-label={t("pageCard.resetSize")}
            title={t("pageCard.resetSize")}
            onClick={() => setMainSize(null)}
          >
            <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M3 8a5 5 0 1 1 1.5 3.6M3 4v4h4" />
            </svg>
          </button>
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
                <button
                  key={page}
                  type="button"
                  className="syl-ev-btn"
                  onClick={() => openSyllabusPage(page)}
                >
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
                selectedId={selectedId}
                onSelect={onSelect}
              />
            </>
          )}
        </div>
        <ResizeCorner
          targetRef={frameRef}
          minWidth={360}
          minHeight={260}
          onResize={setMainSize}
          onReset={() => setMainSize(null)}
          title={t("pageCard.resetSize")}
        />
      </div>

      {selectedHit && onCloseDetail && onOpenSource && (
        <>
          <div className="kg-sidecar-connector" />
          <MappingCard
            key={selectedHit.mapping_id}
            hit={selectedHit}
            onClose={onCloseDetail}
            onOpenSource={onOpenSource}
            onOpenPage={openMaterialPage}
          />
        </>
      )}

      {sidecarPages.map((entry) => (
        <React.Fragment key={entry.id}>
          <div className="kg-sidecar-connector" />
          <SidecarPageCard
            title={entry.kind === "syllabus" ? syllabusTitle || t("tab.syllabus") : entry.title}
            loadKey={
              entry.kind === "syllabus"
                ? `syl:${syllabusId}:${entry.find ?? ""}`
                : `mat:${entry.workspaceId}:${entry.find ?? ""}`
            }
            page={entry.page}
            loadPage={(p) =>
              entry.kind === "syllabus"
                ? syllabusApi.getSyllabusPdfPage(syllabusId, p, entry.find)
                : api.getMaterialPage(entry.workspaceId, p, entry.find)
            }
            pinned={entry.pinned}
            size={entry.size}
            onPageChange={(p) => handlePageChange(entry.id, p)}
            onTogglePin={() => handleTogglePin(entry.id)}
            onClose={() => handleCloseSidecar(entry.id)}
            onResize={(s) => handleResizeSidecar(entry.id, s)}
            onResetSize={() => handleResetSidecarSize(entry.id)}
            fallbackAction={
              entry.kind === "syllabus"
                ? {
                    label: t("syllabus.preview.modeText"),
                    onClick: () => onPreviewPage(entry.page),
                  }
                : undefined
            }
          />
        </React.Fragment>
      ))}
    </div>
  );
};
