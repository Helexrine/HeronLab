import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";

export interface PageHeaderMenuItem {
  id: string;
  label: string;
  title?: string;
  disabled?: boolean;
  /** Red entry, separated from the rest of the menu. */
  danger?: boolean;
  onSelect: () => void;
}

export interface PageHeaderProps {
  title: string;
  /** Short facts under the title, joined with " · ". */
  meta?: string[];
  /** Leads back to the page this one was opened from. */
  back?: { label: string; onClick: () => void };
  onRename?: () => void;
  onRefresh?: () => void;
  refreshDisabled?: boolean;
  /** Frequent actions, placed between refresh and the menu. */
  actions?: React.ReactNode;
  /** Low-frequency actions, collected behind "⋯". */
  menuItems?: PageHeaderMenuItem[];
  /** Job progress strip under the title row. */
  banner?: React.ReactNode;
  /** Feedback line; texts starting with "Error:" are shown as errors. */
  msg?: string;
}

const RenameIcon: React.FC = () => (
  <svg
    viewBox="0 0 16 16"
    width="14"
    height="14"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.6"
    aria-hidden="true"
  >
    <path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z" strokeLinejoin="round" />
  </svg>
);

/** The "⋯" button with its menu; also for rows and groups inside a page. */
export const MoreMenu: React.FC<{ items: PageHeaderMenuItem[]; label?: string }> = ({ items, label }) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="more-menu-wrap" ref={rootRef}>
      <button
        type="button"
        className="more-menu-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label ?? t("common.moreActions")}
        title={label ?? t("common.moreActions")}
        onClick={() => setOpen((v) => !v)}
      >
        ⋯
      </button>
      {open && (
        <div className="more-menu" role="menu">
          {items.map((item, idx) => (
            <React.Fragment key={item.id}>
              {item.danger && idx > 0 && !items[idx - 1].danger && (
                <div className="more-menu-divider" role="separator" />
              )}
              <button
                type="button"
                role="menuitem"
                className={`more-menu-item ${item.danger ? "more-menu-item--danger" : ""}`}
                disabled={item.disabled}
                title={item.title}
                onClick={() => {
                  setOpen(false);
                  item.onSelect();
                }}
              >
                {item.label}
              </button>
            </React.Fragment>
          ))}
        </div>
      )}
    </div>
  );
};

/** Title bar at the top of every module page. */
export const PageHeader: React.FC<PageHeaderProps> = ({
  title,
  meta = [],
  back,
  onRename,
  onRefresh,
  refreshDisabled,
  actions,
  menuItems = [],
  banner,
  msg,
}) => {
  const { t } = useI18n();
  const hasBelow = Boolean(msg || banner);

  return (
    <div className="panel">
      <div
        className={`panel-header-bar page-header-bar ${
          hasBelow ? "page-header-bar--with-below" : ""
        }`}
      >
        <div className="page-header-title-block">
          <div className="ws-title-row">
            {back && (
              <button
                type="button"
                className="page-header-back"
                title={back.label}
                aria-label={back.label}
                onClick={back.onClick}
              >
                ←
              </button>
            )}
            <h2>{title}</h2>
            {onRename && (
              <button
                type="button"
                className="ws-rename-btn"
                onClick={onRename}
                title={t("common.rename")}
                aria-label={t("common.rename")}
              >
                <RenameIcon />
              </button>
            )}
          </div>
          {meta.length > 0 && <div className="path-ellipsis">{meta.join(" · ")}</div>}
        </div>

        {(onRefresh || actions || menuItems.length > 0) && (
          <div className="action-bar-nowrap page-header-actions">
            {onRefresh && (
              <button
                type="button"
                onClick={onRefresh}
                disabled={refreshDisabled}
                title={t("common.refresh")}
                aria-label={t("common.refresh")}
              >
                {t("common.refresh")}
              </button>
            )}
            {actions}
            {menuItems.length > 0 && <MoreMenu items={menuItems} />}
          </div>
        )}
      </div>

      {banner}

      {msg && (
        <div
          className={`status-inline ${msg.startsWith("Error:") ? "status-inline--error" : ""}`}
        >
          {msg}
        </div>
      )}
    </div>
  );
};
