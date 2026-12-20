import React, { useEffect, useState } from "react";
import { api, SyllabusPagePreview } from "../../api";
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
  const [page, setPage] = useState(initialPdfPage);
  const [pageInput, setPageInput] = useState(String(initialPdfPage));
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<SyllabusPagePreview | null>(null);

  useEffect(() => {
    if (!open) return;
    const p = Math.max(1, initialPdfPage || 1);
    setPage(p);
    setPageInput(String(p));
  }, [open, initialPdfPage]);

  useEffect(() => {
    if (!open || !syllabusId || page < 1) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    api
      .getSyllabusPagePreview(syllabusId, page, 3000)
      .then((res) => {
        if (!cancelled) setPreview(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setPreview(null);
          setError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, syllabusId, page]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const jumpToPage = (nextPage: number) => {
    const safe = Math.max(1, Math.floor(nextPage || 1));
    setPage(safe);
    setPageInput(String(safe));
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("syllabus.preview.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog syl-modal-wide">
        <div className="modal-header">
          <span className="modal-title-badge">
            {t("syllabus.preview.title")} · P{page}
          </span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="modal-body syl-preview-body">
          <div className="row form-row-aligned" style={{ marginBottom: 10 }}>
            <button
              type="button"
              className="form-row-btn"
              disabled={page <= 1 || loading}
              onClick={() => jumpToPage(page - 1)}
            >
              {t("syllabus.preview.prev")}
            </button>
            <label className="field" style={{ width: 120, marginBottom: 0 }}>
              <span className="field-label">{t("syllabus.preview.pageLabel")}</span>
              <input
                type="number"
                min={1}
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
              disabled={loading}
              onClick={() => jumpToPage(page + 1)}
            >
              {t("syllabus.preview.next")}
            </button>
          </div>

          <div className="syl-preview-scroll mono-box">
            {loading ? (
              <span className="muted">{t("common.loading")}</span>
            ) : error ? (
              <span className="syl-text-danger">
                {t("syllabus.preview.loadError")}: {error}
              </span>
            ) : !preview || !preview.exists ? (
              <span className="muted">{t("syllabus.preview.notFound")}</span>
            ) : (
              preview.text
            )}
          </div>
        </div>

        <div className="modal-footer">
          <button type="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>
      </div>
    </div>
  );
};
