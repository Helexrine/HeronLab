import React from "react";
import "./SidebarList.css";

interface SidebarRowProps extends Omit<React.HTMLAttributes<HTMLDivElement>, "title" | "onClick"> {
  title: string;
  /** Shown before the button, such as a checkbox or a caret. */
  lead?: React.ReactNode;
  /** Shown before the title. */
  mark?: React.ReactNode;
  /** Shown at the end of the title line. */
  end?: React.ReactNode;
  /** The small second line. */
  meta?: React.ReactNode;
  selected?: boolean;
  /** Buttons that appear while the row is hovered or focused. */
  actions?: React.ReactNode;
  tooltip?: string;
  onClick: () => void;
  onPress?: (e: React.PointerEvent) => void;
}

/** One entry in a sidebar's list. */
export const SidebarRow: React.FC<SidebarRowProps> = ({
  title,
  lead,
  mark,
  end,
  meta,
  selected = false,
  actions,
  tooltip = title,
  onClick,
  onPress,
  className = "",
  ...rest
}) => (
  <div {...rest} className={`side-row ${selected ? "is-selected" : ""} ${className}`}>
    {lead}
    <button
      type="button"
      className="side-row-main"
      aria-current={selected || undefined}
      title={tooltip}
      onPointerDown={onPress}
      onClick={onClick}
    >
      <span className="side-row-line">
        {mark}
        <span className="side-row-title">{title}</span>
        {end}
      </span>
      {meta && (
        <span className="side-row-meta" title={typeof meta === "string" ? meta : undefined}>
          {meta}
        </span>
      )}
    </button>
    {actions && <span className="side-row-actions">{actions}</span>}
  </div>
);
