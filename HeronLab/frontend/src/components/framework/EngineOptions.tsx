import React from "react";
import type { ChatEngineStatus } from "../../api";
import { useI18n } from "../../i18n";

export const API_ENGINE_ID = "api";

export const CLAUDE_CODE_ENGINE_ID = "claude_code";

const ENGINE_NAMES: Record<string, string> = { [CLAUDE_CODE_ENGINE_ID]: "Claude Code" };

export function engineName(id: string, engines: ChatEngineStatus[] | null): string {
  return engines?.find((e) => e.id === id)?.name || ENGINE_NAMES[id] || id;
}

/** The command that fixes a missing, outdated or signed-out Claude Code. */
export const EngineSetupHint: React.FC<{ engine: ChatEngineStatus }> = ({ engine }) => {
  const { t } = useI18n();
  const commands: Partial<Record<ChatEngineStatus["state"], string>> = {
    not_installed: "npm install -g @anthropic-ai/claude-code",
    outdated: "claude update",
    signed_out: `$env:CLAUDE_CONFIG_DIR="${engine.config_dir}"; claude auth login`,
  };
  const command = commands[engine.state];
  if (!command) return null;
  return (
    <div className="harness-engine-signin">
      <span>{t(`agent.engine.setup.${engine.state}` as "agent.engine.setup.signed_out")}</span>
      <code>{command}</code>
    </div>
  );
};

interface EngineOptionsProps {
  /** `null` while the installed engines are still being checked. */
  engines: ChatEngineStatus[] | null;
  currentId: string;
  supportedEngines?: readonly string[];
  startsNewSession: boolean;
  onSelect: (id: string) => void;
}

/** Entries of the model menu for chat engines other than the API models. */
export const EngineOptions: React.FC<EngineOptionsProps> = ({
  engines,
  currentId,
  supportedEngines,
  startsNewSession,
  onSelect,
}) => {
  const { t } = useI18n();
  if (!engines) {
    return <div className="harness-popover-empty muted">{t("agent.engine.state.checking")}</div>;
  }
  return (
    <>
      {engines
        .filter((engine) => engine.id !== API_ENGINE_ID && engine.settings.enabled)
        .map((engine) => {
          const isCurrent = engine.id === currentId;
          const unsupported = Boolean(supportedEngines && !supportedEngines.includes(engine.id));
          const details = unsupported
            ? [t("agent.engine.unsupportedModule")]
            : engine.state === "ready"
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
                disabled={unsupported || engine.state !== "ready"}
                onClick={() => onSelect(engine.id)}
              >
                <span className="harness-model-option-name">{engine.name}</span>
                <span className="harness-model-option-id">
                  {details.filter(Boolean).join(" · ")}
                </span>
              </button>
              {!unsupported && <EngineSetupHint engine={engine} />}
            </React.Fragment>
          );
        })}
    </>
  );
};
