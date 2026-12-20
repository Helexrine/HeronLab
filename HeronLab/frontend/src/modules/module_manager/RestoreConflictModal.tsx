import React, { useEffect, useState } from "react";
import type {
  ArchiveRestoreCheckResult,
  ArchiveRestoreRequest,
  ModuleArchivedItem,
  RestoreConflictReason,
} from "../../api";
import { useI18n, type TranslationKey } from "../../i18n";

interface RestoreConflictModalProps {
  open: boolean;
  moduleId: string;
  item: ModuleArchivedItem | null;
  check: ArchiveRestoreCheckResult | null;
  submitting: boolean;
  errorMsg: string;
  onResolve: (request: ArchiveRestoreRequest) => void;
  onCancel: () => void;
}

const REASON_KEY_MAP: Record<RestoreConflictReason, TranslationKey> = {
  slug_exists: "modules.conflict.reason.slug_exists",
  title_exists: "modules.conflict.reason.title_exists",
  id_exists: "modules.conflict.reason.id_exists",
  dir_exists: "modules.conflict.reason.dir_exists",
};

export const RestoreConflictModal: React.FC<RestoreConflictModalProps> = ({
  open,
  moduleId,
  item,
  check,
  submitting,
  errorMsg,
  onResolve,
  onCancel,
}) => {
  const { t } = useI18n();
  const [newTitle, setNewTitle] = useState("");
  const [newSlug, setNewSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const [validationError, setValidationError] = useState("");

  useEffect(() => {
    if (!open || !check) return;
    setNewTitle(check.suggested_title || item?.title || "");
    setNewSlug(check.suggested_slug || "");
    setSlugEdited(false);
    setValidationError("");
  }, [open, check, item]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) onCancel();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, submitting, onCancel]);

  if (!open || !item || !check) return null;

  const usesSlug = Boolean(check.suggested_slug || item.slug);
  const reasonLabel = check.conflict_reason
    ? t(REASON_KEY_MAP[check.conflict_reason])
    : "";

  const handleRenameSubmit = () => {
    const trimmedTitle = newTitle.trim();
    if (!trimmedTitle) {
      setValidationError(t("modules.conflict.opt1.emptyError"));
      return;
    }
    setValidationError("");
    const req: ArchiveRestoreRequest = {
      strategy: "rename",
      new_title: trimmedTitle,
    };
    if (usesSlug && slugEdited && newSlug.trim()) {
      req.new_slug = newSlug.trim();
    }
    onResolve(req);
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t("modules.conflict.title")}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !submitting) onCancel();
      }}
    >
      <div className="modal-dialog mm-modal-dialog">
        <div className="modal-header">
          <span className="modal-title-badge">{t("modules.conflict.title")}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            disabled={submitting}
            onClick={onCancel}
          >
            ×
          </button>
        </div>

        <div className="modal-body mm-modal-body">
          <div className="mm-conflict-summary">
            {reasonLabel && <div className="mm-conflict-reason">{reasonLabel}</div>}
            <div className="mm-conflict-pair">
              <div className="mm-kv-item">
                <span className="mm-kv-label">{t("modules.conflict.archivedLabel")}</span>
                <span className="mm-kv-value">
                  {item.title || item.archive_name}
                </span>
                <span className="mm-kv-sub path-ellipsis" title={item.archive_name}>
                  {item.archive_name}
                </span>
              </div>
              {check.conflicting_active_item && (
                <div className="mm-kv-item">
                  <span className="mm-kv-label">{t("modules.conflict.activeLabel")}</span>
                  <span className="mm-kv-value">
                    {check.conflicting_active_item.title || check.conflicting_active_item.id}
                  </span>
                  {check.conflicting_active_item.slug && (
                    <span className="mm-kv-sub path-ellipsis">
                      {check.conflicting_active_item.slug}
                    </span>
                  )}
                </div>
              )}
            </div>
            {check.linked_session_count > 0 && (
              <div className="mm-session-hint">
                {check.will_preserve_id
                  ? `${t("modules.conflict.preserveIdHint")} ${check.linked_session_count}`
                  : t("modules.conflict.newIdHint")}
              </div>
            )}
          </div>

          {(errorMsg || validationError) && (
            <div className="status-inline status-inline--error">
              {validationError || errorMsg}
            </div>
          )}

          <div className="mm-choice-list">
            {/* Option 1: Rename & restore */}
            <div className="mm-choice-card">
              <div className="mm-choice-head">
                <strong>{t("modules.conflict.opt1.title")}</strong>
                <span className="muted">{t("modules.conflict.opt1.desc")}</span>
              </div>
              <div className="row form-row-aligned mm-rename-row">
                <label className="field" style={{ flex: 1, minWidth: 160, marginBottom: 0 }}>
                  <span className="field-label">{t("modules.conflict.opt1.titleLabel")}</span>
                  <input
                    type="text"
                    value={newTitle}
                    disabled={submitting}
                    onChange={(e) => setNewTitle(e.target.value)}
                  />
                </label>
                {usesSlug && (
                  <label className="field" style={{ flex: 1, minWidth: 140, marginBottom: 0 }}>
                    <span className="field-label">{t("modules.conflict.opt1.slugLabel")}</span>
                    <input
                      type="text"
                      value={newSlug}
                      disabled={submitting}
                      onChange={(e) => {
                        setSlugEdited(true);
                        setNewSlug(e.target.value);
                      }}
                    />
                  </label>
                )}
                <button
                  type="button"
                  className="primary form-row-btn"
                  disabled={submitting}
                  onClick={handleRenameSubmit}
                >
                  {t("modules.conflict.opt1.action")}
                </button>
              </div>
            </div>

            {/* Option 2: Auto-suffix & restore */}
            <div className="mm-choice-card mm-choice-card--row">
              <div className="mm-choice-copy">
                <strong>{t("modules.conflict.opt2.title")}</strong>
                <div className="muted mm-choice-desc">
                  {t("modules.conflict.opt2.desc")}{" "}
                  <span className="mm-mono-inline">{check.suggested_title}</span>
                  {usesSlug && check.suggested_slug && (
                    <span className="mm-mono-inline mm-slug-tag">
                      ({check.suggested_slug})
                    </span>
                  )}
                </div>
              </div>
              <button
                type="button"
                disabled={submitting}
                onClick={() => onResolve({ strategy: "auto_suffix" })}
              >
                {t("modules.conflict.opt2.action")}
              </button>
            </div>

            {/* Option 3: Safely archive current active item & overwrite */}
            <div className="mm-choice-card mm-choice-card--row mm-choice-card--caution">
              <div className="mm-choice-copy">
                <strong>{t("modules.conflict.opt3.title")}</strong>
                <div className="muted mm-choice-desc">
                  {t("modules.conflict.opt3.desc")}
                </div>
              </div>
              <button
                type="button"
                className="danger"
                disabled={submitting}
                onClick={() => onResolve({ strategy: "archive_and_overwrite" })}
              >
                {t("modules.conflict.opt3.action")}
              </button>
            </div>
          </div>
        </div>

        {/* Option 4: Cancel */}
        <div className="modal-footer">
          <button type="button" disabled={submitting} onClick={onCancel}>
            {t("common.cancel")}
          </button>
        </div>
      </div>
    </div>
  );
};
