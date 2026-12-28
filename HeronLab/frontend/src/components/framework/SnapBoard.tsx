import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import {
  applySnapDrop,
  normalizeRows,
  type SnapDropTarget,
  type SnapLayoutRow,
  type SnapPane,
  type SnapSide,
  type SnapSplitRow,
} from "./snapLayout";
import { SnapSplitter } from "./SnapSplitter";
import type { SnapBlockDef, SnapRow } from "./types";

const MIN_COLUMN_PX = 220;
const MIN_PANE_PX = 110;

export interface SnapBoardProps {
  boardId: string;
  blocks: SnapBlockDef[];
  defaultRows: SnapRow[];
  resetSignal?: number;
}

interface PreviewRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface DragState {
  draggedId: string;
  clientX: number;
  clientY: number;
  target: SnapDropTarget | null;
  previewRect: PreviewRect | null;
}

const STORAGE_PREFIX = "heron.snapBoard.v1.";

function storageKey(boardId: string): string {
  return `${STORAGE_PREFIX}${boardId}`;
}

/**
 * Clears the persisted SnapBoard layout for the given boardId.
 */
export function resetSnapBoardLayout(boardId: string): void {
  try {
    window.localStorage.removeItem(storageKey(boardId));
  } catch {
    // Ignore storage access errors in restricted environments
  }
}

function loadPersistedRows(
  boardId: string,
  blockIds: string[],
  defaultRows: SnapRow[],
): SnapLayoutRow[] {
  try {
    const raw = window.localStorage.getItem(storageKey(boardId));
    if (raw) {
      const parsed = JSON.parse(raw) as unknown;
      if (Array.isArray(parsed)) {
        return normalizeRows(parsed as SnapRow[], blockIds, defaultRows);
      }
    }
  } catch {
    // Fallback to defaultRows if storage is unavailable or malformed
  }
  return normalizeRows(defaultRows, blockIds, defaultRows);
}

function savePersistedRows(boardId: string, rows: SnapLayoutRow[]): void {
  try {
    window.localStorage.setItem(storageKey(boardId), JSON.stringify(rows));
  } catch {
    // Ignore storage quota/access errors
  }
}

