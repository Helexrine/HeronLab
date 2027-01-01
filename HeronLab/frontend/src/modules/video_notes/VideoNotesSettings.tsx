import React, { useCallback, useEffect, useState } from "react";
import { api, type LLMProfile } from "../../api";
import { videoNotesApi, type VideoNotesSettings } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { speechSummary } from "../../components/SpeechPanel";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import { errorText } from "./messages";
import { useNoteModels } from "../../components/textModels";
import "./videoNotes.css";

const VideoNotesSettingsForm: React.FC<{
  onOpenSpeech: () => void;
  onSaved?: () => void;
  reloadToken?: number;
}> = ({
  onOpenSpeech,
  reloadToken,
  onSaved,
}) => {
  const { t } = useI18n();
  const [config, setConfig] = useState<VideoNotesSettings | null>(null);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const models = useNoteModels(profiles);
  const [templateId, setTemplateId] = useState("lecture");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [cfg, list] = await Promise.all([videoNotesApi.getVideoNotesSettings(), api.listLLMProfiles()]);
      setConfig(cfg);
      setProfiles(list);
    } catch (err) {
      setError(errorText(err, t));
    }
  }, [t]);
  useEffect(() => void load(), [load]);
  useEffect(() => {
    if (!reloadToken) return;
    // Unsaved edits stay.
    videoNotesApi
      .getVideoNotesSettings()
      .then(({ speech, tools }) => setConfig((prev) => prev && { ...prev, speech, tools }))
      .catch((err) => setError(errorText(err, t)));
  }, [reloadToken, t]);

  if (!config) return <div className="muted">{error || t("common.loading")}</div>;

  const { settings } = config;
  const change = (patch: Partial<VideoNotesSettings["settings"]>) =>
    setConfig({ ...config, settings: { ...settings, ...patch } });
  const template = config.templates.find((item) => item.id === templateId) ?? config.templates[0];
  const setInstructions = (text: string) =>
    setConfig({
      ...config,
      templates: config.templates.map((item) =>
        item.id === template.id ? { ...item, instructions: text } : item
      ),
    });

  const save = async () => {
    setMsg("");
    setError("");
    try {
      const instructions = Object.fromEntries(
        config.templates.map((item) => [item.id, item.instructions])
      );
      setConfig(await videoNotesApi.saveVideoNotesSettings({ ...settings, instructions }));
      setMsg(t("video.settings.saved"));
      onSaved?.();
    } catch (err) {
      setError(errorText(err, t));
    }
  };

  const modelField = (
    key: "online_profile_id" | "local_profile_id",
    label: string,
    empty: string
  ) => (
    <div className="field">
      <span className="field-label">{label}</span>
      <CustomSelect
        ariaLabel={label}
        value={settings[key]}
        options={[
          { value: "", label: empty },
          ...models,
        ]}
        onChange={(value) => change({ [key]: value })}
      />
    </div>
  );

  return (
    <div className="vn-settings">
      <h3>{t("video.settings.models")}</h3>
      <div className="grid-2">
        {modelField("online_profile_id", t("video.settings.online"), t("video.settings.firstModel"))}
        {modelField("local_profile_id", t("video.settings.local"), t("video.settings.localModel"))}
      </div>
      <p className="vn-hint">{t("video.settings.modelsHint")}</p>

      <h3>{t("video.settings.speech")}</h3>
      <div className="vn-speech-row">
        <span>{speechSummary(config.speech, t)}</span>
        {Object.entries(config.tools)
          .filter(([, found]) => !found)
          .map(([name]) => (
            <span key={name} className="badge failed">
              {t("video.settings.missing", { name })}
            </span>
          ))}
        <button type="button" className="form-row-btn" onClick={onOpenSpeech}>
          {t("video.settings.openSpeech")}
        </button>
      </div>
      <p className="vn-hint">{t("video.settings.toolsHint", { root: config.speech.root })}</p>

      <h3>{t("video.settings.instructions")}</h3>
      <div className="row form-row-aligned vn-template-row">
        <CustomSelect
          ariaLabel={t("video.settings.instructions")}
          value={template.id}
          options={config.templates.map((item) => ({
            value: item.id,
            label: t(item.id === "lecture" ? "video.template.lecture" : "video.template.musing"),
          }))}
          onChange={setTemplateId}
        />
        <button
          type="button"
          className="form-row-btn"
          disabled={template.instructions === template.builtin_instructions}
          onClick={() => setInstructions(template.builtin_instructions)}
        >
          {t("video.settings.reset")}
        </button>
      </div>
      <textarea
        className="vn-instructions"
        aria-label={t("video.settings.instructions")}
        rows={14}
        value={template.instructions}
        onChange={(e) => setInstructions(e.target.value)}
      />
      <p className="vn-hint">{t("video.settings.instructionsHint")}</p>

      {msg && <div className="status-inline status-inline--success">{msg}</div>}
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <button type="button" className="primary" onClick={() => void save()}>
        {t("common.save")}
      </button>
    </div>
  );
};

/** Shown in the module manager. */
export const VideoNotesSettingsPanel: React.FC<HeronModuleSettingsProps> = ({
  onOpenModelSettings,
  reloadToken,
}) => (
  <VideoNotesSettingsForm
    onOpenSpeech={() => onOpenModelSettings?.("speech")}
    reloadToken={reloadToken}
  />
);

export const VideoNotesSettingsModal: React.FC<{
  open: boolean;
  onClose: () => void;
  onOpenSpeech: () => void;
  onSaved: () => void;
}> = ({ open, onClose, onOpenSpeech, onSaved }) => {
  const { t } = useI18n();
  return (
    <ModalDialog open={open} title={t("video.settings.title")} onClose={onClose}>
      <VideoNotesSettingsForm onOpenSpeech={onOpenSpeech} onSaved={onSaved} />
    </ModalDialog>
  );
};
