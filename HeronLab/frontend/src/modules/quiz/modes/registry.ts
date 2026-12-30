import type {
  QuizDeckSummary,
  QuizItemRecord,
  QuizPlayModeId,
  QuizToolSettings,
} from "../../../api";

export type { QuizPlayModeId };

export type QuizPlayModeLabelKey =
  | "quiz.player.styleCard"
  | "quiz.player.styleList"
  | "quiz.player.styleVisualGrid"
  | "quiz.player.styleVisualGridRecall"
  | "quiz.player.styleFlash";

export interface QuizPlayModeDescriptor {
  id: QuizPlayModeId;
  labelKey: QuizPlayModeLabelKey;
  isAvailable: (deck: QuizDeckSummary, items: QuizItemRecord[]) => boolean;
}

export function isVisualAssetItem(item: QuizItemRecord): boolean {
  return Boolean(
    (item.asset_ref && item.asset_ref.trim()) ||
      (item.payload &&
        typeof item.payload === "object" &&
        (item.payload.chem || item.payload.smiles))
  );
}

export function hasVisualAssetItems(
  deck: QuizDeckSummary,
  items: QuizItemRecord[]
): boolean {
  return deck.question_type === "text_recall" && items.some(isVisualAssetItem);
}

export const QUIZ_PLAY_MODES: readonly QuizPlayModeDescriptor[] = [
  {
    id: "sequential_card",
    labelKey: "quiz.player.styleCard",
    isAvailable: (deck) => deck.question_type === "text_recall",
  },
  {
    id: "list_fill",
    labelKey: "quiz.player.styleList",
    isAvailable: (deck, items) =>
      deck.question_type === "text_recall" &&
      items.length > 0 &&
      !items.some(isVisualAssetItem),
  },
  {
    id: "visual_grid_match",
    labelKey: "quiz.player.styleVisualGrid",
    isAvailable: (deck, items) => hasVisualAssetItems(deck, items),
  },
  {
    id: "visual_grid_recall",
    labelKey: "quiz.player.styleVisualGridRecall",
    isAvailable: (deck, items) => hasVisualAssetItems(deck, items),
  },
  {
    id: "flash",
    labelKey: "quiz.player.styleFlash",
    isAvailable: (deck) => deck.question_type === "text_recall",
  },
];

export function getAvailablePlayModes(
  deck: QuizDeckSummary,
  items: QuizItemRecord[]
): QuizPlayModeDescriptor[] {
  const all = QUIZ_PLAY_MODES.filter((mode) => mode.isAvailable(deck, items));
  const declared = declaredPlayModes(deck);
  const narrowed = all.filter((mode) => declared.includes(mode.id));
  // A list naming nothing this deck can do is ignored.
  return narrowed.length > 0 ? narrowed : all;
}

/** ``meta.play_modes``: the modes a deck keeps to; empty means all of them. */
export function declaredPlayModes(deck: QuizDeckSummary): QuizPlayModeId[] {
  const raw = deck.meta?.play_modes;
  return Array.isArray(raw) ? raw.filter(isValidPlayModeId) : [];
}

/** Flash-only decks are not offered for review, whose list would name the answer. */
export function isFlashOnly(deck: QuizDeckSummary): boolean {
  const declared = declaredPlayModes(deck);
  return declared.length > 0 && declared.every((id) => id === "flash");
}

function isValidPlayModeId(value: unknown): value is QuizPlayModeId {
  return (
    value === "sequential_card" ||
    value === "list_fill" ||
    value === "visual_grid_match" ||
    value === "visual_grid_recall" ||
    value === "flash"
  );
}

export function resolveInitialPlayMode(
  deck: QuizDeckSummary,
  items: QuizItemRecord[],
  settings: QuizToolSettings
): QuizPlayModeId {
  const available = getAvailablePlayModes(deck, items);
  const availableIds = new Set(available.map((m) => m.id));

  const deckOverride =
    deck.meta && typeof deck.meta === "object"
      ? deck.meta.default_play_mode
      : undefined;
  if (isValidPlayModeId(deckOverride) && availableIds.has(deckOverride)) {
    return deckOverride;
  }

  // Word lists and other plain text decks open as one list unless the deck says otherwise.
  if (availableIds.has("list_fill")) return "list_fill";

  const globalDefault = settings.default_visual_play_mode;
  if (isValidPlayModeId(globalDefault) && availableIds.has(globalDefault)) {
    return globalDefault;
  }

  return available[0]?.id ?? "sequential_card";
}
