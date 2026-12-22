import React, { useEffect, useState } from "react";
import { api, type ChatEngineStatus } from "../api";
import { useI18n } from "../i18n";
import { modelLabel } from "./ClaudeCodePanel";
import { effortLabel } from "./framework/EffortMenu";
import { API_ENGINE_ID } from "./framework/EngineOptions";

interface LocalEngineListProps {
  hasSettings: (engineId: string) => boolean;
  onOpen: (engineId: string) => void;
}

/** One line for each program on this computer that brings its own models, such as Claude Code. */
export const LocalEngineList: React.FC<LocalEngineListProps> = ({ hasSettings, onOpen }) => {
  const { t } = useI18n();
  const [engines, setEngines] = useState<ChatEngineStatus[]>([]);

  useEffect(() => {
    let checked = false;
    let cancelled = false;
    // Show the list at once; the check fills in the sign-in state.
    api
      .listChatEngines()
      .then((known) => !checked && !cancelled && setEngines(known))
      .catch(() => {
        // The check reports the same problem.
      });
    api
      .checkChatEngines()
      .then((current) => {
        checked = true;
        if (!cancelled) setEngines(current);
      })
      .catch(() => {
        // The list stays without a state; opening an entry shows the reason.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const stateText = (engine: ChatEngineStatus) => {
    if (!engine.settings.enabled) return t("settings.llm.engineOff");
    if (engine.state === "ready") return t("settings.claude.signedIn", { account: engine.account });
    return t(`agent.engine.state.${engine.state}` as const, {
      version: engine.version,
      required: engine.min_version,
    });
  };

  return (
    <div className="llm-engine-list">
      {engines
        .filter((engine) => engine.id !== API_ENGINE_ID && hasSettings(engine.id))
        .map((engine) => (
          <div className="llm-engine-row" key={engine.id}>
            <strong>{engine.name}</strong>
            <span>{stateText(engine)}</span>
            <span className="muted">
              {[
                engine.settings.model && modelLabel(engine.settings.model),
                engine.settings.effort &&
                  t("effort.trigger", { level: t(effortLabel(engine.settings.effort)) }),
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
            <button
              type="button"
              aria-label={`${engine.name} ${t("settings.llm.engineSettings")}`}
              onClick={() => onOpen(engine.id)}
            >
              {t("settings.llm.engineSettings")}
            </button>
          </div>
        ))}
    </div>
  );
};
