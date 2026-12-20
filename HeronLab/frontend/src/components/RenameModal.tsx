import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n";

export interface RenameModalProps {
  open: boolean;
  title: string;
  currentName: string;
  onCancel: () => void;
  onConfirm: (nextName: string) => Promise<void> | void;
}

export const RenameModal: React.FC<RenameModalProps> = ({
  open,
  title,
  currentName,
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

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, submitting, onCancel]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) return;
    if (trimmed === currentName.trim()) {
      onCancel();
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await onConfirm(trimmed);
    } catch (err: any) {
      setError(err?.message || String(err));
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!submitting) onCancel();
      }}
    >
      <div
        className="modal-card"
        style={{ width: "min(440px, 92vw)" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <h3>{title}</h3>
          <button type="button" disabled={submitting} onClick={onCancel}>
            {t("common.close")}
          </button>
        </div>
        <form onSubmit={handleSubmit}>
          <label className="field">
            <span className="field-label">{t("common.newName")}</span>
            <input
              ref={inputRef}
              type="text"
              value={value}
              disabled={submitting}
              onChange={(e) => setValue(e.target.value)}
            />
          </label>
          {error && <div className="status-inline status-inline--error">{error}</div>}
          <div className="modal-actions">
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
          </div>
        </form>
      </div>
    </div>
  );
};
