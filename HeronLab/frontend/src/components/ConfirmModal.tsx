import React, { useEffect } from "react";
import { useI18n } from "../i18n";

interface ConfirmModalProps {
  open: boolean;
  title: string;
  message: string;
  detail?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export const ConfirmModal: React.FC<ConfirmModalProps> = ({
  open,
  title,
  message,
  detail,
  confirmLabel,
  cancelLabel,
  danger = true,
  onConfirm,
  onCancel,
}) => {
  const { t } = useI18n();

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div className="modal-dialog modal-dialog--narrow">
        <div className="modal-header">
          <span className="modal-title-badge">{title}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onCancel}
          >
            ×
          </button>
        </div>
        <div className="modal-body">
          <div style={{ fontWeight: 700, marginBottom: detail ? 8 : 0 }}>{message}</div>
          {detail && <div className="path-ellipsis" title={detail}>{detail}</div>}
        </div>
        <div className="modal-footer">
          <button type="button" onClick={onCancel}>
            {cancelLabel || t("common.cancel")}
          </button>
          <button
            type="button"
            className={danger ? "danger-solid" : "primary"}
            onClick={onConfirm}
          >
            {confirmLabel || t("common.confirm")}
          </button>
        </div>
      </div>
    </div>
  );
};
