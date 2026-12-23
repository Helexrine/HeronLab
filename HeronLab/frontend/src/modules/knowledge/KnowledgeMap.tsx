import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { KnowledgeCard } from "../../api";
import { useI18n } from "../../i18n";
import { ReviewMark } from "./ReviewMark";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { CardMenu } from "./CardMenu";
import { CardReader } from "./CardReader";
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
  ROOT_KEY,
  type Side,
  subtreeOf,
} from "./mapLayout";
import { centerRect, fitRect, keepInPlace, reveal, type Viewport, zoomAt } from "./viewport";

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

export interface OpenCard {
  key: string;
  cardId: string;
  body: string;
  draft?: string;
}

interface KnowledgeMapProps {
  cards: Map<string, KnowledgeCard>;
  centerId: string;
  expanded: Set<string>;
  openCards: OpenCard[];
  menuFor: (node: MapNode) => PageHeaderMenuItem[];
  /** Where nodes were dragged on this map. */
  pins: Readonly<Record<string, Pin>>;
  onPin: (key: string, pin: Pin) => void;
  onResetPins: () => void;
  onTrash: (node: MapNode) => void;
  onToggle: (key: string) => void;
  onEnter: (cardId: string) => void;
  onOpen: (key: string, cardId: string) => void;
  onClose: (key: string) => void;
  onCloseAll: () => void;
  onSaving: (cardId: string, done: Promise<void>) => void;
  onSaved: (cardId: string, body: string) => void;
  onSaveFailed: (cardId: string, body: string, message: string) => void;
  /** Extra buttons for the bar of an open card. */
  readerTools?: (card: KnowledgeCard) => React.ReactNode;
}

/** What the view should do once the next layout is known. */
type NextMove = { kind: "start" } | { kind: "fit" } | { kind: "back"; view: Viewport } | { kind: "keep"; key: string };

const AUTO_ZOOM_KEY = "heron.knowledge.autoZoom.v1";

function readAutoZoom(): boolean {
  try {
    return window.localStorage.getItem(AUTO_ZOOM_KEY) !== "off";
  } catch {
    return true;
  }
}

