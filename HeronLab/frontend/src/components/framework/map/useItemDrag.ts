import React, { useRef, useState } from "react";
import { isAbove } from "./mapLayout";
import type { PlaceRef } from "./outlineData";
import type { MapItem } from "./types";

const DRAG_THRESHOLD = 5;

export interface ItemDrop {
  itemId: string;
  /** The place the item moves away from; missing when it stays there. */
  fromBranchId?: string;
  ownerId: string;
  /** Missing when it is not clear which branch of the owner is meant. */
  branchId?: string;
}

interface Drag {
  item: MapItem;
  x: number;
  y: number;
  /** Key of the row or heading the item would be dropped on. */
  targetKey?: string;
}

export const MAP_DRAG_EVENT = "heron-map-drag";

export type MapDragDetail =
  | {
      phase: "move";
      itemId: string;
      branchKey?: string;
      blockedBranchKey?: string;
      overBlank: boolean;
      overTopZone?: boolean;
      clientX?: number;
      clientY?: number;
    }
  | { phase: "end" }
  | { phase: "drop-branch"; itemId: string; ownerId: string; branchId: string; branchKey: string }
  | { phase: "drop-top-zone"; itemId: string }
  | { phase: "drop-blank"; itemId: string; clientX: number; clientY: number };

const TOP_ZONE_MAX_PX = 72;
const TOP_ZONE_RATIO = 0.14;

export function isInTopSnapZone(rect: DOMRect, clientY: number): boolean {
  const topH = Math.min(TOP_ZONE_MAX_PX, rect.height * TOP_ZONE_RATIO);
  return clientY - rect.top <= topH;
}

function sendMapDrag(el: HTMLElement | null, detail: MapDragDetail) {
  el?.dispatchEvent(new CustomEvent<MapDragDetail>(MAP_DRAG_EVENT, { detail }));
}

/**
 * Drags items onto elements marked with `data-key` and `data-owner` (and `data-branch` for a branch),
 * or onto canvas branch boxes / blank canvas areas marked with `data-map-canvas`.
 * `onDrop` gets the place the item came from in `fromBranchId`, if it has one.
 */
