import { useEffect, useState } from "react";
import { api, type ChatEngineStatus, type LLMProfile } from "../../api";
import type { CustomSelectOption } from "../../components/CustomSelect";
import { CLAUDE_CODE_ENGINE_ID } from "../../components/framework/EngineOptions";
import { useI18n } from "../../i18n";

const UNUSABLE: string[] = ["not_installed", "outdated", "signed_out", "error"];

/** The models that can write notes: those of the pool, and Claude Code unless it is turned off. */
export function useNoteModels(profiles: LLMProfile[], active = true): CustomSelectOption[] {
  const { t } = useI18n();
  const [claude, setClaude] = useState<ChatEngineStatus | null>(null);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    api
      .listChatEngines()
      .then((engines) => {
        if (!cancelled) setClaude(engines.find((e) => e.id === CLAUDE_CODE_ENGINE_ID) ?? null);
      })
      .catch(() => !cancelled && setClaude(null)); // the models of the pool still work
    return () => {
      cancelled = true;
    };
  }, [active]);

  const options = profiles.map((p) => ({ value: p.id, label: `${p.name} (${p.model})` }));
  if (!claude?.settings.enabled) return options;
  const problem = UNUSABLE.includes(claude.state)
    ? t(`agent.engine.state.${claude.state}` as "agent.engine.state.signed_out", {
        version: claude.version,
        required: claude.min_version,
      })
    : "";
  const detail = problem || claude.settings.model;
  return [
    ...options,
    {
      value: CLAUDE_CODE_ENGINE_ID,
      label: detail ? `${claude.name} (${detail})` : claude.name,
      disabled: Boolean(problem),
    },
  ];
}
