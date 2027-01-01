import React, { useEffect, useState } from "react";
import { api, type LLMProfile, type MaterialSettings, type MaterialSource } from "../../../api";
import { knowledgeApi } from "../api";
import { CustomSelect } from "../../../components/CustomSelect";
import { type IsTabVisible, useModuleName } from "../../../components/framework/materials/useMaterialModules";
import { useMaterialSources } from "../../../components/framework/materials/useMaterialSources";
import { useNoteModels } from "../../../components/textModels";
import { useCardText } from "./cardText";

const CARD_STEPS = ["card", "assign", "draft"] as const;

/** The model of each step, chosen where a mapping starts; the same choice as in the mapping settings. */
export const StartModels: React.FC<{ isTabVisible?: IsTabVisible }> = ({ isTabVisible }) => {
  const mt = useCardText();
  const nameOf = useModuleName();
  const sources = useMaterialSources("knowledge", isTabVisible);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [prepare, setPrepare] = useState<[MaterialSource, MaterialSettings][]>([]);
  const [graph, setGraph] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const models = useNoteModels(profiles);
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));

  useEffect(() => {
    if (!sources) return;
    const own = sources.filter((s) => s.has_settings);
    Promise.all([
      api.listLLMProfiles(),
      knowledgeApi.getMappingSettings(),
      Promise.all(own.map((source) => api.getMaterialSettings(source))),
    ])
      .then(([pool, mapping, settings]) => {
        setProfiles(pool);
        setGraph(mapping.settings);
        setPrepare(own.map((source, i) => [source, settings[i]]));
      })
      .catch(fail);
  }, [sources]);

  const pick = (label: string, value: string, onChange: (model: string) => void) => (
    <label key={label} className="field">
      {label}
      <CustomSelect value={value} options={[{ value: "", label: mt("firstModel") }, ...models]} onChange={onChange} />
    </label>
  );

  return (
    <>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {graph && (
        <div className="map-models">
          {prepare.map(([source, settings], i) =>
            pick(
              prepare.length > 1 ? `${mt("s_item")} · ${nameOf({ id: source.module })}` : mt("s_item"),
              settings.model,
              (model) => {
                setPrepare((all) => all.map((one, j) => (j === i ? [source, { ...settings, model }] : one)));
                api.saveMaterialSettings(source, { model, prompt: settings.prompt }).catch(fail);
              }
            )
          )}
          {CARD_STEPS.map((step) =>
            pick(mt(`s_${step}`), String(graph[`${step}_profile_id`] || ""), (model) => {
              setGraph((old) => ({ ...old, [`${step}_profile_id`]: model }));
              knowledgeApi.saveMappingSettings({ [`${step}_profile_id`]: model }).catch(fail);
            })
          )}
        </div>
      )}
    </>
  );
};
