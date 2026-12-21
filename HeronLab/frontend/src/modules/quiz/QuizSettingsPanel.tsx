import React, { useCallback, useEffect, useState } from "react";
import { api, type QuizToolSettings } from "../../api";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";

export const QuizSettingsPanel: React.FC<HeronModuleSettingsProps> = () => {
  const { t } = useI18n();
  const [settings, setSettings] = useState<QuizToolSettings | null>(null);
  const [msg, setMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setErrorMsg("");
      const cfg = await api.getQuizSettings();
      setSettings(cfg);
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
      const updated = await api.updateQuizSettings(settings);
      setSettings(updated);
      setMsg(t("quiz.settings.saved"));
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

      <label className="quiz-settings-option">
        <input
          type="checkbox"
          checked={settings.default_shuffle}
          onChange={(e) =>
            setSettings({ ...settings, default_shuffle: e.target.checked })
          }
        />
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.defaultShuffle")}</strong>
          <span className="muted">{t("quiz.settings.defaultShuffleHint")}</span>
        </div>
      </label>

      <label className="quiz-settings-option">
        <input
          type="checkbox"
          checked={settings.auto_advance_on_locate_correct}
          onChange={(e) =>
            setSettings({
              ...settings,
              auto_advance_on_locate_correct: e.target.checked,
            })
          }
        />
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.autoAdvanceLocate")}</strong>
          <span className="muted">{t("quiz.settings.autoAdvanceLocateHint")}</span>
        </div>
      </label>

      <div>
        <button
          type="button"
          className="primary"
          disabled={saving}
          onClick={() => void handleSave()}
        >
          {t("quiz.settings.save")}
        </button>
      </div>
    </div>
  );
};
