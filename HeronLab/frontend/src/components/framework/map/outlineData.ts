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

export const childIds = (item: MapItem) => [...new Set(childBranches(item).flatMap((b) => b.itemIds))];

export const hasBelow = (item: MapItem) => childBranches(item).some((b) => b.itemIds.length > 0);

/**
 * The whole graph with a fixed depth, like module, folder and workspace in the list of chats:
 * a topic (no item above it), the items below it, and every deeper item with items below it.
 * Deeper groups stand side by side instead of being nested ever further.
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

  const childrenOf = (item: MapItem): OutlineEntry[] =>
    childBranches(item).flatMap((b) =>
      b.itemIds.flatMap((id) => {
        const child = byId.get(id);
        return child
          ? [{ item: child, place: { id: b.id, ownerId: item.id }, branchTitle: b.title }]
          : [];
      })
    );

  const groupOf = (entry: OutlineEntry, key: string, trail: string[] = []): OutlineGroup => ({
    ...entry,
    key,
    trail,
    count: countBelow(entry.item),
    entries: childrenOf(entry.item).filter((e) => !hasBelow(e.item)),
    groups: [],
  });

  return items
    .filter((c) => !upper.has(c.id) && hasBelow(c))
    .map((top) => {
      const topic = groupOf({ item: top, branchTitle: "" }, top.id);
      const folders = new Set<string>();
      for (const entry of childrenOf(top)) {
        if (!hasBelow(entry.item) || folders.has(entry.item.id)) continue;
        folders.add(entry.item.id);
        const folder = groupOf(entry, `${topic.key}/${entry.item.id}`);
        const listed = new Set<string>();
        const collect = (owner: MapItem, trail: string[]) => {
          for (const below of childrenOf(owner)) {
            if (!hasBelow(below.item) || listed.has(below.item.id)) continue;
            listed.add(below.item.id);
            folder.groups.push(groupOf(below, `${folder.key}/${below.item.id}`, trail));
            collect(below.item, [...trail, below.item.title]);
          }
        };
        collect(entry.item, []);
        topic.groups.push(folder);
      }
      return topic;
    });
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

/** Keys of the groups to open so that the last item of a path is in view. */
export function keysAlong(path: string[], byId: Map<string, MapItem>): string[] {
  const withBelow = path.filter((id) => {
    const item = byId.get(id);
    return item && hasBelow(item);
  });
  const [topic, folder, ...deeper] = withBelow;
  if (!topic) return [];
  const keys = [topic];
  if (folder) keys.push(`${topic}/${folder}`);
  if (deeper.length > 0) keys.push(`${topic}/${folder}/${deeper[deeper.length - 1]}`);
  return keys;
}
