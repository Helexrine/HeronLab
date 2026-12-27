import { listedBy } from "./mapLayout";
import type { MapItem } from "./types";

/** That an item is listed in a branch of another item. */
export interface PlaceRef {
  id: string;
  ownerId: string;
}

/** One item at one place. A shared item has an entry at each of its places. */
export interface OutlineEntry {
  item: MapItem;
  /** Missing for items without an item above them. */
  place?: PlaceRef;
  /** The name of the branch that lists it. */
  branchTitle: string;
}

/** An item with items below it: the plain ones are entries, those with more below are groups. */
export interface OutlineGroup extends OutlineEntry {
  key: string;
  /** How many different items are below, on any level. */
  count: number;
  entries: OutlineEntry[];
  groups: OutlineGroup[];
  /** Titles between the folder and this group, for groups that lie deeper. */
  trail: string[];
}

const childBranches = (item: MapItem) => item.branches.filter((b) => b.kind === "child");

/** Child branches first, related branches collected at the end, preserving relative order. */
export const orderedBranches = (item: MapItem) => [
  ...item.branches.filter((b) => b.kind === "child"),
  ...item.branches.filter((b) => b.kind === "related"),
];

export const hasBranches = (item: MapItem) => item.branches.length > 0;

export const childIds = (item: MapItem) => [...new Set(childBranches(item).flatMap((b) => b.itemIds))];

export const hasBelow = (item: MapItem) => childBranches(item).some((b) => b.itemIds.length > 0);

/**
 * Top-level items that have branches (including empty or related branches).
 * Used for topic filtering, collapsed dots, and rendering the real `卡片 › 分支 › 子卡片` tree.
 */
export function outlineOf(items: MapItem[], byId: Map<string, MapItem>): OutlineGroup[] {
  const upper = listedBy(items, "child");
  const counts = new Map<string, number>();
  const countBelow = (item: MapItem) => {
    const known = counts.get(item.id);
    if (known !== undefined) return known;
    const below = belowOf(item, byId).size;
    counts.set(item.id, below);
    return below;
  };

  return items
    .filter((c) => !upper.has(c.id) && hasBranches(c))
    .map((top) => ({
      item: top,
      branchTitle: "",
      key: top.id,
      trail: [],
      count: countBelow(top),
      entries: [],
      groups: [],
    }));
}

/** Ids of all items below an item, on any level. */
export function belowOf(item: MapItem, byId: Map<string, MapItem>): Set<string> {
  const below = new Set<string>();
  const add = (owner: MapItem) => {
    for (const id of childIds(owner)) {
      const child = byId.get(id);
      if (!child || below.has(id)) continue;
      below.add(id);
      add(child);
    }
  };
  add(item);
  return below;
}

/** The items from a topic down to an item. Of several items above, a preferred one is taken. */
export function pathTo(
  itemId: string,
  upper: Map<string, MapItem[]>,
  preferred: (string | undefined)[] = []
): string[] {
  const path = [itemId];
  for (;;) {
    const above = upper.get(path[0])?.filter((c) => !path.includes(c.id));
    if (!above?.length) return path;
    const wanted = preferred.map((id) => above.find((c) => c.id === id)).find(Boolean);
    path.unshift((wanted ?? above[0]).id);
  }
}

/** Keys of the cards and branches to open so that the last item of a path is in view. */
export function keysAlong(path: string[], byId: Map<string, MapItem>): string[] {
  if (path.length === 0) return [];
  const keys: string[] = [];
  let currentKey = path[0];
  for (let i = 0; i < path.length; i += 1) {
    const item = byId.get(path[i]);
    if (!item) break;
    const nextId = path[i + 1];
    if (i < path.length - 1 || hasBranches(item)) {
      keys.push(currentKey);
    }
    if (!nextId) break;
    const branch = orderedBranches(item).find(
      (b) => b.kind === "child" && b.itemIds.includes(nextId)
    );
    if (!branch) break;
    const branchKey = `${currentKey}/br/${branch.id}`;
    keys.push(branchKey);
    currentKey = `${branchKey}/${nextId}`;
  }
  return keys;
}
