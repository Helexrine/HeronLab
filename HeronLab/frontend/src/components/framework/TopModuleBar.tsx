import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import type { HeronTabIcon, HeronTabModule } from "../../moduleRegistry";

export interface TopModuleBarProps {
  tabs: HeronTabModule[];
  activeTab: string;
  expandedAll: boolean;
  tabBadges?: Record<string, number>;
  onToggleExpandedAll: () => void;
  onSelectTab: (id: string) => void;
  onSwitchToLeft: () => void;
  onReorderTabs?: (orderedIds: string[]) => void;
  renderIcon: (icon: HeronTabIcon) => React.ReactNode;
}

const LONG_PRESS_MS = 220;
const SCROLL_DRAG_THRESHOLD_PX = 5;

interface TopModuleDragState {
  active: boolean;
  pointerId: number | null;
  startX: number;
  startScrollLeft: number;
  scrollMoved: boolean;
}

const createIdleDragState = (): TopModuleDragState => ({
  active: false,
  pointerId: null,
  startX: 0,
  startScrollLeft: 0,
  scrollMoved: false,
});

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
  tabBadges,
  onToggleExpandedAll,
  onSelectTab,
  onSwitchToLeft,
  onReorderTabs,
  renderIcon,
}) => {
  const { t } = useI18n();
  const [hoveredTabId, setHoveredTabId] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);

  const trackRef = useRef<HTMLDivElement | null>(null);
  const dragStateRef = useRef<TopModuleDragState>(createIdleDragState());
  const draggingIdRef = useRef<string | null>(null);
  const dragOverIdRef = useRef<string | null>(null);
  const holdTimerRef = useRef<number | null>(null);
  const clickSuppressTimerRef = useRef<number | null>(null);
  const suppressClickRef = useRef(false);
  // Latest values for the window-level drag listeners, so those listeners can
  // stay bound once and still reorder against the current tab list.
  const tabsRef = useRef(tabs);
  const onReorderTabsRef = useRef(onReorderTabs);

  useEffect(() => {
    tabsRef.current = tabs;
    onReorderTabsRef.current = onReorderTabs;
  }, [tabs, onReorderTabs]);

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
    const clearHoldTimer = () => {
      if (holdTimerRef.current !== null) {
        window.clearTimeout(holdTimerRef.current);
        holdTimerRef.current = null;
      }
    };

    const clearClickSuppressTimer = () => {
      if (clickSuppressTimerRef.current !== null) {
        window.clearTimeout(clickSuppressTimerRef.current);
        clickSuppressTimerRef.current = null;
      }
    };

    const suppressNextClick = () => {
      suppressClickRef.current = true;
      clearClickSuppressTimer();
      clickSuppressTimerRef.current = window.setTimeout(() => {
        clickSuppressTimerRef.current = null;
        suppressClickRef.current = false;
      }, 0);
    };

    const resetDragState = () => {
      clearHoldTimer();
      dragStateRef.current = createIdleDragState();
      draggingIdRef.current = null;
      dragOverIdRef.current = null;
      setDraggingId(null);
      setDragOverId(null);
      setIsDragging(false);
    };

    const findTabIdAt = (clientX: number, clientY: number): string | null => {
      const elements = document.elementsFromPoint(clientX, clientY);
      for (const el of elements) {
        if (!(el instanceof HTMLElement)) continue;
        const id = el.dataset.topTabId;
        if (id) return id;
      }
      return null;
    };

    const handlePointerMove = (e: PointerEvent) => {
      const state = dragStateRef.current;
      const track = trackRef.current;
      if (!state.active || !track) return;
      if (state.pointerId !== null && e.pointerId !== state.pointerId) return;

      const activeDragId = draggingIdRef.current;
      if (activeDragId) {
        // Reorder drag: track the tab under the pointer; moving off a tab keeps
        // the last valid target (same behavior as the left module rail).
        const overId = findTabIdAt(e.clientX, e.clientY);
        if (overId) {
          const nextOverId = overId === activeDragId ? activeDragId : overId;
          if (dragOverIdRef.current !== nextOverId) {
            dragOverIdRef.current = nextOverId;
            setDragOverId(nextOverId);
          }
        }
        return;
      }

      // Before the long-press fires, horizontal movement becomes track scroll.
      const deltaX = e.clientX - state.startX;
      if (!state.scrollMoved && Math.abs(deltaX) > SCROLL_DRAG_THRESHOLD_PX) {
        clearHoldTimer();
        state.scrollMoved = true;
        setIsDragging(true);
      }
      if (state.scrollMoved) {
        track.scrollLeft = state.startScrollLeft - deltaX;
      }
    };

    const finishDrag = (cancelled: boolean) => {
      const state = dragStateRef.current;
      if (!state.active) return;

      const activeDragId = draggingIdRef.current;
      const targetId = dragOverIdRef.current;
      const didScroll = state.scrollMoved;

      resetDragState();

      if (cancelled) {
        if (activeDragId || didScroll) suppressNextClick();
        return;
      }

      if (activeDragId) {
        // Suppress the click that follows pointerup before an optional reorder
        // re-renders the tab list.
        suppressNextClick();
        const callback = onReorderTabsRef.current;
        if (callback && targetId && targetId !== activeDragId) {
          const ids = tabsRef.current.map((tab) => tab.id);
          const fromIdx = ids.indexOf(activeDragId);
          const toIdx = ids.indexOf(targetId);
          if (fromIdx >= 0 && toIdx >= 0) {
            const [moved] = ids.splice(fromIdx, 1);
            ids.splice(toIdx, 0, moved);
            callback(ids);
          }
        }
      } else if (didScroll) {
        suppressNextClick();
      }
    };

    const handlePointerUp = (e: PointerEvent) => {
      const state = dragStateRef.current;
      if (!state.active) return;
      if (state.pointerId !== null && e.pointerId !== state.pointerId) return;
      finishDrag(false);
    };

    const handlePointerCancel = (e: PointerEvent) => {
      const state = dragStateRef.current;
      if (!state.active) return;
      if (state.pointerId !== null && e.pointerId !== state.pointerId) return;
      finishDrag(true);
    };

    const handleWindowBlur = () => {
      if (!dragStateRef.current.active) return;
      finishDrag(true);
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerCancel);
    window.addEventListener("blur", handleWindowBlur);
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerCancel);
      window.removeEventListener("blur", handleWindowBlur);
      clearHoldTimer();
      clearClickSuppressTimer();
      suppressClickRef.current = false;
      dragStateRef.current = createIdleDragState();
      draggingIdRef.current = null;
      dragOverIdRef.current = null;
    };
  }, []);

  const handleTrackPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !e.isPrimary) return;
    const track = trackRef.current;
    if (!track) return;

    const target = e.target instanceof Element ? e.target : null;
    const tabEl = target?.closest("[data-top-tab-id]");
    const tabId =
      tabEl instanceof HTMLElement ? tabEl.dataset.topTabId ?? null : null;

    if (holdTimerRef.current !== null) {
      window.clearTimeout(holdTimerRef.current);
      holdTimerRef.current = null;
    }
    // Recover from any drag state left behind by a missed pointerup.
    setIsDragging(false);
    setDraggingId(null);
    setDragOverId(null);
    dragStateRef.current = {
      active: true,
      pointerId: e.pointerId,
      startX: e.clientX,
      startScrollLeft: track.scrollLeft,
      scrollMoved: false,
    };
    draggingIdRef.current = null;
    dragOverIdRef.current = null;

    if (tabId && onReorderTabsRef.current) {
      holdTimerRef.current = window.setTimeout(() => {
        holdTimerRef.current = null;
        const state = dragStateRef.current;
        if (
          !state.active ||
          state.scrollMoved ||
          state.pointerId !== e.pointerId
        ) {
          return;
        }
        if (!tabsRef.current.some((tab) => tab.id === tabId)) return;
        draggingIdRef.current = tabId;
        dragOverIdRef.current = tabId;
        setDraggingId(tabId);
        setDragOverId(tabId);
      }, LONG_PRESS_MS);
    }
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
        <svg
          viewBox="0 0 24 24"
          width="18"
          height="18"
          fill="currentColor"
          aria-hidden="true"
        >
          {expandedAll ? (
            <polygon points="17,4 6,12 17,20" />
          ) : (
            <polygon points="7,4 18,12 7,20" />
          )}
        </svg>
      </button>

      <div
        ref={trackRef}
        className={`top-module-bar-track ${isDragging ? "is-dragging" : ""} ${
          draggingId ? "is-reordering" : ""
        }`}
        role="tablist"
        aria-label="Primary"
        onPointerDown={handleTrackPointerDown}
        onMouseLeave={() => setHoveredTabId(null)}
      >
        {tabs.map((tab) => {
          const isActive = tab.id === activeTab;
          const badgeCount = tabBadges?.[tab.id] ?? 0;
          const showLabel =
            expandedAll ||
            isActive ||
            tab.id === hoveredTabId ||
            tab.id === draggingId ||
            tab.id === dragOverId;

          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              title={t(tab.labelKey)}
              data-top-tab-id={tab.id}
              className={`top-module-bar-tab ${isActive ? "active" : ""} ${
                showLabel ? "is-label-visible" : "is-collapsed"
              } ${draggingId === tab.id ? "is-dragging" : ""} ${
                dragOverId === tab.id &&
                draggingId !== null &&
                draggingId !== tab.id
                  ? "is-drag-over"
                  : ""
              }`}
              onMouseEnter={() => setHoveredTabId(tab.id)}
              onClick={(e) => {
                if (suppressClickRef.current) {
                  e.preventDefault();
                  e.stopPropagation();
                  return;
                }
                onSelectTab(tab.id);
              }}
            >
              <span className="top-module-bar-icon" style={{ position: "relative" }}>
                {renderIcon(tab.icon)}
                {badgeCount > 0 && (
                  <span
                    style={{
                      position: "absolute",
                      top: -5,
                      right: -6,
                      minWidth: 14,
                      height: 14,
                      padding: "0 3px",
                      fontSize: 9.5,
                      fontWeight: 700,
                      lineHeight: "12px",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      background: "var(--color-danger-text, #d93025)",
                      color: "#ffffff",
                      border: "1px solid var(--color-border)",
                      pointerEvents: "none",
                      boxSizing: "border-box",
                    }}
                  >
                    {badgeCount > 99 ? "99+" : badgeCount}
                  </span>
                )}
              </span>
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
