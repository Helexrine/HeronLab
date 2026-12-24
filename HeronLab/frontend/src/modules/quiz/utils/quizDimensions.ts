import type { QuizDimensionSpec, QuizItemRecord } from "../../../api";

const storageKey = (deckId: string) => `heron.quiz.dimension.${deckId}`;

/** The answer dimension chosen last for this deck, else the page language, else the first. */
export function pickDimension(deckId: string, dimensions: QuizDimensionSpec[], lang: string): string {
  if (dimensions.length === 0) return "";
  const saved = window.localStorage.getItem(storageKey(deckId));
  const found =
    dimensions.find((d) => d.key === saved) || dimensions.find((d) => d.key === lang);
  return (found || dimensions[0]).key;
}

export function rememberDimension(deckId: string, key: string): void {
  window.localStorage.setItem(storageKey(deckId), key);
}

export function resolveDimensionAnswer(
  item: Pick<QuizItemRecord, "answer_canonical" | "aliases" | "payload">,
  dimensionKey?: string
): { canonical: string; aliases: string[] } {
  if (dimensionKey) {
    const dims = item.payload?.answer_dimensions;
    if (dims && typeof dims === "object" && !Array.isArray(dims)) {
      const entry = (dims as Record<string, unknown>)[dimensionKey];
      if (entry && typeof entry === "object" && !Array.isArray(entry)) {
        const rec = entry as Record<string, unknown>;
        const ans = typeof rec.answer === "string" ? rec.answer.trim() : "";
        const rawAliases = Array.isArray(rec.aliases)
          ? rec.aliases
              .filter((a): a is string => typeof a === "string" && a.trim().length > 0)
              .map((a) => a.trim())
          : [];
        if (ans) {
          return { canonical: ans, aliases: rawAliases };
        }
      } else if (typeof entry === "string" && entry.trim()) {
        return { canonical: entry.trim(), aliases: [] };
      }
    }
  }
  return {
    canonical: item.answer_canonical,
    aliases: Array.isArray(item.aliases) ? item.aliases : [],
  };
}
