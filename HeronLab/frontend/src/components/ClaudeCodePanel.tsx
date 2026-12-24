import React, { useEffect, useState } from "react";
import { api, type ChatEngineSettings, type ChatEngineStatus } from "../api";
import { useI18n } from "../i18n";
import { CustomSelect } from "./CustomSelect";
import { effortLabel } from "./framework/EffortMenu";
import { CLAUDE_CODE_ENGINE_ID, EngineSetupHint } from "./framework/EngineOptions";

export const modelLabel = (alias: string) => alias.charAt(0).toUpperCase() + alias.slice(1);

/** Settings → Models → Language models → Claude Code. */
export const ClaudeCodePanel: React.FC<{ onDisabled: () => void }> = ({ onDisabled }) => {
  const { t } = useI18n();
  const [engine, setEngine] = useState<ChatEngineStatus | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");

  const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

  const findEngine = (engines: ChatEngineStatus[]) =>
    engines.find((e) => e.id === CLAUDE_CODE_ENGINE_ID) ?? null;

  const check = async () => {
    setChecking(true);
    setError("");
    try {
      const checked = findEngine(await api.checkChatEngines());
      // Settings changed during the check are newer than the ones it read.
      setEngine((prev) => checked && { ...checked, settings: prev?.settings ?? checked.settings });
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    // Show the page at once; the check fills in the sign-in state.
    api
      .listChatEngines()
      .then((engines) => setEngine((prev) => prev ?? findEngine(engines)))
      .catch(() => {
        // The check reports the same problem.
      });
    void check();
  }, []);

  const save = async (patch: Partial<ChatEngineSettings>) => {
    if (!engine) return;
    const previous = engine.settings;
    const next = { ...previous, ...patch };
    setError("");
    // Show the choice at once; put the old one back if it can't be saved.
    setEngine((prev) => prev && { ...prev, settings: next });
    try {
      const settings = await api.updateChatEngineSettings(engine.id, next);
      setEngine((prev) => prev && { ...prev, settings });
      if (!settings.enabled) onDisabled();
    } catch (e: unknown) {
      setEngine((prev) => prev && { ...prev, settings: previous });
      setError(errorText(e));
    }
  };

  if (!engine) {
    return <div className="muted">{error || t("agent.engine.state.checking")}</div>;
  }

  const status =
    engine.state === "ready"
      ? t("settings.claude.signedIn", { account: engine.account })
      : t(`agent.engine.state.${engine.state}` as const, {
          version: engine.version,
          required: engine.min_version,
        });

  return (
    <div>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <label className="claude-panel-toggle">
        <input
          type="checkbox"
          data-tick="single"
          checked={engine.settings.enabled}
          onChange={(e) => void save({ enabled: e.target.checked })}
        />
        {t("settings.claude.enable")}
      </label>

      <table>
        <tbody>
          <tr>
            <th>{t("settings.claude.status")}</th>
            <td>
              <div className="claude-panel-status">
                <span>{checking ? t("agent.engine.state.checking") : status}</span>
                <button type="button" disabled={checking} onClick={() => void check()}>
                  {t("common.refresh")}
                </button>
              </div>
              {!checking && <EngineSetupHint engine={engine} />}
            </td>
          </tr>
          <tr>
            <th>{t("settings.claude.version")}</th>
            <td>{engine.version || "--"}</td>
          </tr>
          <tr>
            <th>{t("settings.claude.configDir")}</th>
            <td>{engine.config_dir}</td>
          </tr>
          <tr>
            <th>{t("settings.claude.access")}</th>
            <td>{t("settings.claude.accessReadOnly")}</td>
          </tr>
        </tbody>
      </table>

      <div className="field claude-panel-model">
        {t("settings.claude.model")}
        <CustomSelect
          value={engine.settings.model}
          ariaLabel={t("settings.claude.model")}
          disabled={!engine.settings.enabled}
          options={[
            { value: "", label: t("settings.claude.modelDefault") },
            ...engine.models.map((alias) => ({ value: alias, label: modelLabel(alias) })),
          ]}
          onChange={(model) => void save({ model })}
        />
        <span className="muted">{t("settings.claude.modelHint")}</span>
      </div>

      <div className="field claude-panel-model">
        {t("effort.title")}
        <CustomSelect
          value={engine.settings.effort}
          ariaLabel={t("effort.title")}
          disabled={!engine.settings.enabled}
          options={[
            { value: "", label: t("settings.claude.modelDefault") },
            ...engine.efforts.map((effort) => ({ value: effort, label: t(effortLabel(effort)) })),
          ]}
          onChange={(effort) => void save({ effort: effort as ChatEngineSettings["effort"] })}
        />
        <span className="muted">{t("effort.hint")}</span>
      </div>
    </div>
  );
};
