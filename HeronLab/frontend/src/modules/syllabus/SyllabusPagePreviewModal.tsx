import React, { useEffect, useState } from "react";
import type { PageImageData } from "../../api";
import { syllabusApi, type SyllabusPagePreview } from "./api";
import { ZoomPane } from "../../components/framework/ZoomPane";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";

export interface SyllabusPagePreviewModalProps {
  open: boolean;
  syllabusId: string;
  initialPdfPage: number;
  onClose: () => void;
}

export const SyllabusPagePreviewModal: React.FC<SyllabusPagePreviewModalProps> = ({
  open,
  syllabusId,
  initialPdfPage,
  onClose,
}) => {
  const { t } = useI18n();
  const [mode, setMode] = useState<"pdf" | "text">("pdf");
  const [page, setPage] = useState(initialPdfPage);
  const [pageInput, setPageInput] = useState(String(initialPdfPage));
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [fallbackNotice, setFallbackNotice] = useState(false);
  const [pdfData, setPdfData] = useState<PageImageData | null>(null);
  const [textPreview, setTextPreview] = useState<SyllabusPagePreview | null>(null);

  useEffect(() => {
    if (!open) return;
    const p = Math.max(1, initialPdfPage || 1);
    setPage(p);
    setPageInput(String(p));
    setMode("pdf");
    setFallbackNotice(false);
    setError("");
  }, [open, initialPdfPage]);

  useEffect(() => {
    if (!open || !syllabusId || page < 1) return;
    let cancelled = false;
    setLoading(true);
    setError("");

    if (mode === "pdf") {
      syllabusApi
        .getSyllabusPdfPage(syllabusId, page)
        .then((res) => {
          if (!cancelled) {
            setPdfData(res);
            setFallbackNotice(false);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setPdfData(null);
            setFallbackNotice(true);
            setMode("text");
          }
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    } else {
      syllabusApi
        .getSyllabusPagePreview(syllabusId, page, 3000)
        .then((res) => {
          if (!cancelled) setTextPreview(res);
        })
        .catch((err) => {
          if (!cancelled) {
            setTextPreview(null);
            setError(err instanceof Error ? err.message : String(err));
          }
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }

    return () => {
      cancelled = true;
    };
  }, [open, syllabusId, page, mode]);

  if (!open) return null;

  const totalPages = pdfData?.page_count;

  const jumpToPage = (nextPage: number) => {
    const safeMax = totalPages ? Math.max(1, totalPages) : Infinity;
    const safe = Math.min(safeMax, Math.max(1, Math.floor(nextPage || 1)));
    setPage(safe);
    setPageInput(String(safe));
  };

  const title = totalPages
    ? `${t("syllabus.preview.title")} · ${t("syllabus.preview.pageOf", { page, total: totalPages })}`
    : `${t("syllabus.preview.title")} · P${page}`;

  return (
    <ModalDialog open={open} title={title} className="syl-modal-wide" onClose={onClose}>
      <div className="syl-preview-body">
        <div className="syl-preview-toolbar">
          <div className="md-mode-group" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "pdf"}
              className={`md-mode-btn ${mode === "pdf" ? "active" : ""}`}
              onClick={() => {
                setFallbackNotice(false);
                setMode("pdf");
              }}
            >
              {t("syllabus.preview.modePdf")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "text"}
              className={`md-mode-btn ${mode === "text" ? "active" : ""}`}
              onClick={() => setMode("text")}
            >
              {t("syllabus.preview.modeText")}
            </button>
          </div>
          <div className="row form-row-aligned">
            <button
              type="button"
              className="form-row-btn"
              disabled={page <= 1 || loading}
              onClick={() => jumpToPage(page - 1)}
            >
              {t("syllabus.preview.prev")}
            </button>
            <label className="field syl-preview-page-field">
              <span className="field-label">{t("syllabus.preview.pageLabel")}</span>
              <input
                type="number"
                min={1}
                max={totalPages || undefined}
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                onBlur={() => {
                  const n = Number(pageInput);
                  if (Number.isFinite(n) && n >= 1) jumpToPage(n);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    const n = Number(pageInput);
                    if (Number.isFinite(n) && n >= 1) jumpToPage(n);
                  }
                }}
              />
            </label>
            <button
              type="button"
              className="form-row-btn"
              disabled={Boolean(totalPages && page >= totalPages) || loading}
              onClick={() => jumpToPage(page + 1)}
            >
              {t("syllabus.preview.next")}
            </button>
          </div>
        </div>

        {fallbackNotice && (
          <div className="syl-detail-notice">{t("syllabus.preview.noPdfFallback")}</div>
        )}

        {mode === "pdf" ? (
          <div className="syl-preview-pdf-wrap">
            {loading && !pdfData ? (
              <div className="muted">{t("common.loading")}</div>
            ) : (
              <ZoomPane className="zoom-pane--modal" defaultFit="page" focusKey={pdfData}>
                {pdfData && (
                  <div className="page-image-sheet">
                    <img src={pdfData.image} alt={`P${pdfData.page}`} draggable={false} />
                    {pdfData.boxes.map(([x0, y0, x1, y1], i) => (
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
                  </div>
                )}
              </ZoomPane>
            )}
          </div>
        ) : (
          <div className="syl-preview-scroll mono-box">
            {loading ? (
              <span className="muted">{t("common.loading")}</span>
            ) : error ? (
              <span className="syl-text-danger">
                {t("syllabus.preview.loadError")}: {error}
              </span>
            ) : !textPreview || !textPreview.exists ? (
              <span className="muted">{t("syllabus.preview.notFound")}</span>
            ) : (
              textPreview.text
            )}
          </div>
        )}
      </div>
    </ModalDialog>
  );
};
