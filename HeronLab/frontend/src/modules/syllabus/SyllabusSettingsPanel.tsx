import React, { useCallback, useEffect, useState } from "react";
import { api, LLMProfile, OCRProfile } from "../../api";
import { syllabusApi, SyllabusToolSettings } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { useMappingText } from "../../components/mappingText";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import "../../components/mapping.css";

export const SyllabusSettingsPanel: React.FC<HeronModuleSettingsProps> = () => {
  const { t } = useI18n();
  const mt = useMappingText();
  const [settings, setSettings] = useState<SyllabusToolSettings | null>(null);
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [msg, setMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setErrorMsg("");
      const [cfg, ocrs, llms] = await Promise.all([
        syllabusApi.getSyllabusSettings(),
        api.listOCRProfiles(),
        api.listLLMProfiles(),
      ]);
      setSettings(cfg);
      setOcrProfiles(ocrs);
      setLlmProfiles(llms);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!settings) return;
    setSaving(true);
    setMsg("");
    setErrorMsg("");
    try {
      const updated = await syllabusApi.updateSyllabusSettings(settings);
      setSettings(updated);
      setMsg(t("syllabus.settings.saved"));
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  if (errorMsg && !settings) {
    return <div className="status-inline status-inline--error">{errorMsg}</div>;
  }

  if (!settings) {
    return <div className="muted">{t("common.loading")}</div>;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12, maxWidth: 760 }}>
      {msg && <div className="status-inline status-inline--success">{msg}</div>}
      {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}

      <div className="grid-2">
        <label className="field" style={{ marginBottom: 0 }}>
          <span className="field-label">{t("syllabus.settings.ocrLabel")}</span>
          <CustomSelect
            value={settings.default_ocr_profile_id}
            placeholder={t("syllabus.settings.autoDefault")}
            options={[
              { value: "", label: t("syllabus.settings.autoDefault") },
              ...ocrProfiles.map((p) => ({
                value: p.id,
                label: `${p.name} · ${t(`settings.ocr.type.${p.provider_type}`)}`,
              })),
            ]}
            onChange={(val) => setSettings({ ...settings, default_ocr_profile_id: val })}
          />
        </label>

        <label className="field" style={{ marginBottom: 0 }}>
          <span className="field-label">{t("syllabus.settings.llmLabel")}</span>
          <CustomSelect
            value={settings.extract_profile_id}
            placeholder={t("syllabus.settings.autoDefault")}
            options={[
              { value: "", label: t("syllabus.settings.autoDefault") },
              ...llmProfiles.map((p) => ({
                value: p.id,
                label: `${p.name} (${p.model})`,
              })),
            ]}
            onChange={(val) => setSettings({ ...settings, extract_profile_id: val })}
          />
        </label>

        <label className="field" style={{ marginBottom: 0 }}>
          <span className="field-label">{t("syllabus.settings.mappingLlmLabel")}</span>
          <CustomSelect
            value={settings.mapping_profile_id || ""}
            placeholder={t("syllabus.settings.mappingFallback")}
            options={[
              { value: "", label: t("syllabus.settings.mappingFallback") },
              ...llmProfiles.map((p) => ({
                value: p.id,
                label: `${p.name} (${p.model})`,
              })),
            ]}
            onChange={(val) => setSettings({ ...settings, mapping_profile_id: val })}
          />
        </label>
      </div>

      <div>
        <label className="map-row">
          <input
            type="checkbox"
            data-tick="single"
            checked={settings.auto_confirm !== "off"}
            onChange={(e) => setSettings({ ...settings, auto_confirm: e.target.checked ? "on" : "off" })}
          />
          {mt("autoSetting")}
        </label>
        <div className="muted">{mt("autoSettingHint")}</div>
      </div>

      <div>
        <button
          type="button"
          className="primary"
          disabled={saving}
          onClick={() => void handleSave()}
        >
          {t("syllabus.settings.save")}
        </button>
      </div>
    </div>
  );
};
