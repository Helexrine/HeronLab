import React, { useCallback, useEffect, useState } from "react";
import { reviewApi, type ReviewOverview, type ReviewSettings } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";
import type { HeronModuleSettingsProps } from "../../moduleRegistry";
import {
  captureShortcutFromEvent,
  DEFAULT_REVIEW_SHORTCUTS,
  type ReviewShortcutSettings,
} from "../../settings/appSettings";
import { notifyReviewChanged, reviewSources } from "./reviewSources";
import "./review.css";

const SHORTCUTS: Array<keyof ReviewShortcutSettings> = ["reveal", "again", "hard", "good"];
type NumberField = "new_per_day" | "review_per_day" | "retention_percent" | "maximum_interval";

const Row: React.FC<{ title: string; hint: string; children: React.ReactNode }> = ({
  title,
  hint,
  children,
}) => (
  <div className="rv-setting">
    <div>
      <strong>{title}</strong>
      <div className="muted">{hint}</div>
    </div>
    <div className="rv-setting-control">{children}</div>
  </div>
);

const Switch: React.FC<{ label: string; on: boolean; onChange: (on: boolean) => void }> = ({
  label,
  on,
  onChange,
}) => {
  const { t } = useI18n();
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      className={`rv-switch${on ? " is-on" : ""}`}
      onClick={() => onChange(!on)}
    >
      <span className="rv-switch-track" aria-hidden="true">
        <span />
      </span>
      {t(on ? "review.settings.on" : "review.settings.off")}
    </button>
  );
};

/** A whole number, saved when the box is left or Enter is pressed. */
const NumberBox: React.FC<{
  label: string;
  value: number;
  min: number;
  max: number;
  onCommit: (value: number) => void;
}> = ({ label, value, min, max, onCommit }) => {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const parsed = Number.parseInt(text, 10);
    const next = Number.isFinite(parsed) ? Math.max(min, Math.min(max, parsed)) : value;
    setText(String(next));
    if (next !== value) onCommit(next);
  };
  return (
    <input
      type="number"
      className="rv-number"
      aria-label={label}
      min={min}
      max={max}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
    />
  );
};

