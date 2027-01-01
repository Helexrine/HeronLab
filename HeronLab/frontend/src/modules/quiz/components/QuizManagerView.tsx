import React, { useMemo, useRef, useState } from "react";
import { picked as ticked, useDragPick } from "../../../components/framework/useDragPick";
import type { ReviewState } from "../../../api";
import { quizApi, type QuizDeckSummary, type QuizDimensionSpec, type QuizItemRecord } from "../api";
import { useGuardedConfirm } from "../../../components/framework/useGuardedConfirm";
import { useI18n } from "../../../i18n";
import { deleteItemWithUndo } from "../quizUndo";
import {
  resolveDimensionLabel,
  resolveItemExplanation,
  resolveItemPrompt,
  resolveItemSectionTitle,
} from "../utils/quizI18n";
import { resolveDimensionAnswer } from "../utils/quizDimensions";
import { QuizAssetViewer } from "./QuizAssetViewer";

type ItemStatus = "due" | "upcoming" | "paused" | "unenrolled";
type StatusFilter = "all" | ItemStatus;

export interface QuizManagerViewProps {
  deck: QuizDeckSummary;
  items: QuizItemRecord[];
  busy: boolean;
  /** Without a review module there is nothing to add to, so those parts are hidden. */
  reviewAvailable: boolean;
  /** False for decks that are not offered for review; what is there can still be paused. */
  canAdd?: boolean;
  /** Scrolled into view when the list first shows it. */
  focusItemId?: string;
  activeDimensionKey?: string;
  activeDimensionLabel?: string;
  onChangeReview: (action: "add" | "pause" | "resume", itemIds: string[]) => void;
  onItemsChanged: () => void;
  onOpenCard: (cardId: string) => void;
}

interface DimensionDraft {
  answer: string;
  aliases: string;
}

interface ItemFormDraft {
  section_title: string;
  prompt: string;
  answer_canonical: string;
  aliases: string;
  explanation: string;
  asset_ref: string;
  dimensions: Record<string, DimensionDraft>;
}

function statusOf(review: ReviewState | null | undefined): ItemStatus {
  if (!review) return "unenrolled";
  if (review.status === "paused") return "paused";
  const due = !review.reps || new Date(review.due_at).getTime() <= Date.now();
  return due ? "due" : "upcoming";
}

function parseAliasesCsv(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[,，]/)) {
    const trimmed = part.trim();
    if (!trimmed || seen.has(trimmed)) continue;
    seen.add(trimmed);
    out.push(trimmed);
  }
  return out;
}

