import React, { useCallback, useRef } from "react";

interface ResizeCornerProps {
  targetRef: React.RefObject<HTMLElement | null>;
  minWidth?: number;
  minHeight?: number;
  onResize: (size: { width: number; height: number }) => void;
  onReset?: () => void;
  title?: string;
}

/**
 * Right-angled triangle resize handle at the bottom-right of cards.
 * Calculates dragging delta based on the canvas scale and does not trigger canvas panning.
 */
export const ResizeCorner: React.FC<ResizeCornerProps> = ({
  targetRef,
  minWidth = 320,
  minHeight = 220,
  onResize,
  onReset,
  title,
}) => {
  const isDraggingRef = useRef(false);

  const handleMouseDown = useCallback(
    (e: React.MouseEvent) => {
      // Prevent canvas panning / selection
      e.preventDefault();
      e.stopPropagation();

      const el = targetRef.current;
      if (!el) return;

      const rect = el.getBoundingClientRect();
      const scale = (rect.width / (el.offsetWidth || 1)) || 1;
      const startX = e.clientX;
      const startY = e.clientY;
      const startW = el.offsetWidth;
      const startH = el.offsetHeight;

      isDraggingRef.current = true;

      const handleMouseMove = (moveEv: MouseEvent) => {
        if (!isDraggingRef.current) return;
        const dx = (moveEv.clientX - startX) / scale;
        const dy = (moveEv.clientY - startY) / scale;
        const nextW = Math.max(minWidth, Math.round(startW + dx));
        const nextH = Math.max(minHeight, Math.round(startH + dy));
        onResize({ width: nextW, height: nextH });
      };

      const handleMouseUp = () => {
        isDraggingRef.current = false;
        window.removeEventListener("mousemove", handleMouseMove);
        window.removeEventListener("mouseup", handleMouseUp);
      };

      window.addEventListener("mousemove", handleMouseMove);
      window.addEventListener("mouseup", handleMouseUp);
    },
    [targetRef, minWidth, minHeight, onResize]
  );

  const handleDoubleClick = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      onReset?.();
    },
    [onReset]
  );

  return (
    <div
      className="kg-resize-corner"
      role="separator"
      tabIndex={-1}
      title={title || "拖动调整大小，双击复原"}
      onMouseDown={handleMouseDown}
      onDoubleClick={handleDoubleClick}
    >
      <svg viewBox="0 0 14 14" width="14" height="14" aria-hidden="true">
        <polygon points="14,0 14,14 0,14" fill="currentColor" />
        <line x1="6" y1="14" x2="14" y2="6" stroke="var(--bg-surface)" strokeWidth="1" />
        <line x1="10" y1="14" x2="14" y2="10" stroke="var(--bg-surface)" strokeWidth="1" />
      </svg>
    </div>
  );
};
