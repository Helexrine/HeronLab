import React, { useState } from "react";
import { useI18n } from "../../i18n";
import type { HeronTabIcon, HeronTabModule } from "../../moduleRegistry";

export interface LeftModuleRailProps {
  tabs: HeronTabModule[];
  activeTab: string;
  pinned: boolean;
  onSelectTab: (id: string) => void;
  onTogglePin: () => void;
  onSwitchToTop: () => void;
  renderIcon: (icon: HeronTabIcon) => React.ReactNode;
}

const LayoutSwitchToTopIcon: React.FC = () => (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="2.2"
    aria-hidden="true"
  >
    <rect x="3" y="4" width="18" height="16" />
    <line x1="3" y1="9" x2="21" y2="9" />
  </svg>
);

export const LeftModuleRail: React.FC<LeftModuleRailProps> = ({
  tabs,
  activeTab,
  pinned,
  onSelectTab,
  onTogglePin,
  onSwitchToTop,
  renderIcon,
}) => {
  const { t } = useI18n();
  const [hovered, setHovered] = useState(false);
  const expanded = pinned || hovered;

  return (
    <aside
      className={`left-rail-shell ${pinned ? "is-pinned" : ""} ${
        expanded ? "is-expanded" : ""
      }`}
    >
      <nav
        className={`left-rail ${expanded ? "is-expanded" : ""} ${
          pinned ? "is-pinned" : ""
        }`}
        role="tablist"
        aria-orientation="vertical"
        aria-label="Primary"
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
      >
        <button
          type="button"
          className={`left-rail-pin-btn ${!expanded ? "is-collapsed" : ""}`}
          title={pinned ? t("nav.collapseRail") : t("nav.expandRail")}
          aria-label={pinned ? t("nav.collapseRail") : t("nav.expandRail")}
          aria-expanded={pinned}
          onClick={onTogglePin}
        >
          <span className="left-rail-icon left-rail-triangle" aria-hidden="true">
            {pinned ? "\u25C2" : "\u25B8"}
          </span>
          {expanded && (
            <span className="left-rail-label">
              {pinned ? t("nav.collapseRail") : t("nav.expandRail")}
            </span>
          )}
        </button>

        <div className="left-rail-tabs">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={tab.id === activeTab}
              title={t(tab.labelKey)}
              className={`left-rail-tab ${tab.id === activeTab ? "active" : ""} ${
                !expanded ? "is-collapsed" : ""
              }`}
              onClick={() => onSelectTab(tab.id)}
            >
              <span className="left-rail-icon">{renderIcon(tab.icon)}</span>
              {expanded && <span className="left-rail-label">{t(tab.labelKey)}</span>}
            </button>
          ))}
        </div>

        <div className="left-rail-footer">
          <button
            type="button"
            className={`left-rail-tab left-rail-switch ${
              !expanded ? "is-collapsed" : ""
            }`}
            title={t("nav.switchToTop")}
            aria-label={t("nav.switchToTop")}
            onClick={onSwitchToTop}
          >
            <span className="left-rail-icon">
              <LayoutSwitchToTopIcon />
            </span>
            {expanded && <span className="left-rail-label">{t("nav.switchToTop")}</span>}
          </button>
        </div>
      </nav>
    </aside>
  );
};
