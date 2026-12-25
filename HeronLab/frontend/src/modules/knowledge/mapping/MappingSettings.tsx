import React, { useEffect, useState } from "react";
import { api, type LLMProfile, type MappingSettings as Saved, type MaterialSource } from "../../../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { type IsTabVisible, useModuleName } from "../../../components/framework/materials/useMaterialModules";
import { useMaterialSources } from "../../../components/framework/materials/useMaterialSources";
import { ModalDialog } from "../../../components/ModalDialog";
import { useNoteModels } from "../../../components/textModels";
import { useCardText } from "./cardText";

const CARD_STEPS = ["card", "assign", "draft"] as const;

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

/** The model and prompt of preparing material and of each step after it. */
export const MappingSettings: React.FC<Props> = ({ isTabVisible, onClose }) => {
  const mt = useCardText();
  const nameOf = useModuleName();
  const sources = useMaterialSources("knowledge", isTabVisible);
  const [active, setActive] = useState("");
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [autoConfirm, setAutoConfirm] = useState(true);
  const [reviewUnsureDuplicates, setReviewUnsureDuplicates] = useState(false);
  const [promptWriteAllAfterReview, setPromptWriteAllAfterReview] = useState(true);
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
      api.getMappingSettings(),
      Promise.all(own.map((source) => api.getMaterialSettings(source))),
    ])
      .then(([pool, graph, prepare]) => {
        setProfiles(pool);
        setAutoConfirm(graph.settings.auto_confirm !== "off");
        setReviewUnsureDuplicates(Boolean(graph.settings.review_unsure_duplicates));
        setBooks(graph.books);
        setBookNames(graph.settings.book_names ?? {});
        setPromptWriteAllAfterReview(graph.settings.prompt_write_all_after_review !== false);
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

  const step = steps?.find((s) => s.id === active) ?? steps?.[0];
  const set = (patch: Partial<Step>) => {
    setSaved(false);
    setSteps((all) => all && all.map((s) => (s.id === step?.id ? { ...s, ...patch } : s)));
  };

  const save = async () => {
    if (!steps) return;
    try {
      const patch: Parameters<typeof api.saveMappingSettings>[0] = {
        book_names: bookNames,
        auto_confirm: autoConfirm ? "on" : "off",
        review_unsure_duplicates: reviewUnsureDuplicates,
        prompt_write_all_after_review: promptWriteAllAfterReview,
      };
      for (const { id, source, model, prompt } of steps) {
        if (source) await api.saveMaterialSettings(source, { model, prompt });
        else Object.assign(patch, { [`${id}_profile_id`]: model, [`${id}_prompt`]: prompt });
      }
      await api.saveMappingSettings(patch);
      setError("");
      if (onClose) onClose();
      else setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const modelName = (id: string) => models.find((m) => m.value === id)?.label ?? mt("firstModel");

  const content = (
    <div onChange={() => setSaved(false)}>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {steps && step && (
        <div className="map-settings">
          <div>
            {steps.map((s, i) => (
              <button
                key={s.id}
                type="button"
                className={`map-settings-step ${step.id === s.id ? "primary" : ""}`}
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
          </div>
          <div>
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