export const ReviewSettingsPanel: React.FC<HeronModuleSettingsProps> = ({
  settings: app,
  onUpdateSettings,
}) => {
  const { t } = useI18n();
  const [settings, setSettings] = useState<ReviewSettings | null>(null);
  const [sources, setSources] = useState<ReviewOverview["sources"]>([]);
  const [error, setError] = useState("");
  const [capturing, setCapturing] = useState<keyof ReviewShortcutSettings | null>(null);
  const hidden = new Set(app.hiddenModules);
  const modules = reviewSources((id) => !hidden.has(id));
  const ids = modules.map((m) => m.id).join(",");

  const load = useCallback(async () => {
    try {
      const [saved, overview] = await Promise.all([
        reviewApi.getReviewSettings(),
        reviewApi.getReviewOverview(ids ? ids.split(",") : []),
      ]);
      setSettings(saved);
      setSources(overview.sources);
      setError("");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [ids]);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async (patch: Partial<ReviewSettings>) => {
    if (!settings) return;
    const next = { ...settings, ...patch };
    setSettings(next);
    try {
      setSettings(await reviewApi.saveReviewSettings(next));
      setError("");
      notifyReviewChanged();
      await load();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  useEffect(() => {
    if (!capturing) return;
    const onKeyDown = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.key !== "Escape") {
        const key = captureShortcutFromEvent(e);
        if (!key) return;
        onUpdateSettings({ reviewShortcuts: { ...app.reviewShortcuts, [capturing]: key } });
      }
      setCapturing(null);
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [capturing, app.reviewShortcuts, onUpdateSettings]);

  if (!settings) {
    return error ? (
      <div className="status-inline status-inline--error">{error}</div>
    ) : (
      <div className="muted">{t("common.loading")}</div>
    );
  }

  const number = (field: NumberField, label: string, min: number, max: number, unit: string) => (
    <>
      <NumberBox
        label={label}
        value={settings[field]}
        min={min}
        max={max}
        onCommit={(value) => void save({ [field]: value })}
      />
      <span className="rv-unit">{unit}</span>
    </>
  );

  const keyName = (binding: string) =>
    binding === "Space" ? t("review.shortcut.space") : binding;

  return (
    <>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <div className="rv-settings">
        <section className="panel">
          <h3>{t("review.settings.amount")}</h3>
          <Row title={t("review.settings.newPerDay")} hint={t("review.settings.newPerDayHint")}>
            {number("new_per_day", t("review.settings.newPerDay"), 0, 999, t("review.settings.items"))}
          </Row>
          <Row title={t("review.settings.oldPerDay")} hint={t("review.settings.oldPerDayHint")}>
            {number("review_per_day", t("review.settings.oldPerDay"), 0, 9999, t("review.settings.items"))}
          </Row>
          <Row title={t("review.settings.dayStart")} hint={t("review.settings.dayStartHint")}>
            <div className="rv-hour">
              <CustomSelect
                value={String(settings.day_start_hour)}
                ariaLabel={t("review.settings.dayStart")}
                onChange={(value) => void save({ day_start_hour: Number(value) })}
                options={Array.from({ length: 24 }, (_, hour) => ({
                  value: String(hour),
                  label: `${String(hour).padStart(2, "0")}:00`,
                }))}
              />
            </div>
          </Row>
          <h3 className="rv-subhead">{t("review.settings.intervals")}</h3>
          <Row title={t("review.settings.retention")} hint={t("review.settings.retentionHint")}>
            {number("retention_percent", t("review.settings.retention"), 70, 99, "%")}
          </Row>
          <Row title={t("review.settings.maxInterval")} hint={t("review.settings.maxIntervalHint")}>
            {number("maximum_interval", t("review.settings.maxInterval"), 1, 36500, t("review.settings.days"))}
          </Row>
        </section>

        <div className="rv-settings-side">
          <section className="panel">
            <h3>{t("review.settings.sources")}</h3>
            {sources.length === 0 && <p className="muted">{t("review.home.noSource")}</p>}
            {sources.map((source) => {
              const tab = modules.find((m) => m.id === source.module_id);
              const name = tab ? t(tab.labelKey) : source.module_id;
              return (
                <Row
                  key={source.module_id}
                  title={name}
                  hint={t(
                    source.mode === "recall"
                      ? "review.settings.sourceRecall"
                      : "review.settings.sourceAnswer",
                    { items: source.items, groups: source.groups }
                  )}
                >
                  <Switch
                    label={name}
                    on={source.enabled}
                    onChange={(on) =>
                      void save({
                        disabled_sources: on
                          ? settings.disabled_sources.filter((id) => id !== source.module_id)
                          : [...settings.disabled_sources, source.module_id],
                      })
                    }
                  />
                </Row>
              );
            })}
          </section>

          <section className="panel">
            <h3>{t("review.settings.during")}</h3>
            <Row title={t("review.settings.reminder")} hint={t("review.settings.reminderHint")}>
              <Switch
                label={t("review.settings.reminder")}
                on={settings.reminder_enabled}
                onChange={(on) => void save({ reminder_enabled: on })}
              />
            </Row>
            <Row title={t("review.settings.mix")} hint={t("review.settings.mixHint")}>
              <Switch
                label={t("review.settings.mix")}
                on={settings.mix}
                onChange={(on) => void save({ mix: on })}
              />
            </Row>
            <Row
              title={t("review.settings.showSuggestedScoring")}
              hint={t("review.settings.showSuggestedScoringHint")}
            >
              <Switch
                label={t("review.settings.showSuggestedScoring")}
                on={settings.show_suggested_scoring}
                onChange={(on) => void save({ show_suggested_scoring: on })}
              />
            </Row>
            <Row
              title={t("review.settings.suggestOnCorrect")}
              hint={t("review.settings.suggestOnCorrectHint")}
            >
              <div className="rv-suggest-select">
                <CustomSelect
                  value={settings.suggest_on_correct}
                  ariaLabel={t("review.settings.suggestOnCorrect")}
                  onChange={(value) =>
                    void save({ suggest_on_correct: value as ReviewSettings["suggest_on_correct"] })
                  }
                  options={[
                    { value: "good", label: t("review.rating.3") },
                    { value: "hard", label: t("review.rating.2") },
                  ]}
                />
              </div>
            </Row>
            <Row
              title={t("review.settings.suggestOnWrong")}
              hint={t("review.settings.suggestOnWrongHint")}
            >
              <div className="rv-suggest-select">
                <CustomSelect
                  value={settings.suggest_on_wrong}
                  ariaLabel={t("review.settings.suggestOnWrong")}
                  onChange={(value) =>
                    void save({ suggest_on_wrong: value as ReviewSettings["suggest_on_wrong"] })
                  }
                  options={[
                    { value: "again", label: t("review.rating.1") },
                    { value: "hard", label: t("review.rating.2") },
                  ]}
                />
              </div>
            </Row>
            <Row title={t("review.settings.shortcuts")} hint={t("review.settings.shortcutsHint")}>
              {SHORTCUTS.map((key) => (
                <button
                  key={key}
                  type="button"
                  className={`btn-compact rv-key${capturing === key ? " primary" : ""}`}
                  aria-label={t(`review.shortcut.${key}`)}
                  title={t(`review.shortcut.${key}`)}
                  onClick={() => setCapturing((prev) => (prev === key ? null : key))}
                >
                  {capturing === key
                    ? t("review.settings.pressKey")
                    : keyName(app.reviewShortcuts[key])}
                </button>
              ))}
              <button
                type="button"
                className="btn-compact"
                onClick={() =>
                  onUpdateSettings({ reviewShortcuts: { ...DEFAULT_REVIEW_SHORTCUTS } })
                }
              >
                {t("review.settings.shortcutsReset")}
              </button>
            </Row>
          </section>
        </div>
      </div>
    </>
  );
};
