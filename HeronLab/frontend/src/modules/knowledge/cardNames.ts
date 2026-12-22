import type { KnowledgeCard } from "../../api";

/** Same folding as `normalize_name` in the backend, so `PCl₃` equals `pcl3`. */
export function normalizeName(name: string): string {
  return name.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
}

const namesOf = (card: KnowledgeCard) => [card.title, ...card.aliases];

/** The card that answers to a name, by title or alias. */
export function findByName(
  cards: Iterable<KnowledgeCard>,
  name: string
): KnowledgeCard | undefined {
  const wanted = normalizeName(name);
  if (!wanted) return undefined;
  for (const card of cards) {
    if (namesOf(card).some((n) => normalizeName(n) === wanted)) return card;
  }
  return undefined;
}

/** Cards with the query in a name; names that begin with it come first. */
export function searchCards(cards: KnowledgeCard[], query: string): KnowledgeCard[] {
  const wanted = normalizeName(query);
  if (!wanted) return cards;
  const rank = (card: KnowledgeCard) =>
    Math.min(
      ...namesOf(card).map((n) => {
        const at = normalizeName(n).indexOf(wanted);
        return at < 0 ? Infinity : at === 0 ? 0 : 1;
      })
    );
  return cards
    .map((card) => ({ card, rank: rank(card) }))
    .filter((r) => r.rank < Infinity)
    .sort((a, b) => a.rank - b.rank)
    .map((r) => r.card);
}

/** Drops what usually differs between two spellings of one name: punctuation, 的, articles, plurals. */
function looseKey(name: string): string {
  return normalizeName(name)
    .split(/[^\p{L}\p{N}]+/u)
    .filter((word) => word && !["the", "a", "an", "of"].includes(word))
    .map((word) => (/^[a-z]{4,}s$/.test(word) ? word.slice(0, -1) : word))
    .join("")
    .replace(/[的之]/g, "");
}

/** Groups of cards whose names are nearly the same. */
export function similarCards(cards: KnowledgeCard[]): KnowledgeCard[][] {
  const groups = new Map<string, Set<KnowledgeCard>>();
  for (const card of cards) {
    for (const name of namesOf(card)) {
      const key = looseKey(name);
      if (!key) continue;
      const group = groups.get(key);
      if (group) group.add(card);
      else groups.set(key, new Set([card]));
    }
  }
  return [...groups.values()].filter((g) => g.size > 1).map((g) => [...g]);
}
