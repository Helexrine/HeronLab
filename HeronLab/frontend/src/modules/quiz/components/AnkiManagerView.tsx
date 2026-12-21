import React, { useMemo, useState } from "react";
import {
  api,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
  type QuizReviewCard,
  type QuizReviewQueueResponse,
} from "../../../api";
import { useI18n } from "../../../i18n";
import {
  resolveDimensionLabel,
  resolveItemExplanation,
  resolveItemPrompt,
  resolveItemSectionTitle,
} from "../utils/quizI18n";
import { resolveDimensionAnswer } from "./AnkiCardView";
import { QuizAssetViewer } from "./QuizAssetViewer";

export type AnkiItemStatus = "due" | "upcoming" | "retired" | "unenrolled";
type StatusFilter = "all" | AnkiItemStatus;

export interface AnkiManagerViewProps {
  deck: QuizDeckSummary;
  items: QuizItemRecord[];
  queueData: QuizReviewQueueResponse | null;
  busy: boolean;
  activeDimensionKey?: string;
  activeDimensionLabel?: string;
  onEnqueueItems: (itemIds: string[] | null, reactivateRetired?: boolean) => void;
  onRetireItems: (itemIds: string[]) => void;
  onRestoreItems: (itemIds: string[]) => void;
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

interface MergedItemRow {
  item: QuizItemRecord;
  status: AnkiItemStatus;
  reviewCard: QuizReviewCard | null;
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

export const AnkiManagerView: React.FC<AnkiManagerViewProps> = ({
  deck,
  items,
  queueData,
  busy,
  activeDimensionKey,
  activeDimensionLabel,
  onEnqueueItems,
  onRetireItems,
  onRestoreItems,
  onItemsChanged,
  onOpenCard,
}) => {
  const { lang } = useI18n();
  const isZh = lang === "zh";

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

  const [localError, setLocalError] = useState("");

  const deckDimensions = useMemo(() => getDeckDimensions(deck, items), [deck, items]);

  const mergedRows = useMemo<MergedItemRow[]>(() => {
    const dueMap = new Map<string, QuizReviewCard>();
    const upcomingMap = new Map<string, QuizReviewCard>();
    const retiredMap = new Map<string, QuizReviewCard>();

    if (queueData) {
      for (const e of queueData.due_cards || []) {
        dueMap.set(e.item.id, e.review_card);
      }
      for (const e of queueData.upcoming_cards || []) {
        upcomingMap.set(e.item.id, e.review_card);
      }
      for (const e of queueData.retired_cards || []) {
        retiredMap.set(e.item.id, e.review_card);
      }
    }

    return items.map((item) => {
      const dueCard = dueMap.get(item.id);
      if (dueCard) {
        return { item, status: "due", reviewCard: dueCard };
      }
      const upcomingCard = upcomingMap.get(item.id);
      if (upcomingCard) {
        return { item, status: "upcoming", reviewCard: upcomingCard };
      }
      const retiredCard = retiredMap.get(item.id);
      if (retiredCard) {
        return { item, status: "retired", reviewCard: retiredCard };
      }
      if (item.review_card) {
        if (item.review_card.status === "retired") {
          return { item, status: "retired", reviewCard: item.review_card };
        }
        if (item.review_card.status === "active") {
          return { item, status: "upcoming", reviewCard: item.review_card };
        }
      }
      return { item, status: "unenrolled", reviewCard: null };
    });
  }, [items, queueData]);

  const statusCounts = useMemo(() => {
    const counts: Record<StatusFilter, number> = {
      all: mergedRows.length,
      due: 0,
      upcoming: 0,
      retired: 0,
      unenrolled: 0,
    };
    for (const row of mergedRows) {
      counts[row.status] += 1;
    }
    return counts;
  }, [mergedRows]);

  const filteredRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return mergedRows.filter((row) => {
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
  }, [filter, lang, mergedRows, search]);

  const validSelectedIds = useMemo(() => {
    const present = new Set(items.map((it) => it.id));
    return Array.from(selectedIds).filter((id) => present.has(id));
  }, [items, selectedIds]);

  const selectedActiveIds = useMemo(() => {
    const statusById = new Map<string, AnkiItemStatus>();
    for (const row of mergedRows) statusById.set(row.item.id, row.status);
    return validSelectedIds.filter((id) => {
      const st = statusById.get(id);
      return st === "due" || st === "upcoming";
    });
  }, [mergedRows, validSelectedIds]);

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
        isZh
          ? "请填写题干与标准答案。"
          : "Prompt and canonical answer are required."
      );
      return;
    }
    setAddSaving(true);
    setLocalError("");
    try {
      const payload = buildUpdatedPayload({}, addDraft, deckDimensions);
      await api.createQuizDeckItem(deck.id, {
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
        isZh
          ? "题干与标准答案不能为空。"
          : "Prompt and canonical answer cannot be empty."
      );
      return;
    }
    setEditSaving(true);
    setLocalError("");
    try {
      const payload = buildUpdatedPayload(item.payload, editDraft, deckDimensions);
      await api.updateQuizDeckItem(deck.id, item.id, {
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

  const handleDeleteClick = async (itemId: string) => {
    if (confirmDeleteId !== itemId) {
      setConfirmDeleteId(itemId);
      return;
    }
    setDeletingId(itemId);
    setLocalError("");
    try {
      await api.deleteQuizDeckItem(deck.id, itemId);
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

  const getStatusLabel = (st: AnkiItemStatus): string => {
    if (st === "due") return isZh ? "待复习" : "Due";
    if (st === "upcoming") return isZh ? "排期中" : "Upcoming";
    if (st === "retired") return isZh ? "已暂停" : "Retired";
    return isZh ? "未加入" : "Unenrolled";
  };

  const filterOptions: Array<{ key: StatusFilter; label: string }> = [
    { key: "all", label: isZh ? "全部" : "All" },
    { key: "due", label: isZh ? "待复习" : "Due" },
    { key: "upcoming", label: isZh ? "排期中" : "Upcoming" },
    { key: "retired", label: isZh ? "已暂停" : "Retired" },
    { key: "unenrolled", label: isZh ? "未加入" : "Unenrolled" },
  ];

  const colSpan = 5;

  return (
    <div className="quiz-anki-manager">
      {/* Top toolbar: status filters, search, add button */}
      <div className="quiz-anki-manager-toolbar">
        <div className="quiz-segmented-bar quiz-anki-manager-filters">
          {filterOptions.map((opt) => (
            <button
              key={opt.key}
              type="button"
              className={filter === opt.key ? "active" : ""}
              onClick={() => setFilter(opt.key)}
            >
              {opt.label} ({statusCounts[opt.key]})
            </button>
          ))}
        </div>

        <div className="quiz-anki-manager-toolbar-right">
          <input
            type="text"
            className="quiz-anki-manager-search"
            value={search}
            placeholder={
              isZh
                ? "搜索题干、答案、维度或分组..."
                : "Search prompt, answer, dimension, section..."
            }
            onChange={(e) => setSearch(e.target.value)}
          />
          <button
            type="button"
            className="quiz-anki-manager-btn primary"
            disabled={busy}
            onClick={openAddForm}
          >
            {showAddForm
              ? isZh
                ? "取消新增"
                : "Cancel"
              : isZh
                ? "+ 新增题目"
                : "+ Add Item"}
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
        <form className="quiz-anki-manager-form" onSubmit={(e) => void handleSaveNewItem(e)}>
          <div className="quiz-anki-manager-form-title">
            {isZh ? "新增题目条目" : "Add Quiz Item"}
          </div>
          <div className="quiz-anki-manager-form-grid">
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "题干 *" : "Prompt *"}</span>
              <input
                type="text"
                value={addDraft.prompt}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, prompt: e.target.value }))
                }
                placeholder={isZh ? "例如：Identify this amino acid" : "e.g. Identify this amino acid"}
              />
            </label>
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "分组 / 章节" : "Section"}</span>
              <input
                type="text"
                value={addDraft.section_title}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, section_title: e.target.value }))
                }
                placeholder={isZh ? "可选" : "Optional"}
              />
            </label>
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "标准答案 *" : "Canonical Answer *"}</span>
              <input
                type="text"
                value={addDraft.answer_canonical}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, answer_canonical: e.target.value }))
                }
              />
            </label>
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "别名（逗号分隔）" : "Aliases (comma-separated)"}</span>
              <input
                type="text"
                value={addDraft.aliases}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, aliases: e.target.value }))
                }
              />
            </label>
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "解析 / 备注" : "Explanation"}</span>
              <input
                type="text"
                value={addDraft.explanation}
                onChange={(e) =>
                  setAddDraft((prev) => ({ ...prev, explanation: e.target.value }))
                }
              />
            </label>
            <label className="quiz-anki-manager-field">
              <span>{isZh ? "素材引用（可选，如 smiles:...）" : "Asset Ref (optional, e.g. smiles:...)"}</span>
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
            <div className="quiz-anki-manager-dims-edit">
              <div className="quiz-anki-manager-dims-title">
                {isZh ? "多维度答案" : "Answer Dimensions"}
              </div>
              <div className="quiz-anki-manager-dims-grid">
                {deckDimensions.map((dim) => {
                  const dimLabel = resolveDimensionLabel(dim, deck.meta, lang);
                  const dd = addDraft.dimensions[dim.key] || { answer: "", aliases: "" };
                  return (
                    <div key={dim.key} className="quiz-anki-manager-dim-box">
                      <span className="quiz-anki-manager-dim-label">
                        {dimLabel} ({dim.key})
                      </span>
                      <input
                        type="text"
                        placeholder={isZh ? "答案" : "Answer"}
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
                        placeholder={isZh ? "别名（逗号分隔）" : "Aliases (csv)"}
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

          <div className="quiz-anki-manager-form-actions">
            <button
              type="button"
              className="quiz-anki-manager-btn"
              disabled={addSaving}
              onClick={() => setShowAddForm(false)}
            >
              {isZh ? "取消" : "Cancel"}
            </button>
            <button
              type="submit"
              className="quiz-anki-manager-btn primary"
              disabled={addSaving}
            >
              {addSaving
                ? isZh
                  ? "保存中..."
                  : "Saving..."
                : isZh
                  ? "保存题目"
                  : "Save Item"}
            </button>
          </div>
        </form>
      )}

      {/* Batch action bar */}
      {validSelectedIds.length > 0 && (
        <div className="quiz-anki-manager-batch-bar">
          <span className="quiz-anki-manager-batch-count">
            {isZh
              ? `已选 ${validSelectedIds.length} 项`
              : `${validSelectedIds.length} selected`}
          </span>
          <div className="quiz-anki-manager-batch-actions">
            <button
              type="button"
              className="quiz-anki-manager-btn primary"
              disabled={busy}
              onClick={() => onEnqueueItems(validSelectedIds, true)}
            >
              {isZh ? "批量加入/恢复 Anki" : "Enroll / Restore"}
            </button>
            <button
              type="button"
              className="quiz-anki-manager-btn"
              disabled={busy || selectedActiveIds.length === 0}
              onClick={() => onRetireItems(selectedActiveIds)}
            >
              {isZh
                ? `批量暂停 (${selectedActiveIds.length})`
                : `Retire (${selectedActiveIds.length})`}
            </button>
            <button
              type="button"
              className="quiz-anki-manager-btn"
              onClick={() => setSelectedIds(new Set())}
            >
              {isZh ? "清空选择" : "Clear"}
            </button>
          </div>
        </div>
      )}

      {/* Entries table */}
      <div className="quiz-anki-manager-table-wrap">
        <table className="quiz-anki-manager-table">
          <thead>
            <tr>
              <th className="col-check">
                <input
                  type="checkbox"
                  className="quiz-square-checkbox"
                  checked={allFilteredSelected}
                  onChange={toggleSelectAllFiltered}
                  aria-label={isZh ? "全选当前列表" : "Select all visible items"}
                />
              </th>
              <th>{isZh ? "题目 / 分组" : "Prompt / Section"}</th>
              <th>
                <span>{isZh ? "答案" : "Answer"}</span>
                {activeDimensionLabel && (
                  <span className="quiz-anki-dim-badge quiz-anki-dim-badge--inline">
                    {activeDimensionLabel}
                  </span>
                )}
              </th>
              <th className="col-status">{isZh ? "Anki 状态 / 排期" : "Anki Status / Schedule"}</th>
              <th className="col-actions">{isZh ? "操作" : "Actions"}</th>
            </tr>
          </thead>
          <tbody>
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={colSpan} className="quiz-anki-manager-empty">
                  {isZh ? "没有匹配的题目条目。" : "No matching items."}
                </td>
              </tr>
            ) : (
              filteredRows.map(({ item, status, reviewCard }) => {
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
                    <tr className={isSelected ? "is-selected" : ""}>
                      <td className="col-check">
                        <input
                          type="checkbox"
                          className="quiz-square-checkbox"
                          checked={isSelected}
                          onChange={() => toggleSelectRow(item.id)}
                          aria-label={promptText}
                        />
                      </td>
                      <td>
                        <div className="quiz-anki-manager-prompt-cell">
                          {isVisual && (
                            <div className="quiz-anki-list-thumb">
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
                          <div className="quiz-anki-manager-prompt-text">
                            <div className="quiz-anki-manager-prompt-title">{promptText}</div>
                            {sectionText && (
                              <div className="quiz-anki-manager-prompt-meta">{sectionText}</div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td>
                        <div className="quiz-anki-manager-answer-main">
                          {dimResolved.canonical}
                        </div>
                        {dimResolved.aliases.length > 0 && (
                          <div className="quiz-anki-manager-answer-aliases">
                            {dimResolved.aliases.join(", ")}
                          </div>
                        )}
                      </td>
                      <td className="col-status">
                        <div className="quiz-anki-manager-status-cell">
                          <span
                            className={`quiz-anki-status-badge quiz-anki-status-badge--${status}`}
                          >
                            {getStatusLabel(status)}
                          </span>
                          {reviewCard && (
                            <div className="quiz-anki-manager-fsrs-meta">
                              <span>
                                reps {reviewCard.reps} · S={reviewCard.stability.toFixed(1)}d
                              </span>
                              {reviewCard.due_at && (
                                <span>{formatDueDate(reviewCard.due_at)}</span>
                              )}
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="col-actions">
                        <div className="quiz-anki-manager-row-actions">
                          {status === "unenrolled" && (
                            <button
                              type="button"
                              className="quiz-anki-row-btn"
                              disabled={busy}
                              onClick={() => onEnqueueItems([item.id], false)}
                            >
                              {isZh ? "加入 Anki" : "Enroll"}
                            </button>
                          )}
                          {(status === "due" || status === "upcoming") && (
                            <button
                              type="button"
                              className="quiz-anki-row-btn"
                              disabled={busy}
                              onClick={() => onRetireItems([item.id])}
                            >
                              {isZh ? "暂停" : "Retire"}
                            </button>
                          )}
                          {status === "retired" && (
                            <button
                              type="button"
                              className="quiz-anki-row-btn"
                              disabled={busy}
                              onClick={() => onRestoreItems([item.id])}
                            >
                              {isZh ? "恢复" : "Restore"}
                            </button>
                          )}
                          {item.card_id && (
                            <button
                              type="button"
                              className="quiz-anki-row-btn"
                              onClick={() => onOpenCard(item.card_id)}
                            >
                              {isZh ? "卡片" : "Card"}
                            </button>
                          )}
                          <button
                            type="button"
                            className={`quiz-anki-row-btn${isEditing ? " is-active" : ""}`}
                            disabled={busy}
                            onClick={() => handleStartEdit(item)}
                          >
                            {isEditing
                              ? isZh
                                ? "收起"
                                : "Close"
                              : isZh
                                ? "编辑"
                                : "Edit"}
                          </button>
                          <button
                            type="button"
                            className={`quiz-anki-row-btn quiz-anki-row-btn--danger${
                              isConfirmDelete ? " is-confirming" : ""
                            }`}
                            disabled={busy || isDeleting}
                            onClick={() => void handleDeleteClick(item.id)}
                            onBlur={() => {
                              if (isConfirmDelete && !isDeleting) {
                                setConfirmDeleteId(null);
                              }
                            }}
                          >
                            {isDeleting
                              ? isZh
                                ? "删除中"
                                : "..."
                              : isConfirmDelete
                                ? isZh
                                  ? "确认删除?"
                                  : "Confirm?"
                                : isZh
                                  ? "删除"
                                  : "Delete"}
                          </button>
                        </div>
                      </td>
                    </tr>

                    {isEditing && editDraft && (
                      <tr className="quiz-anki-manager-edit-row">
                        <td colSpan={colSpan}>
                          <div className="quiz-anki-manager-edit-panel">
                            <div className="quiz-anki-manager-form-grid">
                              <label className="quiz-anki-manager-field">
                                <span>{isZh ? "题干 *" : "Prompt *"}</span>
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
                              <label className="quiz-anki-manager-field">
                                <span>{isZh ? "分组 / 章节" : "Section"}</span>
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
                              <label className="quiz-anki-manager-field">
                                <span>{isZh ? "标准答案 *" : "Canonical Answer *"}</span>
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
                              <label className="quiz-anki-manager-field">
                                <span>{isZh ? "别名（逗号分隔）" : "Aliases (comma-separated)"}</span>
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
                              <label className="quiz-anki-manager-field quiz-anki-manager-field--wide">
                                <span>{isZh ? "解析 / 备注" : "Explanation"}</span>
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
                              <div className="quiz-anki-manager-dims-edit">
                                <div className="quiz-anki-manager-dims-title">
                                  {isZh ? "多维度答案" : "Answer Dimensions"}
                                </div>
                                <div className="quiz-anki-manager-dims-grid">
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
                                      <div key={dim.key} className="quiz-anki-manager-dim-box">
                                        <span className="quiz-anki-manager-dim-label">
                                          {dimLabel} ({dim.key})
                                        </span>
                                        <input
                                          type="text"
                                          placeholder={isZh ? "答案" : "Answer"}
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
                                            isZh ? "别名（逗号分隔）" : "Aliases (csv)"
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

                            <div className="quiz-anki-manager-form-actions">
                              <button
                                type="button"
                                className="quiz-anki-manager-btn"
                                disabled={editSaving}
                                onClick={() => {
                                  setEditingItemId(null);
                                  setEditDraft(null);
                                }}
                              >
                                {isZh ? "取消" : "Cancel"}
                              </button>
                              <button
                                type="button"
                                className="quiz-anki-manager-btn primary"
                                disabled={editSaving}
                                onClick={() => void handleSaveEdit(item)}
                              >
                                {editSaving
                                  ? isZh
                                    ? "保存中..."
                                    : "Saving..."
                                  : isZh
                                    ? "保存修改"
                                    : "Save Changes"}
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
