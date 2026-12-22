import type { KnowledgeCard } from "../../api";

export const NODE_WIDTH = 176;
export const NODE_HEIGHT = 44;
export const READER_WIDTH = 560;
const COLUMN_GAP = 56;
const ROW_GAP = 14;

/** Branch listing the cards that link to the map's centre card. */
export const APPEARS_IN = "appears-in";
export const ROOT_KEY = "root";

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
  /** Missing on branch nodes. */
  card?: KnowledgeCard;
  expandable: boolean;
  expanded: boolean;
  children: MapNode[];
}

export interface MapLayout {
  nodes: Map<string, MapNode>;
  root: MapNode;
}

export interface OpenReader {
  key: string;
  height: number;
}

/** Turns the centre card and the expanded paths into a left-to-right tree. */
export function layoutMap(
  cards: Map<string, KnowledgeCard>,
  centerId: string,
  expanded: Set<string>,
  reader: OpenReader | null,
  appearsInTitle: string
): MapLayout | null {
  const center = cards.get(centerId);
  if (!center) return null;
  const nodes = new Map<string, MapNode>();

  const makeNode = (key: string, title: string, card?: KnowledgeCard): MapNode => {
    const node: MapNode = {
      key,
      title,
      card,
      expandable: card ? card.branches.length > 0 : true,
      expanded: key === ROOT_KEY || expanded.has(key),
      children: [],
      x: 0,
      y: 0,
      width: reader?.key === key ? READER_WIDTH : NODE_WIDTH,
      height: reader?.key === key ? reader.height : NODE_HEIGHT,
    };
    nodes.set(key, node);
    return node;
  };

  const makeBranch = (parentKey: string, id: string, title: string, cardIds: string[]) => {
    const node = makeNode(`${parentKey}/${id}`, title);
    if (node.expanded) {
      for (const cardId of cardIds) {
        const card = cards.get(cardId);
        if (card) node.children.push(makeCard(`${node.key}/${cardId}`, card));
      }
    }
    return node;
  };

  const makeCard = (key: string, card: KnowledgeCard): MapNode => {
    const node = makeNode(key, card.title, card);
    if (node.expanded) {
      node.children = card.branches.map((b) => makeBranch(key, b.id, b.title, b.card_ids));
    }
    return node;
  };

  const root = makeCard(ROOT_KEY, center);
  const parents = [...cards.values()].filter((card) =>
    card.branches.some((b) => b.card_ids.includes(centerId))
  );
  if (parents.length > 0) {
    root.children.push(
      makeBranch(ROOT_KEY, APPEARS_IN, appearsInTitle, parents.map((c) => c.id))
    );
  }

  const measure = (node: MapNode): number =>
    Math.max(node.height, childrenHeight(node));
  const childrenHeight = (node: MapNode): number =>
    node.children.reduce(
      (sum, child, i) => sum + measure(child) + (i > 0 ? ROW_GAP : 0),
      0
    );
  const place = (node: MapNode, x: number, top: number) => {
    const height = measure(node);
    node.x = x;
    node.y = top + (height - node.height) / 2;
    let childTop = top + (height - childrenHeight(node)) / 2;
    for (const child of node.children) {
      place(child, x + node.width + COLUMN_GAP, childTop);
      childTop += measure(child) + ROW_GAP;
    }
  };
  place(root, 0, 0);
  return { nodes, root };
}

export function linkPath(parent: MapNode, child: MapNode): string {
  const x1 = parent.x + parent.width;
  const y1 = parent.y + parent.height / 2;
  const y2 = child.y + child.height / 2;
  const middle = x1 + COLUMN_GAP / 2;
  return `M ${x1} ${y1} L ${middle} ${y1} L ${middle} ${y2} L ${child.x} ${y2}`;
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
