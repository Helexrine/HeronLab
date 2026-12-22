/** Tells the app that quiz data changed; leave the id out for changes to several decks. */
export function notifyQuizMutated(workspaceId?: string): void {
  window.dispatchEvent(
    new CustomEvent("heron:workspace-mutated", {
      detail: { moduleType: "quiz", workspaceId },
    })
  );
}
