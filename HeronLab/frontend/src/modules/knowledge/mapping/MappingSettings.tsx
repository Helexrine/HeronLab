import React, { useEffect, useState } from "react";
import { api, type LLMProfile, type MappingSettings as Settings, type TextbookToolSettings } from "../../../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { useMappingText } from "../../../components/mappingText";
import { ModalDialog } from "../../../components/ModalDialog";
import { useNoteModels } from "../../../components/textModels";

const STEPS = ["item", "card", "assign", "draft"] as const;
type Step = (typeof STEPS)[number];
type Values = Record<Step, { model: string; prompt: string }>;

/** The model and prompt of each of the four steps. */
export const MappingSettings: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const mt = useMappingText();
  const [step, setStep] = useState<Step>("item");
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [values, setValues] = useState<Values | null>(null);
  const [defaults, setDefaults] = useState<Record<Step, string> | null>(null);
  const [error, setError] = useState("");
  const models = useNoteModels(profiles);

  useEffect(() => {
    Promise.all([
      api.listLLMProfiles(),
      api.getMappingSettings(),
      api.getTextbookSettings(),
      api.getDefaultItemPrompt(),
    ])
      .then(([pool, graph, book, item]: [LLMProfile[], Settings, TextbookToolSettings, { default: string }]) => {
        setProfiles(pool);
        const builtin = { item: item.default, ...graph.defaults };
        setDefaults(builtin);
        const of = (s: "card" | "assign" | "draft") => ({
          model: graph.settings[`${s}_profile_id`] || "",
          prompt: graph.settings[`${s}_prompt`] || builtin[s],
        });
        setValues({
          item: { model: book.item_profile_id || "", prompt: book.item_prompt || builtin.item },
          card: of("card"),
          assign: of("assign"),
          draft: of("draft"),
        });
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  const set = (patch: Partial<Values[Step]>) =>
    setValues((v) => v && { ...v, [step]: { ...v[step], ...patch } });

  const save = async () => {
    if (!values || !defaults) return;
    try {
      const kept = (s: Step) => (values[s].prompt.trim() === defaults[s].trim() ? "" : values[s].prompt);
      await api.updateTextbookSettings({ item_profile_id: values.item.model, item_prompt: kept("item") });
      const patch: Record<string, string> = {};
      for (const s of ["card", "assign", "draft"] as const) {
        patch[`${s}_profile_id`] = values[s].model;
        patch[`${s}_prompt`] = values[s].prompt;
      }
      await api.saveMappingSettings(patch);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const modelName = (id: string) => models.find((m) => m.value === id)?.label ?? mt("firstModel");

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
          <button type="button" className="primary" disabled={!values} onClick={() => void save()}>
            ✓
          </button>
        </>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {values && defaults && (
        <div className="map-settings">
          <div>
            {STEPS.map((s, i) => (
              <button
                key={s}
                type="button"
                className={`map-settings-step ${step === s ? "primary" : ""}`}
                onClick={() => setStep(s)}
              >
                <strong>
                  {i + 1} {mt(`s_${s}`)}
                </strong>
                <small>
                  {modelName(values[s].model)}
                  {values[s].prompt.trim() !== defaults[s].trim() ? ` · ${mt("changed")}` : ""}
                </small>
              </button>
            ))}
          </div>
          <div>
            <label className="field">
              {mt("model")}
              <CustomSelect
                value={values[step].model}
                options={[{ value: "", label: mt("firstModel") }, ...models]}
                onChange={(model) => set({ model })}
              />
            </label>
            <div className="map-spread">
              <span>{mt("prompt")}</span>
              <button type="button" onClick={() => set({ prompt: defaults[step] })}>
                {mt("restoreDefault")}
              </button>
            </div>
            <textarea
              rows={14}
              aria-label={mt("prompt")}
              value={values[step].prompt}
              onChange={(e) => set({ prompt: e.target.value })}
            />
            <div className="muted">{mt("promptNote")}</div>
          </div>
        </div>
      )}
    </ModalDialog>
  );
};
