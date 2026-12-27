import React, { useEffect } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../i18n";

export interface ModalDialogProps {
  open: boolean;
  title: string;
  /** Blocks closing while a request is running. */
  busy?: boolean;
  /** Adds a size class such as "modal-dialog--narrow". */
  className?: string;
  /** Tab bar under the title. */
  tabs?: {
    items: { id: string; label: string }[];
    active: string;
    onChange: (id: string) => void;
  };
  footer?: React.ReactNode;
  /** Wraps body and footer in a form, so that Enter submits. */
  onSubmit?: () => void;
  onClose: () => void;
  children: React.ReactNode;
}

/** Shared dialog shell: backdrop, title bar, Escape and outside click to close. */
export const ModalDialog: React.FC<ModalDialogProps> = ({
  open,
  title,
  busy = false,
  className = "",
  tabs,
  footer,
  onSubmit,
  onClose,
  children,
}) => {
  const { t } = useI18n();

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, busy, onClose]);

  if (!open) return null;

  const content = (
    <>
      <div className="modal-body">{children}</div>
      {footer && <div className="modal-footer">{footer}</div>}
    </>
  );

  return createPortal(
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => e.stopPropagation()}
      onPointerDown={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          if (!e.defaultPrevented && !busy) onClose();
        }
      }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className={`modal-dialog ${className}`}>
        <div className="modal-header">
          <span className="modal-title-badge">{title}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            disabled={busy}
            onClick={onClose}
          >
            ×
          </button>
        </div>
        {tabs && (
          <div className="modal-tabs" role="tablist">
            {tabs.items.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={tab.id === tabs.active}
                className={`modal-tab-btn ${tab.id === tabs.active ? "active" : ""}`}
                onClick={() => tabs.onChange(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}
        {onSubmit ? (
          <form
            className="modal-form"
            onSubmit={(e) => {
              e.preventDefault();
              onSubmit();
            }}
          >
            {content}
          </form>
        ) : (
          content
        )}
      </div>
    </div>,
    document.body
  );
};
