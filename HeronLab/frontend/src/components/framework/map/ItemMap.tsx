import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useI18n } from "../../../i18n";
import type { PageHeaderMenuItem } from "../PageHeader";
import { ItemMenu } from "./ItemMenu";
import {
  boundsOf,
  layoutMap,
  linkPath,
  listedBy,
  type MapLayout,
  type MapNode,
  movePin,
  NODE_HEIGHT,
  type Pin,
  pinOf,
  type ReaderSize,
  ROOT_KEY,
  type Side,
  subtreeOf,
} from "./mapLayout";
import type { MapItem, MapLabels } from "./types";
import { centerRect, fitRect, keepInPlace, reveal, type Viewport, zoomAt } from "./viewport";
import "./map.css";

const DRAG_THRESHOLD = 5;
const OVERVIEW_SCALE = 1.1;
const READING_SCALE = 1.3;
const BUTTON_ZOOM = 1.25;

const CARETS: Record<Side, string> = {
  right: "8,4 19,12 8,20",
  left: "16,4 5,12 16,20",
  down: "4,8 20,8 12,19",
  up: "4,16 20,16 12,5",
};
const OPPOSITE: Record<Side, Side> = { right: "left", left: "right", down: "up", up: "down" };
const NO_OPEN: OpenItem[] = [];
const NO_PINS: Readonly<Record<string, Pin>> = {};

/** An item whose content is open at one place of the map. */
export interface OpenItem {
  key: string;
  id: string;
}

interface ItemMapProps {
  items: Map<string, MapItem>;
  centerId: string;
  expanded: Set<string>;
  labels: Pick<MapLabels, "linkedFrom">;
  /** Prefix of what is remembered on this computer. */
  storageKey: string;
  onToggle: (key: string) => void;
  onEnter: (id: string) => void;
  /** Without it, clicking an item enters it. */
  renderOpen?: (
    node: MapNode,
    /** ``onHeight`` also takes the width of content wider than one reader. */
    actions: { onHeight: (height: number, width?: number) => void; onClose: () => void }
  ) => React.ReactNode;
  openItems?: OpenItem[];
  onOpen?: (key: string, id: string) => void;
  onClose?: (key: string) => void;
  onCloseAll?: () => void;
  /** Without it, nodes have no menu button. */
  menuFor?: (node: MapNode) => PageHeaderMenuItem[];
  /** Where nodes were dragged on this map; nodes can be dragged by their menu button with `onPin`. */
  pins?: Readonly<Record<string, Pin>>;
  onPin?: (key: string, pin: Pin) => void;
  onResetPins?: () => void;
  onTrash?: (node: MapNode) => void;
}

/** What the view should do once the next layout is known. */
type NextMove = { kind: "start" } | { kind: "fit" } | { kind: "back"; view: Viewport } | { kind: "keep"; key: string };

function readAutoZoom(key: string): boolean {
  try {
    return window.localStorage.getItem(key) !== "off";
  } catch {
    return true;
  }
}

