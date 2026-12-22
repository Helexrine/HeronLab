import React, { useState } from "react";
import type { AgentRunStatus, ChatSession, ReasoningTrace } from "../../api";
import { useI18n } from "../../i18n";
import "./SessionCardStrip.css";

const DEFAULT_ROWS_STORAGE_KEY = "heron.sessionStrip.rows";
const DEFAULT_CARD_WIDTH = 118;
const DEFAULT_CARD_HEIGHT = 88.5;
const DEFAULT_GAP = 8;
const DEFAULT_PAD_X = 10;
const DEFAULT_PAD_Y = 8;
const MAX_VIEWPORT_RATIO = 0.6;

interface StripMetrics {
  containerWidth: number;
  barHeight: number;
  cardWidth: number;
  cardHeight: number;
  colGap: number;
  rowGap: number;
  padX: number;
  padTop: number;
  padBottom: number;
  viewportHeight: number;
}

interface DragState {
  pointerId: number;
  stripTop: number;
  cardHeight: number;
  rowGap: number;
  padTop: number;
  padBottom: number;
  maxAllowedRows: number;
  actualRows: number;
  maxViewportRows: number;
  startBarHeight: number;
  wasSingleRow: boolean;
  previewRows: number;
}

const DEFAULT_METRICS: StripMetrics = {
  containerWidth: 0,
  barHeight: DEFAULT_CARD_HEIGHT + DEFAULT_PAD_Y * 2,
  cardWidth: DEFAULT_CARD_WIDTH,
  cardHeight: DEFAULT_CARD_HEIGHT,
  colGap: DEFAULT_GAP,
  rowGap: DEFAULT_GAP,
  padX: DEFAULT_PAD_X * 2,
  padTop: DEFAULT_PAD_Y,
  padBottom: DEFAULT_PAD_Y,
  viewportHeight: typeof window !== "undefined" ? window.innerHeight : 900,
};

function loadStoredRows(key: string): number {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return 1;
    const parsed = Number.parseInt(raw, 10);
    return Number.isFinite(parsed) && parsed >= 1 ? parsed : 1;
  } catch {
    return 1;
  }
}

function saveStoredRows(key: string, rows: number): void {
  try {
    window.localStorage.setItem(key, String(Math.max(1, Math.round(rows))));
  } catch {
    // ignore storage errors
  }
}

function parsePx(value: string, fallback: number): number {
  const num = Number.parseFloat(value);
  return Number.isFinite(num) ? num : fallback;
}

function computeStripHeight(
  rows: number,
  cardHeight: number,
  rowGap: number,
  padTop: number,
  padBottom: number
): number {
  return Math.ceil(rows * cardHeight + Math.max(0, rows - 1) * rowGap + padTop + padBottom);
}

function metricsNearlyEqual(a: StripMetrics, b: StripMetrics): boolean {
  return (
    Math.abs(a.containerWidth - b.containerWidth) < 0.5 &&
    Math.abs(a.barHeight - b.barHeight) < 0.5 &&
    Math.abs(a.cardWidth - b.cardWidth) < 0.5 &&
    Math.abs(a.cardHeight - b.cardHeight) < 0.5 &&
    Math.abs(a.colGap - b.colGap) < 0.5 &&
    Math.abs(a.rowGap - b.rowGap) < 0.5 &&
    Math.abs(a.padX - b.padX) < 0.5 &&
    Math.abs(a.padTop - b.padTop) < 0.5 &&
    Math.abs(a.padBottom - b.padBottom) < 0.5 &&
    Math.abs(a.viewportHeight - b.viewportHeight) < 1
  );
}

interface SessionCardStripProps {
  sessions: ChatSession[];
  selectedId: string;
  liveTraces?: ReasoningTrace[];
  sessionStatuses?: Record<string, AgentRunStatus>;
  layout?: "strip" | "grid";
  collapsible?: boolean;
  /** Where the dragged number of rows is remembered, separately for each place the strip is used. */
  rowsStorageKey?: string;
  onSelect: (id: string) => void;
  onCreateSession?: () => void;
  onRename?: (sessionId: string, newTitle: string) => void | Promise<void>;
  onArchive?: (session: ChatSession) => void | Promise<void>;
  onDelete?: (session: ChatSession) => void;
}

