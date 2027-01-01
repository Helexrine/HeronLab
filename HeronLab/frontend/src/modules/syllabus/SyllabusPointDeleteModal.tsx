import React, { useEffect, useMemo, useState } from "react";
import { syllabusApi, SyllabusPoint, SyllabusPointDeleteResult, SyllabusPointReferences } from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import { formatPointCode } from "./SyllabusShared";

export interface SyllabusPointDeleteModalProps {
  open: boolean;
  syllabusId: string;
  point: SyllabusPoint | null;
  allPoints: SyllabusPoint[];
  multiPart: boolean;
  onClose: () => void;
  onDeleted: (result: SyllabusPointDeleteResult, mode: "unbind" | "migrate") => void;
}

export const SyllabusPointDeleteModal: React.FC<SyllabusPointDeleteModalProps> = ({
  open,
  syllabusId,
  point,
  allPoints,
  multiPart,
  onClose,
  onDeleted,
}) => {
  const { t } = useI18n();
  const [loading, setLoading] = useState(false);
  const [refs, setRefs] = useState<SyllabusPointReferences | null>(null);
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"unbind" | "migrate">("unbind");
  const [targetPointId, setTargetPointId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [confirmUnbind, setConfirmUnbind] = useState(false);

  const pointId = point?.point_id || "";

  useEffect(() => {
    if (!open || !syllabusId || !pointId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    setRefs(null);
    setMode("unbind");
    setTargetPointId("");
    setConfirmUnbind(false);
    syllabusApi
      .getSyllabusPointReferences(syllabusId, pointId)
      .then((res) => {
        if (!cancelled) {
          setRefs(res);
          if (res.total_references > 0) {
            setMode("migrate");
          }
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, syllabusId, pointId]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !confirmUnbind && !submitting) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, confirmUnbind, submitting, onClose]);

  const targetOptions = useMemo(() => {
    return allPoints
      .filter((p) => p.point_id && p.point_id !== pointId)
      .map((p) => ({
        value: String(p.point_id),
        label: `${formatPointCode(p, multiPart)} — ${p.title}`,
      }));
  }, [allPoints, pointId, multiPart]);

  if (!open || !point || !pointId) return null;

  const displayCode = refs
    ? formatPointCode({ part_code: refs.part_code, code: refs.code }, multiPart)
    : formatPointCode(point, multiPart);
  const displayTitle = refs?.title || point.title;

  const executeDelete = async (chosenMode: "unbind" | "migrate") => {
    setSubmitting(true);
    setError("");
    try {
      const result = await syllabusApi.deleteSyllabusPoint(syllabusId, pointId, {
        mode: chosenMode,
        ...(chosenMode === "migrate" ? { target_point_id: targetPointId } : {}),
      });
      setConfirmUnbind(false);
      onDeleted(result, chosenMode);
    } catch (err) {
      setConfirmUnbind(false);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("syllabus.pointDelete.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !confirmUnbind && !submitting) onClose();
      }}
    >
      <div className="modal-dialog syl-modal-medium">
        <div className="modal-header">
          <span className="modal-title-badge">{t("syllabus.pointDelete.title")}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            disabled={submitting}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="modal-body syl-delete-modal-body">
          <div className="syl-delete-point-head">
            <span className="badge">{displayCode}</span>
            <strong>{displayTitle}</strong>
          </div>

          {loading ? (
            <div className="muted" style={{ marginTop: 12 }}>
              {t("syllabus.pointDelete.checking")}
            </div>
          ) : (
            <>
              {refs && (
                <div className="syl-ref-summary">
                  <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                    <span>{t("syllabus.pointDelete.refSummary")}</span>
                    <span className={`badge ${refs.total_references > 0 ? "running" : "done"}`}>
                      {refs.total_references}
                    </span>
                  </div>

                  {refs.total_references === 0 ? (
                    <div className="muted">{t("syllabus.pointDelete.noRefs")}</div>
                  ) : (
                    <>
                      <div className="field-label" style={{ marginBottom: 6 }}>
                        {t("syllabus.pointDelete.wsListTitle")}
                      </div>
                      <div className="syl-ref-ws-scroll">
                        {refs.workspaces.map((ws) => (
                          <div key={ws.workspace_id} className="syl-ref-ws-item">
                            <div className="row" style={{ justifyContent: "space-between" }}>
                              <strong>{ws.title}</strong>
                              <span className="muted syl-ref-ws-counts">
                                {t("syllabus.pointDelete.mappingChapters")}: {ws.mapping_chapter_count}
                                {" · "}
                                {t("syllabus.pointDelete.kpLinks")}: {ws.kp_link_count}
                              </span>
                            </div>
                            {ws.chapter_titles && ws.chapter_titles.length > 0 && (
                              <div className="muted syl-ref-chapters">
                                {ws.chapter_titles.join(" · ")}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )}

              <div className="syl-delete-modes">
                <label className={`syl-mode-option ${mode === "migrate" ? "is-selected" : ""}`}>
                  <input
                    type="radio"
                    name="syl-del-mode"
                    checked={mode === "migrate"}
                    disabled={targetOptions.length === 0 || submitting}
                    onChange={() => setMode("migrate")}
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <strong>{t("syllabus.pointDelete.modeMigrate")}</strong>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {t("syllabus.pointDelete.migrateHint")}
                    </div>
                  </div>
                </label>

                {mode === "migrate" && (
                  <label className="field" style={{ marginLeft: 24, marginBottom: 6 }}>
                    <span className="field-label">{t("syllabus.pointDelete.targetLabel")}</span>
                    <CustomSelect
                      value={targetPointId}
                      placeholder={t("syllabus.pointDelete.targetPlaceholder")}
                      options={[
                        { value: "", label: t("syllabus.pointDelete.targetPlaceholder") },
                        ...targetOptions,
                      ]}
                      onChange={setTargetPointId}
                    />
                  </label>
                )}

                <label className={`syl-mode-option syl-mode-option--danger ${mode === "unbind" ? "is-selected" : ""}`}>
                  <input
                    type="radio"
                    name="syl-del-mode"
                    checked={mode === "unbind"}
                    disabled={submitting}
                    onChange={() => setMode("unbind")}
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <strong>{t("syllabus.pointDelete.modeUnbind")}</strong>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {t("syllabus.pointDelete.unbindHint")}
                    </div>
                  </div>
                </label>
              </div>
            </>
          )}

          {error && <div className="status-inline status-inline--error">{error}</div>}
        </div>

        <div className="modal-footer">
          <button type="button" disabled={submitting} onClick={onClose}>
            {t("common.cancel")}
          </button>
          {mode === "migrate" ? (
            <button
              type="button"
              className="primary"
              disabled={loading || submitting || !targetPointId}
              onClick={() => executeDelete("migrate")}
            >
              {submitting
                ? t("syllabus.pointDelete.deleting")
                : t("syllabus.pointDelete.migrateBtn")}
            </button>
          ) : (
            <button
              type="button"
              className="danger-solid"
              disabled={loading || submitting}
              onClick={() => setConfirmUnbind(true)}
            >
              {submitting
                ? t("syllabus.pointDelete.deleting")
                : t("syllabus.pointDelete.modeUnbind")}
            </button>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirmUnbind}
        title={t("syllabus.pointDelete.confirmUnbindTitle")}
        message={t("syllabus.pointDelete.confirmUnbindMsg")}
        detail={`${displayCode} — ${displayTitle}`}
        confirmLabel={t("syllabus.pointDelete.modeUnbind")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={() => executeDelete("unbind")}
        onCancel={() => setConfirmUnbind(false)}
      />
    </div>
  );
};
