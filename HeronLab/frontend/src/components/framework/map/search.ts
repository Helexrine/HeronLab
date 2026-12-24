import type { MapItem } from "./types";

/** Same folding as `normalize_name` in the backend, so `PCl₃` equals `pcl3`. */
export function normalizeName(name: string): string {
  return name.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
}

/** Items with the query in a name; names that begin with it come first. */
export function searchItems<T extends Pick<MapItem, "title" | "aliases">>(items: T[], query: string): T[] {
  const wanted = normalizeName(query);
  if (!wanted) return items;
  const rank = (item: T) =>
    Math.min(
      ...[item.title, ...(item.aliases ?? [])].map((n) => {
        const at = normalizeName(n).indexOf(wanted);
        return at < 0 ? Infinity : at === 0 ? 0 : 1;
      })
    );
  return items
    .map((item) => ({ item, rank: rank(item) }))
    .filter((r) => r.rank < Infinity)
    .sort((a, b) => a.rank - b.rank)
    .map((r) => r.item);
}
