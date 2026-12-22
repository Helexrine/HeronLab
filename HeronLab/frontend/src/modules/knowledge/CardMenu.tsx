import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";

interface CardMenuProps {
  label: string;
  items: PageHeaderMenuItem[];
  className?: string;
  onOpen?: () => void;
}

/** A "⋯" menu drawn outside the canvas and the table, which would both cut it off. */
export const CardMenu: React.FC<CardMenuProps> = ({ label, items, className = "", onOpen }) => {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ left: 0, top: 0 });
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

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
        onClick={() => {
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
