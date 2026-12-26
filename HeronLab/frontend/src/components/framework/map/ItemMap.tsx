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
  isAbove,
  layoutMap,
  linkPath,
  listedBy,
  type MapLayout,
  type MapNode,
  movePin,
  NODE_HEIGHT,
  NODE_WIDTH,
  type Pin,
  pinOf,
  READER_WIDTH,
  type ReaderSize,
  type Rect,
  ROOT_KEY,
  type Side,
  subtreeOf,
} from "./mapLayout";
import { MAP_DRAG_EVENT, type MapDragDetail } from "./useItemDrag";
import type { MapItem, MapLabels } from "./types";
import { centerRect, fitRect, keepInPlace, reveal, type Viewport, zoomAt } from "./viewport";
import "./map.css";

const DRAG_THRESHOLD = 5;
const OVERVIEW_SCALE = 1.1;
const READING_SCALE = 1.3;
const BUTTON_ZOOM = 1.25;
const BADGED_HEIGHT = 58;

const CARETS: Record<Side, string> = {
  right: "8,4 19,12 8,20",
  left: "16,4 5,12 16,20",
  down: "4,8 20,8 12,19",
  up: "4,16 20,16 12,5",
};
const OPPOSITE: Record<Side, Side> = { right: "left", left: "right", down: "up", up: "down" };
const NO_OPEN: OpenItem[] = [];
const NO_PINS: Readonly<Record<string, Pin>> = {};

export type PortSide = "top" | "right" | "bottom" | "left";
const PORT_SIDES: PortSide[] = ["top", "right", "bottom", "left"];

export interface CanvasBranchDrop {
  itemId: string;
  ownerId: string;
  branchId: string;
  branchKey: string;
}

export interface ItemConnectEvent {
  sourceId: string;
  targetId: string;
  sourceKey: string;
  targetKey: string;
  crossGroup: boolean;
  at: { x: number; y: number };
  dismissTemp: (key: string) => void;
}

interface FloatingItem {
  key: string;
  itemId: string;
  x: number;
  y: number;
}

interface ConnectingWire {
  sourceId: string;
  sourceKey: string;
  sourcePort: PortSide;
  startX: number;
  startY: number;
  curX: number;
  curY: number;
  targetId?: string;
  targetKey?: string;
  targetPort?: PortSide;
}

function portPoint(rect: Rect, port: PortSide): { x: number; y: number } {
  switch (port) {
    case "top":
      return { x: rect.x + rect.width / 2, y: rect.y };
    case "right":
      return { x: rect.x + rect.width, y: rect.y + rect.height / 2 };
    case "bottom":
      return { x: rect.x + rect.width / 2, y: rect.y + rect.height };
    case "left":
      return { x: rect.x, y: rect.y + rect.height / 2 };
  }
}

function nearestPort(rect: Rect, px: number, py: number): PortSide {
  let best: PortSide = "left";
  let bestDist = Infinity;
  for (const side of PORT_SIDES) {
    const pt = portPoint(rect, side);
    const d = Math.hypot(pt.x - px, pt.y - py);
    if (d < bestDist) {
      bestDist = d;
      best = side;
    }
  }
  return best;
}

function portNormal(port: PortSide): { x: number; y: number } {
  switch (port) {
    case "top":
      return { x: 0, y: -1 };
    case "right":
      return { x: 1, y: 0 };
    case "bottom":
      return { x: 0, y: 1 };
    case "left":
      return { x: -1, y: 0 };
  }
}

