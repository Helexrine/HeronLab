import { useCallback, useEffect, useState } from "react";
import { api, type FolderItem } from "../../api";
import { quizApi, type QuizDeckSummary } from "./api";

export interface QuizLibrary {
  decks: QuizDeckSummary[];
  folders: FolderItem[];
  pendingDraftCount: number;
  loading: boolean;
  error: string;
  reload: () => Promise<void>;
}

/** Decks, folders and pending drafts of the quiz home page. */
export function useQuizLibrary(reloadToken?: number): QuizLibrary {
  const [decks, setDecks] = useState<QuizDeckSummary[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [pendingDraftCount, setPendingDraftCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [deckList, folderList, draftList] = await Promise.all([
        quizApi.listQuizDecks(),
        api.listFolders("quiz"),
        quizApi.listQuizDrafts("pending"),
      ]);
      setDecks(deckList);
      setFolders(folderList);
      setPendingDraftCount(draftList.drafts.length);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload, reloadToken]);

  // Changes made by the Agent, other dialogs or this page itself.
  useEffect(() => {
    const onMutated = (e: Event) => {
      const detail = (e as CustomEvent<{ moduleType?: string }>).detail;
      if (detail?.moduleType === "quiz") void reload();
    };
    window.addEventListener("heron:workspace-mutated", onMutated);
    return () => window.removeEventListener("heron:workspace-mutated", onMutated);
  }, [reload]);

  return { decks, folders, pendingDraftCount, loading, error, reload };
}
