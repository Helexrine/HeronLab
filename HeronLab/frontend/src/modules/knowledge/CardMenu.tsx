import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";

interface CardMenuProps {
  label: string;
  items: PageHeaderMenuItem[];
  className?: string;
  onOpen?: () => void;
  /** Makes the button a drag handle too: called when it is held, or pressed and moved. */
  onDrag?: (start: { pointerId: number; clientX: number; clientY: number }) => void;
}

const HOLD_MS = 300;
const DRAG_THRESHOLD = 5;

interface PopupMenuProps {
  /** The menu opens below this area, or above it when there is no room. */
  anchor: { left: number; top: number; bottom: number };
  items: PageHeaderMenuItem[];
  onClose: () => void;
}

/** A menu drawn outside the canvas and the outline, which would both cut it off. */
export const PopupMenu: React.FC<PopupMenuProps> = ({ anchor, items, onClose }) => {
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const menuRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useLayoutEffect(() => {
    const menu = menuRef.current;
    if (!menu) return;
    const { offsetWidth: width, offsetHeight: height } = menu;
    const below = anchor.bottom + 4;
    setPosition({
      left: Math.max(4, Math.min(anchor.left, window.innerWidth - width - 4)),
      top: below + height > window.innerHeight - 4 ? Math.max(4, anchor.top - height - 4) : below,
    });
    menu.querySelector("button")?.focus({ preventScroll: true });
  }, [anchor]);

  useEffect(() => {
    const onOutside = (e: Event) => {
      if (!menuRef.current?.contains(e.target as Node)) closeRef.current();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
    };
    const close = () => closeRef.current();
    window.addEventListener("pointerdown", onOutside, true);
    window.addEventListener("wheel", onOutside, true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("pointerdown", onOutside, true);
      window.removeEventListener("wheel", onOutside, true);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", close);
    };
  }, []);

  return createPortal(
    <div
      ref={menuRef}
      className="more-menu kg-menu"
      role="menu"
      style={position}
      // React passes portal events on to the canvas, which would start panning.
      onPointerDown={(e) => e.stopPropagation()}
    >
      {items.map((item, i) => (
        <React.Fragment key={item.id}>
          {item.danger && i > 0 && <div className="more-menu-divider" role="separator" />}
          <button
            type="button"
            role="menuitem"
            className={`more-menu-item ${item.danger ? "more-menu-item--danger" : ""}`}
            disabled={item.disabled}
            title={item.title}
            onClick={() => {
              onClose();
              item.onSelect();
            }}
          >
            {item.label}
          </button>
        </React.Fragment>
      ))}
    </div>,
    document.body
  );
};

/** The "⋯" button of a card or branch, with its menu. */
export const CardMenu: React.FC<CardMenuProps> = ({ label, items, className = "", onOpen, onDrag }) => {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const draggedRef = useRef(false);
  const wasOpenRef = useRef(false);

  const press = (e: React.PointerEvent) => {
    draggedRef.current = false;
    if (!onDrag || e.button !== 0) return;
    e.stopPropagation();
    const { pointerId, clientX, clientY } = e;
    const finish = () => {
      window.clearTimeout(timer);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
    };
    const begin = () => {
      finish();
      draggedRef.current = true;
      onDrag({ pointerId, clientX, clientY });
    };
    const onMove = (ev: PointerEvent) => {
      if (Math.hypot(ev.clientX - clientX, ev.clientY - clientY) >= DRAG_THRESHOLD) begin();
    };
    const timer = window.setTimeout(begin, HOLD_MS);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
  };

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        className={className}
        aria-haspopup="menu"
        aria-expanded={Boolean(anchor)}
        aria-label={label}
        title={label}
        // The menu closes on this press, before the click arrives.
        onPointerDownCapture={() => {
          wasOpenRef.current = Boolean(anchor);
        }}
        onPointerDown={press}
        onClick={() => {
          // Letting go after a drag also counts as a click.
          if (draggedRef.current) {
            draggedRef.current = false;
            return;
          }
          // Pressing the button has already closed an open menu.
          if (wasOpenRef.current) return;
          onOpen?.();
          setAnchor(buttonRef.current?.getBoundingClientRect() ?? null);
        }}
      >
        ⋯
      </button>
      {anchor && (
        <PopupMenu
          anchor={anchor}
          items={items}
          onClose={() => {
            setAnchor(null);
            buttonRef.current?.focus({ preventScroll: true });
          }}
        />
      )}
    </>
  );
};
