import type { KnowledgeCard } from "../../api";
import { isAbove as isItemAbove, listedBy as itemsListing } from "../../components/framework/map/mapLayout";
import type { MapItem } from "../../components/framework/map/types";

/** How the map sees a card. */
export function toMapItem(
  card: KnowledgeCard,
  activeWorkspaceId?: string,
  workspaceTitleById?: Map<string, string>
): MapItem {
  let eyebrow: string | undefined;
  if (
    card.workspace_id &&
    activeWorkspaceId &&
    card.workspace_id !== activeWorkspaceId
  ) {
    eyebrow = workspaceTitleById?.get(card.workspace_id) || undefined;
  }
  return {
    id: card.id,
    title: card.title,
    aliases: card.aliases,
    branches: card.branches.map(({ id, title, kind, card_ids }) => ({ id, title, kind, itemIds: card_ids })),
    hasBody: card.has_body,
    eyebrow,
  };
}

/** For every card, the cards whose branches of one kind list it. */
export function listedBy(
  cards: Iterable<KnowledgeCard>,
  kind: "child" | "related"
): Map<string, KnowledgeCard[]> {
  const byId = new Map([...cards].map((c) => [c.id, c]));
  const owners = itemsListing([...byId.values()].map((c) => toMapItem(c)), kind);
  return new Map([...owners].map(([id, items]) => [id, items.map((i) => byId.get(i.id)!)]));
}

/** Whether one card is another one or any number of levels above it. */
export function isAbove(cards: Map<string, KnowledgeCard>, upperId: string, lowerId: string): boolean {
  return isItemAbove(new Map([...cards.values()].map((c) => [c.id, toMapItem(c)])), upperId, lowerId);
}
