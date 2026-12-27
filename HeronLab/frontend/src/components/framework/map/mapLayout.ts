import type { MapItem } from "./types";

export const NODE_WIDTH = 224;
export const NODE_HEIGHT = 44;
/** A node with a second line. */
const BADGED_HEIGHT = 58;
export const READER_WIDTH = 560;
/** Space between a node and the next level, and between neighbours on one level. */
const LEVEL_GAP = { across: 56, down: 44 };
const SIBLING_GAP = { across: 14, down: 20 };

/** Branch listing the items that link to the centre item without being above it. */
const LINKED_FROM = "linked-from";
const PARENTS = "parents";
export const ROOT_KEY = "root";

/** The direction in which a part of the map grows away from the centre. */
export type Side = "right" | "left" | "down" | "up";
export type RelatedDisplayMode = "auto" | "direct" | "branch";

export interface MapLayoutOptions {
  relatedDisplayMode?: RelatedDisplayMode;
  relatedCollapseThreshold?: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** The box of an open item; without a width it is ``READER_WIDTH``. */
export interface ReaderSize {
  height: number;
  width?: number;
}

export interface MapNode extends Rect {
  /** Path from the centre, because one item can be shown in several places. */
  key: string;
  title: string;
  side: Side;
  /** Missing on branch nodes. */
  item?: MapItem;
  /** The branch shown by this node, or the branch that lists this item. */
  branch?: { id: string; ownerId: string; kind: "child" | "related" };
  /** Kind of link connecting this node to its parent. */
  linkKind: "child" | "related";
  /** True for a branch node that currently holds no items. */
  emptyBranch?: boolean;
  /** True for an item linked directly to the centre card with a dashed line. */
  isDirectRelated?: boolean;
  /** An item above the centre; expanding it shows the items above it in turn. */
  isParent: boolean;
  /** For an item above: the item below it on the map. */
  lowerId?: string;
  expandable: boolean;
  expanded: boolean;
  /** Where the user dragged the node; missing when it is placed automatically. */
  pin?: Pin;
  parent?: MapNode;
  children: MapNode[];
}

/**
 * The distance between the centres of a node and the node it hangs on, both at normal size.
 * It is relative, so a dragged node follows when the rest of the map moves.
 */
export type Pin = readonly [number, number, Side];

type ShownBranch = Pick<MapItem["branches"][number], "id" | "title" | "kind" | "itemIds">;

export interface MapLayout {
  nodes: Map<string, MapNode>;
  root: MapNode;
}

/** For every item, the items whose branches of one kind list it. */
export function listedBy(items: Iterable<MapItem>, kind: "child" | "related"): Map<string, MapItem[]> {
  const result = new Map<string, MapItem[]>();
  for (const item of items) {
    const targets = item.branches.filter((b) => b.kind === kind).flatMap((b) => b.itemIds);
    for (const id of new Set(targets)) {
      const owners = result.get(id);
      if (owners) owners.push(item);
      else result.set(id, [item]);
    }
  }
  return result;
}

/** Whether one item is another one or any number of levels above it. */
export function isAbove(items: Map<string, MapItem>, upperId: string, lowerId: string): boolean {
  const below = new Set([upperId]);
  for (const id of below) {
    for (const b of items.get(id)?.branches || []) {
      if (b.kind === "child") b.itemIds.forEach((c) => below.add(c));
    }
  }
  return below.has(lowerId);
}

const isAcross = (side: Side) => side === "right" || side === "left";

export function isSideOnlyPin(pin?: Pin): boolean {
  return Boolean(pin && pin[0] === 0 && pin[1] === 0);
}

/** Places the centre item, its parents above it and its branches around it. */
export function layoutMap(
  items: Map<string, MapItem>,
  centerId: string,
  expanded: Set<string>,
  /** Sizes of the items whose content is open, by node key. */
  readers: ReadonlyMap<string, ReaderSize>,
  pins: Readonly<Record<string, Pin>>,
  linkedFromTitle: string,
  options?: MapLayoutOptions
): MapLayout | null {
  const center = items.get(centerId);
  if (!center) return null;
  const relatedDisplayMode = options?.relatedDisplayMode ?? "auto";
  const relatedCollapseThreshold = options?.relatedCollapseThreshold ?? 6;
  const nodes = new Map<string, MapNode>();
  const parentsOf = listedBy(items.values(), "child");

  const makeNode = (
    key: string,
    title: string,
    autoSide: Side,
    expandable: boolean,
    item?: MapItem,
    isParent = false,
    allowUp = true
  ): MapNode => {
    const reader = readers.get(key);
    const rawPin = pins[key];
    // What hangs on a dragged node grows away from the centre on its new side.
    const pinSide = rawPin ? (!allowUp && rawPin[2] === "up" ? autoSide : rawPin[2]) : autoSide;
    const pin = isSideOnlyPin(rawPin) ? undefined : rawPin && pinSide !== rawPin[2] ? ([rawPin[0], rawPin[1], pinSide] as Pin) : rawPin;
    const node: MapNode = {
      key,
      title,
      side: pinSide,
      item,
      linkKind: "child",
      isParent,
      pin,
      expandable,
      expanded: expanded.has(key),
      children: [],
      x: 0,
      y: 0,
      width: reader ? (reader.width ?? READER_WIDTH) : NODE_WIDTH,
      height: reader?.height ?? (item?.badge || item?.eyebrow ? BADGED_HEIGHT : NODE_HEIGHT),
    };
    nodes.set(key, node);
    return node;
  };

  const makeBranch = (
    parentKey: string,
    ownerId: string,
    { id, title, kind, itemIds }: ShownBranch,
    side: Side,
    isRootBranch = false
  ) => {
    const node = makeNode(`${parentKey}/${id}`, title, side, true, undefined, false, !isRootBranch);
    node.linkKind = kind;
    if (id !== LINKED_FROM) {
      node.branch = { id, ownerId, kind };
      node.emptyBranch = itemIds.length === 0;
    }
    if (node.expanded) {
      for (const itemId of itemIds) {
        const item = items.get(itemId);
        if (!item) continue;
        const child = makeItem(`${node.key}/${itemId}`, item, node.side);
        child.branch = node.branch;
        child.linkKind = kind;
        node.children.push(child);
      }
    }
    return node;
  };

  const makeItem = (key: string, item: MapItem, side: Side): MapNode => {
    const node = makeNode(key, item.title, side, item.branches.length > 0, item);
    if (node.expanded) {
      node.children = item.branches.map((b) => makeBranch(key, item.id, b, node.side));
    }
    return node;
  };

  const makeDirectRelated = (item: MapItem, side: Side): MapNode => {
    const key = `${ROOT_KEY}/related/${item.id}`;
    const node = makeNode(key, item.title, side, item.branches.length > 0, item, false, false);
    node.linkKind = "related";
    node.isDirectRelated = true;
    if (node.expanded) {
      node.children = item.branches.map((b) => makeBranch(key, item.id, b, node.side));
    }
    return node;
  };

  const makeParent = (key: string, item: MapItem, lowerId: string, side: Side): MapNode => {
    const above = parentsOf.get(item.id) || [];
    const node = makeNode(key, item.title, side, above.length > 0, item, true);
    node.lowerId = lowerId;
    if (node.expanded) node.children = above.map((c) => makeParent(`${key}/${c.id}`, c, item.id, node.side));
    return node;
  };

  const root = makeNode(ROOT_KEY, center.title, "right", false, center);
  root.expanded = true;
  const parents = (parentsOf.get(centerId) || []).filter((c) => c.id !== centerId);
  root.children = parents.map((c) => makeParent(`${ROOT_KEY}/${PARENTS}/${c.id}`, c, centerId, "up"));

  const childBranches = center.branches.filter((b) => b.kind === "child");
  const relatedBranches = center.branches.filter((b) => b.kind === "related");
  const emptyRelatedBranches = relatedBranches.filter((b) => b.itemIds.length === 0);
  const incomingRelated = listedBy(items.values(), "related").get(centerId) || [];

  const outgoingRelatedIds = new Set<string>();
  const allRelatedIds: string[] = [];
  const relatedSeen = new Set<string>([centerId]);

  for (const b of relatedBranches) {
    for (const id of b.itemIds) {
      if (!items.has(id) || id === centerId) continue;
      outgoingRelatedIds.add(id);
      if (!relatedSeen.has(id)) {
        relatedSeen.add(id);
        allRelatedIds.push(id);
      }
    }
  }
  for (const c of incomingRelated) {
    if (!items.has(c.id) || relatedSeen.has(c.id)) continue;
    relatedSeen.add(c.id);
    allRelatedIds.push(c.id);
  }

  const useDirectRelated =
    relatedDisplayMode === "direct" ||
    (relatedDisplayMode === "auto" && allRelatedIds.length <= relatedCollapseThreshold);

  // Top side is reserved for parent cards; branches and direct related nodes only live on right, left, and down.
  const sides: Side[] = ["right", "left", "down"];
  if (useDirectRelated) {
    const rootChildren: MapNode[] = [];
    const branchList: ShownBranch[] = [...childBranches, ...emptyRelatedBranches];
    let idx = 0;
    for (const b of branchList) {
      rootChildren.push(makeBranch(ROOT_KEY, centerId, b, sides[idx % sides.length], true));
      idx += 1;
    }
    for (const id of allRelatedIds) {
      const relItem = items.get(id);
      if (!relItem) continue;
      rootChildren.push(makeDirectRelated(relItem, sides[idx % sides.length]));
      idx += 1;
    }
    root.children.push(...rootChildren);
  } else {
    const branches: ShownBranch[] = [...center.branches];
    const extraIncoming = incomingRelated.filter((c) => c.id !== centerId && !outgoingRelatedIds.has(c.id));
    if (extraIncoming.length > 0) {
      branches.push({
        id: LINKED_FROM,
        title: linkedFromTitle,
        kind: "related",
        itemIds: extraIncoming.map((c) => c.id),
      });
    }
    branches.forEach((b, i) => {
      root.children.push(makeBranch(ROOT_KEY, centerId, b, sides[i % sides.length], true));
    });
  }

  placeAround(root);
  return { nodes, root };
}

/** Moves a pin. The node changes sides only when it no longer is on the side it was on. */
export function movePin([x, y, side]: Pin, byX: number, byY: number, allowUp = true): Pin {
  const dx = x + byX;
  const dy = y + byY;
  const stays = {
    right: dx >= NODE_WIDTH,
    left: dx <= -NODE_WIDTH,
    down: dy >= NODE_HEIGHT,
    up: allowUp && dy <= -NODE_HEIGHT,
  };
  const nextSide = stays[side] ? side : sideOf(dx, dy, allowUp);
  return [dx, dy, nextSide];
}

function sideOf(dx: number, dy: number, allowUp = true): Side {
  if (Math.abs(dx) >= NODE_WIDTH) return dx > 0 ? "right" : "left";
  if (!allowUp && dy <= 0) return dx >= 0 ? "right" : "left";
  return dy > 0 ? "down" : "up";
}

const middleX = (n: Rect) => n.x + n.width / 2;
const middleY = (n: Rect) => n.y + n.height / 2;

const baseHeight = (node: MapNode): number =>
  node.item?.badge || node.item?.eyebrow ? BADGED_HEIGHT : NODE_HEIGHT;

/** Puts a dragged node at its place. The gap is kept when one of the two is open and larger. */
function placePinned(node: MapNode, parent: MapNode, [dx, dy]: Pin) {
  node.x = middleX(parent) + dx - node.width / 2;
  node.y = middleY(parent) + dy - node.height / 2;
  const parentBaseH = baseHeight(parent);
  if (node.side === "right") node.x = parent.x + parent.width + dx - NODE_WIDTH;
  if (node.side === "left") node.x = parent.x + dx + NODE_WIDTH - node.width;
  if (node.side === "down") node.y = parent.y + parent.height + dy - parentBaseH;
  if (node.side === "up") node.y = parent.y + dy + parentBaseH - node.height;
}

/** The pin that would hold a node of normal size where it is now. */
export function pinOf(node: MapNode, parent: MapNode): Pin {
  const dx = middleX(node) - middleX(parent);
  const dy = middleY(node) - middleY(parent);
  const parentBaseH = baseHeight(parent);
  switch (node.side) {
    case "right":
      return [node.x - parent.x - parent.width + NODE_WIDTH, dy, "right"];
    case "left":
      return [node.x + node.width - parent.x - NODE_WIDTH, dy, "left"];
    case "down":
      return [dx, node.y - parent.y - parent.height + parentBaseH, "down"];
    case "up":
      return [dx, node.y + node.height - parent.y - parentBaseH, "up"];
  }
}

function placeAround(root: MapNode) {
  // Siblings line up across the direction of growth: in a column beside, in a row above or below.
  const lineUp = (list: MapNode[], side: Side) => {
    const gap = isAcross(side) ? SIBLING_GAP.across : SIBLING_GAP.down;
    return list.reduce((sum, n, i) => sum + breadth(n, side) + (i > 0 ? gap : 0), 0);
  };
  // A dragged node leaves its slot free, so that dragging one does not move its siblings.
  const breadth = (node: MapNode, side: Side): number => {
    if (node.pin) return isAcross(side) ? baseHeight(node) : NODE_WIDTH;
    return Math.max(isAcross(side) ? node.height : node.width, lineUp(node.children, side));
  };

  /** `edge` is the side facing the centre, `middle` the centre of the line of siblings. */
  const place = (list: MapNode[], parent: MapNode, side: Side, edge: number, middle: number) => {
    let start = middle - lineUp(list, side) / 2;
    for (const node of list) {
      node.parent = parent;
      const own = breadth(node, side);
      const center = start + own / 2;
      if (node.pin) {
        placePinned(node, parent, node.pin);
      } else if (isAcross(side)) {
        node.x = side === "right" ? edge : edge - node.width;
        node.y = center - node.height / 2;
      } else {
        node.x = center - node.width / 2;
        node.y = side === "down" ? edge : edge - node.height;
      }
      place(
        node.children,
        node,
        node.side,
        outerEdge(node, node.side),
        isAcross(node.side) ? middleY(node) : middleX(node)
      );
      start += own + (isAcross(side) ? SIBLING_GAP.across : SIBLING_GAP.down);
    }
  };
  const outerEdge = (node: MapNode, side: Side) => {
    if (side === "right") return node.x + node.width + LEVEL_GAP.across;
    if (side === "left") return node.x - LEVEL_GAP.across;
    return side === "down" ? node.y + node.height + LEVEL_GAP.down : node.y - LEVEL_GAP.down;
  };

  root.x = -NODE_WIDTH / 2;
  root.y = -root.height / 2;
  const on = (side: Side) => root.children.filter((n) => n.side === side && !n.pin);
  for (const side of ["right", "left", "down", "up"] as const) {
    place(on(side), root, side, outerEdge(root, side), 0);
  }
  for (const node of root.children) {
    if (node.pin) place([node], root, node.side, 0, 0);
  }

  // Tall columns at the sides push the rows above and below them further out.
  const automatic = (node: MapNode): MapNode[] =>
    node.pin ? [] : [node, ...node.children.flatMap(automatic)];
  const beside = [...on("right"), ...on("left")].flatMap(automatic);
  for (const side of ["down", "up"] as const) {
    const block = on(side);
    if (block.length === 0) continue;
    const box = boundsOf(block.flatMap(automatic));
    const near = beside.filter(
      (n) =>
        n.x < box.x + box.width + SIBLING_GAP.down && n.x + n.width > box.x - SIBLING_GAP.down
    );
    if (near.length === 0) continue;
    const limit = boundsOf(near);
    const push =
      side === "down"
        ? Math.max(0, limit.y + limit.height + LEVEL_GAP.down - box.y)
        : Math.min(0, limit.y - LEVEL_GAP.down - (box.y + box.height));
    for (const node of block.flatMap(subtreeOf)) node.y += push;
  }
}

/**
 * A line that turns just before the child, so long lines stay clear of other nodes.
 * To a dragged child it turns halfway, because the child can be anywhere.
 */
export function linkPath(parent: MapNode, child: MapNode): string {
  if (isAcross(child.side)) {
    const toRight = child.side === "right";
    const x1 = toRight ? parent.x + parent.width : parent.x;
    const x2 = toRight ? child.x : child.x + child.width;
    const y1 = parent.y + parent.height / 2;
    const y2 = child.y + child.height / 2;
    const turn = child.pin ? (x1 + x2) / 2 : x2 + (toRight ? -1 : 1) * (LEVEL_GAP.across / 2);
    return `M ${x1} ${y1} L ${turn} ${y1} L ${turn} ${y2} L ${x2} ${y2}`;
  }
  const down = child.side === "down";
  const y1 = down ? parent.y + parent.height : parent.y;
  const y2 = down ? child.y : child.y + child.height;
  const x1 = parent.x + parent.width / 2;
  const x2 = child.x + child.width / 2;
  const turn = child.pin ? (y1 + y2) / 2 : y2 + (down ? -1 : 1) * (LEVEL_GAP.down / 2);
  return `M ${x1} ${y1} L ${x1} ${turn} L ${x2} ${turn} L ${x2} ${y2}`;
}

export function boundsOf(nodes: Iterable<Rect>): Rect {
  let left = Infinity;
  let top = Infinity;
  let right = -Infinity;
  let bottom = -Infinity;
  for (const n of nodes) {
    left = Math.min(left, n.x);
    top = Math.min(top, n.y);
    right = Math.max(right, n.x + n.width);
    bottom = Math.max(bottom, n.y + n.height);
  }
  return { x: left, y: top, width: right - left, height: bottom - top };
}

export function subtreeOf(node: MapNode): MapNode[] {
  return [node, ...node.children.flatMap(subtreeOf)];
}