export const ItemMap: React.FC<ItemMapProps> = ({
  items,
  centerId,
  expanded,
  labels,
  storageKey,
  onToggle,
  onEnter,
  renderOpen,
  openItems = NO_OPEN,
  onOpen,
  onClose,
  onCloseAll,
  menuFor,
  pins = NO_PINS,
  onPin,
  onResetPins,
  onTrash,
}) => {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<Viewport>({ x: 0, y: 0, scale: 1 });
  const [dragging, setDragging] = useState(false);
  const [readerSizes, setReaderSizes] = useState<ReadonlyMap<string, ReaderSize>>(new Map());
  const autoZoomKey = `${storageKey}.autoZoom.v1`;
  const [autoZoom, setAutoZoom] = useState(() => readAutoZoom(autoZoomKey));
  const autoZoomRef = useRef(autoZoom);
  const nextMoveRef = useRef<NextMove | null>({ kind: "start" });
  const shownRef = useRef<{ layout: MapLayout; openKeys: Set<string> } | null>(null);
  /** The view from before the item opened last, for going back to when it is closed. */
  const beforeOpenRef = useRef<{ key: string; view: Viewport } | null>(null);

  const readers = useMemo(
    () =>
      new Map<string, ReaderSize>(
        openItems.map(({ key }) => [key, readerSizes.get(key) ?? { height: NODE_HEIGHT }])
      ),
    [openItems, readerSizes]
  );
  const parents = useMemo(() => listedBy(items.values(), "child"), [items]);
  const [held, setHeld] = useState<{ key: string; pin: Pin; overTrash: boolean } | null>(null);
  const trashRef = useRef<HTMLDivElement | null>(null);
  const shownPins = useMemo(() => (held ? { ...pins, [held.key]: held.pin } : pins), [pins, held]);
  const layout = useMemo(
    () => layoutMap(items, centerId, expanded, readers, shownPins, labels.linkedFrom),
    [items, centerId, expanded, readers, shownPins, labels.linkedFrom]
  );

  const canvasSize = () => ({
    width: canvasRef.current?.clientWidth || 1,
    height: canvasRef.current?.clientHeight || 1,
  });

  useLayoutEffect(() => {
    nextMoveRef.current = { kind: "start" };
    beforeOpenRef.current = null;
  }, [centerId]);

  useLayoutEffect(() => {
    if (!layout) return;
    const shown = shownRef.current;
    const openKeys = new Set(readers.keys());
    shownRef.current = { layout, openKeys };
    const move = nextMoveRef.current;
    nextMoveRef.current = null;
    const autoZoom = autoZoomRef.current;
    const size = canvasSize();

    if (move?.kind === "fit" || (move?.kind === "start" && autoZoom)) {
      setView(fitRect(boundsOf(layout.nodes.values()), size, OVERVIEW_SCALE));
      return;
    }
    if (move?.kind === "start") {
      setView((v) => centerRect(layout.root, size, v.scale));
      return;
    }
    if (move?.kind === "back") {
      setView(move.view);
      return;
    }
    const before = (key: string) => shown?.layout.nodes.get(key);
    // The item that was just opened, or whose text just changed its height.
    const changed =
      [...openKeys].find((key) => !shown?.openKeys.has(key)) ??
      [...openKeys].find(
        (key) =>
          before(key)?.height !== layout.nodes.get(key)?.height ||
          before(key)?.width !== layout.nodes.get(key)?.width
      );
    const openNode = changed ? layout.nodes.get(changed) : undefined;
    const openBefore = changed ? before(changed) : undefined;
    if (openNode) {
      setView((v) =>
        autoZoom
          ? fitRect(openNode, size, READING_SCALE)
          : reveal(openBefore ? keepInPlace(v, openBefore, openNode) : v, openNode, size, false)
      );
      return;
    }
    const node = move && layout.nodes.get(move.key);
    const nodeBefore = move && before(move.key);
    if (!node || !nodeBefore) return;
    setView((v) => {
      const kept = keepInPlace(v, nodeBefore, node);
      return autoZoom ? reveal(kept, boundsOf(subtreeOf(node)), size, true) : kept;
    });
  }, [layout, readers]);

  const toggle = (key: string) => {
    nextMoveRef.current = { kind: "keep", key };
    beforeOpenRef.current = null;
    onToggle(key);
  };

  const open = (key: string, id: string) => {
    beforeOpenRef.current = { key, view };
    onOpen?.(key, id);
  };

  const close = (key: string) => {
    // Without a move of the user's own in between, closing brings back the earlier view.
    const earlier = beforeOpenRef.current;
    nextMoveRef.current =
      earlier?.key === key ? { kind: "back", view: earlier.view } : { kind: "keep", key };
    beforeOpenRef.current = null;
    onClose?.(key);
  };

  /** A move made by the user, which closing an item must not undo. */
  const moveView = (change: (view: Viewport) => Viewport) => {
    beforeOpenRef.current = null;
    setView(change);
  };

  const fitAll = () => {
    if (!layout) return;
    beforeOpenRef.current = null;
    if (openItems.length > 0) {
      nextMoveRef.current = { kind: "fit" };
      onCloseAll?.();
    } else {
      setView(fitRect(boundsOf(layout.nodes.values()), canvasSize(), OVERVIEW_SCALE));
    }
  };

  const changeAutoZoom = () => {
    const next = !autoZoom;
    autoZoomRef.current = next;
    setAutoZoom(next);
    try {
      window.localStorage.setItem(autoZoomKey, next ? "on" : "off");
    } catch {
      // ignore storage errors
    }
  };

  const zoomFromCenter = (factor: number) => {
    const { width, height } = canvasSize();
    moveView((v) => zoomAt(v, factor, width / 2, height / 2));
  };

  // React attaches wheel listeners as passive, which cannot stop the page from scrolling.
  useEffect(() => {
    const el = canvasRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const scroller = (e.target as Element).closest(".kg-reader-body, .kg-reader-editor");
      if (scroller && scroller.scrollHeight > scroller.clientHeight) return;
      e.preventDefault();
      const box = el.getBoundingClientRect();
      const pixels = e.deltaMode === WheelEvent.DOM_DELTA_LINE ? e.deltaY * 33 : e.deltaY;
      const factor = Math.exp(-Math.max(-120, Math.min(120, pixels)) * 0.0015);
      moveView((v) => zoomAt(v, factor, e.clientX - box.left, e.clientY - box.top));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const startPan = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as Element).closest(".kg-reader, .kg-zoom")) return;
    const el = e.currentTarget;
    const { pointerId, clientX, clientY } = e;
    let last = { x: clientX, y: clientY };
    let moved = false;
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (!moved) {
        if (Math.hypot(ev.clientX - clientX, ev.clientY - clientY) < DRAG_THRESHOLD) return;
        moved = true;
        // From here on the canvas owns the pointer, so releasing it over an item is no click.
        el.setPointerCapture(pointerId);
        setDragging(true);
      }
      const dx = ev.clientX - last.x;
      const dy = ev.clientY - last.y;
      last = { x: ev.clientX, y: ev.clientY };
      moveView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
    };
    const stop = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      setDragging(false);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  };

  const startNodeDrag = (
    node: MapNode,
    start: { pointerId: number; clientX: number; clientY: number }
  ) => {
    if (!node.parent) return;
    const from = node.pin ?? pinOf(node, node.parent);
    const scale = view.scale;
    let current = { key: node.key, pin: from, overTrash: false };
    let moved = false;
    nextMoveRef.current = null;
    beforeOpenRef.current = null;
    setHeld(current);
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== start.pointerId) return;
      moved = true;
      const bin = trashRef.current?.getBoundingClientRect();
      current = {
        key: node.key,
        pin: movePin(
          from,
          (ev.clientX - start.clientX) / scale,
          (ev.clientY - start.clientY) / scale
        ),
        overTrash: Boolean(
          bin &&
            ev.clientX >= bin.left &&
            ev.clientX <= bin.right &&
            ev.clientY >= bin.top &&
            ev.clientY <= bin.bottom
        ),
      };
      setHeld(current);
    };
    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", onKey);
      setHeld(null);
    };
    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== start.pointerId) return;
      finish();
      if (current.overTrash) onTrash?.(node);
      else if (moved) onPin?.(node.key, current.pin);
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") finish();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", onKey);
  };

  const setReaderSize = useCallback(
    (key: string, height: number, width?: number) =>
      setReaderSizes((all) => {
        const old = all.get(key);
        return old?.height === height && old.width === width
          ? all
          : new Map(all).set(key, { height, width });
      }),
    []
  );

  if (!layout) return null;
  const nodes = [...layout.nodes.values()];

  const activate = (node: MapNode) => {
    if (node.item && !renderOpen && node.key !== ROOT_KEY) {
      onEnter(node.item.id);
      return;
    }
    // An item without content opens what it does have; the centre and ends can always be opened.
    const opens = node.item?.hasBody || node.key === ROOT_KEY || !node.expandable;
    if (node.item && opens && renderOpen) open(node.key, node.item.id);
    else toggle(node.key);
  };

  const renderNode = (node: MapNode) => {
    const isRoot = node.key === ROOT_KEY;
    const style: React.CSSProperties = {
      transform: `translate(${node.x}px, ${node.y}px)`,
      width: node.width,
    };
    if (renderOpen && openItems.some((c) => c.key === node.key)) {
      return (
        <div key={node.key} className="kg-node kg-node--open" style={style}>
          {renderOpen(node, {
            onHeight: (height, width) => setReaderSize(node.key, height, width),
            onClose: () => close(node.key),
          })}
        </div>
      );
    }
    const ownerId = node.branch?.ownerId;
    const owners = (node.item && parents.get(node.item.id)) || [];
    const badge = node.item?.badge;
    // Only where the item is listed as one below; a related one is not at home here anyway.
    const elsewhere = owners.some((c) => c.id === ownerId) ? owners.filter((c) => c.id !== ownerId) : [];
    const caret = (
      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
        <polygon points={CARETS[node.expanded ? OPPOSITE[node.side] : node.side]} />
      </svg>
    );
    return (
      <div
        key={node.key}
        className={`kg-node ${node.item ? "kg-node--card" : "kg-node--branch"} ${
          isRoot ? "kg-node--root" : ""
        } ${node.isParent ? "kg-node--parent" : ""} ${node.key === held?.key ? "is-held" : ""} ${
          badge ? `kg-node--${badge.tone}` : ""
        }`}
        style={{ ...style, height: node.height }}
        data-kg-node={node.title}
        data-kg-key={node.key}
      >
        {node.item && node.expandable && !isRoot && (
          <button
            type="button"
            className="kg-node-caret"
            aria-expanded={node.expanded}
            aria-label={t(
              node.isParent
                ? node.expanded
                  ? "map.collapseParents"
                  : "map.expandParents"
                : node.expanded
                  ? "map.collapse"
                  : "map.expand",
              { title: node.title }
            )}
            onClick={() => toggle(node.key)}
          >
            {caret}
          </button>
        )}
        <button
          type="button"
          className="kg-node-name"
          title={node.title}
          aria-expanded={node.item ? undefined : node.expanded}
          onClick={() => activate(node)}
        >
          {!node.item && caret}
          <span className="kg-node-text">
            <span className="kg-node-title">{node.title}</span>
            {(badge || elsewhere.length > 0) && (
              <small>
                {badge && <span className="kg-node-badge">{badge.text}</span>}
                {badge && elsewhere.length > 0 && " · "}
                {elsewhere.length > 0 &&
                  t("map.alsoIn", { places: elsewhere.map((c) => c.title).join("、") })}
              </small>
            )}
          </span>
          {node.item?.mark}
          {node.item?.hasBody && (isRoot || node.expandable) && (
            <svg
              className="kg-node-text-mark"
              viewBox="0 0 16 16"
              width="14"
              height="14"
              stroke="currentColor"
              strokeWidth="1.8"
              aria-hidden="true"
            >
              <path d="M2 4h12M2 8h12M2 12h7" />
            </svg>
          )}
        </button>
        {node.item && !isRoot && (
          <button
            type="button"
            className="kg-node-enter"
            aria-label={t("map.enter", { title: node.title })}
            title={t("map.enter", { title: node.title })}
            onClick={() => node.item && onEnter(node.item.id)}
          >
            <svg viewBox="0 0 16 16" width="14" height="14" stroke="currentColor" fill="none" strokeWidth="1.8" aria-hidden="true">
              <path d="M6 3h7v7M13 3 4 12" />
            </svg>
          </button>
        )}
        {menuFor && (node.item || node.branch) && (
          <ItemMenu
            className="kg-node-menu"
            label={t("map.manage", { title: node.title })}
            items={menuFor(node)}
            onDrag={isRoot || !onPin ? undefined : (start) => startNodeDrag(node, start)}
            // Whatever is changed from the menu, this node stays where it is.
            onOpen={() => {
              nextMoveRef.current = { kind: "keep", key: node.key };
            }}
          />
        )}
      </div>
    );
  };

  return (
    <div
      ref={canvasRef}
      className={`kg-canvas ${dragging ? "is-dragging" : ""} ${held ? "is-arranging" : ""}`}
      onPointerDown={startPan}
      // Tabbing to an item outside the canvas must not scroll it; the view moves instead.
      onScroll={(e) => {
        e.currentTarget.scrollLeft = 0;
        e.currentTarget.scrollTop = 0;
      }}
      onFocus={(e) => {
        const key = (e.target as Element).closest<HTMLElement>("[data-kg-key]")?.dataset.kgKey;
        const node = key ? layout.nodes.get(key) : undefined;
        if (node && e.target.matches(":focus-visible")) {
          setView((v) => reveal(v, node, canvasSize(), autoZoomRef.current));
        }
      }}
    >
      <div
        className="kg-world"
        style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }}
      >
        <svg className="kg-links" width="1" height="1" aria-hidden="true">
          {nodes.flatMap((parent) =>
            parent.children.map((child) => {
              const d = linkPath(parent, child);
              // `d` as a CSS property lets the line move together with its nodes.
              return (
                <path key={child.key} d={d} style={{ d: `path("${d}")` } as React.CSSProperties} />
              );
            })
          )}
        </svg>
        {nodes.map(renderNode)}
      </div>
      <div className="kg-zoom">
        <button
          type="button"
          role="switch"
          aria-checked={autoZoom}
          title={t("map.autoZoomHint")}
          onClick={changeAutoZoom}
        >
          <span className="kg-switch" aria-hidden="true" />
          {t("map.autoZoom")}
        </button>
        <button type="button" aria-label={t("map.zoomOut")} onClick={() => zoomFromCenter(1 / BUTTON_ZOOM)}>
          −
        </button>
        <button type="button" aria-label={t("map.zoomIn")} onClick={() => zoomFromCenter(BUTTON_ZOOM)}>
          +
        </button>
        <button type="button" onClick={fitAll}>
          {t("map.fitAll")}
        </button>
        {onResetPins && Object.keys(pins).length > 0 && (
          <button type="button" onClick={onResetPins}>
            {t("map.resetPins")}
          </button>
        )}
      </div>
      {held && onTrash && (
        <div ref={trashRef} className={`kg-trash ${held.overTrash ? "is-over" : ""}`}>
          <svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7" />
          </svg>
          {t("map.trash")}
        </div>
      )}
    </div>
  );
};
