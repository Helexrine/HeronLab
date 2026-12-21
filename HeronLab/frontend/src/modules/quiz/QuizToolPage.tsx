import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, type FolderItem, type QuizDeckSummary } from "../../api";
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

  // Folder modals
  const [folderCreateOpen, setFolderCreateOpen] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [folderRenameTarget, setFolderRenameTarget] = useState<FolderItem | null>(null);
  const [renameFolderName, setRenameFolderName] = useState("");
  const [folderDeleteTarget, setFolderDeleteTarget] = useState<FolderItem | null>(null);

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
    if (!folderCreateOpen && !folderRenameTarget && !moveModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setFolderCreateOpen(false);
        setFolderRenameTarget(null);
        setMoveModalOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [folderCreateOpen, folderRenameTarget, moveModalOpen]);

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
      });
      setTitle("");
      setDescription("");
      setTagsText("");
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

  const handleRenameFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!folderRenameTarget) return;
    const name = renameFolderName.trim();
    if (!name) return;
    setBusyAction(true);
    setErrorMsg("");
    try {
      await api.updateFolder(folderRenameTarget.id, { name });
      setFolderRenameTarget(null);
      setRenameFolderName("");
      await loadData();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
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

    if (isExpanded) {
      return (
        <div
          key={`folder-${folder.id}`}
          className={`panel quiz-hub-card quiz-folder-tile--expanded ${
            isFolderChecked ? "is-checked" : ""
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
            <span className="quiz-folder-expanded-title" title={folder.name}>
              {folder.name}
            </span>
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
                const dueCount = deck.due_count ?? 0;
                return (
                  <div
                    key={deck.id}
                    className={`quiz-folder-deck-row ${isContext ? "is-context" : ""}`}
                    onClick={() => setSelectedId(deck.id)}
                    onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
                  >
                    <div className="quiz-folder-deck-row-info">
                      <span className="quiz-folder-deck-row-title" title={deck.title}>
                        {deck.title}
                      </span>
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
        className={`panel quiz-hub-card quiz-folder-tile--collapsed ${
          isFolderChecked ? "is-checked" : ""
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
          <div className="quiz-folder-tile-name" title={folder.name}>
            {folder.name}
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
    const dueCount = deck.due_count ?? 0;
    const retiredCount = deck.retired_count ?? 0;

    return (
      <div
        key={deck.id}
        className={`panel quiz-hub-card ${isContext ? "is-context" : ""} ${
          isChecked ? "is-checked" : ""
        }`}
        onClick={() => setSelectedId(deck.id)}
        onDoubleClick={() => openDeckPlayer(deck.id, "quiz")}
      >
        <div className="quiz-hub-card-header">
          <strong className="quiz-deck-card-title" title={deck.title}>
            {deck.title}
          </strong>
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
            className="quiz-hub-btn"
            disabled={!singleCheckedFolder || busyAction}
            onClick={() => {
              if (singleCheckedFolder) {
                setFolderRenameTarget(singleCheckedFolder);
                setRenameFolderName(singleCheckedFolder.name);
              }
            }}
          >
            {isZh ? "重命名文件夹" : "Rename Folder"}
          </button>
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
          <label className="field" style={{ flex: "0 1 180px", marginBottom: 0 }}>
            <span className="field-label">{t("quiz.create.tagsLabel")}</span>
            <input
              type="text"
              value={tagsText}
              placeholder={t("quiz.create.tagsPlaceholder")}
              disabled={creating}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </label>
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
      <div className="quiz-hub-scroll">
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

      {/* Rename Folder Modal */}
      {folderRenameTarget && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={isZh ? "重命名文件夹" : "Rename Folder"}
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setFolderRenameTarget(null);
          }}
        >
          <form
            className="modal-dialog modal-dialog--narrow"
            onSubmit={(e) => void handleRenameFolder(e)}
          >
            <div className="modal-header">
              <span className="modal-title-badge">
                {isZh ? "重命名文件夹" : "Rename Folder"}
              </span>
              <button
                type="button"
                className="modal-close-btn"
                aria-label={t("common.close")}
                onClick={() => setFolderRenameTarget(null)}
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
                  value={renameFolderName}
                  autoFocus
                  disabled={busyAction}
                  onChange={(e) => setRenameFolderName(e.target.value)}
                />
              </label>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={() => setFolderRenameTarget(null)}
              >
                {t("common.cancel")}
              </button>
              <button
                type="submit"
                className="primary quiz-hub-btn"
                disabled={busyAction || !renameFolderName.trim()}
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
