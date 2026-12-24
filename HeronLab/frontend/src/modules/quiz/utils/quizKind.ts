import type { QuizDeckSummary } from "../../../api";

/** What the player sees: words, pictures or a map. How it is answered is the play mode. */
export type QuizKind = "text" | "picture" | "map";

export function getDeckKind(deck: QuizDeckSummary): QuizKind {
  if (deck.question_type === "svg_map_click") return "map";
  return deck.has_visual ? "picture" : "text";
}

export const QUIZ_KIND_LABEL_KEYS = {
  text: "quiz.kind.text",
  picture: "quiz.kind.picture",
  map: "quiz.kind.map",
} as const;
