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
}

interface Props {
  title: string;
  targets: TargetEntry[];
  activeId: string;
  onSelect: (id: string) => void;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
}

/** The targets of a review at the left, to go through them one by one. */
export const TargetSidebar: React.FC<Props> = ({ title, targets, activeId, onSelect, settings, onUpdateSettings }) => {
  const mt = useMappingText();
  return (
    <SidebarFrame
      title={title}
      collapsed={settings.directorySidebarCollapsed}
      width={settings.sidebarWidth}
      onToggleCollapsed={() => onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })}
      onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
      collapsedList={null}
    >
      <div className="side-list">
        {targets.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`map-side-card ${t.id === activeId ? "primary" : ""}`}
            onClick={() => onSelect(t.id)}
          >
            <span className="map-spread">
              <strong>{t.title}</strong>
              <small>{mt("nItems", { count: t.count })}</small>
            </span>
            {t.note && <small>{t.note}</small>}
          </button>
        ))}
      </div>
    </SidebarFrame>
  );
};