export function useItemDrag(
  byId: Map<string, MapItem>,
  listRef: React.RefObject<HTMLElement | null>,
  onDrop: (drop: ItemDrop, at: { x: number; y: number }) => void
) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const draggedRef = useRef(false);

  const canTake = (ownerId: string, item: MapItem, branchKind?: "child" | "related") =>
    branchKind === "related" ? ownerId !== item.id : !isAbove(byId, item.id, ownerId);

  /** The branch an item goes to when it is dropped on another item, if that is clear. */
  const branchFor = (owner: MapItem | undefined, from?: PlaceRef) => {
    const below = owner?.branches.filter((b) => b.kind === "child") ?? [];
    const title = from && byId.get(from.ownerId)?.branches.find((b) => b.id === from.id)?.title;
    return below.find((b) => b.title === title) || (below.length === 1 ? below[0] : undefined);
  };

  const start = (e: React.PointerEvent, item: MapItem, from?: PlaceRef) => {
    draggedRef.current = false;
    if (e.button !== 0) return;
    const { pointerId, clientX, clientY } = e;
    let drop: ItemDrop | null = null;
    let lastCanvasEl: HTMLElement | null = null;
    let canvasBranchDrop: { canvasEl: HTMLElement; ownerId: string; branchId: string; branchKey: string } | null = null;
    let canvasTopDrop: { canvasEl: HTMLElement } | null = null;
    let canvasBlankDrop: { canvasEl: HTMLElement; x: number; y: number } | null = null;

    const clearCanvas = (nextCanvas: HTMLElement | null) => {
      if (lastCanvasEl && lastCanvasEl !== nextCanvas) {
        sendMapDrag(lastCanvasEl, { phase: "end" });
      }
      lastCanvasEl = nextCanvas;
    };

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const { clientX: x, clientY: y } = ev;
      if (!draggedRef.current && Math.hypot(x - clientX, y - clientY) < DRAG_THRESHOLD) return;
      draggedRef.current = true;
      const hit = document.elementFromPoint(x, y);
      const over = hit?.closest<HTMLElement>("[data-key][data-owner]");
      drop = null;
      canvasBranchDrop = null;
      canvasTopDrop = null;
      canvasBlankDrop = null;

      if (over) {
        clearCanvas(null);
        const { key, owner: ownerId, branch, branchKind } = over.dataset;
        const kind = branchKind === "related" ? "related" : branchKind === "child" ? "child" : undefined;
        if (key && ownerId && canTake(ownerId, item, kind)) {
          const branchId = branch || branchFor(byId.get(ownerId), from)?.id;
          if (!from || branchId !== from.id) {
            drop = { itemId: item.id, fromBranchId: from?.id, ownerId, branchId };
          }
        }
        setDrag({ item, x, y, targetKey: drop ? key : undefined });
        const list = listRef.current?.getBoundingClientRect();
        if (list && y < list.top + 24) listRef.current?.scrollBy(0, -12);
        if (list && y > list.bottom - 24) listRef.current?.scrollBy(0, 12);
        return;
      }

      const branchEl = hit?.closest<HTMLElement>("[data-canvas-branch][data-canvas-owner]");
      if (branchEl) {
        const canvasEl = branchEl.closest<HTMLElement>("[data-map-canvas]");
        clearCanvas(canvasEl);
        const branchId = branchEl.dataset.canvasBranch || "";
        const ownerId = branchEl.dataset.canvasOwner || "";
        const branchKind = branchEl.dataset.canvasBranchKind === "related" ? "related" : "child";
        const branchKey = branchEl.dataset.canvasKey || "";
        const alreadyIn =
          byId.get(ownerId)?.branches.find((b) => b.id === branchId)?.itemIds.includes(item.id) ?? false;
        const valid = Boolean(branchId && ownerId && !alreadyIn && canTake(ownerId, item, branchKind));
        if (valid && canvasEl) {
          canvasBranchDrop = { canvasEl, ownerId, branchId, branchKey };
        }
        sendMapDrag(canvasEl, {
          phase: "move",
          itemId: item.id,
          branchKey: valid ? branchKey : undefined,
          blockedBranchKey: !valid ? branchKey : undefined,
          overBlank: false,
          overTopZone: false,
          clientX: x,
          clientY: y,
        });
        setDrag({ item, x, y, targetKey: undefined });
        return;
      }

      const canvasEl = hit?.closest<HTMLElement>("[data-map-canvas]");
      if (canvasEl) {
        clearCanvas(canvasEl);
        const box = canvasEl.getBoundingClientRect();
        const overTopZone = !hit?.closest(".kg-zoom, .kg-trash") && isInTopSnapZone(box, y);
        const overBlank = !overTopZone && !hit?.closest(".kg-node, .kg-zoom, .kg-trash");
        if (overTopZone) canvasTopDrop = { canvasEl };
        else if (overBlank) canvasBlankDrop = { canvasEl, x, y };
        sendMapDrag(canvasEl, { phase: "move", itemId: item.id, overBlank, overTopZone, clientX: x, clientY: y });
        setDrag({ item, x, y, targetKey: undefined });
        return;
      }

      clearCanvas(null);
      setDrag({ item, x, y, targetKey: undefined });
    };
    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", onKey);
      sendMapDrag(lastCanvasEl, { phase: "end" });
      lastCanvasEl = null;
      setDrag(null);
    };
    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const outlineDrop = drop;
      const branchDrop = canvasBranchDrop;
      const topDrop = canvasTopDrop;
      const blankDrop = canvasBlankDrop;
      finish();
      if (outlineDrop) {
        onDrop(outlineDrop, { x: ev.clientX, y: ev.clientY });
      } else if (branchDrop) {
        sendMapDrag(branchDrop.canvasEl, {
          phase: "drop-branch",
          itemId: item.id,
          ownerId: branchDrop.ownerId,
          branchId: branchDrop.branchId,
          branchKey: branchDrop.branchKey,
        });
      } else if (topDrop) {
        sendMapDrag(topDrop.canvasEl, {
          phase: "drop-top-zone",
          itemId: item.id,
        });
      } else if (blankDrop) {
        sendMapDrag(blankDrop.canvasEl, {
          phase: "drop-blank",
          itemId: item.id,
          clientX: ev.clientX,
          clientY: ev.clientY,
        });
      }
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") finish();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", onKey);
  };

  /** Whether the click that follows a press only ended a drag. */
  const wasDragged = () => draggedRef.current;

  return { drag, start, wasDragged, canTake };
}
