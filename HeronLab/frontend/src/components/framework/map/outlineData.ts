import type { KnowledgeCard } from "../../../api";
import { listedBy } from "./mapLayout";

/** That a card is listed in a branch of another card. */
export interface PlaceRef {
  id: string;
  ownerId: string;
}

/** One card at one place. A shared card has an entry at each of its places. */
export interface OutlineEntry {
  card: KnowledgeCard;
  /** Missing for cards without a card above them. */
  place?: PlaceRef;
  /** The name of the branch that lists it. */
  branchTitle: string;
}

/** A card with cards below it: the plain ones are entries, those with more below are groups. */
export interface OutlineGroup extends OutlineEntry {
  key: string;
  /** How many different cards are below, on any level. */
  count: number;
  entries: OutlineEntry[];
  groups: OutlineGroup[];
  /** Titles between the folder and this group, for groups that lie deeper. */
  trail: string[];
}

const childBranches = (card: KnowledgeCard) => card.branches.filter((b) => b.kind === "child");

export const childIds = (card: KnowledgeCard) => [
  ...new Set(childBranches(card).flatMap((b) => b.card_ids)),
];

export const hasBelow = (card: KnowledgeCard) => childBranches(card).some((b) => b.card_ids.length > 0);

/**
 * The whole graph with a fixed depth, like module, folder and workspace in the list of chats:
 * a topic (no card above it), the cards below it, and every deeper card with cards below it.
 * Deeper groups stand side by side instead of being nested ever further.
 */
export function outlineOf(cards: KnowledgeCard[], byId: Map<string, KnowledgeCard>): OutlineGroup[] {
  const upper = listedBy(cards, "child");
  const counts = new Map<string, number>();
  const countBelow = (card: KnowledgeCard) => {
    const known = counts.get(card.id);
    if (known !== undefined) return known;
    const below = belowOf(card, byId).size;
    counts.set(card.id, below);
    return below;
  };

  const childrenOf = (card: KnowledgeCard): OutlineEntry[] =>
    childBranches(card).flatMap((b) =>
      b.card_ids.flatMap((id) => {
        const child = byId.get(id);
        return child
          ? [{ card: child, place: { id: b.id, ownerId: card.id }, branchTitle: b.title }]
          : [];
      })
    );

  const groupOf = (entry: OutlineEntry, key: string, trail: string[] = []): OutlineGroup => ({
    ...entry,
    key,
    trail,
    count: countBelow(entry.card),
    entries: childrenOf(entry.card).filter((e) => !hasBelow(e.card)),
    groups: [],
  });

  return cards
    .filter((c) => !upper.has(c.id) && hasBelow(c))
    .map((top) => {
      const topic = groupOf({ card: top, branchTitle: "" }, top.id);
      const folders = new Set<string>();
      for (const entry of childrenOf(top)) {
        if (!hasBelow(entry.card) || folders.has(entry.card.id)) continue;
        folders.add(entry.card.id);
        const folder = groupOf(entry, `${topic.key}/${entry.card.id}`);
        const listed = new Set<string>();
        const collect = (owner: KnowledgeCard, trail: string[]) => {
          for (const below of childrenOf(owner)) {
            if (!hasBelow(below.card) || listed.has(below.card.id)) continue;
            listed.add(below.card.id);
            folder.groups.push(groupOf(below, `${folder.key}/${below.card.id}`, trail));
            collect(below.card, [...trail, below.card.title]);
          }
        };
        collect(entry.card, []);
        topic.groups.push(folder);
      }
      return topic;
    });
}

/** Ids of all cards below a card, on any level. */
export function belowOf(card: KnowledgeCard, byId: Map<string, KnowledgeCard>): Set<string> {
  const below = new Set<string>();
  const add = (owner: KnowledgeCard) => {
    for (const id of childIds(owner)) {
      const child = byId.get(id);
      if (!child || below.has(id)) continue;
      below.add(id);
      add(child);
    }
  };
  add(card);
  return below;
}

/** The cards from a topic down to a card. Of several cards above, a preferred one is taken. */
export function pathTo(
  cardId: string,
  upper: Map<string, KnowledgeCard[]>,
  preferred: (string | undefined)[] = []
): string[] {
  const path = [cardId];
  for (;;) {
    const above = upper.get(path[0])?.filter((c) => !path.includes(c.id));
    if (!above?.length) return path;
    const wanted = preferred.map((id) => above.find((c) => c.id === id)).find(Boolean);
    path.unshift((wanted ?? above[0]).id);
  }
}

/** Keys of the groups to open so that the last card of a path is in view. */
export function keysAlong(path: string[], byId: Map<string, KnowledgeCard>): string[] {
  const withBelow = path.filter((id) => {
    const card = byId.get(id);
    return card && hasBelow(card);
  });
  const [topic, folder, ...deeper] = withBelow;
  if (!topic) return [];
  const keys = [topic];
  if (folder) keys.push(`${topic}/${folder}`);
  if (deeper.length > 0) keys.push(`${topic}/${folder}/${deeper[deeper.length - 1]}`);
  return keys;
}
