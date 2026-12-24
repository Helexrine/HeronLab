import { useCallback, useRef } from "react";
import "./dragPick.css";

/*
 * Ticking rows of a list by drawing a box over them (``agents_documents/ui_design.md``).
 * The list gives the returned ref to the box around its rows and \`data-pick-id\` to each row;
 * it gets back the ids the box crossed.
 */

/** How far the mouse must move before a press is a box and not a click. */
const THRESHOLD = 5;
/** Within this many pixels of an edge the list scrolls under the box. */
const EDGE = 40;
const CONTROLS = "button, input, textarea, select, a, summary, [role=button], [contenteditable=true]";
const CHECKBOX = "input[type=checkbox]";

/** Whether the point is on a letter, where a press selects text instead. */
function onText(x: number, y: number): boolean {
  const caret = document.caretRangeFromPoint?.(x, y);
  const node = caret?.startContainer;
  if (!node || node.nodeType !== Node.TEXT_NODE || !node.textContent?.trim()) return false;
  const range = document.createRange();
  range.selectNodeContents(node);
  return Array.from(range.getClientRects()).some(
    (r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom
  );
}

function mayStart(target: Element, x: number, y: number): boolean {
  if (target.matches(CHECKBOX)) return true;
  if (target.closest(CONTROLS)) return false;
  // The column of checkboxes, the space around each box included.
  const cell = target.closest("td, th, [data-pick-column]");
  if (cell?.querySelector(CHECKBOX) && !cell.textContent?.trim()) return true;
  // Rows that can be dragged elsewhere are only picked from the column of checkboxes.
  return !target.closest("[draggable=true]") && !onText(x, y);
}

/** The nearest box around \`from\` that can still scroll that way. */
function scrollable(from: Element | null, down: boolean): HTMLElement | null {
  for (let el = from as HTMLElement | null; el; el = el.parentElement) {
    if (!/auto|scroll/.test(window.getComputedStyle(el).overflowY)) continue;
    const room = down ? el.scrollHeight - el.clientHeight - el.scrollTop : el.scrollTop;
    if (room > 0.5) return el;
  }
  return null;
}

function track(box: HTMLElement, start: PointerEvent, done: (ids: string[], checked: boolean) => void) {
  const anchor = start.target as Element;
  const at = anchor.getBoundingClientRect();
  // Held relative to what was pressed, so that the box grows as the page scrolls.
  const offset = { x: start.clientX - at.left, y: start.clientY - at.top };
  let x = start.clientX;
  let y = start.clientY;
  let remove = start.ctrlKey || start.metaKey;
  let frame = 0;
  let outline: HTMLDivElement | null = null;
  let crossed: HTMLElement[] = [];

  const draw = () => {
    if (!outline) return;
    const from = anchor.getBoundingClientRect();
    const [ax, ay] = [from.left + offset.x, from.top + offset.y];
    const [left, right] = [Math.min(ax, x), Math.max(ax, x)];
    const [top, bottom] = [Math.min(ay, y), Math.max(ay, y)];
    Object.assign(outline.style, {
      left: `${left}px`,
      top: `${top}px`,
      width: `${right - left}px`,
      height: `${bottom - top}px`,
    });
    crossed.forEach((row) => row.removeAttribute("data-drag-picking"));
    crossed = Array.from(box.querySelectorAll<HTMLElement>("[data-pick-id]")).filter((row) => {
      const r = row.getBoundingClientRect();
      const tick = row.querySelector<HTMLInputElement>(CHECKBOX);
      return !tick?.disabled && r.right > left && r.left < right && r.bottom > top && r.top < bottom;
    });
    crossed.forEach((row) => row.setAttribute("data-drag-picking", remove ? "remove" : "add"));
  };

  const scroll = () => {
    const under = document.elementFromPoint(x, y);
    const inside = under && box.contains(under) ? under : box;
    for (const down of [false, true]) {
      const view = scrollable(inside, down);
      if (!view) continue;
      const edge = view.getBoundingClientRect();
      const depth = down
        ? y - (Math.min(edge.bottom, window.innerHeight) - EDGE)
        : Math.max(edge.top, 0) + EDGE - y;
      if (depth > 0) view.scrollTop += (down ? 1 : -1) * Math.ceil(Math.min(depth, EDGE) / 3);
    }
    draw();
    frame = window.requestAnimationFrame(scroll);
  };

  const move = (e: PointerEvent) => {
    [x, y] = [e.clientX, e.clientY];
    remove = e.ctrlKey || e.metaKey;
    if (!outline) {
      if (Math.hypot(x - start.clientX, y - start.clientY) < THRESHOLD) return;
      outline = document.createElement("div");
      outline.className = "drag-pick-box";
      document.body.appendChild(outline);
      document.body.classList.add("is-drag-picking");
      window.getSelection()?.removeAllRanges();
      frame = window.requestAnimationFrame(scroll);
    }
    e.preventDefault();
    draw();
  };

  const end = (commit: boolean) => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", cancel);
    window.removeEventListener("keydown", key, true);
    window.removeEventListener("dragstart", hold, true);
    window.cancelAnimationFrame(frame);
    if (!outline) return;
    if (commit) draw();
    const ids = crossed.map((row) => row.dataset.pickId!);
    crossed.forEach((row) => row.removeAttribute("data-drag-picking"));
    outline.remove();
    outline = null;
    document.body.classList.remove("is-drag-picking");
    // The click that ends a drag must not tick or open what it lands on.
    const swallow = (e: Event) => {
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("click", swallow, true);
    window.addEventListener(
      "pointerup",
      () => window.setTimeout(() => window.removeEventListener("click", swallow, true)),
      { once: true }
    );
    if (commit) {
      window.setTimeout(() => window.removeEventListener("click", swallow, true));
      if (ids.length) window.setTimeout(() => done(ids, !remove));
    }
  };
  const up = () => end(true);
  const cancel = () => end(false);
  const key = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || !outline) return;
    // Only the box is called off, not the dialog around the list.
    e.preventDefault();
    e.stopPropagation();
    end(false);
  };
  const hold = (e: Event) => e.preventDefault();

  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", cancel);
  window.addEventListener("keydown", key, true);
  window.addEventListener("dragstart", hold, true);
}

export function useDragPick(
  onPick: (ids: string[], checked: boolean) => void
): (box: HTMLElement | null) => void | (() => void) {
  const latest = useRef(onPick);
  latest.current = onPick;
  return useCallback((box: HTMLElement | null) => {
    if (!box) return;
    const down = (e: PointerEvent) => {
      if (e.button !== 0 || e.pointerType === "touch" || e.defaultPrevented) return;
      if (!mayStart(e.target as Element, e.clientX, e.clientY)) return;
      track(box, e, (ids, checked) => latest.current(ids, checked));
    };
    box.addEventListener("pointerdown", down);
    return () => box.removeEventListener("pointerdown", down);
  }, []);
}

/** A set of ticked ids after a box was drawn. */
export function picked<T>(before: ReadonlySet<T>, ids: T[], checked: boolean): Set<T> {
  const next = new Set(before);
  ids.forEach((id) => (checked ? next.add(id) : next.delete(id)));
  return next;
}
