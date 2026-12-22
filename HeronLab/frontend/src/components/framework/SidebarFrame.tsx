import React, { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import { clampSidebarWidth } from "../../settings/appSettings";

interface SidebarFrameProps {
  title: string;
  collapsed: boolean;
  width: number;
  /** Expands a collapsed sidebar while the pointer is over it. */
  hoverExpand?: boolean;
  onToggleCollapsed: () => void;
  onWidthChange: (w: number) => void;
  /** Buttons at the right of the title. */
  actions?: React.ReactNode;
  /** The `dir-shape-*` marks shown while the sidebar is collapsed. */
  collapsedList: React.ReactNode;
  children: React.ReactNode;
}

const COLLAPSED_SIDEBAR_WIDTH = 48;

/** The left sidebar shared by all modules: title bar, collapsing, hover-expanding and resizing. */
export const SidebarFrame: React.FC<SidebarFrameProps> = ({
  title,
  collapsed,
  width,
  hoverExpand = true,
  onToggleCollapsed,
  onWidthChange,
  actions,
  collapsedList,
  children,
}) => {
  const { t } = useI18n();
  const [hovered, setHovered] = useState(false);
  const [draggingSplit, setDraggingSplit] = useState(false);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const hoverExpanded = collapsed && hoverExpand && hovered;
  const effectiveCollapsed = collapsed && !hoverExpanded;

  useEffect(() => {
    if (!collapsed) setHovered(false);
  }, [collapsed]);

  // Switching views hides one subtree (inert + visibility), so release focus
  // instead of keeping it trapped inside the invisible view.
  useEffect(() => {
    const active = document.activeElement;
    const sidebar = sidebarRef.current;
    if (!(active instanceof HTMLElement) || !sidebar?.contains(active)) return;
    const hiddenClass = effectiveCollapsed
      ? ".dir-sidebar-view--expanded"
      : ".dir-sidebar-view--collapsed";
    const hiddenView = sidebar.querySelector(hiddenClass);
    if (hiddenView?.contains(active)) active.blur();
  }, [effectiveCollapsed]);

  const startResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarRef.current?.getBoundingClientRect().width ?? width;
    setDraggingSplit(true);

    const onMove = (ev: MouseEvent) => {
      onWidthChange(clampSidebarWidth(startW + (ev.clientX - startX)));
    };
    const onUp = (ev: MouseEvent) => {
      onWidthChange(clampSidebarWidth(startW + (ev.clientX - startX)));
      setDraggingSplit(false);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  return (
    <>
      <aside
        className={`dir-sidebar ${effectiveCollapsed ? "is-collapsed" : "is-expanded"} ${
          draggingSplit ? "is-resizing" : ""
        }`.trim()}
        ref={sidebarRef}
        style={{ width: effectiveCollapsed ? COLLAPSED_SIDEBAR_WIDTH : width }}
        onMouseEnter={() => {
          if (hoverExpand) setHovered(true);
        }}
        onMouseLeave={() => setHovered(false)}
      >
        {/* Both layouts remain mounted under the same aside so the width
            transition cross-fades content instead of swapping DOM trees. The
            inactive view is inert, visibility-hidden and not hit-testable. */}
        <div
          className="dir-sidebar-view dir-sidebar-view--collapsed"
          aria-hidden={!effectiveCollapsed}
          inert={!effectiveCollapsed}
        >
          <button
            type="button"
            className="dir-collapse-btn"
            title={t("dir.expand")}
            aria-label={t("dir.expand")}
            aria-expanded={false}
            onClick={onToggleCollapsed}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
              <polygon points="7,4 18,12 7,20" />
            </svg>
          </button>
          <div className="dir-collapsed-list">{collapsedList}</div>
        </div>

        <div
          className="panel dir-panel dir-sidebar-view dir-sidebar-view--expanded"
          aria-hidden={effectiveCollapsed}
          inert={effectiveCollapsed}
        >
          <div className="panel-header-bar dir-header">
            <div className="dir-header-left">
              <button
                type="button"
                className="dir-collapse-btn"
                title={hoverExpanded ? t("dir.expand") : t("dir.collapse")}
                aria-label={hoverExpanded ? t("dir.expand") : t("dir.collapse")}
                aria-expanded={!hoverExpanded}
                onClick={() => {
                  setHovered(false);
                  onToggleCollapsed();
                }}
              >
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                  <polygon points={hoverExpanded ? "7,4 18,12 7,20" : "17,4 6,12 17,20"} />
                </svg>
              </button>
              <h3 className="dir-title">{title}</h3>
            </div>
            <div className="action-bar-nowrap">{actions}</div>
          </div>
          {children}
        </div>
      </aside>

      {!effectiveCollapsed && (
        <div
          role="separator"
          aria-orientation="vertical"
          className={`split-resizer dir-sidebar-resizer ${draggingSplit ? "is-dragging" : ""}`}
          onMouseDown={startResize}
        />
      )}
    </>
  );
};