export const SnapBoard: React.FC<SnapBoardProps> = React.memo(({
  boardId,
  blocks,
  defaultRows,
  resetSignal,
}) => {
  const { t } = useI18n();
  const boardRef = useRef<HTMLDivElement | null>(null);
  const dragStateRef = useRef<DragState | null>(null);

  // Pages pass new block objects on every render; only the ids affect the layout.
  const blockKey = blocks.map((b) => b.id).join("\n");
  const blockIds = useMemo(() => blockKey.split("\n"), [blockKey]);
  const blockMap = useMemo(() => {
    const map = new Map<string, SnapBlockDef>();
    for (const block of blocks) {
      map.set(block.id, block);
    }
    return map;
  }, [blocks]);

  const [rows, setRows] = useState<SnapLayoutRow[]>(() =>
    loadPersistedRows(boardId, blockIds, defaultRows),
  );
  const [dragState, setDragState] = useState<DragState | null>(null);

  const prevBoardIdRef = useRef(boardId);
  const prevResetSignalRef = useRef(resetSignal);

  // Reload layout when boardId changes
  useEffect(() => {
    if (prevBoardIdRef.current !== boardId) {
      prevBoardIdRef.current = boardId;
      setRows(loadPersistedRows(boardId, blockIds, defaultRows));
    }
  }, [boardId, blockIds, defaultRows]);

  // Reconcile layout if blocks are added/removed dynamically
  useEffect(() => {
    setRows((prev) => normalizeRows(prev, blockIds, defaultRows));
  }, [blockIds, defaultRows]);

  // Reset layout when resetSignal increments
  useEffect(() => {
    if (resetSignal !== undefined && resetSignal !== prevResetSignalRef.current) {
      prevResetSignalRef.current = resetSignal;
      resetSnapBoardLayout(boardId);
      setRows(normalizeRows(defaultRows, blockIds, defaultRows));
    }
  }, [resetSignal, boardId, blockIds, defaultRows]);

  const updateRows = useCallback(
    (change: (prev: SnapLayoutRow[]) => SnapLayoutRow[]) => {
      setRows((prev) => {
        const next = normalizeRows(change(prev), blockIds, defaultRows);
        savePersistedRows(boardId, next);
        return next;
      });
    },
    [boardId, blockIds, defaultRows],
  );

  const computeDropHit = useCallback(
    (
      clientX: number,
      clientY: number,
      draggedId: string,
    ): { target: SnapDropTarget | null; previewRect: PreviewRect | null } => {
      const boardEl = boardRef.current;
      if (!boardEl) return { target: null, previewRect: null };

      const boardRect = boardEl.getBoundingClientRect();
      const blockEls = Array.from(
        boardEl.querySelectorAll<HTMLElement>(".snap-block[data-snap-id]"),
      );

      const candidates: Array<{ id: string; el: HTMLElement; rect: DOMRect }> = [];
      for (const el of blockEls) {
        const id = el.getAttribute("data-snap-id");
        if (!id || id === draggedId) continue;
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) continue;
        candidates.push({ id, el, rect });
      }

      if (candidates.length === 0) {
        return {
          target: { kind: "edge", edge: "top" },
          previewRect: {
            left: 0,
            top: 0,
            width: boardRect.width,
            height: Math.min(72, Math.max(48, boardRect.height)),
          },
        };
      }

      let minTop = Infinity;
      let maxBottom = -Infinity;
      for (const c of candidates) {
        if (c.rect.top < minTop) minTop = c.rect.top;
        if (c.rect.bottom > maxBottom) maxBottom = c.rect.bottom;
      }

      // Dragging above the first visible block
      if (clientY < minTop - 6) {
        return {
          target: { kind: "edge", edge: "top" },
          previewRect: {
            left: 0,
            top: 0,
            width: boardRect.width,
            height: 56,
          },
        };
      }

      // Dragging below the last visible block
      if (clientY > maxBottom + 6) {
        const height = 56;
        return {
          target: { kind: "edge", edge: "bottom" },
          previewRect: {
            left: 0,
            top: Math.max(0, maxBottom - boardRect.top - height / 2),
            width: boardRect.width,
            height,
          },
        };
      }

      // Direct hit first, otherwise nearest block by distance
      let matched = candidates.find(
        (c) =>
          clientX >= c.rect.left &&
          clientX <= c.rect.right &&
          clientY >= c.rect.top &&
          clientY <= c.rect.bottom,
      );

      if (!matched) {
        let bestDist = Infinity;
        for (const c of candidates) {
          const dx =
            clientX < c.rect.left
              ? c.rect.left - clientX
              : clientX > c.rect.right
                ? clientX - c.rect.right
                : 0;
          const dy =
            clientY < c.rect.top
              ? c.rect.top - clientY
              : clientY > c.rect.bottom
                ? clientY - c.rect.bottom
                : 0;
          const dist = dx * dx + dy * dy * 4;
          if (dist < bestDist) {
            bestDist = dist;
            matched = c;
          }
        }
      }

      if (!matched) return { target: null, previewRect: null };

      const { id: targetId, el, rect } = matched;
      const rowEl = el.closest<HTMLElement>(".snap-row");
      const rowRect = rowEl ? rowEl.getBoundingClientRect() : rect;

      const relX = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      const relY = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));

      const rowLeft = rowRect.left - boardRect.left;
      const rowTop = rowRect.top - boardRect.top;
      const rowWidth = rowRect.width;
      const rowHeight = rowRect.height;

      if (relX < 1 / 3) {
        return {
          target: { kind: "block", targetId, zone: "left" },
          previewRect: {
            left: rowLeft,
            top: rowTop,
            width: Math.max(40, rowWidth / 2 - 4),
            height: rowHeight,
          },
        };
      }

      if (relX > 2 / 3) {
        return {
          target: { kind: "block", targetId, zone: "right" },
          previewRect: {
            left: rowLeft + rowWidth / 2 + 4,
            top: rowTop,
            width: Math.max(40, rowWidth / 2 - 4),
            height: rowHeight,
          },
        };
      }

      const placement: "above" | "below" = relY < 0.5 ? "above" : "below";
      if (rowEl?.classList.contains("snap-row--split")) {
        // The block joins this column, above or below the target.
        return {
          target: { kind: "block", targetId, zone: "center", placement },
          previewRect: {
            left: rect.left - boardRect.left,
            top: rect.top - boardRect.top + (placement === "above" ? 0 : rect.height / 2),
            width: rect.width,
            height: rect.height / 2,
          },
        };
      }
      const bandHeight = Math.min(rowHeight, Math.max(56, rowHeight * 0.48));
      return {
        target: { kind: "block", targetId, zone: "center", placement },
        previewRect: {
          left: rowLeft,
          top: placement === "above" ? rowTop : rowTop + rowHeight - bandHeight,
          width: rowWidth,
          height: bandHeight,
        },
      };
    },
    [],
  );

  useEffect(() => {
    if (!dragState) return;

    const handlePointerMove = (e: PointerEvent) => {
      const current = dragStateRef.current;
      if (!current) return;
      const hit = computeDropHit(e.clientX, e.clientY, current.draggedId);
      const next: DragState = {
        draggedId: current.draggedId,
        clientX: e.clientX,
        clientY: e.clientY,
        target: hit.target,
        previewRect: hit.previewRect,
      };
      dragStateRef.current = next;
      setDragState(next);
    };

    const finishDrag = (commit: boolean) => {
      const current = dragStateRef.current;
      dragStateRef.current = null;
      setDragState(null);

      if (commit && current?.target) {
        const dropTarget = current.target;
        const draggedId = current.draggedId;
        updateRows((prev) => applySnapDrop(prev, draggedId, dropTarget));
      }
    };

    const handlePointerUp = () => finishDrag(true);
    const handlePointerCancel = () => finishDrag(false);
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        finishDrag(false);
      }
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", handlePointerCancel);
    window.addEventListener("keydown", handleKeyDown);

    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", handlePointerCancel);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [dragState !== null, updateRows, computeDropHit]);

  const handleDragStart = (
    e: React.PointerEvent<HTMLElement>,
    blockId: string,
  ) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();

    const hit = computeDropHit(e.clientX, e.clientY, blockId);
    const initial: DragState = {
      draggedId: blockId,
      clientX: e.clientX,
      clientY: e.clientY,
      target: hit.target,
      previewRect: hit.previewRect,
    };
    dragStateRef.current = initial;
    setDragState(initial);
  };

  const renderBlock = (blockId: string, size?: number) => {
    const def = blockMap.get(blockId);
    if (!def) return null;
    const isDragging = dragState?.draggedId === blockId;

    return (
      <div
        key={blockId}
        className={`snap-block${isDragging ? " snap-block--dragging" : ""}`}
        data-snap-id={blockId}
        style={{ position: "relative", flexGrow: size }}
      >
        <button
          type="button"
          className="snap-drag-triangle"
          title={t("layout.dragHandle")}
          aria-label={t("layout.dragHandle")}
          onPointerDown={(e) => handleDragStart(e, blockId)}
        />
        {def.render()}
      </div>
    );
  };

  const renderColumn = (row: SnapSplitRow, rowIndex: number, side: SnapSide) => {
    const panes = row[side];
    const resizePanes = (index: number, share: number) => {
      const total = panes[index].size + panes[index + 1].size;
      const resized: SnapPane[] = panes.map((pane, i) =>
        i === index
          ? { ...pane, size: total * share }
          : i === index + 1
            ? { ...pane, size: total * (1 - share) }
            : pane,
      );
      updateRows((prev) =>
        prev.map((r, i) => (i === rowIndex ? { ...row, [side]: resized } : r)),
      );
    };

    return (
      <div
        className="snap-column"
        style={{ flexGrow: side === "left" ? row.leftShare : 1 - row.leftShare }}
      >
        {panes.map((pane, i) => (
          <React.Fragment key={pane.id}>
            {i > 0 && (
              <SnapSplitter
                orientation="horizontal"
                share={panes[i - 1].size / (panes[i - 1].size + pane.size)}
                minSize={MIN_PANE_PX}
                label={t("layout.resizeRows")}
                onChange={(share) => resizePanes(i - 1, share)}
              />
            )}
            {renderBlock(pane.id, pane.size)}
          </React.Fragment>
        ))}
      </div>
    );
  };

  const activeZoneClass =
    dragState?.target?.kind === "block"
      ? ` snap-preview-overlay--${dragState.target.zone}`
      : " snap-preview-overlay--center";

  return (
    <div
      ref={boardRef}
      className={`snap-board${dragState ? " snap-board--dragging" : ""}`}
      data-board-id={boardId}
      style={{ position: "relative" }}
    >
      {rows.map((row, idx) =>
        row.type === "full" ? (
          <div key={`row-full-${row.id}-${idx}`} className="snap-row snap-row--full">
            {renderBlock(row.id)}
          </div>
        ) : (
          <div
            key={`row-split-${row.left[0].id}-${row.right[0].id}-${idx}`}
            className={`snap-row snap-row--split${
              row.left.length > 1 || row.right.length > 1 ? " snap-row--tiled" : ""
            }`}
          >
            {renderColumn(row, idx, "left")}
            <SnapSplitter
              orientation="vertical"
              share={row.leftShare}
              minSize={MIN_COLUMN_PX}
              label={t("layout.resizeColumns")}
              onChange={(leftShare) =>
                updateRows((prev) =>
                  prev.map((r, i) => (i === idx ? { ...row, leftShare } : r)),
                )
              }
            />
            {renderColumn(row, idx, "right")}
          </div>
        ),
      )}

      {dragState?.previewRect && (
        <div
          className={`snap-preview-overlay${activeZoneClass}`}
          aria-hidden="true"
          style={{
            position: "absolute",
            left: dragState.previewRect.left,
            top: dragState.previewRect.top,
            width: dragState.previewRect.width,
            height: dragState.previewRect.height,
            pointerEvents: "none",
          }}
        />
      )}

      {dragState && (
        <div
          className="snap-drag-ghost"
          aria-hidden="true"
          style={{
            position: "fixed",
            left: dragState.clientX + 14,
            top: dragState.clientY + 14,
            pointerEvents: "none",
            zIndex: 9999,
          }}
        >
          {dragState.draggedId}
        </div>
      )}
    </div>
  );
});

export default SnapBoard;
