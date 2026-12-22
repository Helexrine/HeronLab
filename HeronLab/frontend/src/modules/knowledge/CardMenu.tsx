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

/** A "⋯" menu drawn outside the canvas and the table, which would both cut it off. */
export const CardMenu: React.FC<CardMenuProps> = ({ label, items, className = "", onOpen, onDrag }) => {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const draggedRef = useRef(false);

  useLayoutEffect(() => {
    const button = buttonRef.current;
    const menu = menuRef.current;
    if (!open || !button || !menu) return;
    const box = button.getBoundingClientRect();
    const { offsetWidth: width, offsetHeight: height } = menu;
    const below = box.bottom + 4;
    setPosition({
      left: Math.max(4, Math.min(box.left, window.innerWidth - width - 4)),
      top: below + height > window.innerHeight - 4 ? Math.max(4, box.top - height - 4) : below,
    });
    menu.querySelector("button")?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: Event) => {
      const target = e.target as Node;
      if (!menuRef.current?.contains(target) && !buttonRef.current?.contains(target)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      buttonRef.current?.focus();
    };
    const close = () => setOpen(false);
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
  }, [open]);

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
      setOpen(false);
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
        aria-expanded={open}
        aria-label={label}
        title={label}
        onPointerDown={press}
        onClick={() => {
          // Letting go after a drag also counts as a click.
          if (draggedRef.current) {
            draggedRef.current = false;
            return;
          }
          if (!open) onOpen?.();
          setOpen(!open);
        }}
      >
        ⋯
      </button>
      {open &&
        createPortal(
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
                  onClick={() => {
                    setOpen(false);
                    item.onSelect();
                  }}
                >
                  {item.label}
                </button>
              </React.Fragment>
            ))}
          </div>,
          document.body
        )}
    </>
  );
};