function formatDueDate(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace("T", " ");
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

function collectAllDimensionText(item: QuizItemRecord): string {
  const dims = item.payload?.answer_dimensions;
  if (!dims || typeof dims !== "object" || Array.isArray(dims)) return "";
  const parts: string[] = [];
  for (const val of Object.values(dims as Record<string, unknown>)) {
    if (typeof val === "string") {
      parts.push(val);
    } else if (val && typeof val === "object" && !Array.isArray(val)) {
      const rec = val as Record<string, unknown>;
      if (typeof rec.answer === "string") parts.push(rec.answer);
      if (Array.isArray(rec.aliases)) {
        for (const a of rec.aliases) {
          if (typeof a === "string") parts.push(a);
        }
      }
    }
  }
  return parts.join(" ");
}

function getDeckDimensions(
  deck: QuizDeckSummary,
  items: QuizItemRecord[]
): QuizDimensionSpec[] {
  if (Array.isArray(deck.dimensions) && deck.dimensions.length > 0) {
    return deck.dimensions;
  }
  const metaDims = deck.meta?.dimensions;
  if (Array.isArray(metaDims) && metaDims.length > 0) {
    return metaDims
      .filter((d): d is Record<string, unknown> => Boolean(d && typeof d === "object"))
      .map((d) => ({
        key: String(d.key || "").trim(),
        label: String(d.label || d.key || "").trim(),
      }))
      .filter((d) => d.key.length > 0);
  }
  for (const it of items) {
    const ansDims = it.payload?.answer_dimensions;
    if (ansDims && typeof ansDims === "object" && !Array.isArray(ansDims)) {
      const entries = Object.entries(ansDims as Record<string, unknown>);
      if (entries.length > 0) {
        return entries.map(([key, val]) => {
          const rec =
            val && typeof val === "object" && !Array.isArray(val)
              ? (val as Record<string, unknown>)
              : null;
          return {
            key,
            label: typeof rec?.label === "string" && rec.label.trim() ? rec.label.trim() : key,
          };
        });
      }
    }
  }
  return [];
}

function createEmptyDraft(dimensions: QuizDimensionSpec[]): ItemFormDraft {
  const dimDrafts: Record<string, DimensionDraft> = {};
  for (const dim of dimensions) {
    dimDrafts[dim.key] = { answer: "", aliases: "" };
  }
  return {
    section_title: "",
    prompt: "",
    answer_canonical: "",
    aliases: "",
    explanation: "",
    asset_ref: "",
    dimensions: dimDrafts,
  };
}

function createDraftFromItem(
  item: QuizItemRecord,
  dimensions: QuizDimensionSpec[],
  explanationFallback: string
): ItemFormDraft {
  const rawDims =
    item.payload?.answer_dimensions &&
    typeof item.payload.answer_dimensions === "object" &&
    !Array.isArray(item.payload.answer_dimensions)
      ? (item.payload.answer_dimensions as Record<string, unknown>)
      : {};
  const dimDrafts: Record<string, DimensionDraft> = {};
  for (const dim of dimensions) {
    const entry = rawDims[dim.key];
    if (entry && typeof entry === "object" && !Array.isArray(entry)) {
      const rec = entry as Record<string, unknown>;
      dimDrafts[dim.key] = {
        answer: typeof rec.answer === "string" ? rec.answer : "",
        aliases: Array.isArray(rec.aliases)
          ? rec.aliases.filter((a): a is string => typeof a === "string").join(", ")
          : "",
      };
    } else if (typeof entry === "string") {
      dimDrafts[dim.key] = { answer: entry, aliases: "" };
    } else {
      dimDrafts[dim.key] = { answer: "", aliases: "" };
    }
  }
  return {
    section_title: item.section_title || "",
    prompt: item.prompt || "",
    answer_canonical: item.answer_canonical || "",
    aliases: Array.isArray(item.aliases) ? item.aliases.join(", ") : "",
    explanation:
      typeof item.payload?.explanation === "string"
        ? item.payload.explanation
        : explanationFallback,
    asset_ref: item.asset_ref || "",
    dimensions: dimDrafts,
  };
}

function buildUpdatedPayload(
  basePayload: Record<string, unknown> | undefined,
  draft: ItemFormDraft,
  dimensions: QuizDimensionSpec[]
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...(basePayload || {}) };
  const trimmedExp = draft.explanation.trim();
  if (trimmedExp) {
    next.explanation = trimmedExp;
  } else {
    delete next.explanation;
  }

  if (dimensions.length > 0) {
    const existingDims =
      next.answer_dimensions &&
      typeof next.answer_dimensions === "object" &&
      !Array.isArray(next.answer_dimensions)
        ? { ...(next.answer_dimensions as Record<string, unknown>) }
        : {};
    let hasAnyDim = false;
    for (const dim of dimensions) {
      const dd = draft.dimensions[dim.key];
      const prevEntry =
        existingDims[dim.key] &&
        typeof existingDims[dim.key] === "object" &&
        !Array.isArray(existingDims[dim.key])
          ? { ...(existingDims[dim.key] as Record<string, unknown>) }
          : {};
      const ans = dd?.answer.trim() || "";
      const aliases = dd ? parseAliasesCsv(dd.aliases) : [];
      if (ans || aliases.length > 0) {
        hasAnyDim = true;
        existingDims[dim.key] = {
          ...prevEntry,
          label:
            typeof prevEntry.label === "string" && prevEntry.label.trim()
              ? prevEntry.label
              : dim.label || dim.key,
          answer: ans,
          aliases,
        };
      } else if (dim.key in existingDims) {
        delete existingDims[dim.key];
      }
    }
    if (hasAnyDim) {
      next.answer_dimensions = existingDims;
    } else if ("answer_dimensions" in next && Object.keys(existingDims).length === 0) {
      delete next.answer_dimensions;
    }
  }
  return next;
}

