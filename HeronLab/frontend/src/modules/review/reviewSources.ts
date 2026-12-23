import { HERON_TABS, type HeronTabModule } from "../../moduleRegistry";

/** The switched-on modules whose items can be shown here. */
export function reviewSources(isTabVisible: (id: string) => boolean): HeronTabModule[] {
  return HERON_TABS.filter((tab) => tab.reviewFace && isTabVisible(tab.id));
}

/** Tells the app that review data changed, for badges and open pages. */
export function notifyReviewChanged(): void {
  window.dispatchEvent(
    new CustomEvent("heron:workspace-mutated", { detail: { moduleType: "review" } })
  );
}
