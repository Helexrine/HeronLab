import React, { useRef, useState } from "react";
import type { KnowledgeCard } from "../../../api";
import { isAbove } from "./mapLayout";
import type { PlaceRef } from "./outlineData";

const DRAG_THRESHOLD = 5;

export interface CardDrop {
  card: KnowledgeCard;
  /** The place the card moves away from; missing when it stays there. */
  fromBranchId?: string;
  ownerId: string;
  /** Missing when it is not clear which branch of the owner is meant. */
  branchId?: string;
}

interface Drag {
  card: KnowledgeCard;
  x: number;
  y: number;
  /** Key of the row or heading the card would be dropped on. */
  targetKey?: string;
}

/**
 * Drags cards onto elements marked with `data-key` and `data-owner` (and `data-branch` for a branch).
 * `onDrop` gets the place the card came from in `fromBranchId`, if it has one.
 */
export function useCardDrag(
  byId: Map<string, KnowledgeCard>,
  listRef: React.RefObject<HTMLElement | null>,
  onDrop: (drop: CardDrop, at: { x: number; y: number }) => void
) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const draggedRef = useRef(false);

  const canTake = (ownerId: string, card: KnowledgeCard) => !isAbove(byId, card.id, ownerId);

  /** The branch a card goes to when it is dropped on another card, if that is clear. */
  const branchFor = (owner: KnowledgeCard | undefined, from?: PlaceRef) => {
    const below = owner?.branches.filter((b) => b.kind === "child") ?? [];
    const title = from && byId.get(from.ownerId)?.branches.find((b) => b.id === from.id)?.title;
    return below.find((b) => b.title === title) || (below.length === 1 ? below[0] : undefined);
  };

  const start = (e: React.PointerEvent, card: KnowledgeCard, from?: PlaceRef) => {
    draggedRef.current = false;
    if (e.button !== 0) return;
    const { pointerId, clientX, clientY } = e;
    let drop: CardDrop | null = null;
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const { clientX: x, clientY: y } = ev;
      if (!draggedRef.current && Math.hypot(x - clientX, y - clientY) < DRAG_THRESHOLD) return;
      draggedRef.current = true;
      const over = document.elementFromPoint(x, y)?.closest<HTMLElement>("[data-key][data-owner]");
      const { key, owner: ownerId, branch } = over?.dataset ?? {};
      drop = null;
      if (key && ownerId && canTake(ownerId, card)) {
        const branchId = branch || branchFor(byId.get(ownerId), from)?.id;
        if (!from || branchId !== from.id) drop = { card, fromBranchId: from?.id, ownerId, branchId };
      }
      setDrag({ card, x, y, targetKey: drop ? key : undefined });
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
