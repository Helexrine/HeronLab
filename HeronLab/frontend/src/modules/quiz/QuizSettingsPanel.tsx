import React, { useCallback, useEffect, useState } from "react";
import { api, type QuizPlayModeId, type QuizToolSettings } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import {
  captureShortcutFromEvent,
  DEFAULT_QUIZ_SHORTCUTS,
  loadAppSettings,
  saveAppSettings,
  type QuizShortcutSettings,
} from "../../settings/appSettings";

const SHORTCUT_FIELDS: Array<{
  key: keyof QuizShortcutSettings;
  labelKey:
    | "quiz.settings.shortcut.ankiReveal"
    | "quiz.settings.shortcut.ankiRateAgain"
    | "quiz.settings.shortcut.ankiRateHard"
    | "quiz.settings.shortcut.ankiRateGood"
    | "quiz.settings.shortcut.ankiRateEasy"
    | "quiz.settings.shortcut.sequentialReveal"
    | "quiz.settings.shortcut.sequentialNext";
}> = [
  { key: "ankiReveal", labelKey: "quiz.settings.shortcut.ankiReveal" },
  { key: "ankiRateAgain", labelKey: "quiz.settings.shortcut.ankiRateAgain" },
  { key: "ankiRateHard", labelKey: "quiz.settings.shortcut.ankiRateHard" },
  { key: "ankiRateGood", labelKey: "quiz.settings.shortcut.ankiRateGood" },
  { key: "ankiRateEasy", labelKey: "quiz.settings.shortcut.ankiRateEasy" },
  { key: "sequentialReveal", labelKey: "quiz.settings.shortcut.sequentialReveal" },
  { key: "sequentialNext", labelKey: "quiz.settings.shortcut.sequentialNext" },
];

