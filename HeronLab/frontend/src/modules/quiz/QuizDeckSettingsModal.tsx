import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  quizApi,
  type QuizDeckSummary,
  type QuizDimensionSpec,
  type QuizItemRecord,
  type QuizPlayModeId,
} from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { useGuardedConfirm } from "../../components/framework/useGuardedConfirm";
import { useI18n } from "../../i18n";
import { declaredPlayModes, QUIZ_PLAY_MODES } from "./modes/registry";
import { notifyQuizMutated } from "./quizEvents";
import { deleteItemWithUndo } from "./quizUndo";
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

function isDuplicateErrorMessage(msg: string): boolean {
  const lower = msg.toLowerCase();
  return lower.includes("409") || lower.includes("duplicate") || lower.includes("already exists") || lower.includes("已存在") || lower.includes("重名");
}

const TextField: React.FC<{
  label: string;
  value: string;
  disabled: boolean;
  placeholder?: string;
  multiline?: boolean;
  className?: string;
  onChange: (value: string) => void;
}> = ({ label, value, disabled, placeholder, multiline, className = "", onChange }) => (
  <label className={`field ${className}`}>
    <span className="field-label">{label}</span>
    {multiline ? (
      <textarea
        rows={2}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      />
    ) : (
      <input
        type="text"
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      />
    )}
  </label>
);

const Feedback: React.FC<{ msg: { kind: "ok" | "error"; text: string } | null }> = ({ msg }) =>
  msg && (
    <div className={`status-inline status-inline--${msg.kind === "ok" ? "success" : "error"}`}>
      {msg.text}
    </div>
  );

const LANGUAGES = [
  { id: "zh", label: "中文" },
  { id: "en", label: "English" },
] as const;

/** Prompt and explanation of one item in each language. */
const LocalizedItemFields: React.FC<{
  draft: ItemRowDraft;
  disabled: boolean;
  onChange: (patch: Partial<ItemRowDraft>) => void;
}> = ({ draft, disabled, onChange }) => {
  const { t } = useI18n();
  return (
    <div className="quiz-settings-grid">
      {LANGUAGES.map(({ id, label }) => (
        <div key={id}>
          <TextField
            label={`${t("quiz.item.prompt")} · ${label}`}
            value={draft[`${id}Prompt`]}
            disabled={disabled}
            onChange={(value) => onChange({ [`${id}Prompt`]: value })}
          />
          <TextField
            label={`${t("quiz.item.explanation")} · ${label}`}
            value={draft[`${id}Explanation`]}
            disabled={disabled}
            onChange={(value) => onChange({ [`${id}Explanation`]: value })}
          />
        </div>
      ))}
    </div>
  );
};

