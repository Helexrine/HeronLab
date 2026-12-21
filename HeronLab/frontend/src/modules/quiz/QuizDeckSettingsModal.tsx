import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
  type QuizPlayModeId,
} from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import {
  getDeckI18nMap,
  getItemI18nMap,
  resolveDeckTitle,
} from "./utils/quizI18n";

export interface QuizDeckSettingsModalProps {
  open: boolean;
  deck: QuizDeckSummary | null;
  allDecks: QuizDeckSummary[];
  initialTab?: "basic" | "items";
  onClose: () => void;
  onSaved: () => void;
}

type SettingsTab = "basic" | "items";

interface I18nDeckForm {
  zhTitle: string;
  zhDescription: string;
  zhDimensions: Record<string, string>;
  enTitle: string;
  enDescription: string;
  enDimensions: Record<string, string>;
}

interface ItemRowDraft {
  prompt: string;
  answer_canonical: string;
  aliasesText: string;
  explanation: string;
  region_id: string;
  zhPrompt: string;
  zhExplanation: string;
  enPrompt: string;
  enExplanation: string;
}

function getPrimaryRegionId(item: QuizItemRecord): string {
  const payload = item.payload || {};
  if (typeof payload.region_id === "string" && payload.region_id.trim()) {
    return payload.region_id.trim();
  }
  if (Array.isArray(payload.region_ids)) {
    const first = payload.region_ids.find(
      (entry): entry is string => typeof entry === "string" && Boolean(entry.trim())
    );
    if (first) return first.trim();
  }
  return "";
}

function itemToDraft(item: QuizItemRecord): ItemRowDraft {
  const i18n = getItemI18nMap(item.payload);
  return {
    prompt: item.prompt || "",
    answer_canonical: item.answer_canonical || "",
    aliasesText: (item.aliases || []).join(", "),
    explanation:
      typeof item.payload?.explanation === "string" ? item.payload.explanation : "",
    region_id: getPrimaryRegionId(item),
    zhPrompt: i18n.zh?.prompt || "",
    zhExplanation: i18n.zh?.explanation || "",
    enPrompt: i18n.en?.prompt || "",
    enExplanation: i18n.en?.explanation || "",
  };
}

function createEmptyItemDraft(): ItemRowDraft {
  return {
    prompt: "",
    answer_canonical: "",
    aliasesText: "",
    explanation: "",
    region_id: "",
    zhPrompt: "",
    zhExplanation: "",
    enPrompt: "",
    enExplanation: "",
  };
}

function buildPayloadWithDraft(
  basePayload: Record<string, unknown> | undefined,
  draft: ItemRowDraft,
  isMapDeck: boolean
): Record<string, unknown> {
  const nextPayload: Record<string, unknown> = { ...(basePayload || {}) };

  const explanation = draft.explanation.trim();
  if (explanation) {
    nextPayload.explanation = explanation;
  } else {
    delete nextPayload.explanation;
  }

  if (isMapDeck) {
    const nextRegionId = draft.region_id.trim();
    if (nextRegionId) {
      nextPayload.region_id = nextRegionId;
      const existingArr = Array.isArray(nextPayload.region_ids)
        ? (nextPayload.region_ids as unknown[]).filter(
            (x): x is string => typeof x === "string" && Boolean(x.trim())
          )
        : [];
      nextPayload.region_ids =
        existingArr.length > 1
          ? [nextRegionId, ...existingArr.slice(1).filter((r) => r !== nextRegionId)]
          : [nextRegionId];
    } else {
      delete nextPayload.region_id;
      delete nextPayload.region_ids;
    }
  }

  const prevI18nRoot =
    nextPayload.i18n && typeof nextPayload.i18n === "object" && !Array.isArray(nextPayload.i18n)
      ? { ...(nextPayload.i18n as Record<string, unknown>) }
      : {};

  const mergeLang = (lang: "zh" | "en", promptVal: string, explanationVal: string) => {
    const existing =
      prevI18nRoot[lang] &&
      typeof prevI18nRoot[lang] === "object" &&
      !Array.isArray(prevI18nRoot[lang])
        ? { ...(prevI18nRoot[lang] as Record<string, unknown>) }
        : {};
    const p = promptVal.trim();
    const ex = explanationVal.trim();
    if (p) existing.prompt = p;
    else delete existing.prompt;
    if (ex) existing.explanation = ex;
    else delete existing.explanation;

    if (Object.keys(existing).length > 0) {
      prevI18nRoot[lang] = existing;
    } else {
      delete prevI18nRoot[lang];
    }
  };

  mergeLang("zh", draft.zhPrompt, draft.zhExplanation);
  mergeLang("en", draft.enPrompt, draft.enExplanation);

  if (Object.keys(prevI18nRoot).length > 0) {
    nextPayload.i18n = prevI18nRoot;
  } else {
    delete nextPayload.i18n;
  }

  return nextPayload;
}

