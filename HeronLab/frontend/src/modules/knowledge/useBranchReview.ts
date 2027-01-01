import { useEffect } from "react";
import { knowledgeApi, type KnowledgeCard, type KnowledgeGraph } from "./api";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { offerUndo } from "../../components/framework/undo";
import { useI18n } from "../../i18n";

/** Fired after review membership changed outside the page's own requests, such as by an undo. */
const CHANGED = "heron:knowledge-review-changed";

/** The cards ``backend/modules/knowledge/branch_review.py`` would add. */
function addable(byId: ReadonlyMap<string, KnowledgeCard>, card: KnowledgeCard, branchId: string): number {
  const branch = card.branches.find((b) => b.id === branchId);
  if (!branch) return 0;
  const seen = new Set<string>();
  const pending = [...branch.card_ids];
  let count = 0;
  while (pending.length > 0) {
    const next = byId.get(pending.pop()!);
    if (!next || seen.has(next.id)) continue;
    seen.add(next.id);
    if (next.has_body && next.review !== "active") count += 1;
    if (branch.kind === "child") {
      for (const b of next.branches) if (b.kind === "child") pending.push(...b.card_ids);
    }
  }
  return count;
}

export interface BranchReviewOptions {
  byId: ReadonlyMap<string, KnowledgeCard>;
  apply: (graph: KnowledgeGraph) => void;
  reload: () => void;
  /** Texts still being typed are saved first; they decide which cards can be added. */
  settle: () => Promise<unknown>;
  onMessage: (message: string) => void;
}

/** The branch menu entry that puts every card of a branch up for review. */
export function useBranchReview({ byId, apply, reload, settle, onMessage }: BranchReviewOptions) {
  const { t } = useI18n();

  useEffect(() => {
    window.addEventListener(CHANGED, reload);
    return () => window.removeEventListener(CHANGED, reload);
  }, [reload]);

  const add = async (branchId: string) => {
    try {
      await settle();
      const { added, without_text: withoutText, graph } = await knowledgeApi.addKnowledgeBranchToReview(branchId);
      apply(graph);
      onMessage(withoutText ? t("knowledge.review.branchNoText", { count: withoutText }) : "");
      if (added.length === 0) return;
      offerUndo({
        groupKey: "knowledge-branch-review",
        count: added.length,
        message: (count) => t("knowledge.review.branchAdded", { count }),
        undo: async () => {
          await knowledgeApi.pauseKnowledgeReviews(added);
          window.dispatchEvent(new Event(CHANGED));
        },
      });
    } catch (err) {
      onMessage(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  return (card: KnowledgeCard, branchId: string): PageHeaderMenuItem => {
    const count = addable(byId, card, branchId);
    return {
      id: "review-branch",
      label: t("knowledge.review.addBranch", { count }),
      disabled: count === 0,
      onSelect: () => void add(branchId),
    };
  };
}
