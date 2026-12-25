import React, { useEffect, useState } from "react";
import { api, type ArchiveLinkedSession, type ModuleArchivedItem } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { useI18n } from "../../i18n";

interface ArchivePurgeModalProps {
  open: boolean;
  moduleId: string;
  item: ModuleArchivedItem | null;
  onPurged: (archiveName: string, deletedSessionsCount: number) => void;
  onClose: () => void;
}

function formatDateTime(raw: string): string {
  if (!raw) return "-";
  return raw.replace("T", " ").slice(0, 19);
}

export const ArchivePurgeModal: React.FC<ArchivePurgeModalProps> = ({
  open,
  moduleId,
  item,
  onPurged,
  onClose,
}) => {
  const { t } = useI18n();
  const [loading, setLoading] = useState(false);
  const [sessions, setSessions] = useState<ArchiveLinkedSession[]>([]);
  const [loadError, setLoadError] = useState("");
  // MUST remain unchecked by default per ADR-005.
  const [deleteSessions, setDeleteSessions] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");

  useEffect(() => {
    if (!open || !item) return;
    let cancelled = false;
    setDeleteSessions(false);
    setConfirmOpen(false);
    setSubmitError("");
    setLoadError("");
    setSessions([]);
    setLoading(true);
    api
      .previewArchiveSessions(moduleId, item.archive_name)
      .then((res) => {
        if (!cancelled) {
          setSessions(res.sessions || []);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, moduleId, item]);

  useEffect(() => {
    if (!open || confirmOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, confirmOpen, submitting, onClose]);

  if (!open || !item) return null;

  const willDeleteSessions = deleteSessions && sessions.length > 0;

  const handleConfirmedPurge = async () => {
    setConfirmOpen(false);
    setSubmitting(true);
    setSubmitError("");
    try {
      const res = await api.purgeArchive(
        moduleId,
        item.archive_name,
        willDeleteSessions
      );
      onPurged(res.archive_name, res.deleted_sessions_count || 0);
    } catch (err: unknown) {
      setSubmitError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <div
        className="modal-backdrop"
        role="dialog"
        aria-modal="true"
        aria-label={t("modules.purge.title")}
        onMouseDown={(e) => {
          if (e.target === e.currentTarget && !submitting && !confirmOpen) onClose();
        }}
      >
        <div className="modal-dialog mm-modal-dialog">
          <div className="modal-header">
            <span className="modal-title-badge">{t("modules.purge.title")}</span>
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

          <div className="modal-body mm-modal-body">
            <div className="status-inline status-inline--error">
              {t("modules.purge.warning")}
            </div>

            <div className="mm-kv-item">
              <span className="mm-kv-label">{item.title || item.archive_name}</span>
              <span className="mm-kv-sub path-ellipsis" title={item.archive_name}>
                {item.archive_name}
              </span>
            </div>

            {submitError && (
              <div className="status-inline status-inline--error">{submitError}</div>
            )}

            <div className="mm-sessions-preview">
              <div className="mm-sessions-preview-header">
                <strong>{t("modules.purge.sessionsTitle")}</strong>
                <span className="badge">{sessions.length}</span>
              </div>

              {loading ? (
                <div className="muted mm-preview-empty">{t("common.loading")}</div>
              ) : loadError ? (
                <div className="status-inline status-inline--error">{loadError}</div>
              ) : sessions.length === 0 ? (
                <div className="muted mm-preview-empty">
                  {t("modules.purge.sessionsEmpty")}
                </div>
              ) : (
                <div className="mm-sessions-scroll">
                  <table className="mm-table">
                    <thead>
                      <tr>
                        <th>{t("modules.col.title")}</th>
                        <th style={{ width: 90 }}>{t("modules.col.messages")}</th>
                        <th style={{ width: 160 }}>{t("modules.col.updatedAt")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sessions.map((s) => (
                        <tr key={s.id}>
                          <td>
                            <div className="mm-session-title-cell">
                              <span className="mm-ellipsis" title={s.title || s.id}>
                                {s.title || s.id}
                              </span>
                              {s.archived && (
                                <span className="badge">
                                  {t("modules.purge.sessionArchived")}
                                </span>
                              )}
                            </div>
                          </td>
                          <td>{s.message_count}</td>
                          <td className="mm-mono-cell">
                            {formatDateTime(s.updated_at)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <label
              className={`mm-danger-check${sessions.length === 0 ? " is-disabled" : ""}`}
            >
              <input
                type="checkbox"
                data-tick="single"
                checked={deleteSessions}
                disabled={loading || submitting || sessions.length === 0}
                onChange={(e) => setDeleteSessions(e.target.checked)}
              />
              <span>
                {t("modules.purge.deleteSessionsLabel")} ({sessions.length})
              </span>
            </label>
          </div>

          <div className="modal-footer">
            <button type="button" disabled={submitting} onClick={onClose}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="danger-solid"
              disabled={loading || submitting}
              onClick={() => setConfirmOpen(true)}
            >
              {t("modules.purge.submitBtn")}
            </button>
          </div>
        </div>
      </div>

      <ConfirmModal
        open={confirmOpen}
        title={t("modules.purge.confirmTitle")}
        message={
          willDeleteSessions
            ? t("modules.purge.confirmMsgWithSessions")
            : t("modules.purge.confirmMsgKeepSessions")
        }
        detail={
          willDeleteSessions
            ? `${item.archive_name} · ${t("modules.purge.confirmDetailSessions")} ${sessions.length}`
            : item.archive_name
        }
        confirmLabel={t("modules.purge.submitBtn")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={() => void handleConfirmedPurge()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
};
