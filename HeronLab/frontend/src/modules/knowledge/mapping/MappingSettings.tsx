import React, { useEffect, useState } from "react";
import { api, type LLMProfile, type MaterialSource } from "../../../api";
import {
  knowledgeApi,
  DEFAULT_KNOWLEDGE_AGENT_GUARDRAILS,
  type KnowledgeAgentGuardrails,
  type MappingSettings as Saved,
} from "../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { type IsTabVisible, useModuleName } from "../../../components/framework/materials/useMaterialModules";
import { useMaterialSources } from "../../../components/framework/materials/useMaterialSources";
import { ModalDialog } from "../../../components/ModalDialog";
import { useNoteModels } from "../../../components/textModels";
import { useI18n } from "../../../i18n";
import { useCardText } from "./cardText";

const CARD_STEPS = ["card", "assign", "draft"] as const;
const DISPLAY_TAB = "display";
const AGENT_TAB = "agent";

function clampInt(raw: unknown, fallback: number, min: number, max: number): number {
  const num = Number(raw);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(min, Math.min(max, Math.round(num)));
}

function normalizeGuardrails(raw: Partial<KnowledgeAgentGuardrails> | undefined): KnowledgeAgentGuardrails {
  const src = raw || {};
  const d = DEFAULT_KNOWLEDGE_AGENT_GUARDRAILS;
  const readMode = src.cross_workspace_read_mode;
  const writeMode = src.cross_workspace_write_mode;
  return {
    cross_workspace_search_enabled:
      typeof src.cross_workspace_search_enabled === "boolean"
        ? src.cross_workspace_search_enabled
        : d.cross_workspace_search_enabled,
    cross_workspace_search_limit: clampInt(src.cross_workspace_search_limit, d.cross_workspace_search_limit, 1, 50),
    cross_workspace_read_mode:
      readMode === "always_ask" || readMode === "disabled" ? readMode : d.cross_workspace_read_mode,
    cross_workspace_read_max_cards: clampInt(src.cross_workspace_read_max_cards, d.cross_workspace_read_max_cards, 1, 20),
    cross_workspace_read_max_chars: clampInt(src.cross_workspace_read_max_chars, d.cross_workspace_read_max_chars, 500, 10000),
    cross_workspace_write_mode:
      writeMode === "disabled" || writeMode === "auto" ? writeMode : d.cross_workspace_write_mode,
    material_search_limit: clampInt(src.material_search_limit, d.material_search_limit, 1, 50),
    material_read_max_chars: clampInt(src.material_read_max_chars, d.material_read_max_chars, 500, 10000),
    focus_max_open_cards: clampInt(src.focus_max_open_cards, d.focus_max_open_cards, 1, 6),
  };
}

/** A model call with its own model and prompt. */
interface Step {
  id: string;
  label: string;
  /** Set for the preparation of a source's material, which that source keeps. */
  source?: MaterialSource;
  model: string;
  prompt: string;
  builtin: string;
}

interface Props {
  isTabVisible?: IsTabVisible;
  /** Without it the settings stand in the page, as in the module manager, not in a dialog. */
  onClose?: () => void;
}