export const QuizManagerView: React.FC<QuizManagerViewProps> = ({
  deck,
  items,
  busy,
  reviewAvailable,
  canAdd = true,
  focusItemId,
  activeDimensionKey,
  activeDimensionLabel,
  onChangeReview,
  onItemsChanged,
  onOpenCard,
}) => {
  const { lang, t } = useI18n();

  const [filter, setFilter] = useState<StatusFilter>("all");
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const [showAddForm, setShowAddForm] = useState(false);
  const [addDraft, setAddDraft] = useState<ItemFormDraft>(() =>
    createEmptyDraft(getDeckDimensions(deck, items))
  );
  const [addSaving, setAddSaving] = useState(false);

  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<ItemFormDraft | null>(null);
  const [editSaving, setEditSaving] = useState(false);

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const deleteGuard = useGuardedConfirm();

  const [localError, setLocalError] = useState("");

  const scrolledTo = useRef("");
  const showFocused = (row: HTMLTableRowElement | null) => {
    if (!row || scrolledTo.current === focusItemId) return;
    scrolledTo.current = focusItemId ?? "";
    row.scrollIntoView({ block: "center" });
  };

  const deckDimensions = useMemo(() => getDeckDimensions(deck, items), [deck, items]);

  const rows = useMemo(
    () => items.map((item) => ({ item, status: statusOf(item.review) })),
    [items]
  );

  const statusCounts = useMemo(() => {
    const counts: Record<StatusFilter, number> = {
      all: rows.length,
      due: 0,
      upcoming: 0,
      paused: 0,
      unenrolled: 0,
    };
    for (const row of rows) {
      counts[row.status] += 1;
    }
    return counts;
  }, [rows]);

  const filteredRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((row) => {
      if (filter !== "all" && row.status !== filter) return false;
      if (!q) return true;
      const it = row.item;
      const haystack = [
        it.prompt,
        resolveItemPrompt(it, lang),
        it.section_title,
        resolveItemSectionTitle(it, lang),
        it.answer_canonical,
        Array.isArray(it.aliases) ? it.aliases.join(" ") : "",
        collectAllDimensionText(it),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [filter, lang, rows, search]);

  const validSelectedIds = useMemo(() => {
    const present = new Set(items.map((it) => it.id));
    return Array.from(selectedIds).filter((id) => present.has(id));
  }, [items, selectedIds]);

  // What each batch button would act on, out of the selection.
  const selected = useMemo(() => {
    const statusById = new Map(rows.map((row) => [row.item.id, row.status]));
    const withStatus = (...wanted: ItemStatus[]) =>
      validSelectedIds.filter((id) => wanted.includes(statusById.get(id) as ItemStatus));
    return {
      add: withStatus("unenrolled"),
      pause: withStatus("due", "upcoming"),
      resume: withStatus("paused"),
    };
  }, [rows, validSelectedIds]);

  const allFilteredSelected =
    filteredRows.length > 0 &&
    filteredRows.every((row) => selectedIds.has(row.item.id));

  const toggleSelectAllFiltered = () => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allFilteredSelected) {
        for (const row of filteredRows) next.delete(row.item.id);
      } else {
        for (const row of filteredRows) next.add(row.item.id);
      }
      return next;
    });
  };

  const dragPick = useDragPick((ids, on) => setSelectedIds((old) => ticked(old, ids, on)));

  const toggleSelectRow = (itemId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(itemId)) next.delete(itemId);
      else next.add(itemId);
      return next;
    });
  };

  const openAddForm = () => {
    setLocalError("");
    setAddDraft(createEmptyDraft(deckDimensions));
    setShowAddForm((prev) => !prev);
  };

  const handleSaveNewItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const promptTrim = addDraft.prompt.trim();
    const canonicalTrim = addDraft.answer_canonical.trim();
    if (!promptTrim || !canonicalTrim) {
      setLocalError(
        t("quiz.item.needPromptAndAnswer")
      );
      return;
    }
    setAddSaving(true);
    setLocalError("");
    try {
      const payload = buildUpdatedPayload({}, addDraft, deckDimensions);
      await quizApi.createQuizDeckItem(deck.id, {
        section_title: addDraft.section_title.trim() || undefined,
        prompt: promptTrim,
        answer_canonical: canonicalTrim,
        aliases: parseAliasesCsv(addDraft.aliases),
        asset_ref: addDraft.asset_ref.trim() || undefined,
        payload,
      });
      setShowAddForm(false);
      setAddDraft(createEmptyDraft(deckDimensions));
      onItemsChanged();
    } catch (err: unknown) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setAddSaving(false);
    }
  };

  const handleStartEdit = (item: QuizItemRecord) => {
    setLocalError("");
    setConfirmDeleteId(null);
    if (editingItemId === item.id) {
      setEditingItemId(null);
      setEditDraft(null);
      return;
    }
    setEditingItemId(item.id);
    setEditDraft(
      createDraftFromItem(
        item,
        deckDimensions,
        resolveItemExplanation(item, lang)
      )
    );
  };

  const handleSaveEdit = async (item: QuizItemRecord) => {
    if (!editDraft) return;
    const promptTrim = editDraft.prompt.trim();
    const canonicalTrim = editDraft.answer_canonical.trim();
    if (!promptTrim || !canonicalTrim) {
      setLocalError(
        t("quiz.item.needPromptAndAnswer")
      );
      return;
    }
    setEditSaving(true);
    setLocalError("");
    try {
      const payload = buildUpdatedPayload(item.payload, editDraft, deckDimensions);
      await quizApi.updateQuizDeckItem(deck.id, item.id, {
        section_title: editDraft.section_title.trim(),
        prompt: promptTrim,
        answer_canonical: canonicalTrim,
        aliases: parseAliasesCsv(editDraft.aliases),
        payload,
      });
      setEditingItemId(null);
      setEditDraft(null);
      onItemsChanged();
    } catch (err: unknown) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setEditSaving(false);
    }
  };

  const handleDeleteClick = async (itemId: string, click: { detail: number }) => {
    if (confirmDeleteId !== itemId) {
      if (deleteGuard.arm(click)) setConfirmDeleteId(itemId);
      return;
    }
    if (!deleteGuard.confirm(click)) return;
    setDeletingId(itemId);
    setLocalError("");
    try {
      await deleteItemWithUndo(t, deck.id, itemId);
      deleteGuard.done();
      setConfirmDeleteId(null);
      if (editingItemId === itemId) {
        setEditingItemId(null);
        setEditDraft(null);
      }
      setSelectedIds((prev) => {
        if (!prev.has(itemId)) return prev;
        const next = new Set(prev);
        next.delete(itemId);
        return next;
      });
      onItemsChanged();
    } catch (err: unknown) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setDeletingId(null);
    }
  };

  const statusLabel = (status: ItemStatus) => t(`quiz.manage.status.${status}`);

  const filterKeys: StatusFilter[] = ["all", "due", "upcoming", "paused", "unenrolled"];

  const colSpan = reviewAvailable ? 5 : 3;

  return (
    <div className="quiz-manager">
      {/* Top toolbar: status filters, search, add button */}
      <div className="quiz-manager-toolbar">
        {reviewAvailable && (
          <div className="quiz-segmented-bar quiz-manager-filters">
            {filterKeys.map((key) => (
              <button
                key={key}
                type="button"
                className={filter === key ? "active" : ""}
                onClick={() => setFilter(key)}
              >
                {t(`quiz.manage.status.${key}`)} ({statusCounts[key]})
              </button>
            ))}
          </div>
        )}

        <div className="quiz-manager-toolbar-right">
          <input
            type="text"
            className="quiz-manager-search"
            value={search}
            placeholder={
              t("quiz.manage.searchPlaceholder")
            }
            onChange={(e) => setSearch(e.target.value)}
          />
          <button
            type="button"
            className="quiz-manager-btn primary"
            disabled={busy}
            onClick={openAddForm}
          >
            {showAddForm
              ? t("common.cancel")
              : t("quiz.item.add")}
          </button>
        </div>
      </div>

      {localError && (
        <div className="status-inline status-inline--error" style={{ margin: 0 }}>
          {localError}
        </div>
      )}

      {/* Inline Add Item form */}
      {showAddForm && (
        <form className="quiz-manager-form" onSubmit={(e) => void handleSaveNewItem(e)}>
          <div className="quiz-manager-form-title">
            {t("quiz.manage.addTitle")}
          </div>
          <div className="quiz-manager-form-grid">
            <label className="quiz-manager-field">
              <span>{t("quiz.manage.promptRequired")}</span>
              <input
                type="text"
                value={addDraft.prompt}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, prompt: e.target.value }))
                }
                placeholder={t("quiz.manage.promptPlaceholder")}
              />
            </label>
            <label className="quiz-manager-field">
              <span>{t("quiz.manage.section")}</span>
              <input
                type="text"
                value={addDraft.section_title}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, section_title: e.target.value }))
                }
                placeholder={t("quiz.manage.optional")}
              />
            </label>
            <label className="quiz-manager-field">
              <span>{t("quiz.manage.answerRequired")}</span>
              <input
                type="text"
                value={addDraft.answer_canonical}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, answer_canonical: e.target.value }))
                }
              />
            </label>
            <label className="quiz-manager-field">
              <span>{t("quiz.item.aliasesCsv")}</span>
              <input
                type="text"
                value={addDraft.aliases}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, aliases: e.target.value }))
                }
              />
            </label>
            <label className="quiz-manager-field">
              <span>{t("quiz.item.explanation")}</span>
              <input
                type="text"
                value={addDraft.explanation}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, explanation: e.target.value }))
                }
              />
            </label>
            <label className="quiz-manager-field">
              <span>{t("quiz.manage.assetRef")}</span>
              <input
                type="text"
                value={addDraft.asset_ref}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, asset_ref: e.target.value }))
                }
              />
            </label>
          </div>

          {deckDimensions.length > 0 && (
            <div className="quiz-manager-dims-edit">
              <div className="quiz-manager-dims-title">
                {t("quiz.manage.dimensions")}
              </div>
              <div className="quiz-manager-dims-grid">
                {deckDimensions.map((dim) => {
                  const dimLabel = resolveDimensionLabel(dim, deck.meta, lang);
                  const dd = addDraft.dimensions[dim.key] || { answer: "", aliases: "" };
                  return (
                    <div key={dim.key} className="quiz-manager-dim-box">
                      <span className="quiz-manager-dim-label">
                        {dimLabel} ({dim.key})
                      </span>
                      <input
                        type="text"
                        placeholder={t("quiz.item.answer")}
                        value={dd.answer}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            dimensions: {
                              ...prev.dimensions,
                              [dim.key]: { ...dd, answer: e.target.value },
                            },
                          }))
                        }
                      />
                      <input
                        type="text"
                        placeholder={t("quiz.item.aliasesCsv")}
                        value={dd.aliases}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            dimensions: {
                              ...prev.dimensions,
                              [dim.key]: { ...dd, aliases: e.target.value },
                            },
                          }))
                        }
                      />
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div className="quiz-manager-form-actions">
            <button
              type="button"
              className="quiz-manager-btn"
              disabled={addSaving}
              onClick={() => setShowAddForm(false)}
            >
              {t("common.cancel")}
            </button>
            <button
              type="submit"
              className="quiz-manager-btn primary"
              disabled={addSaving}
            >
              {addSaving
                ? t("common.saving")
                : t("quiz.manage.saveItem")}
            </button>
          </div>
        </form>
      )}

      {/* Batch action bar */}
      {reviewAvailable && (
        <div className="quiz-manager-batch-bar">
          <label className="quiz-manager-batch-count">
            <input
              type="checkbox"
              data-tick="single"
              checked={allFilteredSelected}
              disabled={filteredRows.length === 0}
              onChange={toggleSelectAllFiltered}
            />
            {validSelectedIds.length > 0
              ? t("quiz.manage.selected", { count: validSelectedIds.length })
              : t("quiz.manage.selectAll")}
          </label>
          <div className="quiz-manager-batch-actions">
            {(["add", "pause", "resume"] as const).filter((a) => canAdd || a !== "add").map((action) => (
              <button
                key={action}
                type="button"
                className={`quiz-manager-btn${action === "add" ? " primary" : ""}`}
                disabled={busy || selected[action].length === 0}
                onClick={() => onChangeReview(action, selected[action])}
              >
                {t(`quiz.manage.batch.${action}`, { count: selected[action].length })}
              </button>
            ))}
            <button
              type="button"
              className="quiz-manager-btn"
              disabled={validSelectedIds.length === 0}
              onClick={() => setSelectedIds(new Set())}
            >
              {t("quiz.manage.clearSelection")}
            </button>
          </div>
        </div>
      )}

      {/* Entries table */}
      <div className="quiz-manager-table-wrap" ref={reviewAvailable ? dragPick : undefined}>
        <table className="quiz-manager-table">
          <thead>
            <tr>
              {reviewAvailable && (
                <th className="col-check">
                  <input
                    type="checkbox"
                    data-tick="single"
                    checked={allFilteredSelected}
                    onChange={toggleSelectAllFiltered}
                    aria-label={t("quiz.manage.selectAll")}
                  />
                </th>
              )}
              <th>{t("quiz.manage.colPrompt")}</th>
              <th>
                <span>{t("quiz.item.answer")}</span>
                {activeDimensionLabel && (
                  <span className="quiz-dim-badge quiz-dim-badge--inline">
                    {activeDimensionLabel}
                  </span>
                )}
              </th>
              {reviewAvailable && (
                <th className="col-status">{t("quiz.manage.colStatus")}</th>
              )}
              <th className="col-actions">{t("common.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={colSpan} className="quiz-manager-empty">
                  {t("quiz.manage.noMatch")}
                </td>
              </tr>
            ) : (
              filteredRows.map(({ item, status }) => {
                const schedule = item.review;
                const isSelected = selectedIds.has(item.id);
                const isEditing = editingItemId === item.id && editDraft !== null;
                const isConfirmDelete = confirmDeleteId === item.id;
                const isDeleting = deletingId === item.id;
                const isVisual = Boolean(
                  item.asset_ref ||
                    (item.payload && (item.payload.chem || item.payload.smiles))
                );
                const promptText = resolveItemPrompt(item, lang);
                const sectionText = resolveItemSectionTitle(item, lang);
                const dimResolved = resolveDimensionAnswer(item, activeDimensionKey);

                return (
                  <React.Fragment key={item.id}>
                    <tr
                      data-pick-id={reviewAvailable ? item.id : undefined}
                      ref={item.id === focusItemId ? showFocused : undefined}
                      className={
                        isSelected || item.id === focusItemId ? "is-selected" : ""
                      }
                    >
                      {reviewAvailable && (
                        <td className="col-check">
                          <input
                            type="checkbox"
                            data-tick="row"
                            checked={isSelected}
                            onChange={() => toggleSelectRow(item.id)}
                            aria-label={promptText}
                          />
                        </td>
                      )}
                      <td>
                        <div className="quiz-manager-prompt-cell">
                          {isVisual && (
                            <div className="quiz-thumb">
                              <QuizAssetViewer
                                assetRef={item.asset_ref}
                                payload={item.payload}
                                deckId={deck.id}
                                alt={promptText}
                                compact
                                hideErrorRef
                              />
                            </div>
                          )}
                          <div className="quiz-manager-prompt-text">
                            <div className="quiz-manager-prompt-title">{promptText}</div>
                            {sectionText && (
                              <div className="quiz-manager-prompt-meta">{sectionText}</div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="quiz-manager-answer-main">
                          {dimResolved.canonical}
                        </div>
                        {dimResolved.aliases.length > 0 && (
                          <div className="quiz-manager-answer-aliases">
                            {dimResolved.aliases.join(", ")}
                          </div>
                        )}
                      </td>
                      {reviewAvailable && (
                        <td className="col-status">
                          <div className="quiz-manager-status-cell">
                            <span
                              className={`quiz-manager-status quiz-manager-status--${status}`}
                            >
                              {statusLabel(status)}
                            </span>
                            {schedule && schedule.reps > 0 && (
                              <div className="quiz-manager-fsrs-meta">
                                <span>
                                  {t("quiz.manage.reviewed", { count: schedule.reps })}
                                </span>
                                <span>{formatDueDate(schedule.due_at)}</span>
                              </div>
                            )}
                          </div>
                        </td>
                      )}
                      <td className="col-actions">
                        <div className="quiz-manager-row-actions">
                          {reviewAvailable && (canAdd || status !== "unenrolled") && (
                            <button
                              type="button"
                              className="quiz-manager-row-btn"
                              disabled={busy}
                              onClick={() =>
                                onChangeReview(
                                  status === "unenrolled"
                                    ? "add"
                                    : status === "paused"
                                      ? "resume"
                                      : "pause",
                                  [item.id]
                                )
                              }
                            >
                              {t(
                                status === "unenrolled"
                                  ? "quiz.review.add"
                                  : status === "paused"
                                    ? "quiz.review.resume"
                                    : "quiz.review.pause"
                              )}
                            </button>
                          )}
                          {item.card_id && (
                            <button
                              type="button"
                              className="quiz-manager-row-btn"
                              onClick={() => onOpenCard(item.card_id)}
                            >
                              {t("quiz.manage.card")}
                            </button>
                          )}
                          <button
                            type="button"
                            className={`quiz-manager-row-btn${isEditing ? " is-active" : ""}`}
                            disabled={busy}
                            onClick={() => handleStartEdit(item)}
                          >
                            {isEditing
                              ? t("quiz.manage.collapse")
                              : t("common.edit")}
                          </button>
                          {/* Deleting is kept apart from pausing review. */}
                          <button
                            type="button"
                            className={`quiz-manager-row-btn quiz-manager-row-btn--danger quiz-manager-row-btn--delete${
                              isConfirmDelete ? " is-confirming" : ""
                            }`}
                            disabled={busy || isDeleting}
                            onClick={(e) => void handleDeleteClick(item.id, e)}
                            onBlur={() => {
                              if (isConfirmDelete && !isDeleting) {
                                setConfirmDeleteId(null);
                              }
                            }}
                          >
                            {isDeleting
                              ? t("quiz.manage.deleting")
                              : isConfirmDelete
                                ? t("quiz.manage.confirmDelete")
                                : t("quiz.manage.delete")}
                          </button>
                        </div>
                      </td>
                    </tr>

                    {isEditing && editDraft && (
                      <tr className="quiz-manager-edit-row">
                        <td colSpan={colSpan}>
                          <div className="quiz-manager-edit-panel">
                            <div className="quiz-manager-form-grid">
                              <label className="quiz-manager-field">
                                <span>{t("quiz.manage.promptRequired")}</span>
                                <input
                                  type="text"
                                  value={editDraft.prompt}
                                  onChange={(e) =>
                                    setEditDraft((prev) =>
                                      prev ? { ...prev, prompt: e.target.value } : prev
                                    )
                                  }
                                />
                              </label>
                              <label className="quiz-manager-field">
                                <span>{t("quiz.manage.section")}</span>
                                <input
                                  type="text"
                                  value={editDraft.section_title}
                                  onChange={(e) =>
                                    setEditDraft((prev) =>
                                      prev
                                        ? { ...prev, section_title: e.target.value }
                                        : prev
                                    )
                                  }
                                />
                              </label>
                              <label className="quiz-manager-field">
                                <span>{t("quiz.manage.answerRequired")}</span>
                                <input
                                  type="text"
                                  value={editDraft.answer_canonical}
                                  onChange={(e) =>
                                    setEditDraft((prev) =>
                                      prev
                                        ? { ...prev, answer_canonical: e.target.value }
                                        : prev
                                    )
                                  }
                                />
                              </label>
                              <label className="quiz-manager-field">
                                <span>{t("quiz.item.aliasesCsv")}</span>
                                <input
                                  type="text"
                                  value={editDraft.aliases}
                                  onChange={(e) =>
                                    setEditDraft((prev) =>
                                      prev ? { ...prev, aliases: e.target.value } : prev
                                    )
                                  }
                                />
                              </label>
                              <label className="quiz-manager-field quiz-manager-field--wide">
                                <span>{t("quiz.item.explanation")}</span>
                                <input
                                  type="text"
                                  value={editDraft.explanation}
                                  onChange={(e) =>
                                    setEditDraft((prev) =>
                                      prev
                                        ? { ...prev, explanation: e.target.value }
                                        : prev
                                    )
                                  }
                                />
                              </label>
                            </div>

                            {deckDimensions.length > 0 && (
                              <div className="quiz-manager-dims-edit">
                                <div className="quiz-manager-dims-title">
                                  {t("quiz.manage.dimensions")}
                                </div>
                                <div className="quiz-manager-dims-grid">
                                  {deckDimensions.map((dim) => {
                                    const dimLabel = resolveDimensionLabel(
                                      dim,
                                      deck.meta,
                                      lang
                                    );
                                    const dd = editDraft.dimensions[dim.key] || {
                                      answer: "",
                                      aliases: "",
                                    };
                                    return (
                                      <div key={dim.key} className="quiz-manager-dim-box">
                                        <span className="quiz-manager-dim-label">
                                          {dimLabel} ({dim.key})
                                        </span>
                                        <input
                                          type="text"
                                          placeholder={t("quiz.item.answer")}
                                          value={dd.answer}
                                          onChange={(e) =>
                                            setEditDraft((prev) =>
                                              prev
                                                ? {
                                                    ...prev,
                                                    dimensions: {
                                                      ...prev.dimensions,
                                                      [dim.key]: {
                                                        ...dd,
                                                        answer: e.target.value,
                                                      },
                                                    },
                                                  }
                                                : prev
                                            )
                                          }
                                        />
                                        <input
                                          type="text"
                                          placeholder={
                                            t("quiz.item.aliasesCsv")
                                          }
                                          value={dd.aliases}
                                          onChange={(e) =>
                                            setEditDraft((prev) =>
                                              prev
                                                ? {
                                                    ...prev,
                                                    dimensions: {
                                                      ...prev.dimensions,
                                                      [dim.key]: {
                                                        ...dd,
                                                        aliases: e.target.value,
                                                      },
                                                    },
                                                  }
                                                : prev
                                            )
                                          }
                                        />
                                      </div>
                                    );
                                  })}
                                </div>
                              </div>
                            )}

                            <div className="quiz-manager-form-actions">
                              <button
                                type="button"
                                className="quiz-manager-btn"
                                disabled={editSaving}
                                onClick={() => {
                                  setEditingItemId(null);
                                  setEditDraft(null);
                                }}
                              >
                                {t("common.cancel")}
                              </button>
                              <button
                                type="button"
                                className="quiz-manager-btn primary"
                                disabled={editSaving}
                                onClick={() => void handleSaveEdit(item)}
                              >
                                {editSaving
                                  ? t("common.saving")
                                  : t("quiz.draft.saveBtn")}
                              </button>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
