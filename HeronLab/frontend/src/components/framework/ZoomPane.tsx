import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import "../mapping.css";

const MIN = 1;
const MAX = 4;
const STEP = 0.25;
const limit = (zoom: number) => Math.min(MAX, Math.max(MIN, Math.round(zoom * 100) / 100));

/**
 * Page images that can be looked at closely: Ctrl and the wheel or the slider zoom, dragging with
 * the left button moves. `focusKey` changes when a marked place (`.page-image-box`) should be shown.
 */
export const ZoomPane: React.FC<{ className?: string; focusKey?: unknown; children: React.ReactNode }> = ({
  className = "",
  focusKey,
  children,
}) => {
  const { t } = useI18n();
  const [zoom, setZoom] = useState(MIN);
  const scroller = useRef<HTMLDivElement | null>(null);
  /** The size on screen, and the one asked for, which runs ahead while the wheel turns. */
  const zoomNow = useRef(zoom);
  const zoomWanted = useRef(zoom);
  /** The point of the view that stays where it is while the size changes. */
  const anchor = useRef<{ x: number; y: number } | null>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);

  const zoomTo = (next: number, at?: { x: number; y: number }) => {
    const view = scroller.current;
    if (!view || limit(next) === zoomWanted.current) return;
    zoomWanted.current = limit(next);
    anchor.current = at ?? { x: view.clientWidth / 2, y: view.clientHeight / 2 };
    setZoom(limit(next));
  };

  useLayoutEffect(() => {
    const view = scroller.current;
    const ratio = zoom / zoomNow.current;
    zoomNow.current = zoom;
    if (!view || !anchor.current) return;
    const { x, y } = anchor.current;
    view.scrollLeft = (view.scrollLeft + x) * ratio - x;
    view.scrollTop = (view.scrollTop + y) * ratio - y;
    anchor.current = null;
  }, [zoom]);

  // React's own wheel listener cannot stop the browser from zooming the whole window.
  useEffect(() => {
    const view = scroller.current;
    if (!view) return;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const box = view.getBoundingClientRect();
      zoomTo(zoomWanted.current * (e.deltaY < 0 ? 1.15 : 1 / 1.15), {
        x: e.clientX - box.left,
        y: e.clientY - box.top,
      });
    };
    view.addEventListener("wheel", onWheel, { passive: false });
    return () => view.removeEventListener("wheel", onWheel);
  }, []);

  useEffect(() => {
    const view = scroller.current;
    const mark = view?.querySelector<HTMLElement>(".page-image-box");
    if (!view || !mark) return;
    const show = () => {
      const outer = view.getBoundingClientRect();
      const inner = mark.getBoundingClientRect();
      view.scrollLeft += inner.left + inner.width / 2 - outer.left - view.clientWidth / 2;
      view.scrollTop += inner.top + inner.height / 2 - outer.top - view.clientHeight / 2;
    };
    // The place is known only once the picture has its size.
    const image = view.querySelector("img");
    if (image && !image.complete) image.addEventListener("load", show, { once: true });
    else show();
    return () => image?.removeEventListener("load", show);
  }, [focusKey]);

  const stopDrag = () => {
    drag.current = null;
    scroller.current?.classList.remove("is-dragging");
  };

  return (
    <div className={`zoom-pane ${className}`}>
      <div className="zoom-bar">
        <button type="button" aria-label={t("zoom.out")} disabled={zoom <= MIN} onClick={() => zoomTo(zoom - STEP)}>
          −
        </button>
        <input
          type="range"
          min={MIN}
          max={MAX}
          step={0.05}
          aria-label={t("zoom.level")}
          value={zoom}
          onChange={(e) => zoomTo(Number(e.target.value))}
        />
        <button type="button" aria-label={t("zoom.in")} disabled={zoom >= MAX} onClick={() => zoomTo(zoom + STEP)}>
          +
        </button>
        <button type="button" className="zoom-value" title={t("zoom.reset")} onClick={() => zoomTo(MIN)}>
          {Math.round(zoom * 100)}%
        </button>
      </div>
      <div
        ref={scroller}
        className="page-image-scroll"
        title={t("zoom.hint")}
        onDragStart={(e) => e.preventDefault()}
        onPointerDown={(e) => {
          // A finger scrolls by itself; the mouse needs this.
          if (e.button !== 0 || e.pointerType !== "mouse") return;
          const view = e.currentTarget;
          drag.current = { x: e.clientX, y: e.clientY, left: view.scrollLeft, top: view.scrollTop };
          view.setPointerCapture(e.pointerId);
          view.classList.add("is-dragging");
        }}
        onPointerMove={(e) => {
          if (!drag.current) return;
          e.currentTarget.scrollLeft = drag.current.left - (e.clientX - drag.current.x);
          e.currentTarget.scrollTop = drag.current.top - (e.clientY - drag.current.y);
        }}
        onPointerUp={stopDrag}
        onPointerCancel={stopDrag}
        onLostPointerCapture={stopDrag}
      >
        <div className="page-image-sheet" style={{ width: `${zoom * 100}%` }}>
          {children}
        </div>
      </div>
    </div>
  );
};
