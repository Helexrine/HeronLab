import type { KnowledgeCard } from "../../api";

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
  expandable: boolean;
  expanded: boolean;
  children: MapNode[];
}

type ShownBranch = Pick<KnowledgeCard["branches"][number], "id" | "title" | "card_ids">;

export interface MapLayout {
  nodes: Map<string, MapNode>;
  root: MapNode;
}

export interface OpenReader {
  key: string;
  height: number;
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
  reader: OpenReader | null,
  linkedFromTitle: string
): MapLayout | null {
  const center = cards.get(centerId);
  if (!center) return null;
  const nodes = new Map<string, MapNode>();
  const parentsOf = listedBy(cards.values(), "child");

  const makeNode = (
    key: string,
    title: string,
    side: Side,
    expandable: boolean,
    card?: KnowledgeCard,
    isParent = false
  ): MapNode => {
    const isOpen = reader?.key === key;
    const node: MapNode = {
      key,
      title,
      side,
      card,
      isParent,
      expandable,
      expanded: expanded.has(key),
      children: [],
      x: 0,
      y: 0,
      width: isOpen ? READER_WIDTH : NODE_WIDTH,
      height: isOpen ? reader.height : NODE_HEIGHT,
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
        const child = makeCard(`${node.key}/${cardId}`, card, side);
        child.branch = node.branch;
        node.children.push(child);
      }
    }
    return node;
  };

  const makeCard = (key: string, card: KnowledgeCard, side: Side): MapNode => {
    const node = makeNode(key, card.title, side, card.branches.length > 0, card);
    if (node.expanded) {
      node.children = card.branches.map((b) => makeBranch(key, card.id, b, side));
    }
    return node;
  };

  const makeParent = (key: string, card: KnowledgeCard): MapNode => {
    const above = parentsOf.get(card.id) || [];
    const node = makeNode(key, card.title, "up", above.length > 0, card, true);
    if (node.expanded) node.children = above.map((c) => makeParent(`${key}/${c.id}`, c));
    return node;
  };

  const root = makeNode(ROOT_KEY, center.title, "right", false, center);
  root.expanded = true;
  const parents = (parentsOf.get(centerId) || []).filter((c) => c.id !== centerId);
  root.children = parents.map((c) => makeParent(`${ROOT_KEY}/${PARENTS}/${c.id}`, c));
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

function placeAround(root: MapNode) {
  // Siblings line up across the direction of growth: in a column beside, in a row above or below.
  const lineUp = (list: MapNode[], side: Side) => {
    const gap = isAcross(side) ? SIBLING_GAP.across : SIBLING_GAP.down;
    return list.reduce((sum, n, i) => sum + breadth(n) + (i > 0 ? gap : 0), 0);
  };
  const breadth = (node: MapNode): number =>
    Math.max(isAcross(node.side) ? node.height : node.width, lineUp(node.children, node.side));

  /** `edge` is the side facing the centre, `middle` the centre of the line of siblings. */
  const place = (list: MapNode[], side: Side, edge: number, middle: number) => {
    let start = middle - lineUp(list, side) / 2;
    for (const node of list) {
      const own = breadth(node);
      const center = start + own / 2;
      if (isAcross(side)) {
        node.x = side === "right" ? edge : edge - node.width;
        node.y = center - node.height / 2;
      } else {
        node.x = center - node.width / 2;
        node.y = side === "down" ? edge : edge - node.height;
      }
      place(node.children, side, outerEdge(node, side), center);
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
  const on = (side: Side) => root.children.filter((n) => n.side === side);
  for (const side of ["right", "left", "down", "up"] as const) {
    place(on(side), side, outerEdge(root, side), 0);
  }

  // Tall columns at the sides push the rows above and below them further out.
  const beside = [...on("right"), ...on("left")].flatMap(subtreeOf);
  for (const side of ["down", "up"] as const) {
    const block = on(side).flatMap(subtreeOf);
    if (block.length === 0) continue;
    const box = boundsOf(block);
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
    for (const node of block) node.y += push;
  }
}

/** A line that turns just before the child, so long lines stay clear of other nodes. */
export function linkPath(parent: MapNode, child: MapNode): string {
  if (isAcross(child.side)) {
    const toRight = child.side === "right";
    const x1 = toRight ? parent.x + parent.width : parent.x;
    const x2 = toRight ? child.x : child.x + child.width;
    const y1 = parent.y + parent.height / 2;
    const y2 = child.y + child.height / 2;
    const turn = x2 + (toRight ? -1 : 1) * (LEVEL_GAP.across / 2);
    return `M ${x1} ${y1} L ${turn} ${y1} L ${turn} ${y2} L ${x2} ${y2}`;
  }
  const down = child.side === "down";
  const y1 = down ? parent.y + parent.height : parent.y;
  const y2 = down ? child.y : child.y + child.height;
  const x1 = parent.x + parent.width / 2;
  const x2 = child.x + child.width / 2;
  const turn = y2 + (down ? -1 : 1) * (LEVEL_GAP.down / 2);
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
