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
import { QuizDeckSettingsModal } from "./QuizDeckSettingsModal";
import { QuizImportModal } from "./QuizImportModal";
import { QuizPlayerView, type QuizPlayerMode } from "./QuizPlayerView";
import {
  getDeckI18nMap,
  resolveDeckDescription,
  resolveDeckTitle,
} from "./utils/quizI18n";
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
  label: string;
}

type DropIndicator =
  | { kind: "folder-into"; folderId: string }
  | { kind: "folder-order"; folderId: string; position: "before" | "after" }
  | { kind: "deck-order"; deckId: string; position: "before" | "after" }
  | {
      kind: "folder-deck-order";
      folderId: string;
      deckId: string;
      position: "before" | "after";
    }
  | { kind: "top-level" };

interface ActivePointerDrag {
  payload: HubDragPayload;
  clientX: number;
  clientY: number;
  dropIndicator: DropIndicator | null;
}

const BOTTOM_HEIGHT_KEY = "heron.quizHub.bottomHeight";
const SPLIT_RATIO_KEY = "heron.quizHub.splitRatio";
const DEFAULT_BOTTOM_HEIGHT = 200;
const MIN_BOTTOM_HEIGHT = 120;
const MAX_BOTTOM_HEIGHT = 520;
const DEFAULT_SPLIT_RATIO = 50;
const MIN_SPLIT_RATIO = 20;
const MAX_SPLIT_RATIO = 80;

function readPersistedNumber(
  key: string,
  fallback: number,
  min: number,
  max: number
): number {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return fallback;
    return Math.min(max, Math.max(min, parsed));
  } catch {
    return fallback;
  }
}

function savePersistedNumber(key: string, value: number): void {
  try {
    window.localStorage.setItem(key, String(Math.round(value)));
  } catch {
    // Ignore storage errors
  }
}

function notifyQuizMutated(workspaceId?: string) {
  window.dispatchEvent(
    new CustomEvent("heron:workspace-mutated", {
      detail: { moduleType: "quiz", workspaceId },
    })
  );
}

function isDuplicateError(msg: string): boolean {
  const lower = msg.toLowerCase();
  return (
    lower.includes("409") ||
    lower.includes("duplicate") ||
    lower.includes("already exists") ||
    lower.includes("已存在") ||
    lower.includes("重名")
  );
}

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

const GearIcon: React.FC = () => (
  <svg width="13.5" height="13.5" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="2.2" stroke="currentColor" strokeWidth="1.4" />
    <path
      d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.15 1.15M11.45 11.45l1.15 1.15M12.6 3.4l-1.15 1.15M4.55 11.45L3.4 12.6"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="square"
    />
  </svg>
);

