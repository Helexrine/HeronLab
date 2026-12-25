import React from "react";
import { useI18n } from "../../i18n";

export interface ToastNotice {
  id: string;
  tone: "success" | "danger";
  title: string;
  sub?: string;
  onView?: () => void;
}

interface NotificationToastsProps {
  items: ToastNotice[];
  onDismiss: (id: string) => void;
}

/** Short-lived corner alerts for finished background jobs and AI replies. */
export const NotificationToasts: React.FC<NotificationToastsProps> = ({
  items,
  onDismiss,
}) => {
  const { t } = useI18n();
  if (items.length === 0) return null;

  return (
    <div className="notification-toast-host" role="status" aria-live="polite">
      {items.map((item) => (
        <div
          key={item.id}
          className={`notification-toast notification-toast--${item.tone}`}
        >
          <span className={`message-dot message-dot--${item.tone}`} aria-hidden="true" />
          <span className="message-text">
            <strong>{item.title}</strong>
            {item.sub && <span className="muted">{item.sub}</span>}
          </span>
          <span className="message-actions">
            {item.onView && (
              <button
                type="button"
                onClick={() => {
                  onDismiss(item.id);
                  item.onView?.();
                }}
              >
                {t("msg.view")}
              </button>
            )}
            <button
              type="button"
              className="job-stop-btn job-stop-btn--square"
              aria-label={t("common.close")}
              title={t("common.close")}
              onClick={() => onDismiss(item.id)}
            >
              ×
            </button>
          </span>
        </div>
      ))}
    </div>
  );
};
