import React from "react";
import type { QuizPrivateCard } from "../../../api";
import { QuizAssetViewer } from "./QuizAssetViewer";

export interface CardImage {
  ref: string;
  kind?: string;
}

export function getCardImages(card: QuizPrivateCard | null): CardImage[] {
  const raw = card?.structured?.images;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (image): image is CardImage => Boolean(image) && typeof (image as CardImage).ref === "string"
  );
}

export const CardImages: React.FC<{
  card: QuizPrivateCard | null;
  deckId?: string;
  /** Which pictures to show; all of them by default. */
  show?: (image: CardImage) => boolean;
}> = ({ card, deckId, show }) => (
  <>
    {getCardImages(card)
      .filter((image) => !show || show(image))
      .map((image) => (
        <div key={image.ref} className="quiz-card-image">
          <QuizAssetViewer assetRef={image.ref} deckId={deckId} alt={card?.canonical_name} />
        </div>
      ))}
  </>
);
