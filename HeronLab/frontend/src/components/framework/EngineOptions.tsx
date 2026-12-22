import React from "react";
import type { ChatEngineStatus } from "../../api";
import { useI18n } from "../../i18n";

export const API_ENGINE_ID = "api";

const ENGINE_NAMES: Record<string, string> = { claude_code: "Claude Code" };

export function engineName(id: string, engines: ChatEngineStatus[] | null): string {
  return engines?.find((e) => e.id === id)?.name || ENGINE_NAMES[id] || id;
}

interface EngineOptionsProps {
  /** `null` while the installed engines are still being checked. */
  engines: ChatEngineStatus[] | null;
  currentId: string;
  startsNewSession: boolean;
  onSelect: (id: string) => void;
}

/** Entries of the model menu for chat engines other than the API models. */
export const EngineOptions: React.FC<EngineOptionsProps> = ({
  engines,
  currentId,
  startsNewSession,
  onSelect,
}) => {
  const { t } = useI18n();
  if (!engines) {
    return <div className="harness-popover-empty muted">{t("agent.engine.checking")}</div>;
  }
  return (
    <>
      {engines
        .filter((engine) => engine.id !== API_ENGINE_ID)
        .map((engine) => {
          const isCurrent = engine.id === currentId;
          const details =
            engine.state === "ready"
              ? [
                  engine.account,
                  engine.version,
                  engine.read_only && t("agent.engine.readOnly"),
                  !isCurrent && startsNewSession && t("agent.engine.newSession"),
                ]
              : [
                  t(`agent.engine.state.${engine.state}` as const, {
                    version: engine.version,
                    required: engine.min_version,
                  }),
                ];
          return (
            <React.Fragment key={engine.id}>
              <button
                type="button"
                role="menuitem"
                className={`harness-model-option ${isCurrent ? "is-selected" : ""}`}
                disabled={engine.state !== "ready"}
                onClick={() => onSelect(engine.id)}
              >
                <span className="harness-model-option-name">{engine.name}</span>
                <span className="harness-model-option-id">
                  {details.filter(Boolean).join(" · ")}
                </span>
              </button>
              {engine.state === "signed_out" && (
                <div className="harness-engine-signin">
                  <span>{t("agent.engine.signInHint")}</span>
                  <code>{`$env:CLAUDE_CONFIG_DIR="${engine.config_dir}"; claude auth login`}</code>
                </div>
              )}
            </React.Fragment>
          );
        })}
    </>
  );
};
