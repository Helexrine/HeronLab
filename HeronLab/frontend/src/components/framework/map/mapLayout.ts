import type { KnowledgeCard, KnowledgePin } from "../../../api";

export const NODE_WIDTH = 224;
export const NODE_HEIGHT = 44;
export const READER_WIDTH = 560;
/** Space between a node and the next level, and between neighbours on one level. */
const LEVEL_GAP = { across: 56, down: 44 };
const SIBLING_GAP = { across: 14, down: 20 };

/** Branch listing the cards that link to the centre card without being above it. */
const LINKED_FROM = "linked-from";
const PARENTS = "parents";
export const ROOT_KEY = "root";

/** The direction in which a part of the map grows away from the centre. */
export type Side = "right" | "left" | "down" | "up";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface MapNode extends Rect {
  /** Path from the centre, because one card can be shown in several places. */
  key: string;
  title: string;
  side: Side;
  /** Missing on branch nodes. */
  card?: KnowledgeCard;
  /** The branch shown by this node, or the branch that lists this card. */
  branch?: { id: string; ownerId: string };
  /** A card above the centre; expanding it shows the cards above it in turn. */
  isParent: boolean;
  /** For a card above: the card below it on the map. */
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
export type Pin = KnowledgePin;

type ShownBranch = Pick<KnowledgeCard["branches"][number], "id" | "title" | "card_ids">;

export interface MapLayout {
  nodes: Map<string, MapNode>;
  root: MapNode;
}

/** For every card, the cards whose branches of one kind list it. */
export function listedBy(
  cards: Iterable<KnowledgeCard>,
  kind: "child" | "related"
): Map<string, KnowledgeCard[]> {
  const result = new Map<string, KnowledgeCard[]>();
  for (const card of cards) {
    const targets = card.branches.filter((b) => b.kind === kind).flatMap((b) => b.card_ids);
    for (const id of new Set(targets)) {
      const owners = result.get(id);
      if (owners) owners.push(card);
      else result.set(id, [card]);
    }
  }
  return result;
}

/** Whether one card is another one or any number of levels above it. */
export function isAbove(cards: Map<string, KnowledgeCard>, upperId: string, lowerId: string): boolean {
  const below = new Set([upperId]);
  for (const id of below) {
    for (const b of cards.get(id)?.branches || []) {
      if (b.kind === "child") b.card_ids.forEach((c) => below.add(c));
    }
  }
  return below.has(lowerId);
}

const isAcross = (side: Side) => side === "right" || side === "left";

/** Places the centre card, its parents above it and its branches around it. */
export function layoutMap(
  cards: Map<string, KnowledgeCard>,
  centerId: string,
  expanded: Set<string>,
  /** Heights of the cards whose text is open, by node key. */
  readers: ReadonlyMap<string, number>,
  pins: Readonly<Record<string, Pin>>,
  linkedFromTitle: string
): MapLayout | null {
  const center = cards.get(centerId);
  if (!center) return null;
  const nodes = new Map<string, MapNode>();
  const parentsOf = listedBy(cards.values(), "child");

  const makeNode = (
    key: string,
    title: string,
    autoSide: Side,
    expandable: boolean,
    card?: KnowledgeCard,
    isParent = false
  ): MapNode => {
    const readerHeight = readers.get(key);
    const pin = pins[key];
    // What hangs on a dragged node grows away from the centre on its new side.
    const side = pin ? pin[2] : autoSide;
    const node: MapNode = {
      key,
      title,
      side,
      card,
      isParent,
      pin,
      expandable,
      expanded: expanded.has(key),
      children: [],
      x: 0,
      y: 0,
      width: readerHeight ? READER_WIDTH : NODE_WIDTH,
      height: readerHeight ?? NODE_HEIGHT,
    };
    nodes.set(key, node);
    return node;
  };

  const makeBranch = (
    parentKey: string,
    ownerId: string,
    { id, title, card_ids: cardIds }: ShownBranch,
    side: Side
  ) => {
    const node = makeNode(`${parentKey}/${id}`, title, side, true);
    if (id !== LINKED_FROM) node.branch = { id, ownerId };
    if (node.expanded) {
      for (const cardId of cardIds) {
        const card = cards.get(cardId);
        if (!card) continue;
        const child = makeCard(`${node.key}/${cardId}`, card, node.side);
        child.branch = node.branch;
        node.children.push(child);
      }
    }
    return node;
  };

  const makeCard = (key: string, card: KnowledgeCard, side: Side): MapNode => {
    const node = makeNode(key, card.title, side, card.branches.length > 0, card);
    if (node.expanded) {
      node.children = card.branches.map((b) => makeBranch(key, card.id, b, node.side));
    }
    return node;
  };

  const makeParent = (key: string, card: KnowledgeCard, lowerId: string, side: Side): MapNode => {
    const above = parentsOf.get(card.id) || [];
    const node = makeNode(key, card.title, side, above.length > 0, card, true);
    node.lowerId = lowerId;
    if (node.expanded) node.children = above.map((c) => makeParent(`${key}/${c.id}`, c, card.id, node.side));
    return node;
  };

  const root = makeNode(ROOT_KEY, center.title, "right", false, center);
  root.expanded = true;
  const parents = (parentsOf.get(centerId) || []).filter((c) => c.id !== centerId);
  root.children = parents.map((c) => makeParent(`${ROOT_KEY}/${PARENTS}/${c.id}`, c, centerId, "up"));
  const branches: ShownBranch[] = [...center.branches];
  const linkedFrom = listedBy(cards.values(), "related").get(centerId);
  if (linkedFrom) {
    branches.push({ id: LINKED_FROM, title: linkedFromTitle, card_ids: linkedFrom.map((c) => c.id) });
  }
  // The side depends only on the order, so expanding never moves a branch to another side.
  const sides: Side[] = parents.length > 0 ? ["right", "left", "down"] : ["right", "left", "down", "up"];
  branches.forEach((b, i) => {
    root.children.push(makeBranch(ROOT_KEY, centerId, b, sides[i % sides.length]));
  });

  placeAround(root);
  return { nodes, root };
}

/** Moves a pin. The node changes sides only when it no longer is on the side it was on. */
export function movePin([x, y, side]: Pin, byX: number, byY: number): Pin {
  const dx = x + byX;
  const dy = y + byY;
  const stays = {
    right: dx >= NODE_WIDTH,
    left: dx <= -NODE_WIDTH,
    down: dy >= NODE_HEIGHT,
    up: dy <= -NODE_HEIGHT,
  };
  return [dx, dy, stays[side] ? side : sideOf(dx, dy)];
}

function sideOf(dx: number, dy: number): Side {
  if (Math.abs(dx) >= NODE_WIDTH) return dx > 0 ? "right" : "left";
  return dy > 0 ? "down" : "up";
}

const middleX = (n: Rect) => n.x + n.width / 2;
const middleY = (n: Rect) => n.y + n.height / 2;

/** Puts a dragged node at its place. The gap is kept when one of the two is open and larger. */
function placePinned(node: MapNode, parent: MapNode, [dx, dy]: Pin) {
  node.x = middleX(parent) + dx - node.width / 2;
  node.y = middleY(parent) + dy - node.height / 2;
  if (node.side === "right") node.x = parent.x + parent.width + dx - NODE_WIDTH;
  if (node.side === "left") node.x = parent.x + dx + NODE_WIDTH - node.width;
  if (node.side === "down") node.y = parent.y + parent.height + dy - NODE_HEIGHT;
  if (node.side === "up") node.y = parent.y + dy + NODE_HEIGHT - node.height;
}

/** The pin that would hold a node of normal size where it is now. */
export function pinOf(node: MapNode, parent: MapNode): Pin {
  const dx = middleX(node) - middleX(parent);
  const dy = middleY(node) - middleY(parent);
  switch (node.side) {
    case "right":
      return [node.x - parent.x - parent.width + NODE_WIDTH, dy, "right"];
    case "left":
      return [node.x + node.width - parent.x - NODE_WIDTH, dy, "left"];
    case "down":
      return [dx, node.y - parent.y - parent.height + NODE_HEIGHT, "down"];
    case "up":
      return [dx, node.y + node.height - parent.y - NODE_HEIGHT, "up"];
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
    if (node.pin) return isAcross(side) ? NODE_HEIGHT : NODE_WIDTH;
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

  root.x = -root.width / 2;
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