/** The model and prompt of preparing material and of each step after it, plus map/card display and AI guardrail settings. */
export const MappingSettings: React.FC<Props> = ({ isTabVisible, onClose }) => {
  const { t } = useI18n();
  const mt = useCardText();
  const nameOf = useModuleName();
  const sources = useMaterialSources("knowledge", isTabVisible);
  const [active, setActive] = useState("");
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [autoConfirm, setAutoConfirm] = useState(true);
  const [reviewUnsureDuplicates, setReviewUnsureDuplicates] = useState(false);
  const [promptWriteAllAfterReview, setPromptWriteAllAfterReview] = useState(true);
  const [relatedDisplayMode, setRelatedDisplayMode] = useState<"auto" | "direct" | "branch">("auto");
  const [relatedCollapseThreshold, setRelatedCollapseThreshold] = useState(6);
  const [readerHeaderStyle, setReaderHeaderStyle] = useState<"two-row" | "single-row">("two-row");
  const [agentGuardrails, setAgentGuardrails] = useState<KnowledgeAgentGuardrails>(
    DEFAULT_KNOWLEDGE_AGENT_GUARDRAILS
  );
  const [books, setBooks] = useState<Saved["books"]>([]);
  const [bookNames, setBookNames] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const models = useNoteModels(profiles);

  useEffect(() => {
    if (!sources) return;
    const own = sources.filter((s) => s.has_settings);
    Promise.all([
      api.listLLMProfiles(),
      knowledgeApi.getMappingSettings(),
      Promise.all(own.map((source) => api.getMaterialSettings(source))),
    ])
      .then(([pool, graph, prepare]) => {
        setProfiles(pool);
        setAutoConfirm(graph.settings.auto_confirm !== "off");
        setReviewUnsureDuplicates(Boolean(graph.settings.review_unsure_duplicates));
        setBooks(graph.books);
        setBookNames(graph.settings.book_names ?? {});
        setPromptWriteAllAfterReview(graph.settings.prompt_write_all_after_review !== false);
        const relMode = graph.settings.related_display_mode;
        setRelatedDisplayMode(relMode === "direct" || relMode === "branch" ? relMode : "auto");
        const thresh = Number(graph.settings.related_collapse_threshold);
        setRelatedCollapseThreshold(Number.isFinite(thresh) ? Math.max(1, Math.min(50, Math.round(thresh))) : 6);
        setReaderHeaderStyle(graph.settings.reader_header_style === "single-row" ? "single-row" : "two-row");
        setAgentGuardrails(normalizeGuardrails(graph.settings.agent_guardrails));
        setSteps([
          ...own.map((source, i) => ({
            id: `${source.module}/${source.kind}`,
            label: own.length > 1 ? `${mt("s_item")} · ${nameOf({ id: source.module })}` : mt("s_item"),
            source,
            model: prepare[i].model,
            prompt: prepare[i].prompt || prepare[i].default_prompt,
            builtin: prepare[i].default_prompt,
          })),
          ...CARD_STEPS.map((s) => ({
            id: s,
            label: mt(`s_${s}`),
            model: String(graph.settings[`${s}_profile_id`] || ""),
            prompt: String(graph.settings[`${s}_prompt`] || graph.defaults[s]),
            builtin: graph.defaults[s],
          })),
        ]);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [sources]);

  const step =
    active === DISPLAY_TAB || active === AGENT_TAB
      ? undefined
      : (steps?.find((s) => s.id === active) ?? steps?.[0]);
  const set = (patch: Partial<Step>) => {
    setSaved(false);
    setSteps((all) => all && all.map((s) => (s.id === step?.id ? { ...s, ...patch } : s)));
  };
  const setGuardrail = <K extends keyof KnowledgeAgentGuardrails>(
    key: K,
    value: KnowledgeAgentGuardrails[K]
  ) => {
    setSaved(false);
    setAgentGuardrails((prev) => ({ ...prev, [key]: value }));
  };

  const save = async () => {
    if (!steps) return;
    try {
      const clampedThreshold = Math.max(1, Math.min(50, Math.round(Number(relatedCollapseThreshold) || 6)));
      const clampedGuardrails = normalizeGuardrails(agentGuardrails);
      const patch: Record<string, string | boolean | number | Record<string, string> | KnowledgeAgentGuardrails> = {
        book_names: bookNames,
        auto_confirm: autoConfirm ? "on" : "off",
        review_unsure_duplicates: reviewUnsureDuplicates,
        prompt_write_all_after_review: promptWriteAllAfterReview,
        related_display_mode: relatedDisplayMode,
        related_collapse_threshold: clampedThreshold,
        reader_header_style: readerHeaderStyle,
        agent_guardrails: clampedGuardrails,
      };
      for (const { id, source, model, prompt } of steps) {
        if (source) await api.saveMaterialSettings(source, { model, prompt });
        else Object.assign(patch, { [`${id}_profile_id`]: model, [`${id}_prompt`]: prompt });
      }
      await knowledgeApi.saveMappingSettings(patch);
      setAgentGuardrails(clampedGuardrails);
      window.dispatchEvent(
        new CustomEvent("heron:knowledge-settings-updated", {
          detail: {
            related_display_mode: relatedDisplayMode,
            related_collapse_threshold: clampedThreshold,
            reader_header_style: readerHeaderStyle,
            agent_guardrails: clampedGuardrails,
          },
        })
      );
      setError("");
      if (onClose) onClose();
      else setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const modelName = (id: string) => models.find((m) => m.value === id)?.label ?? mt("firstModel");

  const relatedModeLabel =
    relatedDisplayMode === "direct"
      ? t("knowledge.settings.relatedMode.direct")
      : relatedDisplayMode === "branch"
        ? t("knowledge.settings.relatedMode.branch")
        : `${t("knowledge.settings.relatedMode.auto")} (${relatedCollapseThreshold})`;

  const headerStyleLabel =
    readerHeaderStyle === "single-row"
      ? t("knowledge.settings.headerStyle.singleRow")
      : t("knowledge.settings.headerStyle.twoRow");

  const content = (
    <div onChange={() => setSaved(false)}>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {steps && (
        <div className="map-settings">
          <div>
            {steps.map((s, i) => (
              <button
                key={s.id}
                type="button"
                className={`map-settings-step ${step?.id === s.id ? "primary" : ""}`}
                onClick={() => setActive(s.id)}
              >
                <strong>
                  {i + 1} {s.label}
                </strong>
                <small>
                  {modelName(s.model)}
                  {s.prompt.trim() !== s.builtin.trim() ? ` · ${mt("changed")}` : ""}
                </small>
              </button>
            ))}
            <button
              type="button"
              className={`map-settings-step ${active === DISPLAY_TAB ? "primary" : ""}`}
              onClick={() => setActive(DISPLAY_TAB)}
            >
              <strong>{t("knowledge.settings.mapDisplay")}</strong>
              <small>
                {relatedModeLabel} · {headerStyleLabel}
              </small>
            </button>
            <button
              type="button"
              className={`map-settings-step ${active === AGENT_TAB ? "primary" : ""}`}
              onClick={() => setActive(AGENT_TAB)}
            >
              <strong>{t("knowledge.settings.agentTab")}</strong>
              <small>
                {t(`knowledge.settings.agentWriteMode.${agentGuardrails.cross_workspace_write_mode}` as const)}
              </small>
            </button>
          </div>
          <div>
            {active === DISPLAY_TAB ? (
              <div className="kg-form">
                <label className="field">
                  {t("knowledge.settings.relatedMode")}
                  <CustomSelect
                    value={relatedDisplayMode}
                    options={[
                      { value: "auto", label: t("knowledge.settings.relatedMode.auto") },
                      { value: "direct", label: t("knowledge.settings.relatedMode.direct") },
                      { value: "branch", label: t("knowledge.settings.relatedMode.branch") },
                    ]}
                    onChange={(val) => {
                      setSaved(false);
                      setRelatedDisplayMode(val === "direct" || val === "branch" ? val : "auto");
                    }}
                  />
                </label>
                {relatedDisplayMode === "auto" && (
                  <>
                    <label className="field">
                      {t("knowledge.settings.relatedThreshold")}
                      <input
                        type="number"
                        min={1}
                        max={50}
                        value={relatedCollapseThreshold}
                        onChange={(e) => {
                          setSaved(false);
                          setRelatedCollapseThreshold(Number(e.target.value));
                        }}
                      />
                    </label>
                    <div className="muted">{t("knowledge.settings.relatedThresholdHint")}</div>
                  </>
                )}
                <label className="field">
                  {t("knowledge.settings.headerStyle")}
                  <CustomSelect
                    value={readerHeaderStyle}
                    options={[
                      { value: "two-row", label: t("knowledge.settings.headerStyle.twoRow") },
                      { value: "single-row", label: t("knowledge.settings.headerStyle.singleRow") },
                    ]}
                    onChange={(val) => {
                      setSaved(false);
                      setReaderHeaderStyle(val === "single-row" ? "single-row" : "two-row");
                    }}
                  />
                </label>
              </div>
            ) : active === AGENT_TAB ? (
              <div className="kg-form kg-guardrails-form">
                <div className="map-spread">
                  <span>{t("knowledge.settings.agentTab")}</span>
                  <button
                    type="button"
                    onClick={() => {
                      setSaved(false);
                      setAgentGuardrails(DEFAULT_KNOWLEDGE_AGENT_GUARDRAILS);
                    }}
                  >
                    {t("knowledge.settings.agentReset")}
                  </button>
                </div>
                <label className="map-row">
                  <input
                    type="checkbox"
                    data-tick="single"
                    checked={agentGuardrails.cross_workspace_search_enabled}
                    onChange={(e) => setGuardrail("cross_workspace_search_enabled", e.target.checked)}
                  />
                  {t("knowledge.settings.agentCrossSearchEnabled")}
                </label>
                <label className="field">
                  {t("knowledge.settings.agentCrossSearchLimit")}
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={agentGuardrails.cross_workspace_search_limit}
                    onChange={(e) => setGuardrail("cross_workspace_search_limit", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentCrossReadMode")}
                  <CustomSelect
                    value={agentGuardrails.cross_workspace_read_mode}
                    options={[
                      { value: "capped_auto", label: t("knowledge.settings.agentReadMode.capped_auto") },
                      { value: "always_ask", label: t("knowledge.settings.agentReadMode.always_ask") },
                      { value: "disabled", label: t("knowledge.settings.agentReadMode.disabled") },
                    ]}
                    onChange={(val) =>
                      setGuardrail(
                        "cross_workspace_read_mode",
                        val === "always_ask" || val === "disabled" ? val : "capped_auto"
                      )
                    }
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentCrossReadMaxCards")}
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={agentGuardrails.cross_workspace_read_max_cards}
                    onChange={(e) => setGuardrail("cross_workspace_read_max_cards", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentCrossReadMaxChars")}
                  <input
                    type="number"
                    min={500}
                    max={10000}
                    step={100}
                    value={agentGuardrails.cross_workspace_read_max_chars}
                    onChange={(e) => setGuardrail("cross_workspace_read_max_chars", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentCrossWriteMode")}
                  <CustomSelect
                    value={agentGuardrails.cross_workspace_write_mode}
                    options={[
                      { value: "ask", label: t("knowledge.settings.agentWriteMode.ask") },
                      { value: "disabled", label: t("knowledge.settings.agentWriteMode.disabled") },
                      { value: "auto", label: t("knowledge.settings.agentWriteMode.auto") },
                    ]}
                    onChange={(val) =>
                      setGuardrail(
                        "cross_workspace_write_mode",
                        val === "disabled" || val === "auto" ? val : "ask"
                      )
                    }
                  />
                </label>
                <div className="muted">{t("knowledge.settings.agentCrossWriteHint")}</div>
                <label className="field">
                  {t("knowledge.settings.agentMaterialSearchLimit")}
                  <input
                    type="number"
                    min={1}
                    max={50}
                    value={agentGuardrails.material_search_limit}
                    onChange={(e) => setGuardrail("material_search_limit", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentMaterialReadMaxChars")}
                  <input
                    type="number"
                    min={500}
                    max={10000}
                    step={100}
                    value={agentGuardrails.material_read_max_chars}
                    onChange={(e) => setGuardrail("material_read_max_chars", Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  {t("knowledge.settings.agentFocusMaxOpenCards")}
                  <input
                    type="number"
                    min={1}
                    max={6}
                    value={agentGuardrails.focus_max_open_cards}
                    onChange={(e) => setGuardrail("focus_max_open_cards", Number(e.target.value))}
                  />
                </label>
              </div>
            ) : (
              step && (
                <>
                  <label className="field">
                    {mt("model")}
                    <CustomSelect
                      value={step.model}
                      options={[{ value: "", label: mt("firstModel") }, ...models]}
                      onChange={(model) => set({ model })}
                    />
                  </label>
                  <div className="map-spread">
                    <span>{mt("prompt")}</span>
                    <button type="button" onClick={() => set({ prompt: step.builtin })}>
                      {mt("restoreDefault")}
                    </button>
                  </div>
                  <textarea
                    rows={14}
                    aria-label={mt("prompt")}
                    value={step.prompt}
                    onChange={(e) => set({ prompt: e.target.value })}
                  />
                  <div className="muted">{mt("promptNote")}</div>
                  {step.id === "assign" && (
                    <>
                      <label className="map-row">
                        <input type="checkbox" data-tick="single" checked={autoConfirm} onChange={(e) => setAutoConfirm(e.target.checked)} />
                        {mt("autoSetting")}
                      </label>
                      <div className="muted">{mt("autoSettingHint")}</div>
                      <label className="map-row" style={{ marginTop: 8 }}>
                        <input
                          type="checkbox"
                          data-tick="single"
                          checked={reviewUnsureDuplicates}
                          onChange={(e) => setReviewUnsureDuplicates(e.target.checked)}
                        />
                        {mt("reviewUnsureDupsSetting")}
                      </label>
                      <div className="muted">{mt("reviewUnsureDupsHint")}</div>
                    </>
                  )}
                  {step.id === "draft" && (
                    <>
                      <label className="map-row" style={{ marginTop: 8 }}>
                        <input
                          type="checkbox"
                          data-tick="single"
                          checked={promptWriteAllAfterReview}
                          onChange={(e) => setPromptWriteAllAfterReview(e.target.checked)}
                        />
                        {mt("promptWriteAllSetting")}
                      </label>
                      <div className="muted">{mt("promptWriteAllHint")}</div>
                      {books.length > 0 && (
                        <fieldset className="map-book-names">
                          <legend>{mt("bookNames")}</legend>
                          {books.map((book) => (
                            <label key={book.id}>
                              <span>{book.title}</span>
                              <input
                                type="text"
                                maxLength={24}
                                placeholder={bookNames[book.id] === undefined ? book.short : ""}
                                value={bookNames[book.id] ?? ""}
                                onChange={(e) => setBookNames((old) => ({ ...old, [book.id]: e.target.value }))}
                              />
                            </label>
                          ))}
                          <div className="muted">{mt("bookNamesHint")}</div>
                        </fieldset>
                      )}
                    </>
                  )}
                </>
              )
            )}
          </div>
        </div>
      )}
    </div>
  );
  const confirm = (label: string) => (
    <button type="button" className="primary" disabled={!steps} onClick={() => void save()}>
      {label}
    </button>
  );

  if (!onClose)
    return (
      <div className="panel">
        {content}
        <div className="map-row" style={{ justifyContent: "flex-end" }}>
          {saved && <span className="muted">{mt("saved")}</span>}
          {confirm(mt("save"))}
        </div>
      </div>
    );
  return (
    <ModalDialog
      open
      title={mt("settings")}
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose}>
            ×
          </button>
          {confirm("✓")}
        </>
      }
    >
      {content}
    </ModalDialog>
  );
};
