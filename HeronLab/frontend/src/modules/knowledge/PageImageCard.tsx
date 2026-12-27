import React, { useEffect, useRef, useState } from "react";
import { api, type PageImageData } from "../../api";
import { ZoomPane } from "../../components/framework/ZoomPane";
import type { PageRef } from "../../components/PageImage";
import { useI18n } from "../../i18n";
import { ResizeCorner } from "./ResizeCorner";

interface PageImageCardProps {
  cardId: string;
  refData: PageRef;
  bookShort?: string;
  pinned: boolean;
  size?: { width: number; height: number };
  onPageChange: (newPage: number) => void;
  onTogglePin: () => void;
  onClose: () => void;
  onResize: (size: { width: number; height: number }) => void;
  onResetSize: () => void;
  onInsertCrop?: (markdown: string) => void;
}

export const PageImageCard: React.FC<PageImageCardProps> = ({
  cardId,
  refData,
  bookShort,
  pinned,
  size,
  onPageChange,
  onTogglePin,
  onClose,
  onResize,
  onResetSize,
  onInsertCrop,
}) => {
  const { t } = useI18n();
  const cardRef = useRef<HTMLDivElement | null>(null);
  const imageContainerRef = useRef<HTMLDivElement | null>(null);

  const [page, setPage] = useState(refData.page);
  const [data, setData] = useState<PageImageData | null>(null);
  const [error, setError] = useState("");
  const [isCropping, setIsCropping] = useState(false);
  const [croppingBusy, setCroppingBusy] = useState(false);
  const [selection, setSelection] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const [cropLocked, setCropLocked] = useState(false);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    setPage(refData.page);
    setSelection(null);
    setCropLocked(false);
    dragStartRef.current = null;
  }, [refData.page]);

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError("");
    api
      .getMaterialPage(refData.workspaceId, page, refData.find)
      .then((next) => {
        if (!cancelled) setData(next);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [refData.workspaceId, page, refData.find]);

  const handlePrevPage = () => {
    const next = Math.max(1, page - 1);
    setPage(next);
    setSelection(null);
    setCropLocked(false);
    dragStartRef.current = null;
    onPageChange(next);
  };

  const handleNextPage = () => {
    const next = page + 1;
    setPage(next);
    setSelection(null);
    setCropLocked(false);
    dragStartRef.current = null;
    onPageChange(next);
  };

  // Crop drawing overlay mouse events
  const handleOverlayMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!isCropping) return;
    e.preventDefault();
    e.stopPropagation();
    if (cropLocked) return;
    const container = imageContainerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    dragStartRef.current = { x, y };
    setSelection({ x0: x, y0: y, x1: x, y1: y });
  };

  const handleOverlayMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!isCropping || !dragStartRef.current) return;
    e.preventDefault();
    e.stopPropagation();
    const container = imageContainerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const curX = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const curY = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    const x0 = Math.min(dragStartRef.current.x, curX);
    const x1 = Math.max(dragStartRef.current.x, curX);
    const y0 = Math.min(dragStartRef.current.y, curY);
    const y1 = Math.max(dragStartRef.current.y, curY);
    setSelection({ x0, y0, x1, y1 });
  };

  const handleOverlayMouseUp = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!isCropping || !dragStartRef.current) return;
    e.preventDefault();
    e.stopPropagation();
    dragStartRef.current = null;
    setSelection((cur) => {
      if (cur && Math.abs(cur.x1 - cur.x0) >= 0.02 && Math.abs(cur.y1 - cur.y0) >= 0.02) {
        setCropLocked(true);
        return cur;
      }
      setCropLocked(false);
      return null;
    });
  };

  const handleConfirmCrop = async () => {
    if (!selection) return;
    const { x0, y0, x1, y1 } = selection;
    if (Math.abs(x1 - x0) < 0.02 || Math.abs(y1 - y0) < 0.02) {
      setSelection(null);
      setCropLocked(false);
      return;
    }
    setCroppingBusy(true);
    try {
      const res = await api.cropCardAsset(cardId, {
        workspace_id: refData.workspaceId,
        page,
        rect: [x0, y0, x1, y1],
      });
      const citationText = res.citation || `[${res.book_short || bookShort || refData.workspaceId} p.${page}](#src/${encodeURIComponent(refData.workspaceId)}/${page})`;
      const md = `\n![](${res.url}) ${citationText}\n`;
      onInsertCrop?.(md);
      setIsCropping(false);
      setSelection(null);
      setCropLocked(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCroppingBusy(false);
    }
  };

  const handleReselectCrop = () => {
    setSelection(null);
    setCropLocked(false);
    dragStartRef.current = null;
  };

  const handleCancelCrop = () => {
    setIsCropping(false);
    setSelection(null);
    setCropLocked(false);
    dragStartRef.current = null;
  };

  const style: React.CSSProperties = {
    width: size?.width ? `${size.width}px` : "440px",
    height: size?.height ? `${size.height}px` : "520px",
  };

  const displayTitle = `${bookShort || refData.workspaceId} p.${page}`;

  return (
    <div className="kg-reader kg-page-card" ref={cardRef} style={style} role="region" aria-label={displayTitle}>
      <div className="kg-reader-bar kg-page-card-bar">
        <strong className="kg-reader-title" title={displayTitle}>
          {displayTitle}
        </strong>
        <div className="kg-page-card-nav">
          <button
            type="button"
            className="kg-reader-btn"
            onClick={handlePrevPage}
            aria-label="previous page"
            title="‹"
          >
            ‹
          </button>
          <span className="kg-page-card-no">p.{page}</span>
          <button
            type="button"
            className="kg-reader-btn"
            onClick={handleNextPage}
            aria-label="next page"
            title="›"
          >
            ›
          </button>
        </div>
        <button
          type="button"
          className={`kg-reader-btn ${isCropping ? "active" : ""}`}
          aria-pressed={isCropping}
          onClick={() => {
            if (isCropping) handleCancelCrop();
            else {
              setIsCropping(true);
              setSelection(null);
              setCropLocked(false);
            }
          }}
          title={isCropping ? t("knowledge.cancelCrop") : t("knowledge.cropImage")}
          aria-label={t("knowledge.cropImage")}
        >
          <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M4 1v11h11M1 4h11v11" />
          </svg>
        </button>
        <button
          type="button"
          className="kg-reader-btn"
          onClick={onResetSize}
          title={t("knowledge.resetSize")}
          aria-label={t("knowledge.resetSize")}
        >
          <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M3 8a5 5 0 1 1 1.5 3.6M3 4v4h4" />
          </svg>
        </button>
        <button
          type="button"
          className={`kg-reader-btn ${pinned ? "active" : ""}`}
          aria-pressed={pinned}
          onClick={onTogglePin}
          title={pinned ? t("knowledge.unpin") : t("knowledge.pin")}
          aria-label={pinned ? t("knowledge.unpin") : t("knowledge.pin")}
        >
          <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M5 2h6l-1 4 2 2v1H4V8l2-2-1-4ZM8 9v5" />
          </svg>
        </button>
        <button
          type="button"
          className="kg-reader-btn"
          onClick={onClose}
          title={t("common.close")}
          aria-label={t("common.close")}
        >
          ×
        </button>
      </div>

      {isCropping && (
        <div
          className="kg-crop-toolbar"
          role="toolbar"
          aria-label={t("knowledge.cropImage")}
          onPointerDown={(e) => e.stopPropagation()}
          onMouseDown={(e) => e.stopPropagation()}
        >
          <span className="kg-crop-hint">
            {cropLocked && selection ? t("knowledge.cropLockedPrompt") : t("knowledge.cropPrompt")}
          </span>
          <div className="kg-crop-toolbar-actions">
            {cropLocked && selection && (
              <>
                <button
                  type="button"
                  className="primary"
                  disabled={croppingBusy}
                  onClick={() => void handleConfirmCrop()}
                >
                  {croppingBusy ? "…" : t("knowledge.insertCard")}
                </button>
                <button
                  type="button"
                  disabled={croppingBusy}
                  onClick={handleReselectCrop}
                >
                  {t("knowledge.reselect")}
                </button>
              </>
            )}
            <button
              type="button"
              disabled={croppingBusy}
              onClick={handleCancelCrop}
            >
              {t("knowledge.cancelCrop")}
            </button>
          </div>
        </div>
      )}

      <div className="kg-page-card-content">
        {error && <div className="muted kg-page-card-error">{error}</div>}
        <ZoomPane focusKey={data}>
          {data && (
            <div
              className="page-image-sheet kg-page-image-sheet"
              ref={imageContainerRef}
              style={{ position: "relative" }}
            >
              <img src={data.image} alt={displayTitle} draggable={false} />
              {data.boxes.map(([x0, y0, x1, y1], i) => (
                <span
                  key={i}
                  className="page-image-box"
                  style={{
                    left: `${x0 * 100}%`,
                    top: `${y0 * 100}%`,
                    width: `${(x1 - x0) * 100}%`,
                    height: `${(y1 - y0) * 100}%`,
                  }}
                />
              ))}

              {isCropping && (
                <div
                  className={`kg-crop-overlay ${cropLocked ? "is-locked" : ""}`}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                  }}
                  onMouseDown={handleOverlayMouseDown}
                  onMouseMove={handleOverlayMouseMove}
                  onMouseUp={handleOverlayMouseUp}
                  title={cropLocked ? t("knowledge.cropLockedPrompt") : t("knowledge.cropPrompt")}
                >
                  {selection && (
                    <div
                      className={`kg-crop-box ${cropLocked ? "is-locked" : ""}`}
                      style={{
                        left: `${selection.x0 * 100}%`,
                        top: `${selection.y0 * 100}%`,
                        width: `${(selection.x1 - selection.x0) * 100}%`,
                        height: `${(selection.y1 - selection.y0) * 100}%`,
                      }}
                    />
                  )}
                </div>
              )}
            </div>
          )}
        </ZoomPane>
      </div>

      <ResizeCorner
        targetRef={cardRef}
        minWidth={320}
        minHeight={300}
        onResize={onResize}
        onReset={onResetSize}
        title={t("knowledge.resetSize")}
      />
    </div>
  );
};