function connectCurvePath(
  sx: number,
  sy: number,
  sPort: PortSide,
  ex: number,
  ey: number,
  tPort?: PortSide
): string {
  const pull = Math.max(40, Math.hypot(ex - sx, ey - sy) * 0.35);
  const sn = portNormal(sPort);
  const c1x = sx + sn.x * pull;
  const c1y = sy + sn.y * pull;
  const tn = tPort ? portNormal(tPort) : { x: 0, y: 0 };
  const c2x = ex + tn.x * pull;
  const c2y = ey + tn.y * pull;
  return `M ${sx} ${sy} C ${c1x} ${c1y} ${c2x} ${c2y} ${ex} ${ey}`;
}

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
  onDropToBranch?: (drop: CanvasBranchDrop) => void;
  onConnect?: (event: ItemConnectEvent) => void;
  isCrossGroup?: (sourceId: string, targetId: string) => boolean;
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
  onDropToBranch,
  onConnect,
  isCrossGroup,
}) => {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<Viewport>({ x: 0, y: 0, scale: 1 });
  const viewRef = useRef(view);
  viewRef.current = view;
  const onDropToBranchRef = useRef(onDropToBranch);
  onDropToBranchRef.current = onDropToBranch;
  const onConnectRef = useRef(onConnect);
  onConnectRef.current = onConnect;
  const isCrossGroupRef = useRef(isCrossGroup);
  isCrossGroupRef.current = isCrossGroup;

  const [dragging, setDragging] = useState(false);
  const [readerSizes, setReaderSizes] = useState<ReadonlyMap<string, ReaderSize>>(new Map());
  const [floating, setFloating] = useState<FloatingItem[]>([]);
  const [dragHoverBranch, setDragHoverBranch] = useState<{ key: string; valid: boolean } | null>(null);
  const [blankDropOver, setBlankDropOver] = useState(false);
  const [connecting, setConnecting] = useState<ConnectingWire | null>(null);
  const tempDraggedRef = useRef(false);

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

  const floatingNodes = useMemo(() => {
    const out = new Map<string, MapNode>();
    for (const f of floating) {
      const item = items.get(f.itemId);
      if (!item) continue;
      const reader = readers.get(f.key);
      out.set(f.key, {
        key: f.key,
        title: item.title,
        side: "right",
        item,
        linkKind: "child",
        isParent: false,
        expandable: false,
        expanded: false,
        children: [],
        x: f.x,
        y: f.y,
        width: reader ? (reader.width ?? READER_WIDTH) : NODE_WIDTH,
        height: reader?.height ?? (item.badge || item.eyebrow ? BADGED_HEIGHT : NODE_HEIGHT),
      });
    }
    return out;
  }, [floating, items, readers]);
  const floatingNodesRef = useRef(floatingNodes);
  floatingNodesRef.current = floatingNodes;

  const dismissTemp = useCallback(
    (key: string) => {
      setFloating((list) => list.filter((f) => f.key !== key));
      onClose?.(key);
    },
    [onClose]
  );

  const canvasSize = () => ({
    width: canvasRef.current?.clientWidth || 1,
    height: canvasRef.current?.clientHeight || 1,
  });

  useLayoutEffect(() => {
    nextMoveRef.current = { kind: "start" };
    beforeOpenRef.current = null;
    setFloating([]);
    setDragHoverBranch(null);
    setBlankDropOver(false);
    setConnecting(null);
  }, [centerId]);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el || !onDropToBranch) return;
    const onMapDrag = (ev: Event) => {
      const detail = (ev as CustomEvent<MapDragDetail>).detail;
      if (detail.phase === "move") {
        setDragHoverBranch(
          detail.branchKey
            ? { key: detail.branchKey, valid: true }
            : detail.blockedBranchKey
              ? { key: detail.blockedBranchKey, valid: false }
              : null
        );
        setBlankDropOver(detail.overBlank);
      } else if (detail.phase === "end") {
        setDragHoverBranch(null);
        setBlankDropOver(false);
      } else if (detail.phase === "drop-branch") {
        setDragHoverBranch(null);
        setBlankDropOver(false);
        onDropToBranchRef.current?.({
          itemId: detail.itemId,
          ownerId: detail.ownerId,
          branchId: detail.branchId,
          branchKey: detail.branchKey,
        });
      } else if (detail.phase === "drop-blank") {
        setDragHoverBranch(null);
        setBlankDropOver(false);
        const box = el.getBoundingClientRect();
        const v = viewRef.current;
        const x = (detail.clientX - box.left - v.x) / v.scale - NODE_WIDTH / 2;
        const y = (detail.clientY - box.top - v.y) / v.scale - NODE_HEIGHT / 2;
        const key = `temp/${detail.itemId}`;
        setFloating((list) => {
          const rest = list.filter((f) => f.key !== key);
          return [...rest, { key, itemId: detail.itemId, x, y }];
        });
      }
    };
    el.addEventListener(MAP_DRAG_EVENT, onMapDrag);
    return () => el.removeEventListener(MAP_DRAG_EVENT, onMapDrag);
  }, [Boolean(onDropToBranch)]);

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
      setView(fitRect(boundsOf([...layout.nodes.values(), ...floatingNodesRef.current.values()]), size, OVERVIEW_SCALE));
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
    const lookupNode = (key: string) => layout.nodes.get(key) ?? floatingNodesRef.current.get(key);
    // The item that was just opened, or whose text just changed its height.
    const changed =
      [...openKeys].find((key) => !shown?.openKeys.has(key)) ??
      [...openKeys].find(
        (key) =>
          before(key)?.height !== layout.nodes.get(key)?.height ||
          before(key)?.width !== layout.nodes.get(key)?.width
      );
    const openNode = changed ? lookupNode(changed) : undefined;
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
      setView(fitRect(boundsOf([...layout.nodes.values(), ...floatingNodes.values()]), canvasSize(), OVERVIEW_SCALE));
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

  const startTempDrag = (f: FloatingItem, e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as Element).closest(".kg-port, .kg-temp-dismiss, .kg-node-enter")) {
      return;
    }
    e.stopPropagation();
    const { pointerId, clientX: startX, clientY: startY } = e;
    const origX = f.x;
    const origY = f.y;
    let moved = false;
    let hoverTarget: CanvasBranchDrop | null = null;
    nextMoveRef.current = null;
    beforeOpenRef.current = null;

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (!moved) {
        if (Math.hypot(ev.clientX - startX, ev.clientY - startY) < DRAG_THRESHOLD) return;
        moved = true;
        tempDraggedRef.current = true;
      }
      const scale = viewRef.current.scale;
      const nx = origX + (ev.clientX - startX) / scale;
      const ny = origY + (ev.clientY - startY) / scale;
      setFloating((list) => list.map((item) => (item.key === f.key ? { ...item, x: nx, y: ny } : item)));

      const hitList = document.elementsFromPoint(ev.clientX, ev.clientY);
      const branchEl = hitList
        .map((el) => el.closest<HTMLElement>("[data-canvas-branch][data-canvas-owner]"))
        .find(Boolean);
      hoverTarget = null;
      if (branchEl) {
        const branchId = branchEl.dataset.canvasBranch || "";
        const ownerId = branchEl.dataset.canvasOwner || "";
        const branchKind = branchEl.dataset.canvasBranchKind === "related" ? "related" : "child";
        const branchKey = branchEl.dataset.canvasKey || "";
        const alreadyIn =
          items.get(ownerId)?.branches.find((b) => b.id === branchId)?.itemIds.includes(f.itemId) ?? false;
        const valid =
          Boolean(branchId && ownerId && f.itemId !== ownerId && !alreadyIn) &&
          (branchKind === "related" || !isAbove(items, f.itemId, ownerId));
        if (valid) hoverTarget = { itemId: f.itemId, ownerId, branchId, branchKey };
        setDragHoverBranch({ key: branchKey, valid });
      } else {
        setDragHoverBranch(null);
      }
    };

    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      window.removeEventListener("keydown", onKey);
      setDragHoverBranch(null);
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const target = hoverTarget;
      finish();
      if (moved) {
        window.setTimeout(() => {
          tempDraggedRef.current = false;
        }, 0);
        if (target) {
          setFloating((list) => list.filter((item) => item.key !== f.key));
          onDropToBranchRef.current?.(target);
        }
      }
    };

    const onCancel = () => {
      finish();
      tempDraggedRef.current = false;
    };

    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        finish();
        tempDraggedRef.current = false;
        setFloating((list) => list.map((item) => (item.key === f.key ? { ...item, x: origX, y: origY } : item)));
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    window.addEventListener("keydown", onKey);
  };

  const startConnect = (node: MapNode, port: PortSide, e: React.PointerEvent<HTMLSpanElement>) => {
    if (e.button !== 0 || !node.item || !canvasRef.current) return;
    e.stopPropagation();
    e.preventDefault();
    const { pointerId } = e;
    const sourceId = node.item.id;
    const startPt = portPoint(node, port);
    const current: ConnectingWire = {
      sourceId,
      sourceKey: node.key,
      sourcePort: port,
      startX: startPt.x,
      startY: startPt.y,
      curX: startPt.x,
      curY: startPt.y,
    };
    setConnecting({ ...current });

    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId || !canvasRef.current) return;
      const box = canvasRef.current.getBoundingClientRect();
      const v = viewRef.current;
      const wx = (ev.clientX - box.left - v.x) / v.scale;
      const wy = (ev.clientY - box.top - v.y) / v.scale;

      const hitList = document.elementsFromPoint(ev.clientX, ev.clientY);
      const cardEl = hitList
        .map((el) => el.closest<HTMLElement>("[data-kg-card-id][data-kg-key]"))
        .find((el) => el && el.dataset.kgCardId !== sourceId);
      const targetId = cardEl?.dataset.kgCardId;
      const targetKey = cardEl?.dataset.kgKey;
      const targetNode = targetKey
        ? (shownRef.current?.layout.nodes.get(targetKey) ?? floatingNodesRef.current.get(targetKey))
        : undefined;

      if (targetId && targetKey && targetNode) {
        const tPort = nearestPort(targetNode, wx, wy);
        const snapped = portPoint(targetNode, tPort);
        current.targetId = targetId;
        current.targetKey = targetKey;
        current.targetPort = tPort;
        current.curX = snapped.x;
        current.curY = snapped.y;
      } else {
        current.targetId = undefined;
        current.targetKey = undefined;
        current.targetPort = undefined;
        current.curX = wx;
        current.curY = wy;
      }
      setConnecting({ ...current });
    };

    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", onKey);
      setConnecting(null);
    };

    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      const { targetId, targetKey } = current;
      finish();
      if (targetId && targetKey && targetId !== sourceId) {
        const crossGroup = Boolean(isCrossGroupRef.current?.(sourceId, targetId));
        onConnectRef.current?.({
          sourceId,
          targetId,
          sourceKey: node.key,
          targetKey,
          crossGroup,
          at: { x: ev.clientX, y: ev.clientY },
          dismissTemp,
        });
      }
    };

    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") finish();
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", onKey);
  };

  const renderPorts = (node: MapNode) => {
    if (!onConnect || !node.item) return null;
    return PORT_SIDES.map((side) => (
      <span
        key={side}
        className={`kg-port kg-port--${side} ${
          connecting?.targetKey === node.key && connecting.targetPort === side ? "is-snapped" : ""
        }`}
        data-kg-port={side}
        title={t("map.connectPort")}
        onPointerDown={(e) => startConnect(node, side, e)}
      />
    ));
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
    const isBranchRelated = !node.item && (node.branch?.kind === "related" || node.linkKind === "related");
    const hoverState = !node.item && dragHoverBranch?.key === node.key ? dragHoverBranch : null;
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
        } ${node.emptyBranch ? "kg-node--branch-empty" : ""} ${
          isBranchRelated ? "kg-node--branch-related" : ""
        } ${hoverState ? (hoverState.valid ? "is-drop-over" : "is-drop-blocked") : ""} ${
          connecting?.targetKey === node.key ? "is-connect-target" : ""
        }`}
        style={{ ...style, height: node.height }}
        data-kg-node={node.title}
        data-kg-key={node.key}
        data-kg-card-id={node.item?.id}
        data-canvas-branch={node.branch && !node.item ? node.branch.id : undefined}
        data-canvas-owner={node.branch && !node.item ? node.branch.ownerId : undefined}
        data-canvas-branch-kind={node.branch && !node.item ? node.branch.kind : undefined}
        data-canvas-key={node.branch && !node.item ? node.key : undefined}
        data-branch-kind={node.branch && !node.item ? node.branch.kind : undefined}
        data-empty={node.emptyBranch ? "true" : undefined}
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
            {node.item?.eyebrow && <small className="kg-node-eyebrow">{node.item.eyebrow}</small>}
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
          {node.emptyBranch && <span className="kg-branch-empty-tag">{t("map.emptyBranch")}</span>}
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
        {renderPorts(node)}
      </div>
    );
  };

  const renderFloating = (f: FloatingItem) => {
    const node = floatingNodes.get(f.key);
    if (!node || !node.item) return null;
    const item = node.item;
    const style: React.CSSProperties = {
      transform: `translate(${node.x}px, ${node.y}px)`,
      width: node.width,
    };
    if (renderOpen && openItems.some((c) => c.key === node.key)) {
      return (
        <div key={node.key} className="kg-node kg-node--open kg-node--temp-open" style={style}>
          {renderOpen(node, {
            onHeight: (height, width) => setReaderSize(node.key, height, width),
            onClose: () => close(node.key),
          })}
        </div>
      );
    }
    return (
      <div
        key={node.key}
        className={`kg-node kg-node--card kg-node--temp ${
          connecting?.targetKey === node.key ? "is-connect-target" : ""
        }`}
        style={{ ...style, height: node.height }}
        data-kg-temp="true"
        data-kg-node={node.title}
        data-kg-key={node.key}
        data-kg-card-id={item.id}
        onPointerDown={(e) => startTempDrag(f, e)}
      >
        <button
          type="button"
          className="kg-node-name"
          title={node.title}
          onClick={() => {
            if (tempDraggedRef.current) return;
            if (renderOpen) open(node.key, item.id);
            else onEnter(item.id);
          }}
        >
          <span className="kg-node-text">
            {item.eyebrow && <small className="kg-node-eyebrow">{item.eyebrow}</small>}
            <span className="kg-node-title">{node.title}</span>
          </span>
          {item.mark}
          {item.hasBody && (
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
        <button
          type="button"
          className="kg-node-enter"
          aria-label={t("map.enter", { title: node.title })}
          title={t("map.enter", { title: node.title })}
          onClick={() => onEnter(item.id)}
        >
          <svg viewBox="0 0 16 16" width="14" height="14" stroke="currentColor" fill="none" strokeWidth="1.8" aria-hidden="true">
            <path d="M6 3h7v7M13 3 4 12" />
          </svg>
        </button>
        <button
          type="button"
          className="kg-temp-dismiss"
          aria-label={t("map.dismissTemp", { title: node.title })}
          title={t("map.dismissTemp", { title: node.title })}
          onClick={() => dismissTemp(node.key)}
        >
          ×
        </button>
        {renderPorts(node)}
      </div>
    );
  };

  return (
    <div
      ref={canvasRef}
      className={`kg-canvas ${dragging ? "is-dragging" : ""} ${held ? "is-arranging" : ""} ${
        connecting ? "is-connecting" : ""
      } ${blankDropOver ? "is-blank-drop-over" : ""}`}
      data-map-canvas={onDropToBranch ? "true" : undefined}
      onPointerDown={startPan}
      // Tabbing to an item outside the canvas must not scroll it; the view moves instead.
      onScroll={(e) => {
        e.currentTarget.scrollLeft = 0;
        e.currentTarget.scrollTop = 0;
      }}
      onFocus={(e) => {
        const key = (e.target as Element).closest<HTMLElement>("[data-kg-key]")?.dataset.kgKey;
        const node = key ? (layout.nodes.get(key) ?? floatingNodes.get(key)) : undefined;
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
                <path
                  key={child.key}
                  className={child.linkKind === "related" ? "kg-link--related" : "kg-link--child"}
                  data-link-kind={child.linkKind}
                  d={d}
                  style={{ d: `path("${d}")` } as React.CSSProperties}
                />
              );
            })
          )}
        </svg>
        {nodes.map(renderNode)}
        {floating.map(renderFloating)}
        {connecting && (
          <svg className="kg-links kg-links--overlay" width="1" height="1" aria-hidden="true">
            <path
              className="kg-link--connecting"
              d={connectCurvePath(
                connecting.startX,
                connecting.startY,
                connecting.sourcePort,
                connecting.curX,
                connecting.curY,
                connecting.targetPort
              )}
            />
          </svg>
        )}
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