export const SessionCardStrip: React.FC<SessionCardStripProps> = ({
  sessions,
  selectedId,
  liveTraces = [],
  sessionStatuses = {},
  layout = "strip",
  collapsible = false,
  rowsStorageKey = DEFAULT_ROWS_STORAGE_KEY,
  onSelect,
  onCreateSession,
  onRename,
  onArchive,
  onDelete,
}) => {
  const { t, lang } = useI18n();
  const [editingId, setEditingId] = useState<string>("");
  const [draftTitle, setDraftTitle] = useState<string>("");
  const [desiredRows, setDesiredRows] = useState<number>(() => loadStoredRows(rowsStorageKey));
  const [metrics, setMetrics] = useState<StripMetrics>(DEFAULT_METRICS);
  const [dragState, setDragState] = useState<DragState | null>(null);
  const wrapRef = React.useRef<HTMLDivElement | null>(null);
  const barRef = React.useRef<HTMLDivElement | null>(null);
  const stripRef = React.useRef<HTMLDivElement | null>(null);

  const latestLiveTrace = React.useMemo(() => {
    if (!liveTraces.length) return null;
    return liveTraces.find((tr) => tr.status === "thinking" || tr.status === "answering") || null;
  }, [liveTraces]);

  const isGridLayout = layout === "grid";
  const isCollapsibleGrid = collapsible && isGridLayout;

  const totalCards =
    (isGridLayout && onCreateSession ? 1 : 0) +
    (latestLiveTrace ? 1 : 0) +
    sessions.length;

  const measureStrip = React.useCallback(() => {
    const strip = stripRef.current;
    if (!strip) return;

    const styles = window.getComputedStyle(strip);
    const padLeft = parsePx(styles.paddingLeft, DEFAULT_PAD_X);
    const padRight = parsePx(styles.paddingRight, DEFAULT_PAD_X);
    const padTop = parsePx(styles.paddingTop, DEFAULT_PAD_Y);
    const padBottom = parsePx(styles.paddingBottom, DEFAULT_PAD_Y);
    const colGap = parsePx(styles.columnGap, parsePx(styles.gap, DEFAULT_GAP));
    const rowGap = parsePx(styles.rowGap, parsePx(styles.gap, DEFAULT_GAP));

    const firstCard = strip.querySelector<HTMLElement>(".session-card");
    const cardRect = firstCard?.getBoundingClientRect();
    const cardWidth = cardRect && cardRect.width > 0 ? cardRect.width : DEFAULT_CARD_WIDTH;
    const cardHeight = cardRect && cardRect.height > 0 ? cardRect.height : DEFAULT_CARD_HEIGHT;

    const barRect = barRef.current?.getBoundingClientRect();
    const next: StripMetrics = {
      containerWidth: strip.clientWidth,
      barHeight: barRect && barRect.height > 0 ? barRect.height : cardHeight + padTop + padBottom,
      cardWidth,
      cardHeight,
      colGap,
      rowGap,
      padX: padLeft + padRight,
      padTop,
      padBottom,
      viewportHeight: window.innerHeight || 900,
    };

    setMetrics((prev) => (metricsNearlyEqual(prev, next) ? prev : next));
  }, []);

  React.useLayoutEffect(() => {
    if (!isCollapsibleGrid) return;
    measureStrip();
  }, [isCollapsibleGrid, measureStrip, totalCards, desiredRows]);

  React.useEffect(() => {
    if (!isCollapsibleGrid) return;
    const strip = stripRef.current;
    const bar = barRef.current;
    if (!strip && !bar) return;

    const observer =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => measureStrip())
        : null;
    if (observer) {
      if (bar) observer.observe(bar);
      if (strip) observer.observe(strip);
    }

    const handleWindowResize = () => measureStrip();
    window.addEventListener("resize", handleWindowResize);

    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", handleWindowResize);
    };
  }, [isCollapsibleGrid, measureStrip]);

  const availableWidth = Math.max(0, metrics.containerWidth - metrics.padX);
  const cols = Math.max(
    1,
    Math.floor((availableWidth + metrics.colGap + 0.5) / (metrics.cardWidth + metrics.colGap))
  );
  const actualRows = Math.max(1, Math.ceil(totalCards / cols));
  const maxViewportHeight = Math.max(
    computeStripHeight(1, metrics.cardHeight, metrics.rowGap, metrics.padTop, metrics.padBottom),
    metrics.viewportHeight * MAX_VIEWPORT_RATIO
  );
  const maxViewportRows = Math.max(
    1,
    Math.floor(
      (maxViewportHeight - metrics.padTop - metrics.padBottom + metrics.rowGap) /
        (metrics.cardHeight + metrics.rowGap)
    )
  );
  const maxAllowedRows = Math.max(1, Math.min(actualRows, maxViewportRows));
  const effectiveRows = isCollapsibleGrid
    ? Math.max(1, Math.min(desiredRows, maxAllowedRows))
    : 1;
  const isCollapsibleRow = isCollapsibleGrid && effectiveRows === 1;
  const isMultiRowGrid = isCollapsibleGrid && effectiveRows >= 2;
  const multiRowHeight = isMultiRowGrid
    ? computeStripHeight(
        effectiveRows,
        metrics.cardHeight,
        metrics.rowGap,
        metrics.padTop,
        metrics.padBottom
      )
    : undefined;

  const updateDesiredRows = (nextRows: number) => {
    const clamped = Math.max(1, Math.round(nextRows));
    setDesiredRows(clamped);
    saveStoredRows(rowsStorageKey, clamped);
  };

  const handleDragPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const wrapRect = wrapRef.current?.getBoundingClientRect();
    const barRect = barRef.current?.getBoundingClientRect();
    if (!wrapRect) return;

    e.currentTarget.setPointerCapture(e.pointerId);
    setDragState({
      pointerId: e.pointerId,
      stripTop: wrapRect.top,
      cardHeight: metrics.cardHeight,
      rowGap: metrics.rowGap,
      padTop: metrics.padTop,
      padBottom: metrics.padBottom,
      maxAllowedRows,
      actualRows,
      maxViewportRows,
      startBarHeight: barRect && barRect.height > 0 ? barRect.height : metrics.barHeight,
      wasSingleRow: effectiveRows === 1,
      previewRows: effectiveRows,
    });
  };

  const handleDragPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragState || e.pointerId !== dragState.pointerId) return;
    const pointerYFromTop = e.clientY - dragState.stripTop;
    const step = dragState.cardHeight + dragState.rowGap;
    const rawRows =
      (pointerYFromTop - dragState.padTop - dragState.padBottom + dragState.rowGap) / step;
    const snapped = Math.round(rawRows);
    const clamped = Math.max(1, Math.min(dragState.maxAllowedRows, snapped));
    if (clamped !== dragState.previewRows) {
      setDragState((prev) => (prev ? { ...prev, previewRows: clamped } : null));
    }
  };

  const finishDrag = (e: React.PointerEvent<HTMLDivElement>, commit: boolean) => {
    if (!dragState || e.pointerId !== dragState.pointerId) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    const finalRows = dragState.previewRows;
    setDragState(null);
    if (commit) {
      updateDesiredRows(finalRows);
    }
  };

  const handleDragDoubleClick = () => {
    if (maxAllowedRows <= 1) return;
    const targetRows = effectiveRows === 1 ? Math.min(3, maxAllowedRows) : 1;
    updateDesiredRows(targetRows);
  };

  const handleDragKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      updateDesiredRows(Math.min(maxAllowedRows, effectiveRows + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      updateDesiredRows(Math.max(1, effectiveRows - 1));
    }
  };

  const startRename = (e: React.MouseEvent, session: ChatSession) => {
    e.stopPropagation();
    setEditingId(session.id);
    setDraftTitle(session.title || "");
  };

  const commitRename = async (session: ChatSession) => {
    const trimmed = draftTitle.trim();
    setEditingId("");
    if (!trimmed || trimmed === session.title || !onRename) return;
    await onRename(session.id, trimmed);
  };

  const cancelRename = () => {
    setEditingId("");
    setDraftTitle("");
  };

  React.useEffect(() => {
    if (!isCollapsibleRow) return;
    const strip = stripRef.current;
    if (!strip) return;

    const handleWheel = (e: WheelEvent) => {
      if (strip.scrollWidth <= strip.clientWidth) return;
      if (e.deltaY === 0) return;
      e.preventDefault();
      strip.scrollLeft += e.deltaY;
    };

    strip.addEventListener("wheel", handleWheel, { passive: false });
    return () => strip.removeEventListener("wheel", handleWheel);
  }, [isCollapsibleRow]);

  const newSessionCard = onCreateSession ? (
    <button
      type="button"
      className="session-card session-card--new"
      onClick={onCreateSession}
      title={t("agent.newSession")}
      aria-label={t("agent.newSession")}
    >
      <span className="session-card-new-plus">+</span>
    </button>
  ) : null;

  const stripBody = (
    <div
      ref={stripRef}
      className={`session-card-strip session-card-strip--${
        isCollapsibleRow ? "single-row" : layout
      }`}
      style={
        isMultiRowGrid && multiRowHeight !== undefined
          ? { height: `${multiRowHeight}px`, maxHeight: `${multiRowHeight}px` }
          : undefined
      }
      role="listbox"
      aria-label={t("sessions.title")}
    >
      {isGridLayout && newSessionCard}

      {latestLiveTrace && (
        <div
          role="option"
          aria-selected={selectedId === "__live__" || selectedId === latestLiveTrace.id}
          tabIndex={0}
          className={`session-card session-card--live-trace ${
            selectedId === "__live__" || selectedId === latestLiveTrace.id ? "is-selected" : ""
          }`}
          onClick={() => onSelect("__live__")}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              onSelect("__live__");
            }
          }}
          title={`${t("agent.liveTrace")}: ${latestLiveTrace.label}`}
        >
          <div className="session-card-live-badge">
            <span className={`session-card-live-dot status-${latestLiveTrace.status}`} />
            <span>{t("agent.liveTrace")}</span>
          </div>
          <div className="session-card-title">{latestLiveTrace.label || latestLiveTrace.model}</div>
        </div>
      )}

      {sessions.map((s) => {
        const isSelected = selectedId === s.id;
        const isEditing = editingId === s.id;
        const runStatus = sessionStatuses[s.id];
        const showRunDot = runStatus === "running" || runStatus === "waiting_approval";

        return (
          <div
            key={s.id}
            role="option"
            aria-selected={isSelected}
            tabIndex={0}
            className={`session-card ${isSelected ? "is-selected" : ""} ${
              s.archived ? "is-archived" : ""
            }`}
            onClick={() => {
              if (!isEditing) onSelect(s.id);
            }}
            onKeyDown={(e) => {
              if (!isEditing && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                onSelect(s.id);
              }
            }}
            title={s.title || t("agent.newSession")}
          >
            {showRunDot && (
              <span
                className={`session-run-dot session-run-dot--card status-${runStatus}`}
                title={
                  runStatus === "waiting_approval"
                    ? t("agent.runStatus.waiting_approval")
                    : t("agent.runStatus.running")
                }
                aria-label={
                  runStatus === "waiting_approval"
                    ? t("agent.runStatus.waiting_approval")
                    : t("agent.runStatus.running")
                }
              />
            )}
            {isEditing ? (
              <input
                type="text"
                className="session-card-rename-input"
                value={draftTitle}
                autoFocus
                onClick={(e) => e.stopPropagation()}
                onChange={(e) => setDraftTitle(e.target.value)}
                onBlur={() => void commitRename(s)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void commitRename(s);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    cancelRename();
                  }
                }}
              />
            ) : (
              <div className="session-card-title">{s.title || t("agent.newSession")}</div>
            )}

            {!isEditing && (onRename || onArchive || onDelete) && (
              <div className="session-card-hover-actions" onClick={(e) => e.stopPropagation()}>
                {onRename && (
                  <button
                    type="button"
                    className="session-card-action-btn"
                    title={t("agent.renameSession")}
                    aria-label={t("agent.renameSession")}
                    onClick={(e) => startRename(e, s)}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z" strokeLinejoin="round" />
                    </svg>
                  </button>
                )}
                {onArchive && (
                  <button
                    type="button"
                    className="session-card-action-btn"
                    title={s.archived ? t("agent.unarchiveSession") : t("agent.archiveSession")}
                    aria-label={s.archived ? t("agent.unarchiveSession") : t("agent.archiveSession")}
                    onClick={(e) => {
                      e.stopPropagation();
                      void onArchive(s);
                    }}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <rect x="2" y="3" width="12" height="3" rx="0.6" />
                      <path d="M3 6v7h10V6" />
                      <path d="M6.5 9h3" strokeLinecap="round" />
                    </svg>
                  </button>
                )}
                {onDelete && (
                  <button
                    type="button"
                    className="session-card-action-btn session-card-action-btn--danger"
                    title={t("agent.deleteSession")}
                    aria-label={t("agent.deleteSession")}
                    onClick={(e) => {
                      e.stopPropagation();
                      onDelete(s);
                    }}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M3 4.5h10M6 4.5V3h4v1.5M5 4.5l.5 8.5h5l.5-8.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}

      {!isGridLayout && newSessionCard}
    </div>
  );

  if (!collapsible || layout !== "grid") {
    return stripBody;
  }

  const isDragging = dragState !== null;
  const isAtAllRows = dragState ? dragState.previewRows >= dragState.actualRows : false;
  const isAtViewportCap = dragState
    ? dragState.previewRows >= dragState.maxViewportRows &&
      dragState.previewRows < dragState.actualRows
    : false;
  const snapGuideTopPx = dragState
    ? dragState.previewRows === 1 && dragState.wasSingleRow
      ? dragState.startBarHeight
      : computeStripHeight(
          dragState.previewRows,
          dragState.cardHeight,
          dragState.rowGap,
          dragState.padTop,
          dragState.padBottom
        )
    : 0;
  const snapBadgeLabel = dragState
    ? isAtAllRows
      ? lang === "zh"
        ? `已全部显示 (${dragState.previewRows} 栏)`
        : `All shown (${dragState.previewRows} ${dragState.previewRows === 1 ? "row" : "rows"})`
      : isAtViewportCap
        ? lang === "zh"
          ? `${dragState.previewRows} 栏（窗口上限）`
          : `${dragState.previewRows} ${dragState.previewRows === 1 ? "row" : "rows"} (max)`
        : lang === "zh"
          ? `${dragState.previewRows} 栏`
          : `${dragState.previewRows} ${dragState.previewRows === 1 ? "row" : "rows"}`
    : "";

  return (
    <div
      ref={wrapRef}
      className={`session-card-strip-wrap ${isDragging ? "is-dragging" : ""}`}
    >
      <div ref={barRef} className="session-card-strip-bar">
        {stripBody}
      </div>
      <div
        role="separator"
        aria-orientation="horizontal"
        aria-label={
          lang === "zh"
            ? "拖动调整会话显示行数"
            : "Drag to resize visible session rows"
        }
        aria-valuemin={1}
        aria-valuemax={maxAllowedRows}
        aria-valuenow={effectiveRows}
        tabIndex={0}
        className={`session-strip-drag-handle ${isDragging ? "is-dragging" : ""}`}
        title={
          lang === "zh"
            ? "拖动调整显示行数（双击切换）"
            : "Drag to resize rows (double-click to toggle)"
        }
        onPointerDown={handleDragPointerDown}
        onPointerMove={handleDragPointerMove}
        onPointerUp={(e) => finishDrag(e, true)}
        onPointerCancel={(e) => finishDrag(e, false)}
        onLostPointerCapture={(e) => finishDrag(e, false)}
        onDoubleClick={handleDragDoubleClick}
        onKeyDown={handleDragKeyDown}
      >
        <span className="session-strip-drag-grip" aria-hidden="true" />
      </div>
      {isDragging && (
        <div
          className={`session-strip-snap-guide ${isAtAllRows ? "is-at-max" : ""}`}
          style={{ top: `${snapGuideTopPx}px` }}
          aria-hidden="true"
        >
          <span className="session-strip-snap-badge">{snapBadgeLabel}</span>
        </div>
      )}
    </div>
  );
};
