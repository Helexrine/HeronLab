import React, { useEffect, useState } from "react";
import { api, type LLMProfile, type QuestionBankSettings } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { ImportSourcesTable } from "../../components/framework/import/ImportSourcesTable";
import { useImportSources } from "../../components/framework/import/useImportSources";
import { useNoteModels } from "../../components/textModels";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import { useBankSources } from "./bankSources";
import "./pastPapers.css";

/** Models and sources of the question bank. Every change is saved at once. */
export const PastPapersSettingsPanel: React.FC<HeronModuleSettingsProps> = () => {
  const { t } = useI18n();
  const [settings, setSettings] = useState<QuestionBankSettings | null>(null);
  const [engines, setEngines] = useState<{ id: string; name: string }[]>([]);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [error, setError] = useState("");
  const models = useNoteModels(profiles);
  const bank = useBankSources();
  const switches = useImportSources("past_papers");

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    Promise.all([api.getQuestionBankSettings(), api.listQuestionPapers(), api.listLLMProfiles()])
      .then(([saved, papers, llm]) => {
        setSettings(saved);
        setEngines(papers.engines);
        setProfiles(llm);
      })
      .catch(fail);
  }, []);

  const save = (patch: Partial<QuestionBankSettings>) => {
    setError("");
    api.saveQuestionBankSettings(patch).then(setSettings).catch(fail);
  };
  // Something chosen earlier that has been removed since counts as not chosen.
  const known = (id: string, options: { value: string }[]) =>
    options.some((o) => o.value === id) ? id : "";
  const engineOptions = engines.map((e) => ({ value: e.id, label: e.name }));

  const problem = error || bank.error || switches.error;
  return (
    <div className="pp-settings">
      {problem && <div className="status-inline status-inline--error">{problem}</div>}
      {settings && (
        <>
          <div className="field">
            <span className="field-label">{t("papers.engine")}</span>
            <CustomSelect
              ariaLabel={t("papers.engine")}
              value={known(settings.ocr_profile, engineOptions)}
              options={[{ value: "", label: t("papers.engineFollowsApp") }, ...engineOptions]}
              onChange={(ocr_profile) => save({ ocr_profile })}
            />
            <span className="muted">{t("papers.engineHint")}</span>
          </div>
          <div className="field">
            <span className="field-label">{t("papers.settingsCheckModel")}</span>
            <CustomSelect
              ariaLabel={t("papers.settingsCheckModel")}
              value={known(settings.check_model, models)}
              options={[{ value: "", label: t("papers.checkModelFirst") }, ...models]}
              onChange={(check_model) => save({ check_model })}
            />
            <span className="muted">{t("papers.checkModelHint")}</span>
          </div>
        </>
      )}
      <h3>{t("import.manage")}</h3>
      {bank.sources && switches.states && (
        <ImportSourcesTable
          sources={bank.sources}
          states={switches.states}
          countText={(count) => t("papers.sets", { count })}
          onSwitch={(id, enabled) => void switches.setEnabled(id, enabled)}
        />
      )}
    </div>
  );
};