export const KnowledgeMap: React.FC<KnowledgeMapProps> = ({
  cards,
  centerId,
  expanded,
  openCards,
  menuFor,
  pins,
  onPin,
  onResetPins,
  onTrash,
  onToggle,
  onEnter,
  onOpen,
  onClose,
  onCloseAll,
  onSaving,
  onSaved,
  onSaveFailed,
  readerTools,
}) => {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<Viewport>({ x: 0, y: 0, scale: 1 });
  const [dragging, setDragging] = useState(false);
  const [readerHeights, setReaderHeights] = useState<ReadonlyMap<string, number>>(new Map());
  const [autoZoom, setAutoZoom] = useState(readAutoZoom);
  const autoZoomRef = useRef(autoZoom);
  const nextMoveRef = useRef<NextMove | null>({ kind: "start" });
  const shownRef = useRef<{ layout: MapLayout; openKeys: Set<string> } | null>(null);
  /** The view from before the card opened last, for going back to when it is closed. */
  const beforeOpenRef = useRef<{ key: string; view: Viewport } | null>(null);

  const readers = useMemo(
    () => new Map(openCards.map(({ key }) => [key, readerHeights.get(key) ?? NODE_HEIGHT])),
    [openCards, readerHeights]
  );
  const parents = useMemo(() => listedBy(cards.values(), "child"), [cards]);
  const [held, setHeld] = useState<{ key: string; pin: Pin; overTrash: boolean } | null>(null);
  const trashRef = useRef<HTMLDivElement | null>(null);
  const shownPins = useMemo(() => (held ? { ...pins, [held.key]: held.pin } : pins), [pins, held]);
  const layout = useMemo(
    () => layoutMap(cards, centerId, expanded, readers, shownPins, t("knowledge.linkedFrom")),
    [cards, centerId, expanded, readers, shownPins, t]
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
    // The card that was just opened, or whose text just changed its height.
    const changed =
      [...openKeys].find((key) => !shown?.openKeys.has(key)) ??
      [...openKeys].find((key) => before(key)?.height !== layout.nodes.get(key)?.height);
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

  const open = (key: string, cardId: string) => {
    beforeOpenRef.current = { key, view };
    onOpen(key, cardId);
  };

  const close = (key: string) => {
    // Without a move of the user's own in between, closing brings back the earlier view.
    const earlier = beforeOpenRef.current;
    nextMoveRef.current =
      earlier?.key === key ? { kind: "back", view: earlier.view } : { kind: "keep", key };
    beforeOpenRef.current = null;
    onClose(key);
  };

  /** A move made by the user, which closing a card must not undo. */
  const moveView = (change: (view: Viewport) => Viewport) => {
    beforeOpenRef.current = null;
    setView(change);
  };

  const fitAll = () => {
    if (!layout) return;
    beforeOpenRef.current = null;
    if (openCards.length > 0) {
      nextMoveRef.current = { kind: "fit" };
      onCloseAll();
    } else {
      setView(fitRect(boundsOf(layout.nodes.values()), canvasSize(), OVERVIEW_SCALE));
    }
  };

  const changeAutoZoom = () => {
    const next = !autoZoom;
    autoZoomRef.current = next;
    setAutoZoom(next);
    try {
      window.localStorage.setItem(AUTO_ZOOM_KEY, next ? "on" : "off");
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
        // From here on the canvas owns the pointer, so releasing it over a card is no click.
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
      if (current.overTrash) onTrash(node);
      else if (moved) onPin(node.key, current.pin);
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") finish();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", onKey);
  };

  const setReaderHeight = useCallback(
    (key: string, height: number) =>
      setReaderHeights((all) => (all.get(key) === height ? all : new Map(all).set(key, height))),
    []
  );

  if (!layout) return null;
  const nodes = [...layout.nodes.values()];

  const activate = (node: MapNode) => {
    // A card without text opens what it does have; the centre can always be written in.
    const hasText = node.card?.has_body || node.key === ROOT_KEY || !node.expandable;
    if (node.card && hasText) open(node.key, node.card.id);
    else toggle(node.key);
  };

  const renderNode = (node: MapNode) => {
    const isRoot = node.key === ROOT_KEY;
    const style: React.CSSProperties = {
      transform: `translate(${node.x}px, ${node.y}px)`,
      width: node.width,
    };
    const openCard = openCards.find((c) => c.key === node.key);
    if (openCard) {
      return (
        <div key={node.key} className="kg-node kg-node--open" style={style}>
          <CardReader
            key={openCard.key + openCard.cardId}
            cardId={openCard.cardId}
            title={node.title}
            savedBody={openCard.body}
            draft={openCard.draft}
            tools={node.card && readerTools?.(node.card)}
            onEnter={isRoot ? undefined : () => onEnter(openCard.cardId)}
            onClose={() => close(node.key)}
            onHeightChange={(height) => setReaderHeight(node.key, height)}
            onSaving={(done) => onSaving(openCard.cardId, done)}
            onSaved={(body) => onSaved(openCard.cardId, body)}
            onSaveFailed={(body, message) => onSaveFailed(openCard.cardId, body, message)}
          />
        </div>
      );
    }
    const ownerId = node.branch?.ownerId;
    const owners = (node.card && parents.get(node.card.id)) || [];
    // Only where the card is listed as one below; a related card is not at home here anyway.
    const elsewhere = owners.some((c) => c.id === ownerId) ? owners.filter((c) => c.id !== ownerId) : [];
    const caret = (
      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
        <polygon points={CARETS[node.expanded ? OPPOSITE[node.side] : node.side]} />
      </svg>
    );
    return (
      <div
        key={node.key}
        className={`kg-node ${node.card ? "kg-node--card" : "kg-node--branch"} ${
          isRoot ? "kg-node--root" : ""
        } ${node.isParent ? "kg-node--parent" : ""} ${node.key === held?.key ? "is-held" : ""}`}
        style={{ ...style, height: node.height }}
        data-kg-node={node.title}
        data-kg-key={node.key}
      >
        {node.card && node.expandable && !isRoot && (
          <button
            type="button"
            className="kg-node-caret"
            aria-expanded={node.expanded}
            aria-label={t(
              node.isParent
                ? node.expanded
                  ? "knowledge.collapseParents"
                  : "knowledge.expandParents"
                : node.expanded
                  ? "knowledge.collapse"
                  : "knowledge.expand",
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
          aria-expanded={node.card ? undefined : node.expanded}
          onClick={() => activate(node)}
        >
          {!node.card && caret}
          <span className="kg-node-text">
            <span className="kg-node-title">{node.title}</span>
            {elsewhere.length > 0 && (
              <small>{t("knowledge.alsoIn", { places: elsewhere.map((c) => c.title).join("、") })}</small>
            )}
          </span>
          {node.card?.review === "active" && <ReviewMark />}
          {node.card?.has_body && (isRoot || node.expandable) && (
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
        {node.card && !isRoot && (
          <button
            type="button"
            className="kg-node-enter"
            aria-label={t("knowledge.enterCard", { title: node.title })}
            title={t("knowledge.enterCard", { title: node.title })}
            onClick={() => node.card && onEnter(node.card.id)}
          >
            <svg viewBox="0 0 16 16" width="14" height="14" stroke="currentColor" fill="none" strokeWidth="1.8" aria-hidden="true">
              <path d="M6 3h7v7M13 3 4 12" />
            </svg>
          </button>
        )}
        {(node.card || node.branch) && (
          <CardMenu
            className="kg-node-menu"
            label={t("knowledge.manage", { title: node.title })}
            items={menuFor(node)}
            onDrag={isRoot ? undefined : (start) => startNodeDrag(node, start)}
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
      // Tabbing to a card outside the canvas must not scroll it; the view moves instead.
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
          title={t("knowledge.autoZoomHint")}
          onClick={changeAutoZoom}
        >
          <span className="kg-switch" aria-hidden="true" />
          {t("knowledge.autoZoom")}
        </button>
        <button type="button" aria-label={t("knowledge.zoomOut")} onClick={() => zoomFromCenter(1 / BUTTON_ZOOM)}>
          −
        </button>
        <button type="button" aria-label={t("knowledge.zoomIn")} onClick={() => zoomFromCenter(BUTTON_ZOOM)}>
          +
        </button>
        <button type="button" onClick={fitAll}>
          {t("knowledge.fitAll")}
        </button>
        {Object.keys(pins).length > 0 && (
          <button type="button" onClick={onResetPins}>
            {t("knowledge.resetPins")}
          </button>
        )}
      </div>
      {held && (
        <div ref={trashRef} className={`kg-trash ${held.overTrash ? "is-over" : ""}`}>
          <svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7" />
          </svg>
          {t("knowledge.trash")}
        </div>
      )}
    </div>
  );
};
