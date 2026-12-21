import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type FolderItem,
  type QuizDeckSummary,
  type QuizPlayModeId,
} from "../../api";
import { hostBridge } from "../../api/hostBridge";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { QuizImportModal } from "./QuizImportModal";
import { QuizPlayerView, type QuizPlayerMode } from "./QuizPlayerView";
import "./quizHub.css";

interface QuizDeckWithFolder extends QuizDeckSummary {
  folder_id?: string;
  sort_order?: number;
}

type GroupByOption = "none" | "question_type" | "source_type";

type RenameTarget =
  | { kind: "folder"; id: string; currentName: string }
  | { kind: "deck"; id: string; currentName: string };

interface HubDragPayload {
  folderIds: string[];
  deckIds: string[];
}

type DropIndicator =
  | { kind: "folder-into"; folderId: string }
  | { kind: "folder-order"; folderId: string; position: "before" | "after" }
  | { kind: "deck-order"; deckId: string; position: "before" | "after" }
  | { kind: "folder-deck-order"; folderId: string; deckId: string; position: "before" | "after" }
  | { kind: "top-level" };

const PencilIcon: React.FC = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path
      d="M11.6 2.1a1.5 1.5 0 0 1 2.1 2.1L5.4 12.5 2 13.5l1-3.4 8.6-8Z"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="square"
      strokeLinejoin="miter"
    />
  </svg>
);