function parseAliases(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const part of raw.split(/[,，]/)) {
    const trimmed = part.trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(trimmed);
  }
  return out;
}

function notifyQuizMutated(deckId: string) {
  window.dispatchEvent(
    new CustomEvent("heron:workspace-mutated", {
      detail: { moduleType: "quiz", workspaceId: deckId },
    })
  );
}

function isDuplicateErrorMessage(msg: string): boolean {
  const lower = msg.toLowerCase();
  return lower.includes("409") || lower.includes("duplicate") || lower.includes("already exists") || lower.includes("已存在") || lower.includes("重名");
}

export const QuizDeckSettingsModal: React.FC<QuizDeckSettingsModalProps> = ({
  open,
  deck,
  allDecks,
  initialTab = "basic",
  onClose,
  onSaved,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";

  const [tab, setTab] = useState<SettingsTab>(initialTab);

  // Basic settings state
  const [titleInput, setTitleInput] = useState("");
  const [descInput, setDescInput] = useState("");
  const [tagsInput, setTagsInput] = useState("");
  const [defaultPlayMode, setDefaultPlayMode] = useState<"" | QuizPlayModeId>("");
  const [i18nForm, setI18nForm] = useState<I18nDeckForm>({
    zhTitle: "",
    zhDescription: "",
    zhDimensions: {},
    enTitle: "",
    enDescription: "",
    enDimensions: {},
  });
  const [savingBasic, setSavingBasic] = useState(false);
  const [basicMsg, setBasicMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null
  );

  // Items editor state
  const [items, setItems] = useState<QuizItemRecord[]>([]);
  const [dimensions, setDimensions] = useState<QuizDimensionSpec[]>([]);
  const [itemsLoading, setItemsLoading] = useState(false);
  const [itemDrafts, setItemDrafts] = useState<Record<string, ItemRowDraft>>({});
  const [expandedI18nItemIds, setExpandedI18nItemIds] = useState<Set<string>>(
    () => new Set()
  );
  const [itemBusyId, setItemBusyId] = useState<string>("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string>("");
  const [itemsMsg, setItemsMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null
  );

  // Add item form state
  const [showAddItem, setShowAddItem] = useState(false);
  const [addDraft, setAddDraft] = useState<ItemRowDraft>(createEmptyItemDraft);
  const [addingItem, setAddingItem] = useState(false);
  const [addShowI18n, setAddShowI18n] = useState(false);

  const isMapDeck = deck?.question_type === "svg_map_click";
  const effectiveDimensions = useMemo(() => {
    if (dimensions.length > 0) return dimensions;
    return deck?.dimensions || [];
  }, [dimensions, deck?.dimensions]);

  // Reset form when modal opens or deck changes
  useEffect(() => {
    if (!open || !deck) return;
    setTab(initialTab);
    setTitleInput(deck.title || "");
    setDescInput(deck.description || "");
    setTagsInput((deck.tags || []).join(", "));
    const modeRaw =
      typeof deck.meta?.default_play_mode === "string"
        ? (deck.meta.default_play_mode as "" | QuizPlayModeId)
        : "";
    setDefaultPlayMode(modeRaw);

    const i18nMap = getDeckI18nMap(deck.meta);
    setI18nForm({
      zhTitle: i18nMap.zh?.title || "",
      zhDescription: i18nMap.zh?.description || "",
      zhDimensions: { ...(i18nMap.zh?.dimensions || {}) },
      enTitle: i18nMap.en?.title || "",
      enDescription: i18nMap.en?.description || "",
      enDimensions: { ...(i18nMap.en?.dimensions || {}) },
    });

    setBasicMsg(null);
    setItemsMsg(null);
    setConfirmDeleteId("");
    setShowAddItem(false);
    setAddDraft(createEmptyItemDraft());
    setAddShowI18n(false);
    setExpandedI18nItemIds(new Set());
  }, [open, deck, initialTab]);

  const loadItems = useCallback(async () => {
    if (!deck) return;
    setItemsLoading(true);
    setItemsMsg(null);
    try {
      const res = await api.listQuizDeckItems(deck.id);
      const list = Array.isArray(res.items) ? res.items : [];
      setItems(list);
      if (Array.isArray(res.dimensions)) {
        setDimensions(res.dimensions);
      }
      const nextDrafts: Record<string, ItemRowDraft> = {};
      for (const item of list) {
        nextDrafts[item.id] = itemToDraft(item);
      }
      setItemDrafts(nextDrafts);
    } catch (err: unknown) {
      setItemsMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setItemsLoading(false);
    }
  }, [deck]);

  useEffect(() => {
    if (!open || !deck) return;
    if (tab === "items") {
      void loadItems();
    }
  }, [open, deck, tab, loadItems]);

  // Escape key closes modal
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open || !deck) return null;

  const displayDeckTitle = resolveDeckTitle(deck, lang);

  const handleSaveBasic = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedTitle = titleInput.trim();
    if (!trimmedTitle) {
      setBasicMsg({
        kind: "error",
        text: isZh ? "Quiz 名称不能为空。" : "Quiz title cannot be empty.",
      });
      return;
    }

    const duplicate = allDecks.some(
      (d) =>
        d.id !== deck.id &&
        d.title.trim().toLowerCase() === trimmedTitle.toLowerCase()
    );
    if (duplicate) {
      setBasicMsg({
        kind: "error",
        text: isZh
          ? `已存在同名 Quiz「${trimmedTitle}」，请换一个名称。`
          : `A quiz named "${trimmedTitle}" already exists.`,
      });
      return;
    }

    const nextTags = parseAliases(tagsInput);

    // Preserve unrelated meta keys
    const nextMeta: Record<string, unknown> = { ...(deck.meta || {}) };
    if (defaultPlayMode) {
      nextMeta.default_play_mode = defaultPlayMode;
    } else {
      delete nextMeta.default_play_mode;
    }

    const prevI18n =
      nextMeta.i18n && typeof nextMeta.i18n === "object" && !Array.isArray(nextMeta.i18n)
        ? { ...(nextMeta.i18n as Record<string, unknown>) }
        : {};

    const buildLangMeta = (
      langKey: "zh" | "en",
      locTitle: string,
      locDesc: string,
      locDims: Record<string, string>
    ) => {
      const existing =
        prevI18n[langKey] &&
        typeof prevI18n[langKey] === "object" &&
        !Array.isArray(prevI18n[langKey])
          ? { ...(prevI18n[langKey] as Record<string, unknown>) }
          : {};

      const tVal = locTitle.trim();
      const dVal = locDesc.trim();
      if (tVal) existing.title = tVal;
      else delete existing.title;
      if (dVal) existing.description = dVal;
      else delete existing.description;

      const cleanedDims: Record<string, string> = {};
      if (
        existing.dimensions &&
        typeof existing.dimensions === "object" &&
        !Array.isArray(existing.dimensions)
      ) {
        for (const [k, v] of Object.entries(
          existing.dimensions as Record<string, unknown>
        )) {
          if (typeof v === "string" && v.trim()) cleanedDims[k] = v.trim();
        }
      }
      for (const dim of effectiveDimensions) {
        const val = (locDims[dim.key] || "").trim();
        if (val) cleanedDims[dim.key] = val;
        else delete cleanedDims[dim.key];
      }
      if (Object.keys(cleanedDims).length > 0) {
        existing.dimensions = cleanedDims;
      } else {
        delete existing.dimensions;
      }

      if (Object.keys(existing).length > 0) {
        prevI18n[langKey] = existing;
      } else {
        delete prevI18n[langKey];
      }
    };

    buildLangMeta("zh", i18nForm.zhTitle, i18nForm.zhDescription, i18nForm.zhDimensions);
    buildLangMeta("en", i18nForm.enTitle, i18nForm.enDescription, i18nForm.enDimensions);

    if (Object.keys(prevI18n).length > 0) {
      nextMeta.i18n = prevI18n;
    } else {
      delete nextMeta.i18n;
    }

    setSavingBasic(true);
    setBasicMsg(null);
    try {
      await api.updateQuizDeck(deck.id, {
        title: trimmedTitle,
        description: descInput.trim(),
        tags: nextTags,
        meta: nextMeta,
      });
      notifyQuizMutated(deck.id);
      onSaved();
      setBasicMsg({
        kind: "ok",
        text: isZh ? "基础设置已保存。" : "Basic settings saved.",
      });
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : String(err);
      setBasicMsg({
        kind: "error",
        text: isDuplicateErrorMessage(rawMsg)
          ? isZh
            ? `Quiz 名称冲突（${rawMsg}）`
            : `Duplicate quiz title (${rawMsg})`
          : rawMsg,
      });
    } finally {
      setSavingBasic(false);
    }
  };

  const handleSaveItem = async (item: QuizItemRecord) => {
    const draft = itemDrafts[item.id];
    if (!draft) return;
    if (!draft.answer_canonical.trim() && !draft.prompt.trim()) {
      setItemsMsg({
        kind: "error",
        text: isZh
          ? "题干和标准答案不能同时为空。"
          : "Prompt and canonical answer cannot both be empty.",
      });
      return;
    }
    setItemBusyId(item.id);
    setItemsMsg(null);
    try {
      const nextPayload = buildPayloadWithDraft(item.payload, draft, isMapDeck);
      const updated = await api.updateQuizDeckItem(deck.id, item.id, {
        prompt: draft.prompt.trim(),
        answer_canonical: draft.answer_canonical.trim(),
        aliases: parseAliases(draft.aliasesText),
        payload: nextPayload,
      });
      setItems((prev) => prev.map((it) => (it.id === item.id ? updated : it)));
      setItemDrafts((prev) => ({ ...prev, [item.id]: itemToDraft(updated) }));
      notifyQuizMutated(deck.id);
      onSaved();
      setItemsMsg({
        kind: "ok",
        text: isZh
          ? `已保存「${updated.answer_canonical || updated.prompt}」。`
          : `Saved "${updated.answer_canonical || updated.prompt}".`,
      });
    } catch (err: unknown) {
      setItemsMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setItemBusyId("");
    }
  };

  const handleDeleteItem = async (itemId: string) => {
    setItemBusyId(itemId);
    setItemsMsg(null);
    try {
      await api.deleteQuizDeckItem(deck.id, itemId);
      setConfirmDeleteId("");
      setItems((prev) => prev.filter((it) => it.id !== itemId));
      setItemDrafts((prev) => {
        const next = { ...prev };
        delete next[itemId];
        return next;
      });
      notifyQuizMutated(deck.id);
      onSaved();
      setItemsMsg({
        kind: "ok",
        text: isZh ? "题目已删除。" : "Item deleted.",
      });
    } catch (err: unknown) {
      setItemsMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setItemBusyId("");
    }
  };

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const promptVal = addDraft.prompt.trim();
    const ansVal = addDraft.answer_canonical.trim();
    if (!promptVal && !ansVal) {
      setItemsMsg({
        kind: "error",
        text: isZh
          ? "请输入题干或标准答案。"
          : "Enter a prompt or canonical answer.",
      });
      return;
    }
    setAddingItem(true);
    setItemsMsg(null);
    try {
      const payload = buildPayloadWithDraft({}, addDraft, isMapDeck);
      const created = await api.createQuizDeckItem(deck.id, {
        prompt: promptVal || ansVal,
        answer_canonical: ansVal || promptVal,
        aliases: parseAliases(addDraft.aliasesText),
        item_order: items.length,
        payload,
      });
      setItems((prev) => [...prev, created]);
      setItemDrafts((prev) => ({ ...prev, [created.id]: itemToDraft(created) }));
      setAddDraft(createEmptyItemDraft());
      setAddShowI18n(false);
      setShowAddItem(false);
      notifyQuizMutated(deck.id);
      onSaved();
      setItemsMsg({
        kind: "ok",
        text: isZh
          ? `已添加「${created.answer_canonical || created.prompt}」。`
          : `Added "${created.answer_canonical || created.prompt}".`,
      });
    } catch (err: unknown) {
      setItemsMsg({
        kind: "error",
        text: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setAddingItem(false);
    }
  };

  const toggleItemI18n = (itemId: string) => {
    setExpandedI18nItemIds((prev) => {
      const next = new Set(prev);
      if (next.has(itemId)) next.delete(itemId);
      else next.add(itemId);
      return next;
    });
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={isZh ? "Quiz 设置与题目编辑" : "Quiz Settings & Items"}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog quiz-settings-modal">
        <div className="modal-header">
          <span className="modal-title-badge" title={displayDeckTitle}>
            {isZh ? `设置 · ${displayDeckTitle}` : `Settings · ${displayDeckTitle}`}
          </span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        {/* Clean single-bar tab switcher (no double border nesting) */}
        <div className="quiz-settings-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "basic"}
            className={`quiz-settings-tab ${tab === "basic" ? "is-active" : ""}`}
            onClick={() => setTab("basic")}
          >
            {isZh ? "基础设置" : "Basic Settings"}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "items"}
            className={`quiz-settings-tab ${tab === "items" ? "is-active" : ""}`}
            onClick={() => setTab("items")}
          >
            {isZh
              ? `题目编辑 (${items.length || deck.item_count})`
              : `Items Editor (${items.length || deck.item_count})`}
          </button>
        </div>

        {tab === "basic" ? (
          <form
            className="quiz-settings-body"
            onSubmit={(e) => void handleSaveBasic(e)}
          >
            {basicMsg && (
              <div
                className={`status-inline ${
                  basicMsg.kind === "ok"
                    ? "status-inline--success"
                    : "status-inline--error"
                }`}
                style={{ fontSize: 12.5, padding: "7px 10px" }}
              >
                {basicMsg.text}
              </div>
            )}

            <div className="quiz-settings-grid">
              <label className="quiz-hub-modal-field quiz-settings-col-span-2">
                <span className="field-label">
                  {isZh ? "Quiz 名称（默认）" : "Title (Default)"}
                </span>
                <input
                  type="text"
                  className="quiz-hub-modal-input"
                  value={titleInput}
                  disabled={savingBasic}
                  onChange={(e) => {
                    setTitleInput(e.target.value);
                    if (basicMsg?.kind === "error") setBasicMsg(null);
                  }}
                />
              </label>

              <label className="quiz-hub-modal-field quiz-settings-col-span-2">
                <span className="field-label">
                  {isZh ? "描述（默认）" : "Description (Default)"}
                </span>
                <textarea
                  className="quiz-settings-textarea"
                  rows={2}
                  value={descInput}
                  disabled={savingBasic}
                  onChange={(e) => setDescInput(e.target.value)}
                />
              </label>

              <label className="quiz-hub-modal-field">
                <span className="field-label">
                  {isZh ? "标签（逗号分隔）" : "Tags (comma-separated)"}
                </span>
                <input
                  type="text"
                  className="quiz-hub-modal-input"
                  value={tagsInput}
                  placeholder={isZh ? "例如：地理, 欧洲" : "e.g. geography, europe"}
                  disabled={savingBasic}
                  onChange={(e) => setTagsInput(e.target.value)}
                />
              </label>

              <div className="quiz-hub-modal-field">
                <span className="field-label">
                  {t("quiz.create.defaultPlayModeLabel")}
                </span>
                <CustomSelect
                  value={defaultPlayMode}
                  onChange={(val) =>
                    setDefaultPlayMode(val as "" | QuizPlayModeId)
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
            </div>

            {/* Structured meta.i18n editor */}
            <div className="quiz-settings-section">
              <div className="quiz-settings-section-title">
                {isZh ? "多语言内容 (meta.i18n)" : "Localized Content (meta.i18n)"}
              </div>
              <div className="quiz-settings-i18n-cols">
                <div className="quiz-settings-i18n-col">
                  <div className="quiz-settings-lang-label">中文 (zh)</div>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">{isZh ? "名称" : "Title"}</span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={i18nForm.zhTitle}
                      placeholder={titleInput || undefined}
                      disabled={savingBasic}
                      onChange={(e) =>
                        setI18nForm((prev) => ({ ...prev, zhTitle: e.target.value }))
                      }
                    />
                  </label>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">
                      {isZh ? "描述" : "Description"}
                    </span>
                    <textarea
                      className="quiz-settings-textarea"
                      rows={2}
                      value={i18nForm.zhDescription}
                      placeholder={descInput || undefined}
                      disabled={savingBasic}
                      onChange={(e) =>
                        setI18nForm((prev) => ({
                          ...prev,
                          zhDescription: e.target.value,
                        }))
                      }
                    />
                  </label>
                  {effectiveDimensions.map((dim) => (
                    <label key={`zh-${dim.key}`} className="quiz-hub-modal-field">
                      <span className="field-label">
                        {isZh
                          ? `维度 ${dim.key}`
                          : `Dimension ${dim.key}`}
                      </span>
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        value={i18nForm.zhDimensions[dim.key] || ""}
                        placeholder={dim.label || dim.key}
                        disabled={savingBasic}
                        onChange={(e) =>
                          setI18nForm((prev) => ({
                            ...prev,
                            zhDimensions: {
                              ...prev.zhDimensions,
                              [dim.key]: e.target.value,
                            },
                          }))
                        }
                      />
                    </label>
                  ))}
                </div>

                <div className="quiz-settings-i18n-col">
                  <div className="quiz-settings-lang-label">English (en)</div>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">{isZh ? "名称" : "Title"}</span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={i18nForm.enTitle}
                      placeholder={titleInput || undefined}
                      disabled={savingBasic}
                      onChange={(e) =>
                        setI18nForm((prev) => ({ ...prev, enTitle: e.target.value }))
                      }
                    />
                  </label>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">
                      {isZh ? "描述" : "Description"}
                    </span>
                    <textarea
                      className="quiz-settings-textarea"
                      rows={2}
                      value={i18nForm.enDescription}
                      placeholder={descInput || undefined}
                      disabled={savingBasic}
                      onChange={(e) =>
                        setI18nForm((prev) => ({
                          ...prev,
                          enDescription: e.target.value,
                        }))
                      }
                    />
                  </label>
                  {effectiveDimensions.map((dim) => (
                    <label key={`en-${dim.key}`} className="quiz-hub-modal-field">
                      <span className="field-label">
                        {isZh
                          ? `维度 ${dim.key}`
                          : `Dimension ${dim.key}`}
                      </span>
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        value={i18nForm.enDimensions[dim.key] || ""}
                        placeholder={dim.label || dim.key}
                        disabled={savingBasic}
                        onChange={(e) =>
                          setI18nForm((prev) => ({
                            ...prev,
                            enDimensions: {
                              ...prev.enDimensions,
                              [dim.key]: e.target.value,
                            },
                          }))
                        }
                      />
                    </label>
                  ))}
                </div>
              </div>
            </div>

            <div className="modal-footer quiz-settings-footer">
              <button
                type="button"
                className="quiz-hub-btn"
                onClick={onClose}
              >
                {t("common.close")}
              </button>
              <button
                type="submit"
                className="primary quiz-hub-btn"
                disabled={savingBasic || !titleInput.trim()}
              >
                {savingBasic
                  ? isZh
                    ? "保存中..."
                    : "Saving..."
                  : t("common.save")}
              </button>
            </div>
          </form>
        ) : (
          <div className="quiz-settings-body">
            <div className="quiz-settings-items-toolbar">
              <span className="muted" style={{ fontSize: 12.5 }}>
                {isZh
                  ? `共 ${items.length} 道题目`
                  : `${items.length} items total`}
              </span>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className="quiz-hub-btn"
                  disabled={itemsLoading}
                  onClick={() => void loadItems()}
                >
                  {t("common.refresh")}
                </button>
                <button
                  type="button"
                  className="primary quiz-hub-btn"
                  onClick={() => setShowAddItem((v) => !v)}
                >
                  {showAddItem
                    ? t("common.cancel")
                    : isZh
                    ? "+ 添加题目"
                    : "+ Add Item"}
                </button>
              </div>
            </div>

            {itemsMsg && (
              <div
                className={`status-inline ${
                  itemsMsg.kind === "ok"
                    ? "status-inline--success"
                    : "status-inline--error"
                }`}
                style={{ fontSize: 12.5, padding: "7px 10px" }}
              >
                {itemsMsg.text}
              </div>
            )}

            {showAddItem && (
              <form
                className="quiz-settings-add-form"
                onSubmit={(e) => void handleAddItem(e)}
              >
                <div className="quiz-settings-grid">
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">
                      {isZh ? "题干 (Prompt)" : "Prompt"}
                    </span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={addDraft.prompt}
                      disabled={addingItem}
                      onChange={(e) =>
                        setAddDraft((prev) => ({ ...prev, prompt: e.target.value }))
                      }
                    />
                  </label>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">
                      {isZh ? "标准答案 (Answer)" : "Canonical Answer"}
                    </span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={addDraft.answer_canonical}
                      disabled={addingItem}
                      onChange={(e) =>
                        setAddDraft((prev) => ({
                          ...prev,
                          answer_canonical: e.target.value,
                        }))
                      }
                    />
                  </label>
                  <label className="quiz-hub-modal-field">
                    <span className="field-label">
                      {isZh ? "别名（逗号分隔）" : "Aliases (comma-separated)"}
                    </span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={addDraft.aliasesText}
                      disabled={addingItem}
                      onChange={(e) =>
                        setAddDraft((prev) => ({
                          ...prev,
                          aliasesText: e.target.value,
                        }))
                      }
                    />
                  </label>
                  {isMapDeck && (
                    <label className="quiz-hub-modal-field">
                      <span className="field-label">Region ID</span>
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        value={addDraft.region_id}
                        disabled={addingItem}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            region_id: e.target.value,
                          }))
                        }
                      />
                    </label>
                  )}
                  <label className="quiz-hub-modal-field quiz-settings-col-span-2">
                    <span className="field-label">
                      {isZh ? "解析 (Explanation)" : "Explanation"}
                    </span>
                    <input
                      type="text"
                      className="quiz-hub-modal-input"
                      value={addDraft.explanation}
                      disabled={addingItem}
                      onChange={(e) =>
                        setAddDraft((prev) => ({
                          ...prev,
                          explanation: e.target.value,
                        }))
                      }
                    />
                  </label>
                </div>

                <div>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    onClick={() => setAddShowI18n((v) => !v)}
                  >
                    {addShowI18n
                      ? isZh
                        ? "隐藏多语言字段"
                        : "Hide i18n"
                      : isZh
                      ? "展开多语言字段 (zh/en)"
                      : "Edit i18n (zh/en)"}
                  </button>
                </div>

                {addShowI18n && (
                  <div className="quiz-settings-i18n-cols">
                    <div className="quiz-settings-i18n-col">
                      <div className="quiz-settings-lang-label">中文 (zh)</div>
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        placeholder={isZh ? "题干 (zh)" : "Prompt (zh)"}
                        value={addDraft.zhPrompt}
                        disabled={addingItem}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            zhPrompt: e.target.value,
                          }))
                        }
                      />
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        placeholder={isZh ? "解析 (zh)" : "Explanation (zh)"}
                        value={addDraft.zhExplanation}
                        disabled={addingItem}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            zhExplanation: e.target.value,
                          }))
                        }
                      />
                    </div>
                    <div className="quiz-settings-i18n-col">
                      <div className="quiz-settings-lang-label">English (en)</div>
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        placeholder={isZh ? "题干 (en)" : "Prompt (en)"}
                        value={addDraft.enPrompt}
                        disabled={addingItem}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            enPrompt: e.target.value,
                          }))
                        }
                      />
                      <input
                        type="text"
                        className="quiz-hub-modal-input"
                        placeholder={isZh ? "解析 (en)" : "Explanation (en)"}
                        value={addDraft.enExplanation}
                        disabled={addingItem}
                        onChange={(e) =>
                          setAddDraft((prev) => ({
                            ...prev,
                            enExplanation: e.target.value,
                          }))
                        }
                      />
                    </div>
                  </div>
                )}

                <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                  <button
                    type="button"
                    className="quiz-hub-btn"
                    onClick={() => setShowAddItem(false)}
                  >
                    {t("common.cancel")}
                  </button>
                  <button
                    type="submit"
                    className="primary quiz-hub-btn"
                    disabled={addingItem}
                  >
                    {addingItem
                      ? isZh
                        ? "添加中..."
                        : "Adding..."
                      : isZh
                      ? "确认添加"
                      : "Create Item"}
                  </button>
                </div>
              </form>
            )}

            <div className="quiz-settings-items-scroll">
              {itemsLoading ? (
                <div className="muted" style={{ padding: 12 }}>
                  {t("common.loading")}
                </div>
              ) : items.length === 0 ? (
                <div className="muted" style={{ padding: 12 }}>
                  {isZh ? "暂无题目。" : "No items yet."}
                </div>
              ) : (
                <table className="quiz-settings-items-table">
                  <thead>
                    <tr>
                      <th style={{ width: 32 }}>#</th>
                      <th>{isZh ? "题干" : "Prompt"}</th>
                      <th>{isZh ? "答案" : "Answer"}</th>
                      <th>{isZh ? "别名" : "Aliases"}</th>
                      <th>{isZh ? "解析" : "Explanation"}</th>
                      {isMapDeck && <th style={{ width: 110 }}>Region ID</th>}
                      <th style={{ width: 170 }}>{isZh ? "操作" : "Actions"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item, idx) => {
                      const draft = itemDrafts[item.id] || itemToDraft(item);
                      const busy = itemBusyId === item.id;
                      const confirming = confirmDeleteId === item.id;
                      const i18nOpen = expandedI18nItemIds.has(item.id);
                      const colCount = isMapDeck ? 7 : 6;
                      return (
                        <React.Fragment key={item.id}>
                          <tr>
                            <td className="muted">{idx + 1}</td>
                            <td>
                              <input
                                type="text"
                                value={draft.prompt}
                                disabled={busy}
                                onChange={(e) =>
                                  setItemDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: { ...draft, prompt: e.target.value },
                                  }))
                                }
                              />
                            </td>
                            <td>
                              <input
                                type="text"
                                value={draft.answer_canonical}
                                disabled={busy}
                                onChange={(e) =>
                                  setItemDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: {
                                      ...draft,
                                      answer_canonical: e.target.value,
                                    },
                                  }))
                                }
                              />
                            </td>
                            <td>
                              <input
                                type="text"
                                value={draft.aliasesText}
                                disabled={busy}
                                onChange={(e) =>
                                  setItemDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: {
                                      ...draft,
                                      aliasesText: e.target.value,
                                    },
                                  }))
                                }
                              />
                            </td>
                            <td>
                              <input
                                type="text"
                                value={draft.explanation}
                                disabled={busy}
                                onChange={(e) =>
                                  setItemDrafts((prev) => ({
                                    ...prev,
                                    [item.id]: {
                                      ...draft,
                                      explanation: e.target.value,
                                    },
                                  }))
                                }
                              />
                            </td>
                            {isMapDeck && (
                              <td>
                                <input
                                  type="text"
                                  value={draft.region_id}
                                  disabled={busy}
                                  onChange={(e) =>
                                    setItemDrafts((prev) => ({
                                      ...prev,
                                      [item.id]: {
                                        ...draft,
                                        region_id: e.target.value,
                                      },
                                    }))
                                  }
                                />
                              </td>
                            )}
                            <td>
                              <div className="quiz-settings-row-actions">
                                <button
                                  type="button"
                                  className={`quiz-compact-btn ${
                                    i18nOpen ? "primary" : ""
                                  }`}
                                  disabled={busy}
                                  title={
                                    isZh
                                      ? "编辑多语言 (zh/en)"
                                      : "Edit i18n (zh/en)"
                                  }
                                  onClick={() => toggleItemI18n(item.id)}
                                >
                                  i18n
                                </button>
                                <button
                                  type="button"
                                  className="quiz-compact-btn"
                                  disabled={busy}
                                  onClick={() => void handleSaveItem(item)}
                                >
                                  {t("common.save")}
                                </button>
                                {confirming ? (
                                  <>
                                    <button
                                      type="button"
                                      className="danger quiz-compact-btn"
                                      disabled={busy}
                                      onClick={() => void handleDeleteItem(item.id)}
                                    >
                                      {t("common.confirm")}
                                    </button>
                                    <button
                                      type="button"
                                      className="quiz-compact-btn"
                                      disabled={busy}
                                      onClick={() => setConfirmDeleteId("")}
                                    >
                                      ×
                                    </button>
                                  </>
                                ) : (
                                  <button
                                    type="button"
                                    className="danger quiz-compact-btn"
                                    disabled={busy}
                                    onClick={() => setConfirmDeleteId(item.id)}
                                  >
                                    {t("common.delete")}
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                          {i18nOpen && (
                            <tr className="quiz-settings-i18n-row">
                              <td colSpan={colCount}>
                                <div className="quiz-settings-i18n-cols">
                                  <div className="quiz-settings-i18n-col">
                                    <div className="quiz-settings-lang-label">
                                      中文 (zh)
                                    </div>
                                    <input
                                      type="text"
                                      placeholder={isZh ? "题干 (zh)" : "Prompt (zh)"}
                                      value={draft.zhPrompt}
                                      disabled={busy}
                                      onChange={(e) =>
                                        setItemDrafts((prev) => ({
                                          ...prev,
                                          [item.id]: {
                                            ...draft,
                                            zhPrompt: e.target.value,
                                          },
                                        }))
                                      }
                                    />
                                    <input
                                      type="text"
                                      placeholder={
                                        isZh ? "解析 (zh)" : "Explanation (zh)"
                                      }
                                      value={draft.zhExplanation}
                                      disabled={busy}
                                      onChange={(e) =>
                                        setItemDrafts((prev) => ({
                                          ...prev,
                                          [item.id]: {
                                            ...draft,
                                            zhExplanation: e.target.value,
                                          },
                                        }))
                                      }
                                    />
                                  </div>
                                  <div className="quiz-settings-i18n-col">
                                    <div className="quiz-settings-lang-label">
                                      English (en)
                                    </div>
                                    <input
                                      type="text"
                                      placeholder={isZh ? "题干 (en)" : "Prompt (en)"}
                                      value={draft.enPrompt}
                                      disabled={busy}
                                      onChange={(e) =>
                                        setItemDrafts((prev) => ({
                                          ...prev,
                                          [item.id]: {
                                            ...draft,
                                            enPrompt: e.target.value,
                                          },
                                        }))
                                      }
                                    />
                                    <input
                                      type="text"
                                      placeholder={
                                        isZh ? "解析 (en)" : "Explanation (en)"
                                      }
                                      value={draft.enExplanation}
                                      disabled={busy}
                                      onChange={(e) =>
                                        setItemDrafts((prev) => ({
                                          ...prev,
                                          [item.id]: {
                                            ...draft,
                                            enExplanation: e.target.value,
                                          },
                                        }))
                                      }
                                    />
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>

            <div className="modal-footer quiz-settings-footer">
              <button type="button" className="quiz-hub-btn" onClick={onClose}>
                {t("common.close")}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