export const QuizDeckSettingsModal: React.FC<QuizDeckSettingsModalProps> = ({
  open,
  deck,
  allDecks,
  initialTab = "basic",
  onClose,
  onSaved,
}) => {
  const { lang, t } = useI18n();
  const deckId = deck?.id ?? "";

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
  const [playModes, setPlayModes] = useState<QuizPlayModeId[]>([]);
  const [nameAnswers, setNameAnswers] = useState(false);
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

  const deleteGuard = useGuardedConfirm();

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
    setPlayModes(declaredPlayModes(deck));
    setNameAnswers(deck.meta?.name_answers === true);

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
    // Saving reloads the deck; only another deck may discard what is being edited.
  }, [open, deckId, initialTab]);

  const loadItems = useCallback(async () => {
    if (!deckId) return;
    setItemsLoading(true);
    setItemsMsg(null);
    try {
      const res = await quizApi.listQuizDeckItems(deckId);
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
  }, [deckId]);

  useEffect(() => {
    if (open && tab === "items") void loadItems();
  }, [open, tab, loadItems]);

  // A delete can be undone from the toast while this list is open. Only the
  // rows that came back get new drafts, so unsaved edits are kept.
  useEffect(() => {
    if (!open || tab !== "items" || !deckId) return;
    const onMutated = (e: Event) => {
      if ((e as CustomEvent<{ workspaceId?: string }>).detail?.workspaceId !== deckId) return;
      void quizApi.listQuizDeckItems(deckId).then((res) => {
        setItems(res.items);
        setItemDrafts((prev) =>
          Object.fromEntries(res.items.map((it) => [it.id, prev[it.id] ?? itemToDraft(it)]))
        );
      });
    };
    window.addEventListener("heron:workspace-mutated", onMutated);
    return () => window.removeEventListener("heron:workspace-mutated", onMutated);
  }, [open, tab, deckId]);

  if (!open || !deck) return null;

  const displayDeckTitle = resolveDeckTitle(deck, lang);

  const handleSaveBasic = async () => {
    const trimmedTitle = titleInput.trim();
    if (!trimmedTitle) {
      setBasicMsg({
        kind: "error",
        text: t("quiz.deckSettings.titleRequired"),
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
        text: t("quiz.home.duplicateTitle", { title: trimmedTitle }),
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
    // An empty list lifts the restriction; a missing key would leave the old one.
    if (deck.question_type === "text_recall") {
      nextMeta.play_modes = playModes;
      nextMeta.name_answers = nameAnswers;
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
      await quizApi.updateQuizDeck(deck.id, {
        title: trimmedTitle,
        description: descInput.trim(),
        tags: nextTags,
        meta: nextMeta,
      });
      notifyQuizMutated(deck.id);
      onSaved();
      setBasicMsg({
        kind: "ok",
        text: t("quiz.deckSettings.saved"),
      });
    } catch (err: unknown) {
      const rawMsg = err instanceof Error ? err.message : String(err);
      setBasicMsg({
        kind: "error",
        text: isDuplicateErrorMessage(rawMsg)
          ? t("quiz.home.duplicateTitle", { title: trimmedTitle })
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
        text: t("quiz.item.needPromptOrAnswer"),
      });
      return;
    }
    setItemBusyId(item.id);
    setItemsMsg(null);
    try {
      const nextPayload = buildPayloadWithDraft(item.payload, draft, isMapDeck);
      const updated = await quizApi.updateQuizDeckItem(deck.id, item.id, {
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
        text: t("quiz.item.saved", { name: updated.answer_canonical || updated.prompt }),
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
      await deleteItemWithUndo(t, deck.id, itemId);
      deleteGuard.done();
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
        text: t("quiz.map.itemDeleted"),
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
        text: t("quiz.item.needPromptOrAnswer"),
      });
      return;
    }
    setAddingItem(true);
    setItemsMsg(null);
    try {
      const payload = buildPayloadWithDraft({}, addDraft, isMapDeck);
      const created = await quizApi.createQuizDeckItem(deck.id, {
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
        text: t("quiz.item.added", { name: created.answer_canonical || created.prompt }),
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

  const patchItem = (item: QuizItemRecord, patch: Partial<ItemRowDraft>) =>
    setItemDrafts((prev) => ({
      ...prev,
      [item.id]: { ...(prev[item.id] || itemToDraft(item)), ...patch },
    }));
  const patchAddDraft = (patch: Partial<ItemRowDraft>) =>
    setAddDraft((prev) => ({ ...prev, ...patch }));
  const patchI18nForm = (patch: Partial<I18nDeckForm>) =>
    setI18nForm((prev) => ({ ...prev, ...patch }));

  const basicTab = (
    <>
      <Feedback msg={basicMsg} />
      <div className="quiz-settings-grid">
        <TextField
          className="quiz-settings-col-span-2"
          label={t("quiz.deckSettings.titleLabel")}
          value={titleInput}
          disabled={savingBasic}
          onChange={(value) => {
            setTitleInput(value);
            if (basicMsg?.kind === "error") setBasicMsg(null);
          }}
        />
        <TextField
          className="quiz-settings-col-span-2"
          multiline
          label={t("quiz.deckSettings.descLabel")}
          value={descInput}
          disabled={savingBasic}
          onChange={setDescInput}
        />
        <TextField
          label={t("quiz.deckSettings.tagsLabel")}
          value={tagsInput}
          placeholder={t("quiz.deckSettings.tagsPlaceholder")}
          disabled={savingBasic}
          onChange={setTagsInput}
        />
        <div className="field">
          <span className="field-label">{t("quiz.create.defaultPlayModeLabel")}</span>
          <CustomSelect
            value={defaultPlayMode}
            onChange={(val) => setDefaultPlayMode(val as "" | QuizPlayModeId)}
            ariaLabel={t("quiz.create.defaultPlayModeLabel")}
            options={[
              { value: "", label: t("quiz.create.defaultPlayModeGlobal") },
              { value: "sequential_card", label: t("quiz.player.styleCard") },
              { value: "list_fill", label: t("quiz.player.styleList") },
              { value: "visual_grid_match", label: t("quiz.player.styleVisualGrid") },
              { value: "visual_grid_recall", label: t("quiz.player.styleVisualGridRecall") },
              { value: "flash", label: t("quiz.player.styleFlash") },
            ]}
          />
        </div>
        {deck.question_type === "text_recall" && (
          <div className="field">
            <span className="field-label">{t("quiz.deckSettings.playModes")}</span>
            <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
              {QUIZ_PLAY_MODES.map((mode) => (
                <label key={mode.id} className="row" style={{ gap: 4, alignItems: "center" }}>
                  <input
                    type="checkbox"
                    data-tick="single"
                    checked={playModes.includes(mode.id)}
                    disabled={savingBasic}
                    onChange={() =>
                      setPlayModes((v) =>
                        v.includes(mode.id) ? v.filter((m) => m !== mode.id) : [...v, mode.id]
                      )
                    }
                  />
                  {t(mode.labelKey)}
                </label>
              ))}
            </div>
            <label className="row" style={{ gap: 4, alignItems: "center" }}>
              <input
                type="checkbox"
                data-tick="single"
                checked={nameAnswers}
                disabled={savingBasic}
                onChange={(e) => setNameAnswers(e.target.checked)}
              />
              {t("quiz.deckSettings.nameAnswers")}
            </label>
          </div>
        )}
      </div>

      <h4 className="quiz-settings-section-title">{t("quiz.deckSettings.localized")}</h4>
      <div className="quiz-settings-grid">
        {LANGUAGES.map(({ id, label }) => (
          <div key={id}>
            <TextField
              label={`${t("quiz.create.titleLabel")} · ${label}`}
              value={i18nForm[`${id}Title`]}
              placeholder={titleInput}
              disabled={savingBasic}
              onChange={(value) => patchI18nForm({ [`${id}Title`]: value })}
            />
            <TextField
              multiline
              label={`${t("quiz.create.descLabel")} · ${label}`}
              value={i18nForm[`${id}Description`]}
              placeholder={descInput}
              disabled={savingBasic}
              onChange={(value) => patchI18nForm({ [`${id}Description`]: value })}
            />
            {effectiveDimensions.map((dim) => (
              <TextField
                key={dim.key}
                label={`${t("quiz.deckSettings.dimension", { key: dim.key })} · ${label}`}
                value={i18nForm[`${id}Dimensions`][dim.key] || ""}
                placeholder={dim.label || dim.key}
                disabled={savingBasic}
                onChange={(value) =>
                  patchI18nForm({
                    [`${id}Dimensions`]: { ...i18nForm[`${id}Dimensions`], [dim.key]: value },
                  })
                }
              />
            ))}
          </div>
        ))}
      </div>
    </>
  );

  const addItemForm = (
    <form className="ws-create-box" onSubmit={(e) => void handleAddItem(e)}>
      <div className="quiz-settings-grid">
        <TextField
          label={t("quiz.item.prompt")}
          value={addDraft.prompt}
          disabled={addingItem}
          onChange={(prompt) => patchAddDraft({ prompt })}
        />
        <TextField
          label={t("quiz.player.canonicalAnswer")}
          value={addDraft.answer_canonical}
          disabled={addingItem}
          onChange={(answer_canonical) => patchAddDraft({ answer_canonical })}
        />
        <TextField
          className={isMapDeck ? "" : "quiz-settings-col-span-2"}
          label={t("quiz.item.aliasesCsv")}
          value={addDraft.aliasesText}
          disabled={addingItem}
          onChange={(aliasesText) => patchAddDraft({ aliasesText })}
        />
        {isMapDeck && (
          <TextField
            label={t("quiz.map.colRegionId")}
            value={addDraft.region_id}
            disabled={addingItem}
            onChange={(region_id) => patchAddDraft({ region_id })}
          />
        )}
        <TextField
          className="quiz-settings-col-span-2"
          label={t("quiz.item.explanation")}
          value={addDraft.explanation}
          disabled={addingItem}
          onChange={(explanation) => patchAddDraft({ explanation })}
        />
      </div>
      {addShowI18n && (
        <LocalizedItemFields draft={addDraft} disabled={addingItem} onChange={patchAddDraft} />
      )}
      <div className="quiz-settings-toolbar">
        <button type="button" onClick={() => setAddShowI18n((v) => !v)}>
          {addShowI18n ? t("quiz.item.hideLocalized") : t("quiz.item.showLocalized")}
        </button>
        <button type="submit" className="primary" disabled={addingItem}>
          {addingItem ? t("quiz.item.adding") : t("quiz.item.confirmAdd")}
        </button>
      </div>
    </form>
  );

  const renderItemRow = (item: QuizItemRecord, idx: number) => {
    const draft = itemDrafts[item.id] || itemToDraft(item);
    const busy = itemBusyId === item.id;
    const i18nOpen = expandedI18nItemIds.has(item.id);
    const cell = (
      field: "prompt" | "answer_canonical" | "aliasesText" | "explanation" | "region_id",
      label: string
    ) => (
      <td>
        <input
          type="text"
          aria-label={label}
          value={draft[field]}
          disabled={busy}
          onChange={(e) => patchItem(item, { [field]: e.target.value })}
        />
      </td>
    );
    return (
      <React.Fragment key={item.id}>
        <tr>
          <td className="muted">{idx + 1}</td>
          {cell("prompt", t("quiz.item.prompt"))}
          {cell("answer_canonical", t("quiz.item.answer"))}
          {cell("aliasesText", t("quiz.item.aliases"))}
          {cell("explanation", t("quiz.item.explanation"))}
          {isMapDeck && cell("region_id", t("quiz.map.colRegionId"))}
          <td>
            <div className="quiz-settings-row-actions">
              <button
                type="button"
                className={`quiz-compact-btn ${i18nOpen ? "primary" : ""}`}
                disabled={busy}
                aria-expanded={i18nOpen}
                title={t("quiz.item.editLocalized")}
                aria-label={t("quiz.item.editLocalized")}
                onClick={() => toggleItemI18n(item.id)}
              >
                文/A
              </button>
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={busy}
                onClick={() => void handleSaveItem(item)}
              >
                {t("common.save")}
              </button>
              {confirmDeleteId === item.id ? (
                <>
                  <button
                    type="button"
                    className="danger quiz-compact-btn"
                    disabled={busy}
                    onClick={(e) => {
                      if (deleteGuard.confirm(e)) void handleDeleteItem(item.id);
                    }}
                  >
                    {t("common.confirm")}
                  </button>
                  <button
                    type="button"
                    className="quiz-compact-btn"
                    disabled={busy}
                    aria-label={t("common.cancel")}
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
                  onClick={(e) => {
                    if (deleteGuard.arm(e)) setConfirmDeleteId(item.id);
                  }}
                >
                  {t("quiz.manage.delete")}
                </button>
              )}
            </div>
          </td>
        </tr>
        {i18nOpen && (
          <tr className="quiz-settings-i18n-row">
            <td colSpan={isMapDeck ? 7 : 6}>
              <LocalizedItemFields
                draft={draft}
                disabled={busy}
                onChange={(patch) => patchItem(item, patch)}
              />
            </td>
          </tr>
        )}
      </React.Fragment>
    );
  };

  const itemsTab = (
    <>
      <div className="quiz-settings-toolbar">
        <span className="muted">{t("quiz.item.total", { count: items.length })}</span>
        <div className="row">
          <button type="button" disabled={itemsLoading} onClick={() => void loadItems()}>
            {t("common.refresh")}
          </button>
          <button type="button" className="primary" onClick={() => setShowAddItem((v) => !v)}>
            {showAddItem ? t("common.cancel") : t("quiz.item.add")}
          </button>
        </div>
      </div>
      <Feedback msg={itemsMsg} />
      {showAddItem && addItemForm}
      {itemsLoading || items.length === 0 ? (
        <div className="muted">{itemsLoading ? t("common.loading") : t("quiz.item.empty")}</div>
      ) : (
        <div className="quiz-table-scroll">
          <table className="quiz-edit-table">
            <thead>
              <tr>
                <th>#</th>
                <th>{t("quiz.item.prompt")}</th>
                <th>{t("quiz.item.answer")}</th>
                <th>{t("quiz.item.aliases")}</th>
                <th>{t("quiz.item.explanation")}</th>
                {isMapDeck && <th>{t("quiz.map.colRegionId")}</th>}
                <th>{t("common.actions")}</th>
              </tr>
            </thead>
            <tbody>{items.map(renderItemRow)}</tbody>
          </table>
        </div>
      )}
    </>
  );

  return (
    <ModalDialog
      open
      title={t("quiz.deckSettings.title", { title: displayDeckTitle })}
      onClose={onClose}
      tabs={{
        items: [
          { id: "basic", label: t("quiz.deckSettings.tabBasic") },
          {
            id: "items",
            label: t("quiz.deckSettings.tabItems", { count: items.length || deck.item_count }),
          },
        ],
        active: tab,
        onChange: (id) => setTab(id as SettingsTab),
      }}
      onSubmit={tab === "basic" ? () => void handleSaveBasic() : undefined}
      footer={
        tab === "basic" && (
          <>
            <button type="button" onClick={onClose}>
              {t("common.close")}
            </button>
            <button
              type="submit"
              className="primary"
              disabled={savingBasic || !titleInput.trim()}
            >
              {savingBasic ? t("common.saving") : t("common.save")}
            </button>
          </>
        )
      }
    >
      <div className="quiz-dialog-body">{tab === "basic" ? basicTab : itemsTab}</div>
    </ModalDialog>
  );
};
