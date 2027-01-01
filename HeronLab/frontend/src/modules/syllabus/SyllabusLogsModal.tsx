import React, { useEffect } from "react";
import type { JobRecord } from "../../api";
import type { SyllabusPart } from "./api";
import { useI18n } from "../../i18n";

export interface SyllabusLogsModalProps {
  open: boolean;
  jobs: JobRecord[];
  parts: SyllabusPart[];
  onClose: () => void;
}

export const SyllabusLogsModal: React.FC<SyllabusLogsModalProps> = ({
  open,
  jobs,
  parts,
  onClose,
}) => {
  const { t } = useI18n();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const partsWithNotes = parts.filter((p) => (p.extract_warnings || []).length > 0);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ width: "min(720px, 94vw)" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3>{t("syllabus.logs.title")}</h3>
          <button type="button" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>

        <div className="syl-logs-modal-body">
          <div className="syl-logs-section">
            <div className="syl-logs-section-title">{t("syllabus.logs.partNotes")}</div>
            {partsWithNotes.length === 0 ? (
              <div className="muted" style={{ fontSize: 12.5 }}>
                {t("syllabus.logs.emptyParts")}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {partsWithNotes.map((part) => (
                  <div key={part.id}>
                    <div style={{ fontSize: 12.5, fontWeight: 700, marginBottom: 3 }}>
                      <span className="syl-mono-code">{part.part_code}</span> · {part.title}
                    </div>
                    {(part.extract_warnings || []).map((w, idx) => (
                      <div key={idx} className="muted" style={{ fontSize: 12, paddingLeft: 8 }}>
                        • {w}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="syl-logs-section">
            <div className="syl-logs-section-title">{t("syllabus.logs.recentJobs")}</div>
            {jobs.length === 0 ? (
              <div className="muted" style={{ fontSize: 12.5 }}>
                {t("syllabus.logs.emptyJobs")}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {jobs.slice(0, 8).map((job) => (
                  <div key={job.id}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4, fontSize: 12.5 }}>
                      <span className={`badge ${job.status}`}>{job.status}</span>
                      <strong>{job.title}</strong>
                      {job.message && <span className="muted">— {job.message}</span>}
                    </div>
                    {job.error && (
                      <div className="status-inline status-inline--error" style={{ marginBottom: 4 }}>
                        {job.error}
                      </div>
                    )}
                    {job.logs && job.logs.length > 0 && (
                      <div className="syl-log-lines">{job.logs.join("\n")}</div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
