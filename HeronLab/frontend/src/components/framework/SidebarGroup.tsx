import React from "react";
import { useI18n } from "../../i18n";
import { CaretIcon } from "./icons";
import "./SidebarList.css";

interface SidebarGroupProps {
  title: string;
  count?: number;
  /** Small text at the end of the title, such as where the group belongs. */
  note?: string;
  /** From the outside in: a section holds folders, a folder holds groups. */
  level?: "section" | "folder" | "group";
  open: boolean;
  onToggle: () => void;
  /** Set when the title opens something itself; then only the caret folds the group. */
  onOpen?: () => void;
  onPress?: (e: React.PointerEvent) => void;
  selected?: boolean;
  tooltip?: string;
  /** Buttons that appear while the header is hovered or focused. */
  actions?: React.ReactNode;
  /** Buttons that are always shown. */
  buttons?: React.ReactNode;
  headerProps?: React.HTMLAttributes<HTMLElement> & Record<`data-${string}`, string | undefined>;
  children?: React.ReactNode;
}

/** A heading in a sidebar's list, with the rows or groups under it. */
export const SidebarGroup: React.FC<SidebarGroupProps> = ({
  title,
  count,
  note,
  level = "group",
  open,
  onToggle,
  onOpen,
  onPress,
  selected = false,
  tooltip = title,
  actions,
  buttons,
  headerProps,
  children,
}) => {
  const { t } = useI18n();
  const caret = <CaretIcon direction={open ? "down" : "right"} />;
  return (
    <section className={`side-group side-group--${level}`}>
      <header
        {...headerProps}
        className={`side-group-header ${selected ? "is-selected" : ""} ${headerProps?.className ?? ""}`}
      >
        {onOpen && (
          <button
            type="button"
            className="side-group-caret"
            aria-expanded={open}
            aria-label={t(open ? "sidebar.fold" : "sidebar.unfold", { title })}
            onClick={onToggle}
          >
            {caret}
          </button>
        )}
        <button
          type="button"
          className="side-group-toggle"
          aria-expanded={onOpen ? undefined : open}
          aria-current={selected || undefined}
          title={tooltip}
          onPointerDown={onPress}
          onClick={onOpen ?? onToggle}
        >
          {!onOpen && caret}
          <span className="side-group-title">{title}</span>
          {count !== undefined && <span className="side-group-count">{count}</span>}
          {note && <span className="side-group-note">{note}</span>}
        </button>
        {actions && <span className="side-group-actions">{actions}</span>}
        {buttons}
      </header>
      {open && <div className="side-group-items">{children}</div>}
    </section>
  );
};
