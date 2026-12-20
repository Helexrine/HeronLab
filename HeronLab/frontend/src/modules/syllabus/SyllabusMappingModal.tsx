import React, { useEffect, useState } from "react";
import { api, AvailableTextbookForMapping, LLMProfile } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";

export interface SyllabusMappingModalProps {
  open: boolean;
  syllabusId: string;
  routeId: string;
  routeName?: string;
  llmProfiles: LLMProfile[];
  defaultMappingProfileId: string;
  onClose: () => void;
  onJobStarted: (message: string) => void;
}

export const SyllabusMappingModal: React.FC<SyllabusMappingModalProps> = ({
  open,
  syllabusId,
  routeId,
  routeName,
  llmProfiles,
  defaultMappingProfileId,
  onClose,
  onJobStarted,
}) => {
  const { t } = useI18n();
  const [books, setBooks] = useState<AvailableTextbookForMapping[]>([]);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [runCoarse, setRunCoarse] = useState(true);
  const [runRefined, setRunRefined] = useState(true);
  const [staleOnly, setStaleOnly] = useState(false);
  const [llmProfileId, setLlmProfileId] = useState("");

  useEffect(() => {
    if (!open || !syllabusId) return;
    let cancelled = false;
    setLoading(true);
    setErrorMsg("");
    setStaleOnly(false);
    setRunCoarse(true);
    setRunRefined(true);
    setLlmProfileId(defaultMappingProfileId || "");

    api
      .listSyllabusAvailableBooks(syllabusId)
      .then((items) => {
        if (cancelled) return;
        setBooks(items);
        // Pre-select books that already have mappings or are ready
        const preselected = items
          .filter((b) => b.total_mappings > 0)
          .map((b) => b.workspace_id);
        if (preselected.length > 0) {
          setSelectedIds(preselected);
        } else {
          setSelectedIds(items.filter((b) => b.has_toc || b.refined_chapter_count > 0).map((b) => b.workspace_id));
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setErrorMsg(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [open, syllabusId, defaultMappingProfileId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, submitting, onClose]);

  if (!open) return null;

  const toggleBook = (wsId: string) => {
    setSelectedIds((prev) =>
      prev.includes(wsId) ? prev.filter((id) => id !== wsId) : [...prev, wsId]
    );
  };

  const totalStaleSelected = books
    .filter((b) => selectedIds.includes(b.workspace_id))
    .reduce((sum, b) => sum + (b.stale_count || 0), 0);

  const canSubmit =
    !submitting &&
    selectedIds.length > 0 &&
    (staleOnly || runCoarse || runRefined);

  const handleSubmit = async () => {
    if (!canSubmit) return;
    setSubmitting(true);
    setErrorMsg("");
    try {
      if (staleOnly) {
        await api.recomputeStaleMappings(syllabusId, {
          workspace_ids: selectedIds,
          llm_profile_id: llmProfileId,
        });
        onJobStarted(t("syllabus.mapping.recomputeStarted"));
      } else {
        const mode =
          runCoarse && runRefined ? "both" : runCoarse ? "coarse" : "refined";
        await api.runSyllabusMappings(syllabusId, {
          workspace_ids: selectedIds,
          mode,
          llm_profile_id: llmProfileId,
          route_id: routeId,
        });
        onJobStarted(t("syllabus.mapping.runStarted"));
      }
      onClose();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
    >
      <div className="modal-card syl-modal-medium">
        <div className="modal-header">
          <h3 style={{ margin: 0 }}>{t("syllabus.mapping.modalTitle")}</h3>
          <button
            type="button"
            className="modal-close-btn"
            disabled={submitting}
            onClick={onClose}
            aria-label={t("common.close")}
          >
            ✕
          </button>
        </div>

        <div className="modal-body syl-mapping-modal-body">
          {errorMsg && (
            <div className="status-inline status-inline--error" style={{ marginBottom: 10 }}>
              {errorMsg}
            </div>
          )}

          <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <span className="field-label" style={{ marginBottom: 0 }}>
              {t("syllabus.mapping.selectBooks")} ({selectedIds.length}/{books.length})
            </span>
            {books.length > 0 && (
              <div className="row" style={{ gap: 6 }}>
                <button
                  type="button"
                  className="syl-range-btn"
                  onClick={() => setSelectedIds(books.map((b) => b.workspace_id))}
                >
                  {t("syllabus.mapping.selectAll")}
                </button>
                <button
                  type="button"
                  className="syl-range-btn"
                  onClick={() => setSelectedIds([])}
                >
                  {t("syllabus.mapping.clearAll")}
                </button>
              </div>
            )}
          </div>

          {loading ? (
            <div className="muted" style={{ padding: "12px 0" }}>
              {t("common.loading")}
            </div>
          ) : books.length === 0 ? (
            <div className="muted" style={{ padding: "12px 0" }}>
              {t("syllabus.mapping.modalEmpty")}
            </div>
          ) : (
            <div className="syl-mapping-book-list">
              {books.map((b) => {
                const checked = selectedIds.includes(b.workspace_id);
                return (
                  <label
                    key={b.workspace_id}
                    className={`syl-mapping-book-item ${checked ? "is-selected" : ""}`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleBook(b.workspace_id)}
                    />
                    <div className="syl-mapping-book-info">
                      <div className="syl-mapping-book-head">
                        <strong>{b.title}</strong>
                        {b.subject && <span className="muted">{b.subject}</span>}
                      </div>
                      <div className="syl-mapping-book-meta">
                        <span className={`badge ${b.has_toc ? "done" : ""}`}>
                          {b.has_toc
                            ? `${t("syllabus.mapping.bookTocReady")} · ${b.chapter_count} ${t("syllabus.mapping.bookChapters")}`
                            : t("syllabus.mapping.bookNoToc")}
                        </span>
                        <span className="badge">
                          {b.refined_chapter_count} {t("syllabus.mapping.bookRefined")}
                        </span>
                        {b.total_mappings > 0 && (
                          <span className="badge">
                            {b.total_mappings} {t("syllabus.mapping.bookMapped")}
                          </span>
                        )}
                        {b.stale_count > 0 && (
                          <span className="badge syl-badge-stale">
                            {b.stale_count} {t("syllabus.mapping.bookStale")}
                          </span>
                        )}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          )}

          <div className="syl-mapping-options">
            <div className="field-label">{t("syllabus.mapping.modeLabel")}</div>
            <label className="syl-inline-check">
              <input
                type="checkbox"
                checked={runCoarse}
                disabled={staleOnly}
                onChange={(e) => setRunCoarse(e.target.checked)}
              />
              <span>{t("syllabus.mapping.modeCoarse")}</span>
            </label>
            <label className="syl-inline-check">
              <input
                type="checkbox"
                checked={runRefined}
                disabled={staleOnly}
                onChange={(e) => setRunRefined(e.target.checked)}
              />
              <span>{t("syllabus.mapping.modeRefined")}</span>
            </label>
            <label className="syl-inline-check">
              <input
                type="checkbox"
                checked={staleOnly}
                onChange={(e) => setStaleOnly(e.target.checked)}
              />
              <span>
                {t("syllabus.mapping.modeStaleOnly")}
                {totalStaleSelected > 0 ? ` (${totalStaleSelected})` : ""}
              </span>
            </label>
          </div>

          <div className="row form-row-aligned" style={{ marginTop: 12 }}>
            <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
              <span className="field-label">{t("syllabus.mapping.modelLabel")}</span>
              <CustomSelect
                value={llmProfileId}
                placeholder={t("syllabus.mapping.modelDefault")}
                options={[
                  { value: "", label: t("syllabus.mapping.modelDefault") },
                  ...llmProfiles.map((p) => ({
                    value: p.id,
                    label: `${p.name} (${p.model})`,
                  })),
                ]}
                onChange={(val) => setLlmProfileId(val)}
              />
            </label>
          </div>

          <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>
            {t("syllabus.mapping.routeScope")}:{" "}
            <strong>{routeName || t("syllabus.mapping.allPartsScope")}</strong>
          </div>
        </div>

        <div className="modal-footer">
          <button type="button" disabled={submitting} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={!canSubmit}
            onClick={() => void handleSubmit()}
          >
            {submitting ? t("common.loading") : t("syllabus.mapping.startBtn")}
          </button>
        </div>
      </div>
    </div>
  );
};
