import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n";
import "../mapping.css";

const MIN = 0.25;
const MAX = 4;
const STEP = 0.25;
const MIN_HEIGHT = 200;
const limit = (zoom: number) => Math.min(MAX, Math.max(MIN, Math.round(zoom * 100) / 100));
const clampHeight = (px: number) =>
  Math.round(Math.min(Math.max(MIN_HEIGHT, px), Math.max(MIN_HEIGHT, window.innerHeight * 0.85)));

function readHeight(storageKey?: string): number | null {
  if (!storageKey) return null;
  try {
    const raw = Number(window.localStorage.getItem(storageKey));
    return Number.isFinite(raw) && raw >= MIN_HEIGHT ? clampHeight(raw) : null;
  } catch {
    return null;
  }
}

/**
 * Page images that can be looked at closely: Ctrl and the wheel or the slider zoom, dragging with
 * the left button moves. `focusKey` changes when a marked place (`.page-image-box`) should be shown.
 */
export const ZoomPane: React.FC<{
  className?: string;
  focusKey?: unknown;
  defaultFit?: "width" | "page";
  resizable?: boolean;
  storageKey?: string;
  extraActions?: React.ReactNode;
  children: React.ReactNode;
}> = ({
  className = "",
  focusKey,
  defaultFit = "width",
  resizable = false,
  storageKey,
  extraActions,
  children,
}) => {
  const { t } = useI18n();
  const [zoom, setZoom] = useState(1);
  const [fitMode, setFitMode] = useState<"page" | "width" | "manual">(defaultFit);
  const [heightPx, setHeightPx] = useState<number | null>(() => (resizable ? readHeight(storageKey) : null));
  const scroller = useRef<HTMLDivElement | null>(null);
  /** The size on screen, and the one asked for, which runs ahead while the wheel turns. */
  const zoomNow = useRef(zoom);
  const zoomWanted = useRef(zoom);
  /** The point of the view that stays where it is while the size changes. */
  const anchor = useRef<{ x: number; y: number } | null>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const resizeDrag = useRef<{ startY: number; startH: number } | null>(null);

  const fitRafRef = useRef<number | null>(null);

  const cancelFitRaf = () => {
    if (fitRafRef.current !== null) {
      window.cancelAnimationFrame(fitRafRef.current);
      fitRafRef.current = null;
    }
  };

  const applyFitPage = () => {
    const view = scroller.current;
    const img = view?.querySelector("img");
    if (!view || !img || !img.naturalWidth || !img.naturalHeight) return false;
    if (view.clientWidth < 80 || view.clientHeight < 80) {
      if (fitRafRef.current === null) {
        fitRafRef.current = window.requestAnimationFrame(() => {
          fitRafRef.current = null;
          applyFitPage();
        });
      }
      return false;
    }
    const availH = Math.max(40, view.clientHeight - 4);
    const targetW = availH * (img.naturalWidth / img.naturalHeight);
    const next = limit(targetW / view.clientWidth);
    zoomWanted.current = next;
    anchor.current = null;
    setZoom((prev) => (prev === next ? prev : next));
    return true;
  };

  const zoomTo = (next: number, at?: { x: number; y: number }, mode: "width" | "manual" = "manual") => {
    cancelFitRaf();
    const view = scroller.current;
    const clamped = limit(next);
    setFitMode(mode);
    if (!view || clamped === zoomWanted.current) return;
    zoomWanted.current = clamped;
    anchor.current = at ?? { x: view.clientWidth / 2, y: view.clientHeight / 2 };
    setZoom(clamped);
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

  useEffect(() => {
    if (fitMode !== "page") {
      cancelFitRaf();
      return;
    }
    const view = scroller.current;
    if (!view) return;
    let watchedImg: HTMLImageElement | null = null;
    let resizeTimer: number | null = null;
    const fit = () => {
      applyFitPage();
    };
    const watchImg = (nextImg: HTMLImageElement | null, forceAttach = false) => {
      if (nextImg !== watchedImg) {
        watchedImg?.removeEventListener("load", fit);
        watchedImg = nextImg;
      } else if (!forceAttach) {
        if (nextImg?.complete) fit();
        return;
      } else {
        watchedImg?.removeEventListener("load", fit);
      }
      if (!watchedImg) return;
      if (watchedImg.complete) fit();
      else watchedImg.addEventListener("load", fit, { once: true });
    };
    watchImg(view.querySelector("img"));
    const ro = new ResizeObserver(() => {
      if (resizeDrag.current) {
        if (fitRafRef.current === null) {
          fitRafRef.current = window.requestAnimationFrame(() => {
            fitRafRef.current = null;
            applyFitPage();
          });
        }
        return;
      }
      if (resizeTimer !== null) window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => {
        resizeTimer = null;
        applyFitPage();
      }, 100);
    });
    ro.observe(view);
    const mo = new MutationObserver((mutations) => {
      const srcChanged = mutations.some((m) => m.type === "attributes");
      watchImg(view.querySelector("img"), srcChanged);
    });
    mo.observe(view, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
    return () => {
      cancelFitRaf();
      if (resizeTimer !== null) window.clearTimeout(resizeTimer);
      watchedImg?.removeEventListener("load", fit);
      ro.disconnect();
      mo.disconnect();
    };
  }, [fitMode]);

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

  const stopResize = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!resizeDrag.current) return;
    resizeDrag.current = null;
    e.currentTarget.classList.remove("is-dragging");
    const view = scroller.current;
    if (view && storageKey) {
      try {
        window.localStorage.setItem(storageKey, String(Math.round(view.getBoundingClientRect().height)));
      } catch {
        // ignore storage errors
      }
    }
  };

  return (
    <div className={`zoom-pane ${className}`}>
      <div className="zoom-bar">
        <div className="zoom-step-group">
          <button
            type="button"
            className="zoom-step-btn"
            aria-label={t("zoom.out")}
            disabled={zoom <= MIN}
            onClick={() => zoomTo(zoom - STEP)}
          >
            −
          </button>
          <button
            type="button"
            className="zoom-step-btn"
            aria-label={t("zoom.in")}
            disabled={zoom >= MAX}
            onClick={() => zoomTo(zoom + STEP)}
          >
            +
          </button>
        </div>
        <input
          type="range"
          min={MIN}
          max={MAX}
          step={0.05}
          aria-label={t("zoom.level")}
          value={zoom}
          onChange={(e) => zoomTo(Number(e.target.value))}
        />
        <button type="button" className="zoom-value" title={t("zoom.reset")} onClick={() => zoomTo(1, undefined, "width")}>
          {Math.round(zoom * 100)}%
        </button>
        <button
          type="button"
          className={`zoom-fit-btn ${fitMode === "page" ? "is-active" : ""}`}
          aria-pressed={fitMode === "page"}
          onClick={() => {
            if (fitMode === "page") zoomTo(1, undefined, "width");
            else {
              setFitMode("page");
              applyFitPage();
            }
          }}
        >
          {fitMode === "page" ? t("zoom.fitWidth") : t("zoom.fitPage")}
        </button>
        {extraActions}
      </div>
      <div
        ref={scroller}
        className="page-image-scroll"
        style={heightPx ? { height: `${heightPx}px`, maxHeight: "85vh" } : undefined}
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
      {resizable && (
        <div
          className="zoom-resize-handle"
          role="separator"
          aria-orientation="horizontal"
          aria-label={t("zoom.resize")}
          title={t("zoom.resize")}
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            const view = scroller.current;
            if (!view) return;
            resizeDrag.current = { startY: e.clientY, startH: view.getBoundingClientRect().height };
            e.currentTarget.setPointerCapture(e.pointerId);
            e.currentTarget.classList.add("is-dragging");
          }}
          onPointerMove={(e) => {
            if (!resizeDrag.current) return;
            setHeightPx(clampHeight(resizeDrag.current.startH + (e.clientY - resizeDrag.current.startY)));
          }}
          onPointerUp={stopResize}
          onPointerCancel={stopResize}
          onLostPointerCapture={stopResize}
        />
      )}
    </div>
  );
};
