import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, type QuizDeckSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { QuizImportModal } from "./QuizImportModal";
import { QuizPlayerView, type QuizPlayerMode } from "./QuizPlayerView";

type GroupByOption = "none" | "question_type" | "source_type";

export const QuizToolPage: React.FC<HeronModuleProps> = ({
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t } = useI18n();
  const [decks, setDecks] = useState<QuizDeckSummary[]>([]);
  const [pendingDraftCount, setPendingDraftCount] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activePlayerDeckId, setActivePlayerDeckId] = useState<string | null>(null);
  const [activePlayerMode, setActivePlayerMode] = useState<QuizPlayerMode>("quiz");

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [archiveTarget, setArchiveTarget] = useState<QuizDeckSummary | null>(null);

  // Create deck inline toggle
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tagsText, setTagsText] = useState("");

  // Import / Drafts modal
  const [importOpen, setImportOpen] = useState(false);
  const [importInitialTab, setImportInitialTab] = useState<"json" | "drafts">("json");

  // Filter / Group bar
  const [searchText, setSearchText] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [tagFilter, setTagFilter] = useState("all");
  const [groupBy, setGroupBy] = useState<GroupByOption>("none");

  const loadDecks = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const [list, draftsRes] = await Promise.all([
        api.listQuizDecks(),
        api.listQuizDrafts("pending").catch(() => ({ drafts: [] })),
      ]);
      setDecks(list);
      setPendingDraftCount(draftsRes.drafts.length);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDecks();
  }, [loadDecks, reloadToken]);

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

  const groupedDecks = useMemo(() => {
    if (groupBy === "none") {
      return [{ groupKey: "", items: filteredDecks }];
    }
    const map = new Map<string, QuizDeckSummary[]>();
    for (const d of filteredDecks) {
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
  }, [filteredDecks, groupBy]);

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
      await loadDecks();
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

  const handleConfirmArchive = async () => {
    if (!archiveTarget) return;
    const target = archiveTarget;
    setArchiveTarget(null);
    setErrorMsg("");
    try {
      await api.deleteQuizDeck(target.id);
      if (selectedId === target.id) setSelectedId(null);
      if (activePlayerDeckId === target.id) setActivePlayerDeckId(null);
      await loadDecks();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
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
          void loadDecks();
        }}
        onDeckStatsChanged={() => void loadDecks()}
      />
    );
  }

  return (
    <div className="panel quiz-hub-shell">
      <div className="quiz-hub-topbar">
        <h2 style={{ margin: 0 }}>{t("quiz.title")}</h2>
        <div className="quiz-hub-topbar-actions">
          <button
            type="button"
            className="primary quiz-action-btn"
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
            className="quiz-action-btn"
            onClick={() => setShowCreateForm((v) => !v)}
          >
            {showCreateForm ? t("common.cancel") : t("quiz.create.submit")}
          </button>
          <button
            type="button"
            className="quiz-action-btn"
            onClick={() => void loadDecks()}
            disabled={loading}
          >
            {t("common.refresh")}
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

      <div className="quiz-hub-scroll">
        {loading && decks.length === 0 ? (
          <div className="muted">{t("common.loading")}</div>
        ) : filteredDecks.length === 0 ? (
          <div className="muted">{t("quiz.empty")}</div>
        ) : (
          groupedDecks.map((group) => (
            <div key={group.groupKey || "all"} style={{ marginBottom: 18 }}>
              {group.groupKey && (
                <div className="quiz-group-heading">
                  <span>{group.groupKey}</span>
                  <span className="muted">({group.items.length})</span>
                </div>
              )}
              <div className="quiz-deck-grid">
                {group.items.map((deck) => {
                  const isSelected = deck.id === selectedId;
                  const dueCount = deck.due_count ?? 0;
                  const retiredCount = deck.retired_count ?? 0;
                  return (
                    <div
                      key={deck.id}
                      className={`panel quiz-deck-card ${isSelected ? "selected" : ""}`}
                      onClick={() => setSelectedId(deck.id)}
                    >
                      <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                        <strong className="quiz-deck-card-title">{deck.title}</strong>
                        <span className="badge">{deck.question_type}</span>
                      </div>

                      <div className="muted quiz-deck-card-desc">
                        {deck.description || "\u00A0"}
                      </div>

                      {deck.tags && deck.tags.length > 0 && (
                        <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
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
                        <span style={{ color: dueCount > 0 ? "var(--color-accent)" : undefined, fontWeight: dueCount > 0 ? 600 : 400 }}>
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

                      <div className="row quiz-deck-card-actions">
                        <button
                          type="button"
                          className="primary quiz-compact-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedId(deck.id);
                            setActivePlayerDeckId(deck.id);
                            setActivePlayerMode("quiz");
                          }}
                        >
                          {t("quiz.mode.quiz")}
                        </button>
                        <button
                          type="button"
                          className="quiz-compact-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedId(deck.id);
                            setActivePlayerDeckId(deck.id);
                            setActivePlayerMode("anki");
                          }}
                        >
                          {t("quiz.mode.anki")}
                          {dueCount > 0 ? ` (${dueCount})` : ""}
                        </button>
                        <button
                          type="button"
                          className="quiz-compact-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleExportDeck(deck);
                          }}
                        >
                          {t("quiz.exportBtn")}
                        </button>
                        <button
                          type="button"
                          className="danger quiz-compact-btn"
                          style={{ marginLeft: "auto" }}
                          onClick={(e) => {
                            e.stopPropagation();
                            setArchiveTarget(deck);
                          }}
                        >
                          {t("quiz.archiveBtn")}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))
        )}
      </div>

      <QuizImportModal
        open={importOpen}
        initialTab={importInitialTab}
        onClose={() => setImportOpen(false)}
        onCommitted={(deckId) => {
          setImportOpen(false);
          setSelectedId(deckId);
          void loadDecks();
        }}
        onDraftsChanged={() => void loadDecks()}
      />

      <ConfirmModal
        open={Boolean(archiveTarget)}
        title={t("quiz.archiveConfirmTitle")}
        message={
          archiveTarget
            ? `${t("quiz.archiveConfirmMsg")} "${archiveTarget.title}"`
            : ""
        }
        confirmLabel={t("quiz.archiveBtn")}
        danger
        onConfirm={() => void handleConfirmArchive()}
        onCancel={() => setArchiveTarget(null)}
      />
    </div>
  );
};
