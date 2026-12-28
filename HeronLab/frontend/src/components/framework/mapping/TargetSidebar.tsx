import React from "react";
import type { AppSettings } from "../../../settings/appSettings";
import { useMappingText } from "../../mappingText";
import { SidebarFrame } from "../SidebarFrame";
import "../../mapping.css";

export interface TargetEntry {
  id: string;
  title: string;
  /** How many items it has. */
  count: number;
  note?: string;
  /** A heading above the first of each group. */
  group?: string;
  /** Optional right-side status text (e.g. "要看 3" or "✓"); falls back to item count. */
  status?: string;
  statusKind?: "pending" | "done" | "";
  /** Optional summary entry separated from the target list below. */
  pinned?: boolean;
}

interface Props {
  title: string;
  targets: TargetEntry[];
  activeId: string;
  onSelect: (id: string) => void;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  /** Above the list, such as a filter. */
  children?: React.ReactNode;
}

/** The targets of a review at the left, to go through them one by one. */
export const TargetSidebar: React.FC<Props> = ({ title, targets, activeId, onSelect, settings, onUpdateSettings, children }) => {
  const mt = useMappingText();
  return (
    <SidebarFrame
      title={title}
      collapsed={settings.directorySidebarCollapsed}
      width={settings.sidebarWidth}
      hoverExpand={settings.directorySidebarHoverExpand}
      onToggleCollapsed={() => onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })}
      onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
      collapsedList={null}
    >
      <div className="side-list">
        {children}
        {targets.map((t, i) => (
          <React.Fragment key={t.id}>
          {t.group && t.group !== targets[i - 1]?.group && <div className="map-side-group muted">{t.group}</div>}
          <button
            type="button"
            className={`map-side-card ${t.id === activeId ? "primary" : ""}${t.pinned ? " map-side-card--pinned" : ""}`}
            onClick={() => onSelect(t.id)}
          >
            <span className="map-spread">
              <strong>{t.title}</strong>
              {t.status !== undefined ? (
                <small
                  className={
                    t.statusKind === "done"
                      ? "badge done"
                      : t.statusKind === "pending"
                        ? "badge running"
                        : ""
                  }
                >
                  {t.status}
                </small>
              ) : (
                <small>{mt("nItems", { count: t.count })}</small>
              )}
            </span>
            {t.note && <small>{t.note}</small>}
          </button>
          {t.pinned && !targets[i + 1]?.pinned && <div className="map-side-divider" />}
          </React.Fragment>
        ))}
      </div>
    </SidebarFrame>
  );
};