async function quizHubPost<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const base = await hostBridge.getBackendUrl();
  const res = await fetch(`${base}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || JSON.stringify(err);
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

async function moveQuizDecksToFolder(deckIds: string[], folderId: string): Promise<void> {
  await quizHubPost("/api/modules/quiz/decks/move", {
    deck_ids: deckIds,
    folder_id: folderId,
  });
}

async function batchArchiveQuizDecks(deckIds: string[]): Promise<void> {
  await quizHubPost("/api/modules/quiz/decks/batch-archive", {
    deck_ids: deckIds,
  });
}

export const QuizToolPage: React.FC<HeronModuleProps> = ({
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";

  const [decks, setDecks] = useState<QuizDeckWithFolder[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [pendingDraftCount, setPendingDraftCount] = useState(0);

  // Active context deck (for right-side AgentDock) & player state
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activePlayerDeckId, setActivePlayerDeckId] = useState<string | null>(null);
  const [activePlayerMode, setActivePlayerMode] = useState<QuizPlayerMode>("quiz");

  // Multi-select checkboxes & in-place expanded folder tiles
  const [checkedDeckIds, setCheckedDeckIds] = useState<Set<string>>(() => new Set());
  const [checkedFolderIds, setCheckedFolderIds] = useState<Set<string>>(() => new Set());
  const [expandedFolderIds, setExpandedFolderIds] = useState<Set<string>>(() => new Set());

  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  // Create deck inline toggle
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [createDefaultPlayMode, setCreateDefaultPlayMode] = useState<"" | QuizPlayModeId>("");

  // Folder & deck rename/delete modals
  const [folderCreateOpen, setFolderCreateOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [renameTarget, setRenameTarget] = useState<RenameTarget | null>(null);
  const [renameInputValue, setRenameInputValue] = useState("");
  const [folderDeleteTarget, setFolderDeleteTarget] = useState<FolderItem | null>(null);

  // Drag-and-drop state
  const dragPayloadRef = useRef<HubDragPayload | null>(null);
  const [draggingKeySet, setDraggingKeySet] = useState<Set<string>>(() => new Set());
  const [dropIndicator, setDropIndicator] = useState<DropIndicator | null>(null);

  // Move to folder modal & batch archive confirm modal
  const [moveModalOpen, setMoveModalOpen] = useState(false);
  const [moveTargetFolderId, setMoveTargetFolderId] = useState<string>("");
  const [archiveConfirmOpen, setArchiveConfirmOpen] = useState(false);

  // Import / Drafts modal
  const [importOpen, setImportOpen] = useState(false);
  const [importInitialTab, setImportInitialTab] = useState<"json" | "drafts">("json");

  // Filter / Group bar
  const [searchText, setSearchText] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [tagFilter, setTagFilter] = useState("all");
  const [groupBy, setGroupBy] = useState<GroupByOption>("none");

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const [deckList, folderList, draftsRes] = await Promise.all([
        api.listQuizDecks() as Promise<QuizDeckWithFolder[]>,
        api.listFolders("quiz").catch(() => [] as FolderItem[]),
        api.listQuizDrafts("pending").catch(() => ({ drafts: [] })),
      ]);
      const deckIdSet = new Set(deckList.map((d) => d.id));
      const folderIdSet = new Set(folderList.map((f) => f.id));

      setDecks(deckList);
      setFolders(folderList);
      setPendingDraftCount(draftsRes.drafts.length);

      setCheckedDeckIds((prev) => {
        const next = new Set<string>();
        prev.forEach((id) => {
          if (deckIdSet.has(id)) next.add(id);
        });
        return next.size === prev.size ? prev : next;
      });
      setCheckedFolderIds((prev) => {
        const next = new Set<string>();
        prev.forEach((id) => {
          if (folderIdSet.has(id)) next.add(id);
        });
        return next.size === prev.size ? prev : next;
      });
      setExpandedFolderIds((prev) => {
        const next = new Set<string>();
        prev.forEach((id) => {
          if (folderIdSet.has(id)) next.add(id);
        });
        return next.size === prev.size ? prev : next;
      });
      setSelectedId((prev) => (prev && deckIdSet.has(prev) ? prev : null));
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData, reloadToken]);

  // Listen to global workspace mutation events from Agent / other views
  useEffect(() => {
    const onWorkspaceMutated = (ev: Event) => {
      const detail = (ev as CustomEvent<{ moduleType?: string; workspaceId?: string }>).detail;
      if (detail?.moduleType === "quiz") {
        void loadData();
      }
    };
    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    return () => window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
  }, [loadData]);

  // Escape key closes lightweight folder/move modals
  useEffect(() => {
    if (!folderCreateOpen && !renameTarget && !moveModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setFolderCreateOpen(false);
        setRenameTarget(null);
        setMoveModalOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [folderCreateOpen, renameTarget, moveModalOpen]);

  useEffect(() => {
    if (!initialWorkspaceId) return;
    if (decks.some((d) => d.id === initialWorkspaceId)) {
      setSelectedId(initialWorkspaceId);
      onConsumeInitialWorkspace?.();
    }
  }, [initialWorkspaceId, decks, onConsumeInitialWorkspace]);

  const activeContextDeckId = activePlayerDeckId || selectedId;
  useEffect(() => {
    const selected = decks.find((d) => d.id === activeContextDeckId) || null;
    if (selected) {
      onActiveWorkspaceChange?.({
        moduleType: "quiz",
        workspaceId: selected.id,
        workspaceTitle: selected.title,
      });
    } else {
      onActiveWorkspaceChange?.(null);
    }
  }, [decks, activeContextDeckId, onActiveWorkspaceChange]);

  const allTags = useMemo(() => {
    const set = new Set<string>();
    for (const d of decks) {
      for (const tag of d.tags || []) {
        if (tag.trim()) set.add(tag.trim());
      }
    }
    return Array.from(set).sort();
  }, [decks]);

  const allQuestionTypes = useMemo(() => {
    const set = new Set<string>();
    for (const d of decks) {
      if (d.question_type) set.add(d.question_type);
    }
    return Array.from(set).sort();
  }, [decks]);

  const hasActiveFilter =
    Boolean(searchText.trim()) || typeFilter !== "all" || tagFilter !== "all";

  const filteredDecks = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return decks.filter((d) => {
      if (typeFilter !== "all" && d.question_type !== typeFilter) return false;
      if (tagFilter !== "all" && !(d.tags || []).includes(tagFilter)) return false;
      if (!q) return true;
      const inTitle = d.title.toLowerCase().includes(q);
      const inDesc = (d.description || "").toLowerCase().includes(q);
      const inTags = (d.tags || []).some((tg) => tg.toLowerCase().includes(q));
      return inTitle || inDesc || inTags;
    });
  }, [decks, searchText, typeFilter, tagFilter]);

  const sortedFolders = useMemo(
    () =>
      [...folders].sort(
        (a, b) => a.sort_order - b.sort_order || a.created_at.localeCompare(b.created_at)
      ),
    [folders]
  );

  const folderIdSet = useMemo(() => new Set(folders.map((f) => f.id)), [folders]);

  const folderEntries = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    const allByFolder = new Map<string, QuizDeckWithFolder[]>();
    const filteredByFolder = new Map<string, QuizDeckWithFolder[]>();

    for (const d of decks) {
      const fid = d.folder_id || "";
      if (fid && folderIdSet.has(fid)) {
        const list = allByFolder.get(fid) || [];
        list.push(d);
        allByFolder.set(fid, list);
      }
    }
    for (const d of filteredDecks) {
      const fid = d.folder_id || "";
      if (fid && folderIdSet.has(fid)) {
        const list = filteredByFolder.get(fid) || [];
        list.push(d);
        filteredByFolder.set(fid, list);
      }
    }

    return sortedFolders
      .map((folder) => {
        const totalDecks = allByFolder.get(folder.id) || [];
        const matchedDecks = filteredByFolder.get(folder.id) || [];
        return { folder, totalDecks, matchedDecks };
      })
      .filter(({ folder, matchedDecks }) => {
        if (!hasActiveFilter) return true;
        if (matchedDecks.length > 0) return true;
        if (typeFilter === "all" && tagFilter === "all" && q) {
          return folder.name.toLowerCase().includes(q);
        }
        return false;
      });
  }, [decks, filteredDecks, sortedFolders, folderIdSet, hasActiveFilter, searchText, typeFilter, tagFilter]);

  const uncategorizedDecks = useMemo(
    () => filteredDecks.filter((d) => !d.folder_id || !folderIdSet.has(d.folder_id)),
    [filteredDecks, folderIdSet]
  );

  const groupedUncategorized = useMemo(() => {
    if (groupBy === "none") {
      return [{ groupKey: "", items: uncategorizedDecks }];
    }
    const map = new Map<string, QuizDeckWithFolder[]>();
    for (const d of uncategorizedDecks) {
      const key =
        groupBy === "question_type"
          ? d.question_type || "unknown"
          : d.source_type || "manual";
      const list = map.get(key) || [];
      list.push(d);
      map.set(key, list);
    }
    return Array.from(map.entries()).map(([groupKey, items]) => ({
      groupKey,
      items,
    }));
  }, [uncategorizedDecks, groupBy]);

  // Selection helpers
  const toggleDeckChecked = (deckId: string) => {
    setCheckedDeckIds((prev) => {
      const next = new Set(prev);
      if (next.has(deckId)) next.delete(deckId);
      else next.add(deckId);
      return next;
    });
  };

  const toggleFolderChecked = (folderId: string) => {
    setCheckedFolderIds((prev) => {
      const next = new Set(prev);
      if (next.has(folderId)) next.delete(folderId);
      else next.add(folderId);
      return next;
    });
  };

  const expandFolder = (folderId: string) => {
    setExpandedFolderIds((prev) => {
      if (prev.has(folderId)) return prev;
      const next = new Set(prev);
      next.add(folderId);
      return next;
    });
  };

  const collapseFolder = (folderId: string) => {
    setExpandedFolderIds((prev) => {
      if (!prev.has(folderId)) return prev;
      const next = new Set(prev);
      next.delete(folderId);
      return next;
    });
  };

  const clearSelection = () => {
    setCheckedDeckIds(new Set());
    setCheckedFolderIds(new Set());
  };

  const openDeckPlayer = (deckId: string, mode: QuizPlayerMode) => {
    setSelectedId(deckId);
    setActivePlayerDeckId(deckId);
    setActivePlayerMode(mode);
  };

  const singleCheckedDeck = useMemo(() => {
    if (checkedDeckIds.size !== 1) return null;
    const onlyId = Array.from(checkedDeckIds)[0];
    return decks.find((d) => d.id === onlyId) || null;
  }, [checkedDeckIds, decks]);

  const singleCheckedFolder = useMemo(() => {
    if (checkedFolderIds.size !== 1) return null;
    const onlyId = Array.from(checkedFolderIds)[0];
    return folders.find((f) => f.id === onlyId) || null;
  }, [checkedFolderIds, folders]);

  const totalCheckedCount = checkedDeckIds.size + checkedFolderIds.size;

  // Deck & folder CRUD handlers
  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = title.trim();
    if (!trimmed) return;
    setCreating(true);
    setErrorMsg("");
    try {
      const tags = tagsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const created = await api.createQuizDeck({
        title: trimmed,
        description: description.trim(),
        tags,
        meta: createDefaultPlayMode
          ? { default_play_mode: createDefaultPlayMode }
          : undefined,
      });
      setTitle("");
      setDescription("");
      setTagsText("");
      setCreateDefaultPlayMode("");
      setShowCreateForm(false);
      await loadData();
      setSelectedId(created.id);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const handleExportDeck = async (deck: QuizDeckSummary) => {
    setErrorMsg("");
    try {
      const payload = await api.exportQuizDeck(deck.id, true);
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${deck.slug || deck.id}.quiz.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = newFolderName.trim();
    if (!name) return;
    setBusyAction(true);
    setErrorMsg("");
    try {
      await api.createFolder({ module_type: "quiz", name });
      setNewFolderName("");
      setFolderCreateOpen(false);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const openRenameFolder = (folder: FolderItem) => {
    setRenameTarget({ kind: "folder", id: folder.id, currentName: folder.name });
    setRenameInputValue(folder.name);
  };

  const openRenameDeck = (deck: QuizDeckWithFolder) => {
    setRenameTarget({ kind: "deck", id: deck.id, currentName: deck.title });
    setRenameInputValue(deck.title);
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renameTarget) return;
    const nextName = renameInputValue.trim();
    if (!nextName) return;
    setBusyAction(true);
    setErrorMsg("");
    try {
      if (renameTarget.kind === "folder") {
        await api.updateFolder(renameTarget.id, { name: nextName });
      } else {
        await api.updateQuizDeck(renameTarget.id, { title: nextName });
      }
      setRenameTarget(null);
      setRenameInputValue("");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  // Drag-and-drop helpers (partitioned ordering + folder move + multi-select drag)
  const resetDragState = useCallback(() => {
    dragPayloadRef.current = null;
    setDraggingKeySet(new Set());
    setDropIndicator(null);
  }, []);

  const persistReorder = useCallback(
    async (
      nextFolders: FolderItem[],
      nextDecks: QuizDeckWithFolder[]
    ) => {
      const folder_orders = nextFolders.map((f, idx) => ({
        id: f.id,
        sort_order: idx,
      }));
      const bucketMap = new Map<string, QuizDeckWithFolder[]>();
      for (const d of nextDecks) {
        const fid = d.folder_id && folderIdSet.has(d.folder_id) ? d.folder_id : "";
        const list = bucketMap.get(fid) || [];
        list.push(d);
        bucketMap.set(fid, list);
      }
      const item_orders: Array<{ id: string; folder_id: string; sort_order: number }> = [];
      bucketMap.forEach((list, fid) => {
        list.forEach((d, idx) => {
          item_orders.push({ id: d.id, folder_id: fid, sort_order: idx });
        });
      });

      const orderById = new Map(item_orders.map((io) => [io.id, io]));
      const optimisticFolders = nextFolders.map((f, idx) => ({ ...f, sort_order: idx }));
      const optimisticDecks = nextDecks
        .map((d) => {
          const entry = orderById.get(d.id);
          return entry
            ? { ...d, folder_id: entry.folder_id, sort_order: entry.sort_order }
            : d;
        })
        .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));

      setFolders(optimisticFolders);
      setDecks(optimisticDecks);

      try {
        await api.reorderFolders({
          module_type: "quiz",
          folder_orders,
          item_orders,
        });
      } catch (err: unknown) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
        await loadData();
      }
    },
    [folderIdSet, loadData]
  );

  const startHubDrag = (
    e: React.DragEvent,
    source: { kind: "folder"; id: string } | { kind: "deck"; id: string }
  ) => {
    let payload: HubDragPayload;
    if (source.kind === "folder") {
      if (checkedFolderIds.has(source.id)) {
        payload = {
          folderIds: sortedFolders
            .filter((f) => checkedFolderIds.has(f.id))
            .map((f) => f.id),
          deckIds: decks
            .filter((d) => checkedDeckIds.has(d.id))
            .map((d) => d.id),
        };
      } else {
        payload = { folderIds: [source.id], deckIds: [] };
      }
    } else {
      if (checkedDeckIds.has(source.id)) {
        payload = {
          folderIds: sortedFolders
            .filter((f) => checkedFolderIds.has(f.id))
            .map((f) => f.id),
          deckIds: decks
            .filter((d) => checkedDeckIds.has(d.id))
            .map((d) => d.id),
        };
      } else {
        payload = { folderIds: [], deckIds: [source.id] };
      }
    }

    dragPayloadRef.current = payload;
    const keys = new Set<string>();
    payload.folderIds.forEach((id) => keys.add(`folder:${id}`));
    payload.deckIds.forEach((id) => keys.add(`deck:${id}`));
    setDraggingKeySet(keys);

    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", JSON.stringify(payload));

    const totalCount = payload.folderIds.length + payload.deckIds.length;
    if (totalCount > 1) {
      const badge = document.createElement("div");
      badge.className = "quiz-drag-ghost-badge";
      badge.textContent = isZh ? `拖拽 ${totalCount} 个项目` : `Dragging ${totalCount} items`;
      document.body.appendChild(badge);
      e.dataTransfer.setDragImage(badge, 16, 16);
      window.requestAnimationFrame(() => {
        badge.remove();
      });
    }
  };

  const applyReorderDecksInBucket = (
    dragDeckIds: string[],
    targetFolderId: string,
    anchorDeckId: string | null,
    position: "before" | "after"
  ) => {
    const dragSet = new Set(dragDeckIds);
    const draggedDecks = decks
      .filter((d) => dragSet.has(d.id))
      .map((d) => ({ ...d, folder_id: targetFolderId }));
    if (draggedDecks.length === 0) return;

    const remaining = decks.filter((d) => !dragSet.has(d.id));
    const otherBuckets = remaining.filter((d) => {
      const fid = d.folder_id && folderIdSet.has(d.folder_id) ? d.folder_id : "";
      return fid !== targetFolderId;
    });
    const targetBucket = remaining.filter((d) => {
      const fid = d.folder_id && folderIdSet.has(d.folder_id) ? d.folder_id : "";
      return fid === targetFolderId;
    });

    let nextBucket: QuizDeckWithFolder[];
    if (!anchorDeckId) {
      nextBucket = [...targetBucket, ...draggedDecks];
    } else {
      const idx = targetBucket.findIndex((d) => d.id === anchorDeckId);
      if (idx < 0) {
        nextBucket = [...targetBucket, ...draggedDecks];
      } else {
        const insertAt = position === "before" ? idx : idx + 1;
        nextBucket = [
          ...targetBucket.slice(0, insertAt),
          ...draggedDecks,
          ...targetBucket.slice(insertAt),
        ];
      }
    }

    void persistReorder(sortedFolders, [...otherBuckets, ...nextBucket]);
  };

  const applyReorderFolders = (
    dragFolderIds: string[],
    targetFolderId: string,
    position: "before" | "after"
  ) => {
    const dragSet = new Set(dragFolderIds);
    if (dragSet.has(targetFolderId)) return;
    const dragged = sortedFolders.filter((f) => dragSet.has(f.id));
    const remaining = sortedFolders.filter((f) => !dragSet.has(f.id));
    const idx = remaining.findIndex((f) => f.id === targetFolderId);
    if (idx < 0) return;
    const insertAt = position === "before" ? idx : idx + 1;
    const nextFolders = [
      ...remaining.slice(0, insertAt),
      ...dragged,
      ...remaining.slice(insertAt),
    ];
    void persistReorder(nextFolders, decks);
  };

  const handleConfirmDeleteFolder = async () => {
    if (!folderDeleteTarget) return;
    const target = folderDeleteTarget;
    setFolderDeleteTarget(null);
    setBusyAction(true);
    setErrorMsg("");
    try {
      await api.deleteFolder(target.id);
      setCheckedFolderIds((prev) => {
        const next = new Set(prev);
        next.delete(target.id);
        return next;
      });
      setExpandedFolderIds((prev) => {
        const next = new Set(prev);
        next.delete(target.id);
        return next;
      });
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleConfirmMoveDecks = async () => {
    const ids = Array.from(checkedDeckIds);
    if (ids.length === 0) return;
    setBusyAction(true);
    setErrorMsg("");
    try {
      await moveQuizDecksToFolder(ids, moveTargetFolderId);
      setMoveModalOpen(false);
      setCheckedDeckIds(new Set());
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleConfirmBatchArchive = async () => {
    const ids = Array.from(checkedDeckIds);
    setArchiveConfirmOpen(false);
    if (ids.length === 0) return;
    setBusyAction(true);
    setErrorMsg("");
    try {
      await batchArchiveQuizDecks(ids);
      setCheckedDeckIds(new Set());
      if (selectedId && ids.includes(selectedId)) setSelectedId(null);
      if (activePlayerDeckId && ids.includes(activePlayerDeckId)) setActivePlayerDeckId(null);
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const activePlayerDeck = decks.find((d) => d.id === activePlayerDeckId) || null;
  if (activePlayerDeck) {
    return (
      <QuizPlayerView
        deck={activePlayerDeck}
        initialMode={activePlayerMode}
        onBack={() => {
          setActivePlayerDeckId(null);
          void loadData();
        }}
        onDeckStatsChanged={() => void loadData()}
      />
    );
  }

  const selectionSummaryText = (() => {
    if (totalCheckedCount === 0) {
      return isZh ? "未选中项目" : "No items selected";
    }
    const parts: string[] = [];
    if (checkedDeckIds.size > 0) {
      parts.push(
        isZh
          ? `${checkedDeckIds.size} 个 Quiz`
          : `${checkedDeckIds.size} ${checkedDeckIds.size === 1 ? "Quiz" : "Quizzes"}`
      );
    }
    if (checkedFolderIds.size > 0) {
      parts.push(
        isZh
          ? `${checkedFolderIds.size} 个文件夹`
          : `${checkedFolderIds.size} ${checkedFolderIds.size === 1 ? "folder" : "folders"}`
      );
    }
    return isZh ? `已选 ${parts.join(" · ")}` : `Selected: ${parts.join(" · ")}`;
  })();

  const renderFolderCard = ({
    folder,
    totalDecks,
    matchedDecks,
  }: {
    folder: FolderItem;
    totalDecks: QuizDeckWithFolder[];
    matchedDecks: QuizDeckWithFolder[];
  }) => {
    const isExpanded = expandedFolderIds.has(folder.id);
    const isFolderChecked = checkedFolderIds.has(folder.id);
    const visibleDecks = hasActiveFilter ? matchedDecks : totalDecks;
    const totalDue = visibleDecks.reduce((acc, d) => acc + (d.due_count ?? 0), 0);
    const countLabel =
      hasActiveFilter && matchedDecks.length !== totalDecks.length
        ? `${matchedDecks.length}/${totalDecks.length}`
        : `${totalDecks.length}`;

    const isDraggingFolder = draggingKeySet.has(`folder:${folder.id}`);
    const isDropInto =
      dropIndicator?.kind === "folder-into" && dropIndicator.folderId === folder.id;
    const isDropBefore =
      dropIndicator?.kind === "folder-order" &&
      dropIndicator.folderId === folder.id &&
      dropIndicator.position === "before";
    const isDropAfter =
      dropIndicator?.kind === "folder-order" &&
      dropIndicator.folderId === folder.id &&
      dropIndicator.position === "after";

    const handleFolderDragOver = (e: React.DragEvent<HTMLDivElement>) => {
      const payload = dragPayloadRef.current;
      if (!payload) return;
      if (payload.deckIds.length > 0) {
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = "move";
        setDropIndicator({ kind: "folder-into", folderId: folder.id });
        return;
      }
      if (payload.folderIds.length > 0 && !payload.folderIds.includes(folder.id)) {
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = "move";
        const rect = e.currentTarget.getBoundingClientRect();
        const pos = e.clientX < rect.left + rect.width / 2 ? "before" : "after";
        setDropIndicator({ kind: "folder-order", folderId: folder.id, position: pos });
      }
    };

    const handleFolderDrop = (e: React.DragEvent<HTMLDivElement>) => {
      const payload = dragPayloadRef.current;
      if (!payload) return;
      e.preventDefault();
      e.stopPropagation();
      if (payload.deckIds.length > 0) {
        applyReorderDecksInBucket(payload.deckIds, folder.id, null, "after");
      } else if (
        payload.folderIds.length > 0 &&
        !payload.folderIds.includes(folder.id)
      ) {
        const rect = e.currentTarget.getBoundingClientRect();
        const pos = e.clientX < rect.left + rect.width / 2 ? "before" : "after";
        applyReorderFolders(payload.folderIds, folder.id, pos);
      }
      resetDragState();
    };

    if (isExpanded) {
      return (
        <div
          key={`folder-${folder.id}`}
          draggable
          onDragStart={(e) => startHubDrag(e, { kind: "folder", id: folder.id })}
          onDragEnd={resetDragState}
          onDragOver={handleFolderDragOver}
          onDrop={handleFolderDrop}
          className={`panel quiz-hub-card quiz-folder-tile--expanded ${
            isFolderChecked ? "is-checked" : ""
          } ${isDraggingFolder ? "is-dragging" : ""} ${
            isDropInto ? "is-drop-into" : ""
          } ${isDropBefore ? "is-drop-before" : ""} ${
            isDropAfter ? "is-drop-after" : ""
          }`}
        >
          <div className="quiz-folder-expanded-header">
            <button
              type="button"
              className="quiz-folder-back-tri"
              title={isZh ? "收起文件夹" : "Collapse folder"}
              aria-label={isZh ? "收起文件夹" : "Collapse folder"}
              onClick={(e) => {
                e.stopPropagation();
                collapseFolder(folder.id);
              }}
            >
              <svg width="10" height="12" viewBox="0 0 10 12" aria-hidden="true">
                <polygon points="8,1 1,6 8,11" fill="currentColor" />
              </svg>
            </button>
            <div className="quiz-title-with-pencil">
              <span className="quiz-folder-expanded-title" title={folder.name}>
                {folder.name}
              </span>
              <button
                type="button"
                className="quiz-rename-pencil-btn"
                title={isZh ? "重命名文件夹" : "Rename folder"}
                aria-label={isZh ? "重命名文件夹" : "Rename folder"}
                onClick={(e) => {
                  e.stopPropagation();
                  openRenameFolder(folder);
                }}
                onDoubleClick={(e) => e.stopPropagation()}
              >
                <PencilIcon />
              </button>
            </div>
            <span className="quiz-folder-expanded-count">({countLabel})</span>
            <input
              type="checkbox"
              className="quiz-square-checkbox"
              checked={isFolderChecked}
              aria-label={folder.name}
              onClick={(e) => e.stopPropagation()}
              onDoubleClick={(e) => e.stopPropagation()}
              onChange={() => toggleFolderChecked(folder.id)}
            />
          </div>

          <div className="quiz-folder-deck-list">
            {visibleDecks.length === 0 ? (
              <div className="quiz-folder-empty">
                {hasActiveFilter
                  ? isZh
                    ? "无匹配 Quiz"
                    : "No matching quizzes"
                  : isZh
                  ? "文件夹为空"
                  : "Empty folder"}
              </div>
            ) : (
              visibleDecks.map((deck) => {
                const isContext = deck.id === selectedId;
                const isDeckChecked = checkedDeckIds.has(deck.id);
                const isDraggingDeck = draggingKeySet.has(`deck:${deck.id}`);
                const isRowBefore =
                  dropIndicator?.kind === "folder-deck-order" &&
                  dropIndicator.folderId === folder.id &&
                  dropIndicator.deckId === deck.id &&
                  dropIndicator.position === "before";
                const isRowAfter =
                  dropIndicator?.kind === "folder-deck-order" &&
                  dropIndicator.folderId === folder.id &&
                  dropIndicator.deckId === deck.id &&
                  dropIndicator.position === "after";
                const dueCount = deck.due_count ?? 0;
                return (
                  <div
                    key={deck.id}
                    draggable
                    onDragStart={(e) => {
                      e.stopPropagation();
                      startHubDrag(e, { kind: "deck", id: deck.id });
                    }}
                    onDragEnd={resetDragState}
                    onDragOver={(e) => {
                      const payload = dragPayloadRef.current;
                      if (!payload || payload.deckIds.length === 0) return;
                      if (payload.deckIds.includes(deck.id)) return;
                      e.preventDefault();
                      e.stopPropagation();
                      e.dataTransfer.dropEffect = "move";
                      const rect = e.currentTarget.getBoundingClientRect();
                      const pos =
                        e.clientY < rect.top + rect.height / 2 ? "before" : "after";
                      setDropIndicator({
                        kind: "folder-deck-order",
                        folderId: folder.id,
                        deckId: deck.id,
                        position: pos,
                      });
                    }}
                    onDrop={(e) => {
                      const payload = dragPayloadRef.current;
                      if (!payload || payload.deckIds.length === 0) return;
                      if (payload.deckIds.includes(deck.id)) return;
                      e.preventDefault();
                      e.stopPropagation();
                      const rect = e.currentTarget.getBoundingClientRect();
                      const pos =
                        e.clientY < rect.top + rect.height / 2 ? "before" : "after";
                      applyReorderDecksInBucket(payload.deckIds, folder.id, deck.id, pos);
                      resetDragState();
                    }}
                    className={`quiz-folder-deck-row ${isContext ? "is-context" : ""} ${
                      isDraggingDeck ? "is-dragging" : ""
                    } ${isRowBefore ? "is-drop-row-before" : ""} ${
                      isRowAfter ? "is-drop-row-after" : ""
                    }`}
                    onClick={() => setSelectedId(deck.id)}
                    onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
                  >
                    <div className="quiz-folder-deck-row-info">
                      <div className="quiz-title-with-pencil">
                        <span className="quiz-folder-deck-row-title" title={deck.title}>
                          {deck.title}
                        </span>
                        <button
                          type="button"
                          className="quiz-rename-pencil-btn"
                          title={isZh ? "重命名 Quiz" : "Rename Quiz"}
                          aria-label={isZh ? "重命名 Quiz" : "Rename Quiz"}
                          onClick={(e) => {
                            e.stopPropagation();
                            openRenameDeck(deck);
                          }}
                          onDoubleClick={(e) => e.stopPropagation()}
                        >
                          <PencilIcon />
                        </button>
                      </div>
                      <span className="quiz-folder-deck-row-sub">
                        <span>{deck.question_type}</span>
                        <span>·</span>
                        <span>
                          {deck.item_count} {t("quiz.itemsUnit")}
                        </span>
                        {dueCount > 0 && (
                          <>
                            <span>·</span>
                            <span style={{ color: "var(--color-accent)", fontWeight: 600 }}>
                              {t("quiz.anki.dueLabel")} {dueCount}
                            </span>
                          </>
                        )}
                      </span>
                    </div>
                    <input
                      type="checkbox"
                      className="quiz-square-checkbox"
                      checked={isDeckChecked}
                      aria-label={deck.title}
                      onClick={(e) => e.stopPropagation()}
                      onDoubleClick={(e) => e.stopPropagation()}
                      onChange={() => toggleDeckChecked(deck.id)}
                    />
                  </div>
                );
              })
            )}
          </div>
        </div>
      );
    }

    return (
      <div
        key={`folder-${folder.id}`}
        draggable
        onDragStart={(e) => startHubDrag(e, { kind: "folder", id: folder.id })}
        onDragEnd={resetDragState}
        onDragOver={handleFolderDragOver}
        onDrop={handleFolderDrop}
        className={`panel quiz-hub-card quiz-folder-tile--collapsed ${
          isFolderChecked ? "is-checked" : ""
        } ${isDraggingFolder ? "is-dragging" : ""} ${
          isDropInto ? "is-drop-into" : ""
        } ${isDropBefore ? "is-drop-before" : ""} ${
          isDropAfter ? "is-drop-after" : ""
        }`}
        onDoubleClick={() => expandFolder(folder.id)}
      >
        <div className="quiz-folder-tile-top">
          <div className="quiz-folder-icon-wrap" aria-hidden="true">
            <svg width="32" height="26" viewBox="0 0 32 26" fill="none">
              <path
                d="M1.5 3.5H12.5L15 6.5H30.5V24.5H1.5V3.5Z"
                fill="currentColor"
                fillOpacity="0.18"
                stroke="currentColor"
                strokeWidth="2"
              />
            </svg>
          </div>
          <input
            type="checkbox"
            className="quiz-square-checkbox"
            checked={isFolderChecked}
            aria-label={folder.name}
            onClick={(e) => e.stopPropagation()}
            onDoubleClick={(e) => e.stopPropagation()}
            onChange={() => toggleFolderChecked(folder.id)}
          />
        </div>

        <div className="quiz-folder-tile-body">
          <div className="quiz-title-with-pencil">
            <div className="quiz-folder-tile-name" title={folder.name}>
              {folder.name}
            </div>
            <button
              type="button"
              className="quiz-rename-pencil-btn"
              title={isZh ? "重命名文件夹" : "Rename folder"}
              aria-label={isZh ? "重命名文件夹" : "Rename folder"}
              onClick={(e) => {
                e.stopPropagation();
                openRenameFolder(folder);
              }}
              onDoubleClick={(e) => e.stopPropagation()}
            >
              <PencilIcon />
            </button>
          </div>
          <div className="muted" style={{ fontSize: 12.5 }}>
            {isZh ? `${countLabel} 个 Quiz` : `${countLabel} decks`}
          </div>
        </div>

        <div className="quiz-folder-tile-meta">
          <span>
            {totalDue > 0 ? (
              <span style={{ color: "var(--color-accent)", fontWeight: 600 }}>
                {t("quiz.anki.dueLabel")} {totalDue}
              </span>
            ) : (
              <span>
                {t("quiz.anki.dueLabel")} 0
              </span>
            )}
          </span>
        </div>
      </div>
    );
  };

  const renderDeckCard = (deck: QuizDeckWithFolder) => {
    const isContext = deck.id === selectedId;
    const isChecked = checkedDeckIds.has(deck.id);
    const isDraggingDeck = draggingKeySet.has(`deck:${deck.id}`);
    const isDropBefore =
      dropIndicator?.kind === "deck-order" &&
      dropIndicator.deckId === deck.id &&
      dropIndicator.position === "before";
    const isDropAfter =
      dropIndicator?.kind === "deck-order" &&
      dropIndicator.deckId === deck.id &&
      dropIndicator.position === "after";
    const dueCount = deck.due_count ?? 0;
    const retiredCount = deck.retired_count ?? 0;

    return (
      <div
        key={deck.id}
        draggable
        onDragStart={(e) => startHubDrag(e, { kind: "deck", id: deck.id })}
        onDragEnd={resetDragState}
        onDragOver={(e) => {
          const payload = dragPayloadRef.current;
          if (!payload || payload.deckIds.length === 0) return;
          if (payload.deckIds.includes(deck.id)) return;
          e.preventDefault();
          e.stopPropagation();
          e.dataTransfer.dropEffect = "move";
          const rect = e.currentTarget.getBoundingClientRect();
          const pos = e.clientX < rect.left + rect.width / 2 ? "before" : "after";
          setDropIndicator({ kind: "deck-order", deckId: deck.id, position: pos });
        }}
        onDrop={(e) => {
          const payload = dragPayloadRef.current;
          if (!payload || payload.deckIds.length === 0) return;
          if (payload.deckIds.includes(deck.id)) return;
          e.preventDefault();
          e.stopPropagation();
          const rect = e.currentTarget.getBoundingClientRect();
          const pos = e.clientX < rect.left + rect.width / 2 ? "before" : "after";
          applyReorderDecksInBucket(payload.deckIds, "", deck.id, pos);
          resetDragState();
        }}
        className={`panel quiz-hub-card ${isContext ? "is-context" : ""} ${
          isChecked ? "is-checked" : ""
        } ${isDraggingDeck ? "is-dragging" : ""} ${
          isDropBefore ? "is-drop-before" : ""
        } ${isDropAfter ? "is-drop-after" : ""}`}
        onClick={() => setSelectedId(deck.id)}
        onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
      >
        <div className="quiz-hub-card-header">
          <div className="quiz-title-with-pencil">
            <strong className="quiz-deck-card-title" title={deck.title}>
              {deck.title}
            </strong>
            <button
              type="button"
              className="quiz-rename-pencil-btn"
              title={isZh ? "重命名 Quiz" : "Rename Quiz"}
              aria-label={isZh ? "重命名 Quiz" : "Rename Quiz"}
              onClick={(e) => {
                e.stopPropagation();
                openRenameDeck(deck);
              }}
              onDoubleClick={(e) => e.stopPropagation()}
            >
              <PencilIcon />
            </button>
          </div>
          <div className="quiz-hub-card-header-right">
            <span className="badge">{deck.question_type}</span>
            <input
              type="checkbox"
              className="quiz-square-checkbox"
              checked={isChecked}
              aria-label={deck.title}
              onClick={(e) => e.stopPropagation()}
              onDoubleClick={(e) => e.stopPropagation()}
              onChange={() => toggleDeckChecked(deck.id)}
            />
          </div>
        </div>

        <div className="muted quiz-deck-card-desc">
          {deck.description || "\u00A0"}
        </div>

        {deck.tags && deck.tags.length > 0 && (
          <div className="quiz-hub-card-tags">
            {deck.tags.slice(0, 4).map((tg) => (
              <span key={tg} className="quiz-tag-chip">
                #{tg}
              </span>
            ))}
          </div>
        )}

        <div className="quiz-deck-card-metrics muted">
          <span>
            {deck.item_count} {t("quiz.itemsUnit")}
          </span>
          <span>·</span>
          <span
            style={{
              color: dueCount > 0 ? "var(--color-accent)" : undefined,
              fontWeight: dueCount > 0 ? 600 : 400,
            }}
          >
            {t("quiz.anki.dueLabel")} {dueCount}
          </span>
          {retiredCount > 0 && (
            <>
              <span>·</span>
              <span>
                {t("quiz.anki.retiredLabel")} {retiredCount}
              </span>
            </>
          )}
        </div>
      </div>
    );
  };

  const hasAnyVisibleItem = folderEntries.length > 0 || uncategorizedDecks.length > 0;

  return (
    <div className="panel quiz-hub-shell">
      {/* Row 1: Header + Persistent Base Actions */}
      <div className="quiz-hub-topbar">
        <h2 style={{ margin: 0 }}>{t("quiz.title")}</h2>
        <div className="quiz-hub-topbar-actions">
          <button
            type="button"
            className="quiz-hub-btn"
            onClick={() => {
              setNewFolderName("");
              setFolderCreateOpen(true);
            }}
          >
            {isZh ? "+ 新建文件夹" : "+ New Folder"}
          </button>
          <button
            type="button"
            className="primary quiz-hub-btn"
            onClick={() => {
              setImportInitialTab(pendingDraftCount > 0 ? "drafts" : "json");
              setImportOpen(true);
            }}
          >
            {t("quiz.import.openBtn")}
            {pendingDraftCount > 0 ? ` (${pendingDraftCount})` : ""}
          </button>
          <button
            type="button"
            className="quiz-hub-btn"
            onClick={() => setShowCreateForm((v) => !v)}
          >
            {showCreateForm ? t("common.cancel") : t("quiz.create.submit")}
          </button>
          <button
            type="button"
            className="quiz-hub-btn"
            onClick={() => void loadData()}
            disabled={loading}
          >
            {t("common.refresh")}
          </button>
        </div>
      </div>

      {/* Row 2: Unified Selection Context Action Bar */}
      <div className="quiz-batch-bar">
        <div className="quiz-batch-summary">
          <span className={totalCheckedCount > 0 ? "quiz-batch-count" : ""}>
            {selectionSummaryText}
          </span>
          {totalCheckedCount > 0 && (
            <button
              type="button"
              className="quiz-hub-btn quiz-hub-btn--clear"
              onClick={clearSelection}
            >
              {isZh ? "清空选中" : "Clear"}
            </button>
          )}
        </div>

        <div className="quiz-batch-actions">
          <button
            type="button"
            className="primary quiz-hub-btn"
            disabled={!singleCheckedDeck || busyAction}
            onClick={() => {
              if (singleCheckedDeck) openDeckPlayer(singleCheckedDeck.id, "quiz");
            }}
          >
            {isZh ? "开始 Quiz" : t("quiz.mode.quiz")}
          </button>
          <button
            type="button"
            className="quiz-hub-btn"
            disabled={!singleCheckedDeck || busyAction}
            onClick={() => {
              if (singleCheckedDeck) openDeckPlayer(singleCheckedDeck.id, "anki");
            }}
          >
            {isZh ? "Anki 复习" : t("quiz.mode.anki")}
            {singleCheckedDeck && (singleCheckedDeck.due_count ?? 0) > 0
              ? ` (${singleCheckedDeck.due_count})`
              : ""}
          </button>
          <button
            type="button"
            className="quiz-hub-btn"
            disabled={!singleCheckedDeck || busyAction}
            onClick={() => {
              if (singleCheckedDeck) void handleExportDeck(singleCheckedDeck);
            }}
          >
            {isZh ? "导出 JSON" : t("quiz.exportBtn")}
          </button>

          <span className="quiz-batch-divider" aria-hidden="true" />

          <button
            type="button"
            className="quiz-hub-btn"
            disabled={checkedDeckIds.size === 0 || busyAction}
            onClick={() => {
              setMoveTargetFolderId(sortedFolders[0]?.id ?? "");
              setMoveModalOpen(true);
            }}
          >
            {isZh ? "移入文件夹" : "Move to Folder"}
          </button>
          <button
            type="button"
            className="danger quiz-hub-btn"
            disabled={checkedDeckIds.size === 0 || busyAction}
            onClick={() => setArchiveConfirmOpen(true)}
          >
            {t("quiz.archiveBtn")}
          </button>

          <span className="quiz-batch-divider" aria-hidden="true" />

          <button
            type="button"
            className="danger quiz-hub-btn"
            disabled={!singleCheckedFolder || busyAction}
            onClick={() => {
              if (singleCheckedFolder) setFolderDeleteTarget(singleCheckedFolder);
            }}
          >
            {isZh ? "删除文件夹" : "Delete Folder"}
          </button>
        </div>
      </div>

      {showCreateForm && (
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="panel row form-row-aligned"
          style={{ gap: 8, flexWrap: "wrap", padding: 12 }}
        >
          <label className="field" style={{ flex: "1 1 180px", marginBottom: 0 }}>
            <span className="field-label">{t("quiz.create.titleLabel")}</span>
            <input
              type="text"
              value={title}
              placeholder={t("quiz.create.titlePlaceholder")}
              disabled={creating}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="field" style={{ flex: "1 1 200px", marginBottom: 0 }}>
            <span className="field-label">{t("quiz.create.descLabel")}</span>
            <input
              type="text"
              value={description}
              placeholder={t("quiz.create.descPlaceholder")}
              disabled={creating}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <label className="field" style={{ flex: "0 1 160px", marginBottom: 0 }}>
            <span className="field-label">{t("quiz.create.tagsLabel")}</span>
            <input
              type="text"
              value={tagsText}
              placeholder={t("quiz.create.tagsPlaceholder")}
              disabled={creating}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </label>
          <div className="field" style={{ flex: "0 1 190px", marginBottom: 0 }}>
            <span className="field-label">{t("quiz.create.defaultPlayModeLabel")}</span>
            <CustomSelect
              value={createDefaultPlayMode}
              onChange={(val) => setCreateDefaultPlayMode(val as "" | QuizPlayModeId)}
              ariaLabel={t("quiz.create.defaultPlayModeLabel")}
              options={[
                { value: "", label: t("quiz.create.defaultPlayModeGlobal") },
                { value: "sequential_card", label: t("quiz.player.styleCard") },
                { value: "visual_grid_match", label: t("quiz.player.styleVisualGrid") },
                { value: "visual_grid_recall", label: t("quiz.player.styleVisualGridRecall") },
              ]}
            />
          </div>
          <button
            type="submit"
            className="primary form-row-btn"
            disabled={creating || !title.trim()}
          >
            {t("quiz.create.submit")}
          </button>
        </form>
      )}

      {/* Filter Bar */}
      <div className="quiz-filter-bar">
        <input
          type="text"
          value={searchText}
          placeholder={t("quiz.filter.searchPlaceholder")}
          onChange={(e) => setSearchText(e.target.value)}
          style={{ flex: "1 1 200px" }}
        />
        <CustomSelect
          className="quiz-filter-select"
          value={typeFilter}
          onChange={setTypeFilter}
          ariaLabel={t("quiz.filter.allTypes")}
          options={[
            { value: "all", label: t("quiz.filter.allTypes") },
            ...allQuestionTypes.map((qt) => ({ value: qt, label: qt })),
          ]}
        />
        {allTags.length > 0 && (
          <CustomSelect
            className="quiz-filter-select"
            value={tagFilter}
            onChange={setTagFilter}
            ariaLabel={t("quiz.filter.allTags")}
            options={[
              { value: "all", label: t("quiz.filter.allTags") },
              ...allTags.map((tg) => ({ value: tg, label: `#${tg}` })),
            ]}
          />
        )}
        <CustomSelect
          className="quiz-filter-select"
          value={groupBy}
          onChange={(val) => setGroupBy(val as GroupByOption)}
          ariaLabel={t("quiz.group.none")}
          options={[
            { value: "none", label: t("quiz.group.none") },
            { value: "question_type", label: t("quiz.group.byType") },
            { value: "source_type", label: t("quiz.group.bySource") },
          ]}
        />
      </div>

      {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}

      {/* Main Grid: Folders + Uncategorized Quiz Cards */}
      <div
        className={`quiz-hub-scroll ${
          dropIndicator?.kind === "top-level" ? "is-drop-top-level" : ""
        }`}
        onDragOver={(e) => {
          const payload = dragPayloadRef.current;
          if (!payload || payload.deckIds.length === 0) return;
          const hasInFolderDeck = payload.deckIds.some((id) => {
            const d = decks.find((item) => item.id === id);
            return Boolean(d?.folder_id && folderIdSet.has(d.folder_id));
          });
          if (!hasInFolderDeck) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "move";
          setDropIndicator({ kind: "top-level" });
        }}
        onDrop={(e) => {
          const payload = dragPayloadRef.current;
          if (!payload || payload.deckIds.length === 0) return;
          const hasInFolderDeck = payload.deckIds.some((id) => {
            const d = decks.find((item) => item.id === id);
            return Boolean(d?.folder_id && folderIdSet.has(d.folder_id));
          });
          if (!hasInFolderDeck) return;
          e.preventDefault();
          applyReorderDecksInBucket(payload.deckIds, "", null, "after");
          resetDragState();
        }}
      >
        {loading && decks.length === 0 && folders.length === 0 ? (
          <div className="muted">{t("common.loading")}</div>
        ) : !hasAnyVisibleItem ? (
          <div className="muted">{t("quiz.empty")}</div>
        ) : groupBy === "none" ? (
          <div className="quiz-hub-grid">
            {folderEntries.map((entry) => renderFolderCard(entry))}
            {uncategorizedDecks.map((deck) => renderDeckCard(deck))}
          </div>
        ) : (
          <>
            {folderEntries.length > 0 && (
              <div style={{ marginBottom: 18 }}>
                <div className="quiz-group-heading">
                  <span>{isZh ? "文件夹" : "Folders"}</span>
                  <span className="muted">({folderEntries.length})</span>
                </div>
                <div className="quiz-hub-grid">
                  {folderEntries.map((entry) => renderFolderCard(entry))}
                </div>
              </div>
            )}
            {groupedUncategorized.map((group) => (
              <div key={group.groupKey || "all"} style={{ marginBottom: 18 }}>
                {group.groupKey && (
                  <div className="quiz-group-heading">
                    <span>{group.groupKey}</span>
                    <span className="muted">({group.items.length})</span>
                  </div>
                )}
                <div className="quiz-hub-grid">
                  {group.items.map((deck) => renderDeckCard(deck))}
                </div>
              </div>
            ))}
          </>
        )}
      </div>

      {/* Import / Drafts Modal */}
      <QuizImportModal
        open={importOpen}
        initialTab={importInitialTab}
        onClose={() => setImportOpen(false)}
        onCommitted={(deckId) => {
          setImportOpen(false);
          setSelectedId(deckId);
          void loadData();
        }}
        onDraftsChanged={() => void loadData()}
      />

      {/* Batch Archive Confirm Modal */}
      <ConfirmModal
        open={archiveConfirmOpen}
        title={t("quiz.archiveConfirmTitle")}
        message={
          checkedDeckIds.size === 1 && singleCheckedDeck
            ? `${t("quiz.archiveConfirmMsg")} "${singleCheckedDeck.title}"`
            : isZh
            ? `确认将已选中的 ${checkedDeckIds.size} 个 Quiz 归档？归档后可在模块管理中恢复。`
            : `Archive ${checkedDeckIds.size} selected quizzes? You can restore them in Modules Manager.`
        }
        confirmLabel={t("quiz.archiveBtn")}
        danger
        onConfirm={() => void handleConfirmBatchArchive()}
        onCancel={() => setArchiveConfirmOpen(false)}
      />

      {/* Delete Folder Confirm Modal */}
      <ConfirmModal
        open={Boolean(folderDeleteTarget)}
        title={isZh ? "删除文件夹" : "Delete Folder"}
        message={
          folderDeleteTarget
            ? isZh
              ? `确认删除文件夹「${folderDeleteTarget.name}」？内含 Quiz 不会被删除，将自动保留在顶层未分类中。`
              : `Delete folder "${folderDeleteTarget.name}"? Quizzes inside will not be deleted and will remain at the top level.`
            : ""
        }
        confirmLabel={t("common.delete")}
        danger
        onConfirm={() => void handleConfirmDeleteFolder()}
        onCancel={() => setFolderDeleteTarget(null)}
      />

      {/* New Folder Modal */}
      {folderCreateOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={isZh ? "新建文件夹" : "New Folder"}
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setFolderCreateOpen(false);
          }}
        >
          <form
            className="modal-dialog modal-dialog--narrow"
            onSubmit={(e) => void handleCreateFolder(e)}
          >
            <div className="modal-header">
              <span className="modal-title-badge">
                {isZh ? "新建文件夹" : "New Folder"}
              </span>
              <button
                type="button"
                className="modal-close-btn"
                aria-label={t("common.close")}
                onClick={() => setFolderCreateOpen(false)}
              >
                ×
              </button>
            </div>
            <div className="modal-body">
              <label className="quiz-hub-modal-field">
                <span className="field-label">
                  {isZh ? "文件夹名称" : "Folder Name"}
                </span>
                <input
                  type="text"
                  className="quiz-hub-modal-input"
                  value={newFolderName}
                  autoFocus
                  disabled={busyAction}
                  placeholder={isZh ? "输入文件夹名称..." : "Enter folder name..."}
                  onChange={(e) => setNewFolderName(e.target.value)}
                />
              </label>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={() => setFolderCreateOpen(false)}
              >
                {t("common.cancel")}
              </button>
              <button
                type="submit"
                className="primary quiz-hub-btn"
                disabled={busyAction || !newFolderName.trim()}
              >
                {t("common.confirm")}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Rename Folder / Quiz Modal */}
      {renameTarget && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={
            renameTarget.kind === "folder"
              ? isZh
                ? "重命名文件夹"
                : "Rename Folder"
              : isZh
              ? "重命名 Quiz"
              : "Rename Quiz"
          }
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setRenameTarget(null);
          }}
        >
          <form
            className="modal-dialog modal-dialog--narrow"
            onSubmit={(e) => void handleRenameSubmit(e)}
          >
            <div className="modal-header">
              <span className="modal-title-badge">
                {renameTarget.kind === "folder"
                  ? isZh
                    ? "重命名文件夹"
                    : "Rename Folder"
                  : isZh
                  ? "重命名 Quiz"
                  : "Rename Quiz"}
              </span>
              <button
                type="button"
                className="modal-close-btn"
                aria-label={t("common.close")}
                onClick={() => setRenameTarget(null)}
              >
                ×
              </button>
            </div>
            <div className="modal-body">
              <label className="quiz-hub-modal-field">
                <span className="field-label">
                  {isZh ? "新名称" : "New Name"}
                </span>
                <input
                  type="text"
                  className="quiz-hub-modal-input"
                  value={renameInputValue}
                  autoFocus
                  disabled={busyAction}
                  onChange={(e) => setRenameInputValue(e.target.value)}
                />
              </label>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={() => setRenameTarget(null)}
              >
                {t("common.cancel")}
              </button>
              <button
                type="submit"
                className="primary quiz-hub-btn"
                disabled={busyAction || !renameInputValue.trim()}
              >
                {t("common.save")}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Move Decks to Folder Modal */}
      {moveModalOpen && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={isZh ? "移入文件夹" : "Move to Folder"}
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setMoveModalOpen(false);
          }}
        >
          <div className="modal-dialog modal-dialog--narrow">
            <div className="modal-header">
              <span className="modal-title-badge">
                {isZh
                  ? `移入文件夹（${checkedDeckIds.size} 个 Quiz）`
                  : `Move to Folder (${checkedDeckIds.size})`}
              </span>
              <button
                type="button"
                className="modal-close-btn"
                aria-label={t("common.close")}
                onClick={() => setMoveModalOpen(false)}
              >
                ×
              </button>
            </div>
            <div className="modal-body">
              <div className="quiz-move-target-list">
                <button
                  type="button"
                  className={`quiz-move-target-btn ${
                    moveTargetFolderId === "" ? "is-selected" : ""
                  }`}
                  onClick={() => setMoveTargetFolderId("")}
                >
                  <span>{isZh ? "移回顶层未分类" : "Top Level (Uncategorized)"}</span>
                </button>
                {sortedFolders.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    className={`quiz-move-target-btn ${
                      moveTargetFolderId === f.id ? "is-selected" : ""
                    }`}
                    onClick={() => setMoveTargetFolderId(f.id)}
                  >
                    <span>{f.name}</span>
                  </button>
                ))}
              </div>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={() => setMoveModalOpen(false)}
              >
                {t("common.cancel")}
              </button>
              <button
                type="button"
                className="primary quiz-hub-btn"
                disabled={busyAction}
                onClick={() => void handleConfirmMoveDecks()}
              >
                {t("common.confirm")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