export const QuizSettingsPanel: React.FC<HeronModuleSettingsProps> = () => {
  const { t } = useI18n();
  const [settings, setSettings] = useState<QuizToolSettings | null>(null);
  const [shortcuts, setShortcuts] = useState<QuizShortcutSettings>(
    () => loadAppSettings().quizShortcuts
  );
  const [capturingKey, setCapturingKey] = useState<keyof QuizShortcutSettings | null>(null);
  const [msg, setMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setErrorMsg("");
      const cfg = await api.getQuizSettings();
      setSettings({
        default_shuffle: cfg.default_shuffle,
        auto_advance_on_locate_correct: cfg.auto_advance_on_locate_correct,
        default_visual_play_mode: cfg.default_visual_play_mode || "sequential_card",
        sequential_max_retries: cfg.sequential_max_retries ?? 3,
        allow_fuzzy_spelling: cfg.allow_fuzzy_spelling ?? true,
        anki_default_view: cfg.anki_default_view || "card",
        anki_reminder_enabled: cfg.anki_reminder_enabled ?? true,
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!capturingKey) return;
    const onKeyDown = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === "Escape") {
        setCapturingKey(null);
        return;
      }
      const captured = captureShortcutFromEvent(e);
      if (!captured) return;
      const next: QuizShortcutSettings = {
        ...shortcuts,
        [capturingKey]: captured,
      };
      setShortcuts(next);
      saveAppSettings({ quizShortcuts: next });
      window.dispatchEvent(new Event("heron:settings-updated"));
      setCapturingKey(null);
      setErrorMsg("");
      setMsg(t("quiz.settings.shortcutsSaved"));
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [capturingKey, shortcuts, t]);

  const handleSave = async () => {
    if (!settings) return;
    const retriesRaw = Number(settings.sequential_max_retries ?? 3);
    const retries = Number.isFinite(retriesRaw)
      ? Math.max(0, Math.min(20, Math.round(retriesRaw)))
      : 3;
    setSaving(true);
    setMsg("");
    setErrorMsg("");
    try {
      const updated = await api.updateQuizSettings({
        ...settings,
        sequential_max_retries: retries,
      });
      setSettings({
        default_shuffle: updated.default_shuffle,
        auto_advance_on_locate_correct: updated.auto_advance_on_locate_correct,
        default_visual_play_mode: updated.default_visual_play_mode || "sequential_card",
        sequential_max_retries: updated.sequential_max_retries ?? retries,
        allow_fuzzy_spelling: updated.allow_fuzzy_spelling ?? true,
        anki_default_view: updated.anki_default_view || "card",
        anki_reminder_enabled: updated.anki_reminder_enabled ?? true,
      });
      window.dispatchEvent(new Event("heron:settings-updated"));
      setMsg(t("quiz.settings.saved"));
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  const handleResetShortcuts = () => {
    const defaults = { ...DEFAULT_QUIZ_SHORTCUTS };
    setCapturingKey(null);
    setShortcuts(defaults);
    saveAppSettings({ quizShortcuts: defaults });
    window.dispatchEvent(new Event("heron:settings-updated"));
    setErrorMsg("");
    setMsg(t("quiz.settings.shortcutsResetDone"));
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

      <label className="quiz-settings-option">
        <input
          type="checkbox"
          checked={settings.allow_fuzzy_spelling ?? true}
          onChange={(e) =>
            setSettings({
              ...settings,
              allow_fuzzy_spelling: e.target.checked,
            })
          }
        />
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.allowFuzzySpelling")}</strong>
          <span className="muted">{t("quiz.settings.allowFuzzySpellingHint")}</span>
        </div>
      </label>

      <label className="quiz-settings-option">
        <input
          type="checkbox"
          checked={settings.anki_reminder_enabled ?? true}
          onChange={(e) =>
            setSettings({
              ...settings,
              anki_reminder_enabled: e.target.checked,
            })
          }
        />
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.ankiReminderEnabled")}</strong>
          <span className="muted">{t("quiz.settings.ankiReminderEnabledHint")}</span>
        </div>
      </label>

      <div className="quiz-settings-option" style={{ flexDirection: "column", alignItems: "stretch", gap: 8 }}>
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.sequentialMaxRetries")}</strong>
          <span className="muted">{t("quiz.settings.sequentialMaxRetriesHint")}</span>
        </div>
        <div style={{ maxWidth: 140 }}>
          <input
            type="number"
            min={0}
            max={20}
            step={1}
            aria-label={t("quiz.settings.sequentialMaxRetries")}
            value={settings.sequential_max_retries ?? 3}
            style={{ width: "100%", height: 36, boxSizing: "border-box", margin: 0 }}
            onChange={(e) => {
              const raw = e.target.value;
              const parsed = Number.parseInt(raw, 10);
              setSettings({
                ...settings,
                sequential_max_retries: Number.isFinite(parsed)
                  ? Math.max(0, Math.min(20, parsed))
                  : 0,
              });
            }}
          />
        </div>
      </div>

      <div className="quiz-settings-option" style={{ flexDirection: "column", alignItems: "stretch", gap: 8 }}>
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.defaultVisualPlayMode")}</strong>
          <span className="muted">{t("quiz.settings.defaultVisualPlayModeHint")}</span>
        </div>
        <div style={{ maxWidth: 280 }}>
          <CustomSelect
            value={settings.default_visual_play_mode || "sequential_card"}
            onChange={(val) =>
              setSettings({
                ...settings,
                default_visual_play_mode: val as QuizPlayModeId,
              })
            }
            ariaLabel={t("quiz.settings.defaultVisualPlayMode")}
            options={[
              { value: "sequential_card", label: t("quiz.player.styleCard") },
              { value: "visual_grid_match", label: t("quiz.player.styleVisualGrid") },
              { value: "visual_grid_recall", label: t("quiz.player.styleVisualGridRecall") },
            ]}
          />
        </div>
      </div>

      <div className="quiz-settings-option" style={{ flexDirection: "column", alignItems: "stretch", gap: 8 }}>
        <div className="quiz-settings-option-text">
          <strong>{t("quiz.settings.ankiDefaultView")}</strong>
          <span className="muted">{t("quiz.settings.ankiDefaultViewHint")}</span>
        </div>
        <div style={{ maxWidth: 280 }}>
          <CustomSelect
            value={settings.anki_default_view || "card"}
            onChange={(val) =>
              setSettings({
                ...settings,
                anki_default_view: val === "list" ? "list" : "card",
              })
            }
            ariaLabel={t("quiz.settings.ankiDefaultView")}
            options={[
              { value: "card", label: t("quiz.settings.ankiViewCard") },
              { value: "list", label: t("quiz.settings.ankiViewList") },
            ]}
          />
        </div>
      </div>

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

      <hr className="panel-divider" style={{ margin: "6px 0" }} />

      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <div className="quiz-settings-option-text">
            <strong>{t("quiz.settings.shortcutsTitle")}</strong>
            <span className="muted">{t("quiz.settings.shortcutsHint")}</span>
          </div>
          <button
            type="button"
            style={{ boxShadow: "none", transform: "none", margin: 0, flexShrink: 0 }}
            onClick={handleResetShortcuts}
          >
            {t("quiz.settings.shortcutsReset")}
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {SHORTCUT_FIELDS.map(({ key, labelKey }) => {
            const isCapturing = capturingKey === key;
            return (
              <div
                key={key}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "6px 10px",
                  border: "1.5px solid var(--color-border)",
                  background: "var(--bg-surface)",
                }}
              >
                <span style={{ fontSize: 13 }}>{t(labelKey)}</span>
                <button
                  type="button"
                  style={{
                    minWidth: 112,
                    height: 30,
                    padding: "0 10px",
                    margin: 0,
                    fontFamily: "var(--font-mono)",
                    fontSize: 12,
                    fontWeight: 700,
                    boxShadow: "none",
                    transform: "none",
                    borderColor: isCapturing ? "var(--color-accent)" : undefined,
                    background: isCapturing ? "var(--color-accent)" : undefined,
                    color: isCapturing ? "var(--text-on-accent)" : undefined,
                  }}
                  onClick={() =>
                    setCapturingKey((prev) => (prev === key ? null : key))
                  }
                >
                  {isCapturing ? t("quiz.settings.shortcutsPressKey") : shortcuts[key]}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
