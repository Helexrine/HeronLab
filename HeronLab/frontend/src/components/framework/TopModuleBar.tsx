import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import type { HeronTabIcon, HeronTabModule } from "../../moduleRegistry";

export interface TopModuleBarProps {
  tabs: HeronTabModule[];
  activeTab: string;
  expandedAll: boolean;
  onToggleExpandedAll: () => void;
  onSelectTab: (id: string) => void;
  onSwitchToLeft: () => void;
  renderIcon: (icon: HeronTabIcon) => React.ReactNode;
}

const LayoutSwitchToLeftIcon: React.FC = () => (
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
    <line x1="9" y1="4" x2="9" y2="20" />
  </svg>
);

export const TopModuleBar: React.FC<TopModuleBarProps> = ({
  tabs,
  activeTab,
  expandedAll,
  onToggleExpandedAll,
  onSelectTab,
  onSwitchToLeft,
  renderIcon,
}) => {
  const { t } = useI18n();
  const [hoveredTabId, setHoveredTabId] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const trackRef = useRef<HTMLDivElement | null>(null);
  const dragStateRef = useRef<{
    active: boolean;
    startX: number;
    startScrollLeft: number;
    moved: boolean;
  }>({
    active: false,
    startX: 0,
    startScrollLeft: 0,
    moved: false,
  });
  const suppressClickRef = useRef(false);

  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;

    const handleWheel = (e: WheelEvent) => {
      if (track.scrollWidth <= track.clientWidth) return;
      if (e.deltaY !== 0) {
        e.preventDefault();
        track.scrollLeft += e.deltaY;
      }
    };

    track.addEventListener("wheel", handleWheel, { passive: false });
    return () => {
      track.removeEventListener("wheel", handleWheel);
    };
  }, []);

  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      const state = dragStateRef.current;
      const track = trackRef.current;
      if (!state.active || !track) return;

      const deltaX = e.clientX - state.startX;
      if (!state.moved && Math.abs(deltaX) > 5) {
        state.moved = true;
        setIsDragging(true);
      }
      if (state.moved) {
        track.scrollLeft = state.startScrollLeft - deltaX;
      }
    };

    const handleMouseUp = () => {
      const state = dragStateRef.current;
      if (!state.active) return;
      const didMove = state.moved;
      state.active = false;
      state.moved = false;
      setIsDragging(false);

      if (didMove) {
        suppressClickRef.current = true;
        window.setTimeout(() => {
          suppressClickRef.current = false;
        }, 0);
      }
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, []);

  const handleTrackMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const track = trackRef.current;
    if (!track) return;
    dragStateRef.current = {
      active: true,
      startX: e.clientX,
      startScrollLeft: track.scrollLeft,
      moved: false,
    };
  };

  const toggleTitle = expandedAll
    ? t("nav.collapseAllTabs")
    : t("nav.expandAllTabs");

  return (
    <div className="top-module-bar">
      <button
        type="button"
        className="top-module-bar-toggle"
        title={toggleTitle}
        aria-label={toggleTitle}
        aria-expanded={expandedAll}
        onClick={onToggleExpandedAll}
      >
        <span aria-hidden="true">{expandedAll ? "\u25C2" : "\u25B8"}</span>
      </button>

      <div
        ref={trackRef}
        className={`top-module-bar-track ${isDragging ? "is-dragging" : ""}`}
        role="tablist"
        aria-label="Primary"
        onMouseDown={handleTrackMouseDown}
      >
        {tabs.map((tab) => {
          const isActive = tab.id === activeTab;
          const showLabel = expandedAll
            ? true
            : hoveredTabId && hoveredTabId !== activeTab
              ? tab.id === hoveredTabId
              : isActive;

          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              title={t(tab.labelKey)}
              className={`top-module-bar-tab ${isActive ? "active" : ""} ${
                showLabel ? "is-label-visible" : "is-collapsed"
              }`}
              onMouseEnter={() => setHoveredTabId(tab.id)}
              onMouseLeave={() =>
                setHoveredTabId((prev) => (prev === tab.id ? null : prev))
              }
              onClick={(e) => {
                if (suppressClickRef.current) {
                  e.preventDefault();
                  e.stopPropagation();
                  return;
                }
                onSelectTab(tab.id);
              }}
            >
              <span className="top-module-bar-icon">{renderIcon(tab.icon)}</span>
              {showLabel && (
                <span className="top-module-bar-label">{t(tab.labelKey)}</span>
              )}
            </button>
          );
        })}
      </div>

      <button
        type="button"
        className="top-module-bar-switch"
        title={t("nav.switchToLeft")}
        aria-label={t("nav.switchToLeft")}
        onClick={onSwitchToLeft}
      >
        <LayoutSwitchToLeftIcon />
      </button>
    </div>
  );
};
