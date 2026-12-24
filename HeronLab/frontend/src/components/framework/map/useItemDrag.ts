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

/**
 * Drags items onto elements marked with `data-key` and `data-owner` (and `data-branch` for a branch).
 * `onDrop` gets the place the item came from in `fromBranchId`, if it has one.
 */
export function useItemDrag(
  byId: Map<string, MapItem>,
  listRef: React.RefObject<HTMLElement | null>,
  onDrop: (drop: ItemDrop, at: { x: number; y: number }) => void
) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const draggedRef = useRef(false);

  const canTake = (ownerId: string, item: MapItem) => !isAbove(byId, item.id, ownerId);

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
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const { clientX: x, clientY: y } = ev;
      if (!draggedRef.current && Math.hypot(x - clientX, y - clientY) < DRAG_THRESHOLD) return;
      draggedRef.current = true;
      const over = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-key][data-owner]");
      const { key, owner: ownerId, branch } = over?.dataset ?? {};
      drop = null;
      if (key && ownerId && canTake(ownerId, item)) {
        const branchId = branch || branchFor(byId.get(ownerId), from)?.id;
        if (!from || branchId !== from.id) {
          drop = { itemId: item.id, fromBranchId: from?.id, ownerId, branchId };
        }
      }
      setDrag({ item, x, y, targetKey: drop ? key : undefined });
      const list = listRef.current?.getBoundingClientRect();
      if (list && y < list.top + 24) listRef.current?.scrollBy(0, -12);
      if (list && y > list.bottom - 24) listRef.current?.scrollBy(0, 12);
    };
    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", onKey);
      setDrag(null);
    };
    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      finish();
      if (drop) onDrop(drop, { x: ev.clientX, y: ev.clientY });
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
