import React, { useRef } from "react";

const KEYBOARD_STEP = 0.02;

interface SnapSplitterProps {
  /** "vertical" is an upright bar between two columns. */
  orientation: "vertical" | "horizontal";
  /** Share of the block before the bar, from 0 to 1, of both blocks together. */
  share: number;
  /** Smallest size of either block, in pixels. */
  minSize: number;
  label: string;
  onChange: (share: number) => void;
}

interface DragStart {
  pointer: number;
  before: HTMLElement;
  after: HTMLElement;
  beforeSize: number;
  totalSize: number;
  beforeGrow: string;
  afterGrow: string;
}

/**
 * Bar between two flex siblings that shares their space out. While dragging it
 * only changes their `flex-grow`, so the blocks don't re-render until release.
 */
export const SnapSplitter: React.FC<SnapSplitterProps> = ({
  orientation,
  share,
  minSize,
  label,
  onChange,
}) => {
  const barRef = useRef<HTMLDivElement | null>(null);
  const startRef = useRef<DragStart | null>(null);
  const shareRef = useRef(share);
  const isVertical = orientation === "vertical";

  const measure = (pointer: number): DragStart | null => {
    const before = barRef.current?.previousElementSibling;
    const after = barRef.current?.nextElementSibling;
    if (!(before instanceof HTMLElement) || !(after instanceof HTMLElement)) return null;
    const sizeOf = (el: HTMLElement) => (isVertical ? el.offsetWidth : el.offsetHeight);
    return {
      pointer,
      before,
      after,
      beforeSize: sizeOf(before),
      totalSize: sizeOf(before) + sizeOf(after),
      beforeGrow: before.style.flexGrow,
      afterGrow: after.style.flexGrow,
    };
  };

  const shareFor = (start: DragStart, beforeSize: number) => {
    const min = Math.min(minSize, start.totalSize / 2);
    return Math.max(min, Math.min(start.totalSize - min, beforeSize)) / start.totalSize;
  };

  const finish = (commit: boolean) => {
    const start = startRef.current;
    if (!start) return;
    startRef.current = null;
    barRef.current?.classList.remove("is-dragging");
    if (commit && shareRef.current !== share) {
      onChange(shareRef.current);
    } else {
      start.before.style.flexGrow = start.beforeGrow;
      start.after.style.flexGrow = start.afterGrow;
    }
  };

  return (
    <div
      ref={barRef}
      className={`split-resizer snap-splitter snap-splitter--${orientation}`}
      role="separator"
      tabIndex={0}
      aria-orientation={orientation}
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(share * 100)}
      title={label}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        const start = measure(isVertical ? e.clientX : e.clientY);
        if (!start || start.totalSize <= 0) return;
        e.preventDefault();
        e.currentTarget.focus({ preventScroll: true });
        e.currentTarget.setPointerCapture(e.pointerId);
        e.currentTarget.classList.add("is-dragging");
        startRef.current = start;
        shareRef.current = share;
      }}
      onPointerMove={(e) => {
        const start = startRef.current;
        if (!start) return;
        const moved = (isVertical ? e.clientX : e.clientY) - start.pointer;
        const next = shareFor(start, start.beforeSize + moved);
        const grow = Number(start.beforeGrow) + Number(start.afterGrow);
        start.before.style.flexGrow = String(grow * next);
        start.after.style.flexGrow = String(grow * (1 - next));
        shareRef.current = next;
      }}
      onPointerUp={() => finish(true)}
      onPointerCancel={() => finish(false)}
      onLostPointerCapture={() => finish(false)}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          finish(false);
          return;
        }
        const step =
          e.key === (isVertical ? "ArrowLeft" : "ArrowUp")
            ? -KEYBOARD_STEP
            : e.key === (isVertical ? "ArrowRight" : "ArrowDown")
              ? KEYBOARD_STEP
              : 0;
        const current = step !== 0 && !startRef.current ? measure(0) : null;
        if (!current) return;
        e.preventDefault();
        onChange(shareFor(current, (share + step) * current.totalSize));
      }}
    />
  );
};
