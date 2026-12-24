import type { KnowledgeCard } from "../../api";
import { normalizeName } from "../../components/framework/map/search";

export { searchItems as searchCards } from "../../components/framework/map/search";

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
