import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import type { SnapBlockDef, SnapRow } from "./types";

export type SnapDropZone = "left" | "right" | "center";

export type SnapDropTarget =
  | {
      kind: "block";
      targetId: string;
      zone: SnapDropZone;
      placement?: "above" | "below";
    }
  | {
      kind: "edge";
      edge: "top" | "bottom";
    };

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

/**
 * Reconciles a stored or candidate row layout against the current set of block IDs,
 * ensuring every valid block appears exactly once and no orphaned IDs remain.
 */
export function normalizeRows(
  rows: SnapRow[],
  blockIds: string[],
  defaultRows: SnapRow[],
): SnapRow[] {
  const validSet = new Set(blockIds);
  const seen = new Set<string>();
  const source = Array.isArray(rows) && rows.length > 0 ? rows : defaultRows;
  const result: SnapRow[] = [];

  for (const row of source) {
    if (!row || typeof row !== "object") continue;

    if (row.type === "full") {
      if (typeof row.id === "string" && validSet.has(row.id) && !seen.has(row.id)) {
        seen.add(row.id);
        result.push({ type: "full", id: row.id });
      }
    } else if (row.type === "split") {
      const leftOk =
        typeof row.left === "string" && validSet.has(row.left) && !seen.has(row.left);
      const rightOk =
        typeof row.right === "string" &&
        validSet.has(row.right) &&
        !seen.has(row.right) &&
        row.right !== row.left;

      if (leftOk && rightOk) {
        seen.add(row.left);
        seen.add(row.right);
        result.push({ type: "split", left: row.left, right: row.right });
      } else if (leftOk) {
        seen.add(row.left);
        result.push({ type: "full", id: row.left });
      } else if (rightOk) {
        seen.add(row.right);
        result.push({ type: "full", id: row.right });
      }
    }
  }

  for (const id of blockIds) {
    if (!seen.has(id)) {
      seen.add(id);
      result.push({ type: "full", id });
    }
  }

  return result;
}

function removeBlockFromRows(rows: SnapRow[], blockId: string): SnapRow[] {
  const next: SnapRow[] = [];
  for (const row of rows) {
    if (row.type === "full") {
      if (row.id !== blockId) {
        next.push(row);
      }
    } else {
      if (row.left === blockId && row.right === blockId) {
        continue;
      }
      if (row.left === blockId) {
        next.push({ type: "full", id: row.right });
      } else if (row.right === blockId) {
        next.push({ type: "full", id: row.left });
      } else {
        next.push(row);
      }
    }
  }
  return next;
}

/**
 * Pure layout transition helper for SnapBoard drag-and-drop.
 * Guarantees no block is ever duplicated or lost across full/split/edge drops.
 */
export function applySnapDrop(
  rows: SnapRow[],
  draggedId: string,
  target: SnapDropTarget,
): SnapRow[] {
  if (target.kind === "block" && target.targetId === draggedId) {
    return rows;
  }

  const withoutDragged = removeBlockFromRows(rows, draggedId);

  if (target.kind === "edge") {
    const inserted: SnapRow = { type: "full", id: draggedId };
    return target.edge === "top"
      ? [inserted, ...withoutDragged]
      : [...withoutDragged, inserted];
  }

  const { targetId, zone, placement = "below" } = target;
  const targetIndex = withoutDragged.findIndex((row) =>
    row.type === "full"
      ? row.id === targetId
      : row.left === targetId || row.right === targetId,
  );

  if (targetIndex === -1) {
    return [...withoutDragged, { type: "full", id: draggedId }];
  }

  const targetRow = withoutDragged[targetIndex];
  const before = withoutDragged.slice(0, targetIndex);
  const after = withoutDragged.slice(targetIndex + 1);

  if (zone === "center") {
    const inserted: SnapRow = { type: "full", id: draggedId };
    return placement === "above"
      ? [...before, inserted, targetRow, ...after]
      : [...before, targetRow, inserted, ...after];
  }

  const splitRow: SnapRow =
    zone === "left"
      ? { type: "split", left: draggedId, right: targetId }
      : { type: "split", left: targetId, right: draggedId };

  if (targetRow.type === "full") {
    return [...before, splitRow, ...after];
  }

  // Target row was already a 2-column split: displace non-target sibling right below.
  const siblingId = targetRow.left === targetId ? targetRow.right : targetRow.left;
  const displacedRow: SnapRow = { type: "full", id: siblingId };
  return [...before, splitRow, displacedRow, ...after];
}

function loadPersistedRows(
  boardId: string,
  blockIds: string[],
  defaultRows: SnapRow[],
): SnapRow[] {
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

function savePersistedRows(boardId: string, rows: SnapRow[]): void {
  try {
    window.localStorage.setItem(storageKey(boardId), JSON.stringify(rows));
  } catch {
    // Ignore storage quota/access errors
  }
}

export const SnapBoard: React.FC<SnapBoardProps> = ({
  boardId,
  blocks,
  defaultRows,
  resetSignal,
}) => {
  const { t } = useI18n();
  const boardRef = useRef<HTMLDivElement | null>(null);
  const dragStateRef = useRef<DragState | null>(null);

  const blockIds = useMemo(() => blocks.map((b) => b.id), [blocks]);
  const blockMap = useMemo(() => {
    const map = new Map<string, SnapBlockDef>();
    for (const block of blocks) {
      map.set(block.id, block);
    }
    return map;
  }, [blocks]);

  const [rows, setRows] = useState<SnapRow[]>(() =>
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
        setRows((prev) => {
          const next = normalizeRows(
            applySnapDrop(prev, draggedId, dropTarget),
            blockIds,
            defaultRows,
          );
          savePersistedRows(boardId, next);
          return next;
        });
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
  }, [dragState !== null, boardId, blockIds, defaultRows, computeDropHit]);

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

  const renderBlock = (blockId: string) => {
    const def = blockMap.get(blockId);
    if (!def) return null;
    const isDragging = dragState?.draggedId === blockId;

    return (
      <div
        key={blockId}
        className={`snap-block${isDragging ? " snap-block--dragging" : ""}`}
        data-snap-id={blockId}
        style={{ position: "relative" }}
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
            key={`row-split-${row.left}-${row.right}-${idx}`}
            className="snap-row snap-row--split"
          >
            {renderBlock(row.left)}
            {renderBlock(row.right)}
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
};

export default SnapBoard;
