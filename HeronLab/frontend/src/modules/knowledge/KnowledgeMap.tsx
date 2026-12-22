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
import { CardReader } from "./CardReader";
import {
  boundsOf,
  layoutMap,
  linkPath,
  type MapNode,
  NODE_HEIGHT,
  type OpenReader,
  type Rect,
  ROOT_KEY,
  subtreeOf,
} from "./mapLayout";
import { fitRect, keepInPlace, reveal, type Viewport, zoomAt } from "./viewport";

const DRAG_THRESHOLD = 5;
const OVERVIEW_SCALE = 1.1;
const READING_SCALE = 1.3;
const BUTTON_ZOOM = 1.25;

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
  openCard: OpenCard | null;
  onToggle: (key: string) => void;
  onEnter: (cardId: string) => void;
  onOpen: (key: string, cardId: string) => void;
  onClose: () => void;
  onSaving: (done: Promise<void>) => void;
  onSaved: (cardId: string, body: string) => void;
  onSaveFailed: (cardId: string, body: string, message: string) => void;
}

/** What the view should do once the next layout is known. */
type NextMove = { kind: "fit" } | { kind: "reveal"; key: string; before: Rect };

export const KnowledgeMap: React.FC<KnowledgeMapProps> = ({
  cards,
  centerId,
  expanded,
  openCard,
  onToggle,
  onEnter,
  onOpen,
  onClose,
  onSaving,
  onSaved,
  onSaveFailed,
}) => {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<Viewport>({ x: 0, y: 0, scale: 1 });
  const [dragging, setDragging] = useState(false);
  const [readerHeight, setReaderHeight] = useState(NODE_HEIGHT);
  const nextMoveRef = useRef<NextMove | null>({ kind: "fit" });

  const openKey = openCard?.key;
  const reader = useMemo<OpenReader | null>(
    () => (openKey ? { key: openKey, height: readerHeight } : null),
    [openKey, readerHeight]
  );
  const layout = useMemo(
    () => layoutMap(cards, centerId, expanded, reader, t("knowledge.appearsIn")),
    [cards, centerId, expanded, reader, t]
  );

  const canvasSize = () => ({
    width: canvasRef.current?.clientWidth || 1,
    height: canvasRef.current?.clientHeight || 1,
  });

  useLayoutEffect(() => {
    nextMoveRef.current = { kind: "fit" };
  }, [centerId]);

  useLayoutEffect(() => {
    if (!layout) return;
    const openNode = openKey ? layout.nodes.get(openKey) : undefined;
    if (openNode) {
      nextMoveRef.current = null;
      setView(fitRect(openNode, canvasSize(), READING_SCALE));
      return;
    }
    const move = nextMoveRef.current;
    nextMoveRef.current = null;
    if (move?.kind === "fit") {
      setView(fitRect(boundsOf(layout.nodes.values()), canvasSize(), OVERVIEW_SCALE));
    } else if (move?.kind === "reveal") {
      const node = layout.nodes.get(move.key);
      if (!node) return;
      const area = boundsOf(subtreeOf(node));
      setView((v) => reveal(keepInPlace(v, move.before, node), area, canvasSize()));
    }
  }, [layout, openKey]);

  const planReveal = (key: string) => {
    const node = layout?.nodes.get(key);
    if (node) nextMoveRef.current = { kind: "reveal", key, before: { ...node } };
  };

  const close = () => {
    if (openKey === ROOT_KEY) nextMoveRef.current = { kind: "fit" };
    else if (openKey) planReveal(openKey);
    onClose();
  };

  const fitAll = () => {
    if (!layout) return;
    if (openKey) {
      nextMoveRef.current = { kind: "fit" };
      onClose();
    } else {
      setView(fitRect(boundsOf(layout.nodes.values()), canvasSize(), OVERVIEW_SCALE));
    }
  };

  const zoomFromCenter = (factor: number) => {
    const { width, height } = canvasSize();
    setView((v) => zoomAt(v, factor, width / 2, height / 2));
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
      setView((v) => zoomAt(v, factor, e.clientX - box.left, e.clientY - box.top));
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
      setView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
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

  const handleReaderHeight = useCallback((height: number) => setReaderHeight(height), []);

  if (!layout) return null;
  const nodes = [...layout.nodes.values()];

  const activate = (node: MapNode) => {
    if (!node.card) {
      planReveal(node.key);
      onToggle(node.key);
    } else if (node.key !== ROOT_KEY && node.card.branches.length > 0) {
      onEnter(node.card.id);
    } else {
      onOpen(node.key, node.card.id);
    }
  };

  const renderNode = (node: MapNode) => {
    const isRoot = node.key === ROOT_KEY;
    const style: React.CSSProperties = {
      transform: `translate(${node.x}px, ${node.y}px)`,
      width: node.width,
    };
    if (openCard && node.key === openKey) {
      return (
        <div key={node.key} className="kg-node kg-node--open" style={style}>
          <CardReader
            key={openCard.key + openCard.cardId}
            cardId={openCard.cardId}
            title={node.title}
            savedBody={openCard.body}
            draft={openCard.draft}
            onEnter={isRoot ? undefined : () => onEnter(openCard.cardId)}
            onClose={close}
            onHeightChange={handleReaderHeight}
            onSaving={onSaving}
            onSaved={(body) => onSaved(openCard.cardId, body)}
            onSaveFailed={(body, message) => onSaveFailed(openCard.cardId, body, message)}
          />
        </div>
      );
    }
    const caret = (
      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
        <polygon points={node.expanded ? "4,7 20,7 12,18" : "8,4 19,12 8,20"} />
      </svg>
    );
    return (
      <div
        key={node.key}
        className={`kg-node ${node.card ? "kg-node--card" : "kg-node--branch"} ${
          isRoot ? "kg-node--root" : ""
        }`}
        style={{ ...style, height: node.height }}
        data-kg-node={node.title}
        data-kg-key={node.key}
      >
        {node.card && node.expandable && !isRoot && (
          <button
            type="button"
            className="kg-node-caret"
            aria-expanded={node.expanded}
            aria-label={t(node.expanded ? "knowledge.collapse" : "knowledge.expand", {
              title: node.title,
            })}
            onClick={() => {
              planReveal(node.key);
              onToggle(node.key);
            }}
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
          <span>{node.title}</span>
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
      </div>
    );
  };

  return (
    <div
      ref={canvasRef}
      className={`kg-canvas ${dragging ? "is-dragging" : ""}`}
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
          setView((v) => reveal(v, node, canvasSize()));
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
        <button type="button" aria-label={t("knowledge.zoomOut")} onClick={() => zoomFromCenter(1 / BUTTON_ZOOM)}>
          −
        </button>
        <button type="button" aria-label={t("knowledge.zoomIn")} onClick={() => zoomFromCenter(BUTTON_ZOOM)}>
          +
        </button>
        <button type="button" onClick={fitAll}>
          {t("knowledge.fitAll")}
        </button>
      </div>
    </div>
  );
};
