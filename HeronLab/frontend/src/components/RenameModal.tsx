import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n";
import { ModalDialog } from "./ModalDialog";

export interface RenameModalProps {
  open: boolean;
  title: string;
  /** Leave empty when naming something new. */
  currentName: string;
  fieldLabel?: string;
  onCancel: () => void;
  /** Throw to keep the dialog open and show the message. */
  onConfirm: (nextName: string) => Promise<void> | void;
}

export const RenameModal: React.FC<RenameModalProps> = ({
  open,
  title,
  currentName,
  fieldLabel,
  onCancel,
  onConfirm,
}) => {
  const { t } = useI18n();
  const [value, setValue] = useState(currentName);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setValue(currentName);
    setError("");
    setSubmitting(false);
    const timer = window.setTimeout(() => {
      inputRef.current?.focus();
      inputRef.current?.select();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [open, currentName]);

  const handleSubmit = async () => {
    const trimmed = value.trim();
    if (!trimmed || submitting) return;
    if (trimmed === currentName.trim()) {
      onCancel();
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await onConfirm(trimmed);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <ModalDialog
      open={open}
      title={title}
      busy={submitting}
      className="modal-dialog--narrow"
      onClose={onCancel}
      onSubmit={() => void handleSubmit()}
      footer={
        <>
          <button type="button" disabled={submitting} onClick={onCancel}>
            {t("common.cancel")}
          </button>
          <button
            type="submit"
            className="primary"
            disabled={submitting || !value.trim()}
          >
            {submitting ? t("common.saving") : t("common.save")}
          </button>
        </>
      }
    >
      <label className="field">
        <span className="field-label">{fieldLabel || t("common.newName")}</span>
        <input
          ref={inputRef}
          type="text"
          value={value}
          disabled={submitting}
          onChange={(e) => {
            setValue(e.target.value);
            if (error) setError("");
          }}
        />
      </label>
      {error && <div className="status-inline status-inline--error">{error}</div>}
    </ModalDialog>
  );
};
