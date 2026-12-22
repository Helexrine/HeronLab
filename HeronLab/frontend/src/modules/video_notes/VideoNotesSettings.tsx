import React, { useCallback, useEffect, useState } from "react";
import { api, type LLMProfile, type VideoNotesSettings } from "../../api";
import { hostBridge } from "../../api/hostBridge";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import { errorText } from "./messages";
import "./videoNotes.css";

const VideoNotesSettingsForm: React.FC<{ onSaved?: () => void }> = ({ onSaved }) => {
  const { t } = useI18n();
  const [config, setConfig] = useState<VideoNotesSettings | null>(null);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [templateId, setTemplateId] = useState("lecture");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [cfg, list] = await Promise.all([api.getVideoNotesSettings(), api.listLLMProfiles()]);
      setConfig(cfg);
      setProfiles(list);
    } catch (err) {
      setError(errorText(err, t));
    }
  }, [t]);
  useEffect(() => void load(), [load]);

  if (!config) return <div className="muted">{error || t("common.loading")}</div>;

  const { settings, toolchain } = config;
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
      setConfig(await api.saveVideoNotesSettings({ ...settings, instructions }));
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
          ...profiles.map((p) => ({ value: p.id, label: `${p.name} (${p.model})` })),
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

      <h3>{t("video.settings.tools")}</h3>
      <div className="row form-row-aligned">
        <label className="field" style={{ flex: 1, minWidth: 0 }}>
          <span className="field-label">{t("video.settings.toolsFolder")}</span>
          <input
            type="text"
            value={settings.toolchain_dir}
            placeholder={toolchain.root}
            onChange={(e) => change({ toolchain_dir: e.target.value })}
          />
        </label>
        <button
          type="button"
          className="form-row-btn"
          onClick={() =>
            void hostBridge.pickFolder(settings.toolchain_dir).then((folder) => {
              if (folder) change({ toolchain_dir: folder });
            })
          }
        >
          {t("video.settings.pickFolder")}
        </button>
      </div>
      <div className="vn-parts">
        {Object.entries(toolchain.parts).map(([name, found]) => (
          <span key={name} className={`badge ${found ? "done" : "failed"}`}>
            {name} {found ? "✓" : "✗"}
          </span>
        ))}
      </div>
      <p className="vn-hint">{t("video.settings.toolsHint", { root: toolchain.root })}</p>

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
export const VideoNotesSettingsPanel: React.FC<HeronModuleSettingsProps> = () => (
  <VideoNotesSettingsForm />
);

export const VideoNotesSettingsModal: React.FC<{
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}> = ({ open, onClose, onSaved }) => {
  const { t } = useI18n();
  return (
    <ModalDialog open={open} title={t("video.settings.title")} onClose={onClose}>
      <VideoNotesSettingsForm onSaved={onSaved} />
    </ModalDialog>
  );
};