async function quizHubPost<T>(
  path: string,
  body: Record<string, unknown>
): Promise<T> {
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

async function moveQuizDecksToFolder(
  deckIds: string[],
  folderId: string
): Promise<void> {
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
  const [createError, setCreateError] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [createDefaultPlayMode, setCreateDefaultPlayMode] = useState<"" | QuizPlayModeId>("");

  // Folder & deck rename/delete modals
  const [folderCreateOpen, setFolderCreateOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [renameTarget, setRenameTarget] = useState<RenameTarget | null>(null);
  const [renameInputValue, setRenameInputValue] = useState("");
  const [renameError, setRenameError] = useState("");
  const [folderDeleteTarget, setFolderDeleteTarget] = useState<FolderItem | null>(null);

  // Unified dual-tab Deck Settings & Items Editor Modal
  const [settingsDeckId, setSettingsDeckId] = useState<string | null>(null);

  // Pointer-event drag-and-drop state
  const pointerDragRef = useRef<ActivePointerDrag | null>(null);
  const [pointerDrag, setPointerDrag] = useState<ActivePointerDrag | null>(null);

  // Bottom resizable split pane state
  const bottomPaneRef = useRef<HTMLDivElement | null>(null);
  const [bottomHeight, setBottomHeight] = useState<number>(() =>
    readPersistedNumber(
      BOTTOM_HEIGHT_KEY,
      DEFAULT_BOTTOM_HEIGHT,
      MIN_BOTTOM_HEIGHT,
      MAX_BOTTOM_HEIGHT
    )
  );
  const [splitRatio, setSplitRatio] = useState<number>(() =>
    readPersistedNumber(
      SPLIT_RATIO_KEY,
      DEFAULT_SPLIT_RATIO,
      MIN_SPLIT_RATIO,
      MAX_SPLIT_RATIO
    )
  );
  const [resizingAxis, setResizingAxis] = useState<"h" | "v" | null>(null);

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
      setSettingsDeckId((prev) => (prev && deckIdSet.has(prev) ? prev : null));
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
      const detail = (
        ev as CustomEvent<{ moduleType?: string; workspaceId?: string }>
      ).detail;
      if (detail?.moduleType === "quiz") {
        void loadData();
      }
    };
    window.addEventListener("heron:workspace-mutated", onWorkspaceMutated);
    return () =>
      window.removeEventListener("heron:workspace-mutated", onWorkspaceMutated);
  }, [loadData]);

  // Escape key closes lightweight folder/move/rename modals
  useEffect(() => {
    if (!folderCreateOpen && !renameTarget && !moveModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setFolderCreateOpen(false);
        setRenameTarget(null);
        setRenameError("");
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
        workspaceTitle: resolveDeckTitle(selected, lang),
      });
    } else {
      onActiveWorkspaceChange?.(null);
    }
  }, [decks, activeContextDeckId, lang, onActiveWorkspaceChange]);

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
      const i18n = getDeckI18nMap(d.meta);
      const locTitle = resolveDeckTitle(d, lang);
      const locDesc = resolveDeckDescription(d, lang);
      const candidates = [
        d.title,
        d.description || "",
        locTitle,
        locDesc,
        i18n.zh?.title || "",
        i18n.zh?.description || "",
        i18n.en?.title || "",
        i18n.en?.description || "",
      ];
      if (candidates.some((c) => c.toLowerCase().includes(q))) return true;
      return (d.tags || []).some((tg) => tg.toLowerCase().includes(q));
    });
  }, [decks, searchText, typeFilter, tagFilter, lang]);

  const sortedFolders = useMemo(
    () =>
      [...folders].sort(
        (a, b) =>
          a.sort_order - b.sort_order || a.created_at.localeCompare(b.created_at)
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
  }, [
    decks,
    filteredDecks,
    sortedFolders,
    folderIdSet,
    hasActiveFilter,
    searchText,
    typeFilter,
    tagFilter,
  ]);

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

  // Pending Anki decks sorted descending by due_count
  const pendingAnkiDecks = useMemo(
    () =>
      decks
        .filter((d) => (d.due_count ?? 0) > 0)
        .sort(
          (a, b) =>
            (b.due_count ?? 0) - (a.due_count ?? 0) ||
            resolveDeckTitle(a, lang).localeCompare(resolveDeckTitle(b, lang))
        ),
    [decks, lang]
  );

  const totalPendingAnki = useMemo(
    () => pendingAnkiDecks.reduce((acc, d) => acc + (d.due_count ?? 0), 0),
    [pendingAnkiDecks]
  );

  const totalItemsCount = useMemo(
    () => decks.reduce((acc, d) => acc + (d.item_count ?? 0), 0),
    [decks]
  );

  // Selection helpers (single-click vs multi-select checkbox)
  const selectOnlyDeck = (deckId: string) => {
    setCheckedDeckIds(new Set([deckId]));
    setCheckedFolderIds(new Set());
    setSelectedId(deckId);
  };

  const selectOnlyFolder = (folderId: string) => {
    setCheckedFolderIds(new Set([folderId]));
    setCheckedDeckIds(new Set());
    setSelectedId(null);
  };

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
    setSelectedId(null);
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

  const rightPaneDeck = useMemo(() => {
    if (checkedFolderIds.size > 0 || checkedDeckIds.size > 1) return null;
    if (singleCheckedDeck) return singleCheckedDeck;
    if (selectedId) return decks.find((d) => d.id === selectedId) || null;
    return null;
  }, [checkedFolderIds.size, checkedDeckIds.size, singleCheckedDeck, selectedId, decks]);

  const totalCheckedCount = checkedDeckIds.size + checkedFolderIds.size;

  const hasDuplicateDeckTitle = useCallback(
    (candidate: string, excludeDeckId?: string) => {
      const norm = candidate.trim().toLowerCase();
      if (!norm) return false;
      return decks.some(
        (d) =>
          d.id !== excludeDeckId && d.title.trim().toLowerCase() === norm
      );
    },
    [decks]
  );

  // Deck & folder CRUD handlers
  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = title.trim();
    if (!trimmed) return;
    if (hasDuplicateDeckTitle(trimmed)) {
      setCreateError(
        isZh
          ? `已存在同名 Quiz「${trimmed}」，请换一个名称。`
          : `A quiz named "${trimmed}" already exists.`
      );
      return;
    }
    setCreating(true);
    setCreateError("");
    setErrorMsg("");
    try {
      const tags = tagsText
        .split(/[,，]/)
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
      notifyQuizMutated(created.id);
      await loadData();
      selectOnlyDeck(created.id);
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : String(err);
      setCreateError(
        isDuplicateError(rawMsg)
          ? isZh
            ? `Quiz 名称已存在（${rawMsg}）`
            : `Duplicate quiz title (${rawMsg})`
          : rawMsg
      );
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
      notifyQuizMutated();
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const openRenameFolder = (folder: FolderItem) => {
    setRenameError("");
    setRenameTarget({ kind: "folder", id: folder.id, currentName: folder.name });
    setRenameInputValue(folder.name);
  };

  const openRenameDeck = (deck: QuizDeckWithFolder) => {
    setRenameError("");
    const currentDisplay = resolveDeckTitle(deck, lang);
    setRenameTarget({ kind: "deck", id: deck.id, currentName: currentDisplay });
    setRenameInputValue(currentDisplay);
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renameTarget) return;
    const nextName = renameInputValue.trim();
    if (!nextName) return;

    if (
      renameTarget.kind === "deck" &&
      hasDuplicateDeckTitle(nextName, renameTarget.id)
    ) {
      setRenameError(
        isZh
          ? `已存在同名 Quiz「${nextName}」，请换一个名称。`
          : `A quiz named "${nextName}" already exists.`
      );
      return;
    }

    setBusyAction(true);
    setRenameError("");
    setErrorMsg("");
    try {
      if (renameTarget.kind === "folder") {
        await api.updateFolder(renameTarget.id, { name: nextName });
        notifyQuizMutated();
      } else {
        const targetDeck = decks.find((d) => d.id === renameTarget.id);
        const body: {
          title: string;
          meta?: Record<string, unknown>;
        } = { title: nextName };
        // Keep current language meta.i18n[lang].title in sync if already present
        if (targetDeck?.meta?.i18n && typeof targetDeck.meta.i18n === "object") {
          const prevI18n = {
            ...(targetDeck.meta.i18n as Record<string, unknown>),
          };
          const langEntry = prevI18n[lang];
          if (
            langEntry &&
            typeof langEntry === "object" &&
            !Array.isArray(langEntry) &&
            typeof (langEntry as Record<string, unknown>).title === "string" &&
            String((langEntry as Record<string, unknown>).title).trim()
          ) {
            prevI18n[lang] = {
              ...(langEntry as Record<string, unknown>),
              title: nextName,
            };
            body.meta = { ...targetDeck.meta, i18n: prevI18n };
          }
        }
        await api.updateQuizDeck(renameTarget.id, body);
        notifyQuizMutated(renameTarget.id);
      }
      setRenameTarget(null);
      setRenameInputValue("");
      setRenameError("");
      await loadData();
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : String(err);
      setRenameError(
        isDuplicateError(rawMsg)
          ? isZh
            ? `Quiz 名称已存在（${rawMsg}）`
            : `Duplicate quiz title (${rawMsg})`
          : rawMsg
      );
    } finally {
      setBusyAction(false);
    }
  };

  // Drag-and-drop persistence helpers (partitioned ordering + folder move)
  const persistReorder = useCallback(
    async (nextFolders: FolderItem[], nextDecks: QuizDeckWithFolder[]) => {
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
      const item_orders: Array<{
        id: string;
        folder_id: string;
        sort_order: number;
      }> = [];
      bucketMap.forEach((list, fid) => {
        list.forEach((d, idx) => {
          item_orders.push({ id: d.id, folder_id: fid, sort_order: idx });
        });
      });

      const orderById = new Map(item_orders.map((io) => [io.id, io]));
      const optimisticFolders = nextFolders.map((f, idx) => ({
        ...f,
        sort_order: idx,
      }));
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

  const applyReorderDecksInBucket = useCallback(
    (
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
    },
    [decks, folderIdSet, persistReorder, sortedFolders]
  );

  const applyReorderFolders = useCallback(
    (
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
    },
    [sortedFolders, decks, persistReorder]
  );

  // Pointer-event drop target resolution using elementsFromPoint
  const computePointerDropIndicator = useCallback(
    (
      clientX: number,
      clientY: number,
      payload: HubDragPayload
    ): DropIndicator | null => {
      const hitElements = document.elementsFromPoint(clientX, clientY);

      if (payload.deckIds.length > 0) {
        // 1. Check folder-internal deck row first
        for (const el of hitElements) {
          if (!(el instanceof HTMLElement)) continue;
          const deckId = el.getAttribute("data-hub-folder-deck-id");
          const folderId = el.getAttribute("data-hub-parent-folder-id");
          if (deckId && folderId) {
            if (payload.deckIds.includes(deckId)) return null;
            const rect = el.getBoundingClientRect();
            const pos =
              clientY < rect.top + rect.height / 2 ? "before" : "after";
            return {
              kind: "folder-deck-order",
              folderId,
              deckId,
              position: pos,
            };
          }
        }

        // 2. Check folder card (collapsed or expanded) -> drop into folder
        for (const el of hitElements) {
          if (!(el instanceof HTMLElement)) continue;
          const folderId = el.getAttribute("data-hub-folder-id");
          if (folderId && !payload.folderIds.includes(folderId)) {
            return { kind: "folder-into", folderId };
          }
        }

        // 3. Check top-level deck card -> reorder before/after
        for (const el of hitElements) {
          if (!(el instanceof HTMLElement)) continue;
          const deckId = el.getAttribute("data-hub-deck-id");
          if (deckId) {
            if (payload.deckIds.includes(deckId)) return null;
            const rect = el.getBoundingClientRect();
            const pos =
              clientX < rect.left + rect.width / 2 ? "before" : "after";
            return { kind: "deck-order", deckId, position: pos };
          }
        }

        // 4. Check top-level grid container -> move in-folder decks out
        const hasInFolderDeck = payload.deckIds.some((id) => {
          const d = decks.find((item) => item.id === id);
          return Boolean(d?.folder_id && folderIdSet.has(d.folder_id));
        });
        if (hasInFolderDeck) {
          for (const el of hitElements) {
            if (!(el instanceof HTMLElement)) continue;
            if (el.getAttribute("data-hub-top-grid") === "1") {
              return { kind: "top-level" };
            }
          }
        }
        return null;
      }

      if (payload.folderIds.length > 0) {
        for (const el of hitElements) {
          if (!(el instanceof HTMLElement)) continue;
          const folderId = el.getAttribute("data-hub-folder-id");
          if (folderId && !payload.folderIds.includes(folderId)) {
            const rect = el.getBoundingClientRect();
            const pos =
              clientX < rect.left + rect.width / 2 ? "before" : "after";
            return { kind: "folder-order", folderId, position: pos };
          }
        }
      }

      return null;
    },
    [decks, folderIdSet]
  );

  // Keep fresh callbacks accessible inside window listeners
  const commitDropRef = useRef<
    (payload: HubDragPayload, indicator: DropIndicator | null) => void
  >(() => {});
  commitDropRef.current = (payload, indicator) => {
    if (!indicator) return;
    if (indicator.kind === "folder-into" && payload.deckIds.length > 0) {
      applyReorderDecksInBucket(payload.deckIds, indicator.folderId, null, "after");
    } else if (
      indicator.kind === "folder-deck-order" &&
      payload.deckIds.length > 0
    ) {
      applyReorderDecksInBucket(
        payload.deckIds,
        indicator.folderId,
        indicator.deckId,
        indicator.position
      );
    } else if (indicator.kind === "deck-order" && payload.deckIds.length > 0) {
      applyReorderDecksInBucket(
        payload.deckIds,
        "",
        indicator.deckId,
        indicator.position
      );
    } else if (indicator.kind === "top-level" && payload.deckIds.length > 0) {
      applyReorderDecksInBucket(payload.deckIds, "", null, "after");
    } else if (
      indicator.kind === "folder-order" &&
      payload.folderIds.length > 0
    ) {
      applyReorderFolders(
        payload.folderIds,
        indicator.folderId,
        indicator.position
      );
    }
  };

  const computeDropRef = useRef(computePointerDropIndicator);
  computeDropRef.current = computePointerDropIndicator;

  const isPointerDragging = pointerDrag !== null;
  useEffect(() => {
    if (!isPointerDragging) return;

    const handleMove = (e: PointerEvent) => {
      const current = pointerDragRef.current;
      if (!current) return;
      const nextIndicator = computeDropRef.current(
        e.clientX,
        e.clientY,
        current.payload
      );
      const nextState: ActivePointerDrag = {
        payload: current.payload,
        clientX: e.clientX,
        clientY: e.clientY,
        dropIndicator: nextIndicator,
      };
      pointerDragRef.current = nextState;
      setPointerDrag(nextState);
    };

    const finish = (commit: boolean) => {
      const current = pointerDragRef.current;
      pointerDragRef.current = null;
      setPointerDrag(null);
      if (commit && current) {
        commitDropRef.current(current.payload, current.dropIndicator);
      }
    };

    const handleUp = () => finish(true);
    const handleCancel = () => finish(false);
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") finish(false);
    };

    window.addEventListener("pointermove", handleMove);
    window.addEventListener("pointerup", handleUp);
    window.addEventListener("pointercancel", handleCancel);
    window.addEventListener("keydown", handleKey);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      window.removeEventListener("pointerup", handleUp);
      window.removeEventListener("pointercancel", handleCancel);
      window.removeEventListener("keydown", handleKey);
    };
  }, [isPointerDragging]);

  const startPointerDrag = (
    e: React.PointerEvent<HTMLElement>,
    source: { kind: "folder"; id: string } | { kind: "deck"; id: string }
  ) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();

    let payload: HubDragPayload;
    if (source.kind === "folder") {
      if (checkedFolderIds.has(source.id)) {
        const fIds = sortedFolders
          .filter((f) => checkedFolderIds.has(f.id))
          .map((f) => f.id);
        const dIds = decks
          .filter((d) => checkedDeckIds.has(d.id))
          .map((d) => d.id);
        const total = fIds.length + dIds.length;
        const singleFolder = sortedFolders.find((f) => f.id === source.id);
        payload = {
          folderIds: fIds,
          deckIds: dIds,
          label:
            total > 1
              ? isZh
                ? `拖拽 ${total} 个项目`
                : `Dragging ${total} items`
              : singleFolder?.name || "",
        };
      } else {
        const singleFolder = sortedFolders.find((f) => f.id === source.id);
        payload = {
          folderIds: [source.id],
          deckIds: [],
          label: singleFolder?.name || "",
        };
      }
    } else {
      if (checkedDeckIds.has(source.id)) {
        const fIds = sortedFolders
          .filter((f) => checkedFolderIds.has(f.id))
          .map((f) => f.id);
        const dIds = decks
          .filter((d) => checkedDeckIds.has(d.id))
          .map((d) => d.id);
        const total = fIds.length + dIds.length;
        const singleDeck = decks.find((d) => d.id === source.id);
        payload = {
          folderIds: fIds,
          deckIds: dIds,
          label:
            total > 1
              ? isZh
                ? `拖拽 ${total} 个项目`
                : `Dragging ${total} items`
              : singleDeck
              ? resolveDeckTitle(singleDeck, lang)
              : "",
        };
      } else {
        const singleDeck = decks.find((d) => d.id === source.id);
        payload = {
          folderIds: [],
          deckIds: [source.id],
          label: singleDeck ? resolveDeckTitle(singleDeck, lang) : "",
        };
      }
    }

    const initial: ActivePointerDrag = {
      payload,
      clientX: e.clientX,
      clientY: e.clientY,
      dropIndicator: null,
    };
    pointerDragRef.current = initial;
    setPointerDrag(initial);
  };

  // Bottom split pane resize handlers
  const handleStartHorizontalResize = (
    e: React.PointerEvent<HTMLDivElement>
  ) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const startY = e.clientY;
    const startHeight = bottomHeight;
    let latestHeight = startHeight;
    setResizingAxis("h");

    const onMove = (ev: PointerEvent) => {
      const delta = startY - ev.clientY;
      latestHeight = Math.min(
        MAX_BOTTOM_HEIGHT,
        Math.max(MIN_BOTTOM_HEIGHT, startHeight + delta)
      );
      setBottomHeight(latestHeight);
    };
    const onUp = () => {
      setResizingAxis(null);
      savePersistedNumber(BOTTOM_HEIGHT_KEY, latestHeight);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };

  const handleStartVerticalResize = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const container = bottomPaneRef.current;
    if (!container) return;
    e.preventDefault();
    const rect = container.getBoundingClientRect();
    let latestRatio = splitRatio;
    setResizingAxis("v");

    const onMove = (ev: PointerEvent) => {
      if (rect.width <= 0) return;
      const pct = ((ev.clientX - rect.left) / rect.width) * 100;
      latestRatio = Math.min(MAX_SPLIT_RATIO, Math.max(MIN_SPLIT_RATIO, pct));
      setSplitRatio(latestRatio);
    };
    const onUp = () => {
      setResizingAxis(null);
      savePersistedNumber(SPLIT_RATIO_KEY, latestRatio);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };

  const draggingKeySet = useMemo(() => {
    const keys = new Set<string>();
    if (!pointerDrag) return keys;
    pointerDrag.payload.folderIds.forEach((id) => keys.add(`folder:${id}`));
    pointerDrag.payload.deckIds.forEach((id) => keys.add(`deck:${id}`));
    return keys;
  }, [pointerDrag]);

  const dropIndicator = pointerDrag?.dropIndicator ?? null;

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
      notifyQuizMutated();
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
      notifyQuizMutated();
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
      if (activePlayerDeckId && ids.includes(activePlayerDeckId))
        setActivePlayerDeckId(null);
      notifyQuizMutated();
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const settingsDeck = useMemo(
    () => (settingsDeckId ? decks.find((d) => d.id === settingsDeckId) || null : null),
    [decks, settingsDeckId]
  );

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
          : `${checkedDeckIds.size} ${
              checkedDeckIds.size === 1 ? "Quiz" : "Quizzes"
            }`
      );
    }
    if (checkedFolderIds.size > 0) {
      parts.push(
        isZh
          ? `${checkedFolderIds.size} 个文件夹`
          : `${checkedFolderIds.size} ${
              checkedFolderIds.size === 1 ? "folder" : "folders"
            }`
      );
    }
    return isZh ? `已选 ${parts.join(" · ")}` : `Selected: ${parts.join(" · ")}`;
  })();

  const dragHandleLabel = isZh ? "拖动排序或移动" : "Drag to reorder or move";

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
      dropIndicator?.kind === "folder-into" &&
      dropIndicator.folderId === folder.id;
    const isDropBefore =
      dropIndicator?.kind === "folder-order" &&
      dropIndicator.folderId === folder.id &&
      dropIndicator.position === "before";
    const isDropAfter =
      dropIndicator?.kind === "folder-order" &&
      dropIndicator.folderId === folder.id &&
      dropIndicator.position === "after";

    if (isExpanded) {
      return (
        <div
          key={`folder-${folder.id}`}
          data-hub-folder-id={folder.id}
          className={`panel quiz-hub-card quiz-folder-tile--expanded ${
            isFolderChecked ? "is-checked" : ""
          } ${isDraggingFolder ? "is-dragging" : ""} ${
            isDropInto ? "is-drop-into" : ""
          } ${isDropBefore ? "is-drop-before" : ""} ${
            isDropAfter ? "is-drop-after" : ""
          }`}
        >
          <button
            type="button"
            className="snap-drag-triangle quiz-drag-triangle"
            title={dragHandleLabel}
            aria-label={dragHandleLabel}
            onPointerDown={(e) =>
              startPointerDrag(e, { kind: "folder", id: folder.id })
            }
            onClick={(e) => e.stopPropagation()}
            onDoubleClick={(e) => e.stopPropagation()}
          />
          <div
            className="quiz-folder-expanded-header"
            onClick={() => selectOnlyFolder(folder.id)}
          >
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
                const displayTitle = resolveDeckTitle(deck, lang);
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
                    data-hub-folder-deck-id={deck.id}
                    data-hub-parent-folder-id={folder.id}
                    className={`quiz-folder-deck-row ${
                      isContext || isDeckChecked ? "is-context" : ""
                    } ${isDraggingDeck ? "is-dragging" : ""} ${
                      isRowBefore ? "is-drop-row-before" : ""
                    } ${isRowAfter ? "is-drop-row-after" : ""}`}
                    onClick={() => selectOnlyDeck(deck.id)}
                    onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
                  >
                    <button
                      type="button"
                      className="snap-drag-triangle quiz-drag-triangle quiz-drag-triangle--row"
                      title={dragHandleLabel}
                      aria-label={dragHandleLabel}
                      onPointerDown={(e) =>
                        startPointerDrag(e, { kind: "deck", id: deck.id })
                      }
                      onClick={(e) => e.stopPropagation()}
                      onDoubleClick={(e) => e.stopPropagation()}
                    />
                    <div className="quiz-folder-deck-row-info">
                      <div className="quiz-title-with-pencil">
                        <span
                          className="quiz-folder-deck-row-title"
                          title={displayTitle}
                        >
                          {displayTitle}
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
                            <span
                              style={{
                                color: "var(--color-accent)",
                                fontWeight: 600,
                              }}
                            >
                              {t("quiz.anki.dueLabel")} {dueCount}
                            </span>
                          </>
                        )}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="quiz-gear-btn"
                      title={isZh ? "设置与题目编辑" : "Settings & Items"}
                      aria-label={isZh ? "设置与题目编辑" : "Settings & Items"}
                      onClick={(e) => {
                        e.stopPropagation();
                        setSettingsDeckId(deck.id);
                      }}
                      onDoubleClick={(e) => e.stopPropagation()}
                    >
                      <GearIcon />
                    </button>
                    <input
                      type="checkbox"
                      className="quiz-square-checkbox"
                      checked={isDeckChecked}
                      aria-label={displayTitle}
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
        data-hub-folder-id={folder.id}
        className={`panel quiz-hub-card quiz-folder-tile--collapsed ${
          isFolderChecked ? "is-checked" : ""
        } ${isDraggingFolder ? "is-dragging" : ""} ${
          isDropInto ? "is-drop-into" : ""
        } ${isDropBefore ? "is-drop-before" : ""} ${
          isDropAfter ? "is-drop-after" : ""
        }`}
        onClick={() => selectOnlyFolder(folder.id)}
        onDoubleClick={() => expandFolder(folder.id)}
      >
        <button
          type="button"
          className="snap-drag-triangle quiz-drag-triangle"
          title={dragHandleLabel}
          aria-label={dragHandleLabel}
          onPointerDown={(e) =>
            startPointerDrag(e, { kind: "folder", id: folder.id })
          }
          onClick={(e) => e.stopPropagation()}
          onDoubleClick={(e) => e.stopPropagation()}
        />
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
              <span>{t("quiz.anki.dueLabel")} 0</span>
            )}
          </span>
        </div>
      </div>
    );
  };

  const renderDeckCard = (deck: QuizDeckWithFolder) => {
    const displayTitle = resolveDeckTitle(deck, lang);
    const displayDesc = resolveDeckDescription(deck, lang);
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
        data-hub-deck-id={deck.id}
        className={`panel quiz-hub-card ${isContext ? "is-context" : ""} ${
          isChecked ? "is-checked" : ""
        } ${isDraggingDeck ? "is-dragging" : ""} ${
          isDropBefore ? "is-drop-before" : ""
        } ${isDropAfter ? "is-drop-after" : ""}`}
        onClick={() => selectOnlyDeck(deck.id)}
        onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
      >
        <button
          type="button"
          className="snap-drag-triangle quiz-drag-triangle"
          title={dragHandleLabel}
          aria-label={dragHandleLabel}
          onPointerDown={(e) =>
            startPointerDrag(e, { kind: "deck", id: deck.id })
          }
          onClick={(e) => e.stopPropagation()}
          onDoubleClick={(e) => e.stopPropagation()}
        />
        <div className="quiz-hub-card-header">
          <div className="quiz-title-with-pencil">
            <strong className="quiz-deck-card-title" title={displayTitle}>
              {displayTitle}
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
              aria-label={displayTitle}
              onClick={(e) => e.stopPropagation()}
              onDoubleClick={(e) => e.stopPropagation()}
              onChange={() => toggleDeckChecked(deck.id)}
            />
          </div>
        </div>

        <div className="muted quiz-deck-card-desc">
          {displayDesc || "\u00A0"}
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

        <div className="quiz-deck-card-footer">
          <button
            type="button"
            className="quiz-gear-btn"
            title={isZh ? "设置与题目编辑" : "Settings & Items"}
            aria-label={isZh ? "设置与题目编辑" : "Settings & Items"}
            onClick={(e) => {
              e.stopPropagation();
              setSettingsDeckId(deck.id);
            }}
            onDoubleClick={(e) => e.stopPropagation()}
          >
            <GearIcon />
          </button>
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
      </div>
    );
  };

  const hasAnyVisibleItem =
    folderEntries.length > 0 || uncategorizedDecks.length > 0;

  return (
    <div
      className={`panel quiz-hub-shell ${
        resizingAxis ? "quiz-hub-shell--resizing" : ""
      }`}
    >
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
            onClick={() => {
              setCreateError("");
              setShowCreateForm((v) => !v);
            }}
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
          className="panel"
          style={{ display: "flex", flexDirection: "column", gap: 8, padding: 12 }}
        >
          <div className="row form-row-aligned" style={{ gap: 8, flexWrap: "wrap" }}>
            <label className="field" style={{ flex: "1 1 180px", marginBottom: 0 }}>
              <span className="field-label">{t("quiz.create.titleLabel")}</span>
              <input
                type="text"
                value={title}
                placeholder={t("quiz.create.titlePlaceholder")}
                disabled={creating}
                onChange={(e) => {
                  setTitle(e.target.value);
                  if (createError) setCreateError("");
                }}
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
              <span className="field-label">
                {t("quiz.create.defaultPlayModeLabel")}
              </span>
              <CustomSelect
                value={createDefaultPlayMode}
                onChange={(val) =>
                  setCreateDefaultPlayMode(val as "" | QuizPlayModeId)
                }
                ariaLabel={t("quiz.create.defaultPlayModeLabel")}
                options={[
                  { value: "", label: t("quiz.create.defaultPlayModeGlobal") },
                  { value: "sequential_card", label: t("quiz.player.styleCard") },
                  {
                    value: "visual_grid_match",
                    label: t("quiz.player.styleVisualGrid"),
                  },
                  {
                    value: "visual_grid_recall",
                    label: t("quiz.player.styleVisualGridRecall"),
                  },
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
          </div>
          {createError && (
            <div
              className="status-inline status-inline--error"
              style={{ fontSize: 12.5, padding: "6px 10px" }}
            >
              {createError}
            </div>
          )}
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
        data-hub-top-grid="1"
        className={`quiz-hub-scroll ${
          dropIndicator?.kind === "top-level" ? "is-drop-top-level" : ""
        }`}
        onClick={(e) => {
          if (e.target === e.currentTarget) clearSelection();
        }}
      >
        {loading && decks.length === 0 && folders.length === 0 ? (
          <div className="muted">{t("common.loading")}</div>
        ) : !hasAnyVisibleItem ? (
          <div className="muted">{t("quiz.empty")}</div>
        ) : groupBy === "none" ? (
          <div
            className="quiz-hub-grid"
            onClick={(e) => {
              if (e.target === e.currentTarget) clearSelection();
            }}
          >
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
                <div
                  className="quiz-hub-grid"
                  onClick={(e) => {
                    if (e.target === e.currentTarget) clearSelection();
                  }}
                >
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
                <div
                  className="quiz-hub-grid"
                  onClick={(e) => {
                    if (e.target === e.currentTarget) clearSelection();
                  }}
                >
                  {group.items.map((deck) => renderDeckCard(deck))}
                </div>
              </div>
            ))}
          </>
        )}
      </div>

      {/* Horizontal Splitter */}
      <div
        className={`quiz-hub-h-splitter ${
          resizingAxis === "h" ? "is-dragging" : ""
        }`}
        role="separator"
        aria-orientation="horizontal"
        aria-label={isZh ? "调整底部面板高度" : "Resize bottom pane height"}
        onPointerDown={handleStartHorizontalResize}
      />

      {/* Bottom Resizable Left / Right Split Pane */}
      <div
        ref={bottomPaneRef}
        className="quiz-hub-bottom-pane"
        style={{ height: bottomHeight }}
      >
        {/* Left Pane: Pending Anki List */}
        <div
          className="quiz-hub-bottom-left"
          style={{ width: `${splitRatio}%`, flexShrink: 0 }}
        >
          <div className="quiz-hub-bottom-header">
            <span>{isZh ? "待复习 Anki" : "Pending Anki"}</span>
            <span className="quiz-due-badge">{totalPendingAnki}</span>
          </div>
          <div className="quiz-hub-bottom-scroll">
            {pendingAnkiDecks.length === 0 ? (
              <div className="muted" style={{ padding: 12, fontSize: 12.5 }}>
                {isZh ? "暂无待复习项目" : "No pending Anki reviews"}
              </div>
            ) : (
              pendingAnkiDecks.map((deck) => {
                const displayTitle = resolveDeckTitle(deck, lang);
                return (
                  <button
                    key={deck.id}
                    type="button"
                    className="quiz-pending-anki-row"
                    title={displayTitle}
                    onClick={() => openDeckPlayer(deck.id, "anki")}
                  >
                    <span className="quiz-pending-anki-title">
                      {displayTitle}
                    </span>
                    <span className="quiz-due-badge">{deck.due_count ?? 0}</span>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Vertical Splitter */}
        <div
          className={`quiz-hub-v-splitter ${
            resizingAxis === "v" ? "is-dragging" : ""
          }`}
          role="separator"
          aria-orientation="vertical"
          aria-label={isZh ? "调整左右分栏比例" : "Resize split pane ratio"}
          onPointerDown={handleStartVerticalResize}
        />

        {/* Right Pane: Selected Quiz / Overview */}
        <div className="quiz-hub-bottom-right" style={{ flex: 1 }}>
          <div className="quiz-hub-bottom-header">
            <span>
              {rightPaneDeck
                ? isZh
                  ? "选中 Quiz"
                  : "Selected Quiz"
                : isZh
                ? "概览"
                : "Overview"}
            </span>
            {rightPaneDeck && (
              <span className="badge">{rightPaneDeck.question_type}</span>
            )}
          </div>
          <div className="quiz-hub-bottom-scroll">
            {rightPaneDeck ? (
              <div className="quiz-hub-overview-body">
                <div style={{ fontSize: 14, fontWeight: 700 }}>
                  {resolveDeckTitle(rightPaneDeck, lang)}
                </div>
                {resolveDeckDescription(rightPaneDeck, lang) && (
                  <div className="muted" style={{ fontSize: 12.5 }}>
                    {resolveDeckDescription(rightPaneDeck, lang)}
                  </div>
                )}
                {rightPaneDeck.tags && rightPaneDeck.tags.length > 0 && (
                  <div className="quiz-hub-card-tags">
                    {rightPaneDeck.tags.map((tg) => (
                      <span key={tg} className="quiz-tag-chip">
                        #{tg}
                      </span>
                    ))}
                  </div>
                )}
                <div
                  className="muted"
                  style={{ display: "flex", gap: 12, fontSize: 12 }}
                >
                  <span>
                    {rightPaneDeck.item_count} {t("quiz.itemsUnit")}
                  </span>
                  <span
                    style={{
                      color:
                        (rightPaneDeck.due_count ?? 0) > 0
                          ? "var(--color-accent)"
                          : undefined,
                      fontWeight:
                        (rightPaneDeck.due_count ?? 0) > 0 ? 700 : 400,
                    }}
                  >
                    {t("quiz.anki.dueLabel")} {rightPaneDeck.due_count ?? 0}
                  </span>
                  {(rightPaneDeck.retired_count ?? 0) > 0 && (
                    <span>
                      {t("quiz.anki.retiredLabel")}{" "}
                      {rightPaneDeck.retired_count}
                    </span>
                  )}
                </div>
                <div className="quiz-hub-overview-actions">
                  <button
                    type="button"
                    className="primary quiz-compact-btn"
                    onClick={() => openDeckPlayer(rightPaneDeck.id, "quiz")}
                  >
                    {isZh ? "开始 Quiz" : "Start Quiz"}
                  </button>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    onClick={() => openDeckPlayer(rightPaneDeck.id, "anki")}
                  >
                    {isZh ? "Anki 复习" : "Anki Review"}
                  </button>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    onClick={() => setSettingsDeckId(rightPaneDeck.id)}
                  >
                    {isZh ? "设置编辑" : "Settings & Items"}
                  </button>
                </div>
              </div>
            ) : (
              <div className="quiz-hub-overview-body">
                <div className="quiz-hub-overview-stats">
                  <div className="quiz-hub-stat-cell">
                    <span className="quiz-hub-stat-value">{decks.length}</span>
                    <span className="quiz-hub-stat-label">
                      {isZh ? "Quiz 总数" : "Total Quizzes"}
                    </span>
                  </div>
                  <div className="quiz-hub-stat-cell">
                    <span className="quiz-hub-stat-value">
                      {totalItemsCount}
                    </span>
                    <span className="quiz-hub-stat-label">
                      {isZh ? "题目总数" : "Total Items"}
                    </span>
                  </div>
                  <div className="quiz-hub-stat-cell">
                    <span
                      className="quiz-hub-stat-value"
                      style={{
                        color:
                          totalPendingAnki > 0
                            ? "var(--color-accent)"
                            : undefined,
                      }}
                    >
                      {totalPendingAnki}
                    </span>
                    <span className="quiz-hub-stat-label">
                      {isZh ? "待复习 Anki" : "Pending Anki"}
                    </span>
                  </div>
                  <div className="quiz-hub-stat-cell">
                    <span className="quiz-hub-stat-value">
                      {folders.length}
                    </span>
                    <span className="quiz-hub-stat-label">
                      {isZh ? "文件夹" : "Folders"}
                    </span>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Floating ghost badge during active pointer drag */}
      {pointerDrag && (
        <div
          className="quiz-drag-ghost-badge"
          aria-hidden="true"
          style={{
            left: pointerDrag.clientX + 14,
            top: pointerDrag.clientY + 14,
          }}
        >
          {pointerDrag.payload.label ||
            (isZh ? "移动项目" : "Moving item")}
        </div>
      )}

      {/* Unified Dual-Tab Deck Settings & Items Editor Modal */}
      <QuizDeckSettingsModal
        open={Boolean(settingsDeck)}
        deck={settingsDeck}
        allDecks={decks}
        onClose={() => setSettingsDeckId(null)}
        onSaved={() => void loadData()}
      />

      {/* Import / Drafts Modal */}
      <QuizImportModal
        open={importOpen}
        initialTab={importInitialTab}
        onClose={() => setImportOpen(false)}
        onCommitted={(deckId) => {
          setImportOpen(false);
          selectOnlyDeck(deckId);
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
            ? `${t("quiz.archiveConfirmMsg")} "${resolveDeckTitle(
                singleCheckedDeck,
                lang
              )}"`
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
                  placeholder={
                    isZh ? "输入文件夹名称..." : "Enter folder name..."
                  }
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
            if (e.target === e.currentTarget) {
              setRenameTarget(null);
              setRenameError("");
            }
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
                onClick={() => {
                  setRenameTarget(null);
                  setRenameError("");
                }}
              >
                ×
              </button>
            </div>
            <div className="modal-body" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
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
                  onChange={(e) => {
                    setRenameInputValue(e.target.value);
                    if (renameError) setRenameError("");
                  }}
                />
              </label>
              {renameError && (
                <div
                  className="status-inline status-inline--error"
                  style={{ fontSize: 12.5, padding: "6px 10px" }}
                >
                  {renameError}
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={() => {
                  setRenameTarget(null);
                  setRenameError("");
                }}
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
                  <span>
                    {isZh ? "移回顶层未分类" : "Top Level (Uncategorized)"}
                  </span>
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
