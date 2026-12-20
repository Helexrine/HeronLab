import React from "react";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";

// Entry placeholder for syllabus module settings (backed by tool_settings['syllabus'] in M1-3).
export const SyllabusSettingsPanel: React.FC<HeronModuleSettingsProps> = () => {
  const { t } = useI18n();

  return (
    <div className="mm-settings-placeholder">
      <div className="mm-settings-placeholder-header">
        <h3>{t("syllabus.settings.title")}</h3>
        <span className="badge">{t("syllabus.settings.storageKey")}</span>
      </div>
      <div className="mm-settings-placeholder-body">
        <p className="muted" style={{ margin: 0 }}>
          {t("syllabus.settings.description")}
        </p>
        <div className="mm-kv-grid">
          <div className="mm-kv-item">
            <span className="mm-kv-label">{t("syllabus.settings.ocrLabel")}</span>
            <span className="mm-kv-value">{t("syllabus.settings.inheritDefault")}</span>
          </div>
          <div className="mm-kv-item">
            <span className="mm-kv-label">{t("syllabus.settings.llmLabel")}</span>
            <span className="mm-kv-value">{t("syllabus.settings.inheritDefault")}</span>
          </div>
        </div>
      </div>
    </div>
  );
};
