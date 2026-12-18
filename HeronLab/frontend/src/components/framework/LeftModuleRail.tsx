import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import type { HeronTabIcon, HeronTabModule } from "../../moduleRegistry";

export interface LeftModuleRailProps {
  tabs: HeronTabModule[];
  activeTab: string;
  pinned: boolean;
  onSelectTab: (id: string) => void;
  onTogglePin: () => void;
  onSwitchToTop: () => void;
  onReorderTabs?: (orderedIds: string[]) => void;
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
  onReorderTabs,
  renderIcon,
}) => {
  const { t } = useI18n();
  const [hovered, setHovered] = useState(false);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);
  const dragTimerRef = useRef<number | null>(null);
  const dragActiveIdRef = useRef<string | null>(null);
  const dragOverIdRef = useRef<string | null>(null);
  const suppressClickRef = useRef(false);
  const expanded = pinned || hovered;

  useEffect(() => {
    const cancelHold = () => {
      if (dragTimerRef.current !== null) {
        window.clearTimeout(dragTimerRef.current);
        dragTimerRef.current = null;
      }
    };

    const handlePointerMove = (e: PointerEvent) => {
      const activeId = dragActiveIdRef.current;
      if (!activeId) return;
      const els = document.elementsFromPoint(e.clientX, e.clientY);
      for (const el of els) {
        if (!(el instanceof HTMLElement)) continue;
        const tid = el.dataset.railTabId;
        if (tid && tid !== activeId) {
          dragOverIdRef.current = tid;
          setDragOverId(tid);
          return;
        }
      }
    };

    const handlePointerUp = () => {
      cancelHold();
      const activeId = dragActiveIdRef.current;
      const targetId = dragOverIdRef.current;
      if (activeId && targetId && activeId !== targetId && onReorderTabs) {
        const ids = tabs.map((tab) => tab.id);
        const fromIdx = ids.indexOf(activeId);
        const toIdx = ids.indexOf(targetId);
        if (fromIdx >= 0 && toIdx >= 0) {
          const [moved] = ids.splice(fromIdx, 1);
          ids.splice(toIdx, 0, moved);
          onReorderTabs(ids);
        }
      }
      if (activeId) {
        suppressClickRef.current = true;
        window.setTimeout(() => {
          suppressClickRef.current = false;
        }, 0);
      }
      dragActiveIdRef.current = null;
      dragOverIdRef.current = null;
      setDraggingId(null);
      setDragOverId(null);
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerUp);
    return () => {
      cancelHold();
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerUp);
    };
  }, [tabs, onReorderTabs]);

  const handleIconPointerDown = (e: React.PointerEvent, tabId: string) => {
    if (!expanded || !onReorderTabs || e.button !== 0) return;
    if (dragTimerRef.current !== null) {
      window.clearTimeout(dragTimerRef.current);
    }
    dragTimerRef.current = window.setTimeout(() => {
      dragActiveIdRef.current = tabId;
      dragOverIdRef.current = tabId;
      setDraggingId(tabId);
      setDragOverId(tabId);
    }, 220);
  };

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
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
              {pinned ? <polygon points="17,4 6,12 17,20" /> : <polygon points="7,4 18,12 7,20" />}
            </svg>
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
              data-rail-tab-id={tab.id}
              aria-selected={tab.id === activeTab}
              title={t(tab.labelKey)}
              className={`left-rail-tab ${tab.id === activeTab ? "active" : ""} ${
                !expanded ? "is-collapsed" : ""
              } ${draggingId === tab.id ? "is-dragging" : ""} ${
                dragOverId === tab.id && draggingId && draggingId !== tab.id ? "is-drag-over" : ""
              }`}
              onPointerDown={(e) => handleIconPointerDown(e, tab.id)}
              onClick={() => {
                if (suppressClickRef.current) return;
                onSelectTab(tab.id);
              }}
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
