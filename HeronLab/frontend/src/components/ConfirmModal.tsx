import React from "react";
import { useI18n } from "../i18n";
import { ModalDialog } from "./ModalDialog";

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

  return (
    <ModalDialog
      open={open}
      title={title}
      className="modal-dialog--narrow"
      onClose={onCancel}
      footer={
        <>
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
        </>
      }
    >
      <div style={{ fontWeight: 700, marginBottom: detail ? 8 : 0 }}>{message}</div>
      {detail && <div className="path-ellipsis" title={detail}>{detail}</div>}
    </ModalDialog>
  );
};
