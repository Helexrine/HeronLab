import React, { useEffect, useState } from "react";
import { api, type LLMProfile } from "../api";
import { useI18n } from "../i18n";
import { ClaudeCodePanel } from "./ClaudeCodePanel";
import { ConfirmModal } from "./ConfirmModal";
import { CustomSelect } from "./CustomSelect";
import { effortLabel } from "./framework/EffortMenu";
import { CLAUDE_CODE_ENGINE_ID, engineName } from "./framework/EngineOptions";
import { LocalEngineList } from "./LocalEngineList";

interface ProfileDraft {
  max_concurrency: string;
  agent_max_steps: string;
  reasoning_effort: LLMProfile["reasoning_effort"];
}

interface LlmModelsPanelProps {
  onStatus: (message: string) => void;
  onError: (message: string) => void;
  onEngineDisabled: (engineId: string) => void;
}

/** The settings page of each program on this computer that can answer with a language model. */
const ENGINE_PANELS: Record<string, React.FC<{ onDisabled: () => void }>> = {
  [CLAUDE_CODE_ENGINE_ID]: ClaudeCodePanel,
};

/** Settings → Models → Language models: local programs and API models. */
export const LlmModelsPanel: React.FC<LlmModelsPanelProps> = ({
  onStatus,
  onError,
  onEngineDisabled,
}) => {
  const { t } = useI18n();
  const [openEngineId, setOpenEngineId] = useState("");
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [agentMaxSteps, setAgentMaxSteps] = useState<string>("12");
  const [savingAgentSteps, setSavingAgentSteps] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  // Opens by itself while there is no API model yet.
  const [formOpen, setFormOpen] = useState(false);
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com/v1");
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState("deepseek-flash");
  const [maxConc, setMaxConc] = useState(4);
  const [newAgentMaxSteps, setNewAgentMaxSteps] = useState("");
  const [supportsVision, setSupportsVision] = useState(false);

  // Per-row inline edits for existing LLM profiles
  const [profileDrafts, setProfileDrafts] = useState<Record<string, ProfileDraft>>({});
  const [savingProfileId, setSavingProfileId] = useState<string | null>(null);
  const [pendingDeleteProfile, setPendingDeleteProfile] = useState<LLMProfile | null>(null);

  const loadProfiles = async () => {
    const profs = await api.listLLMProfiles();
    setProfiles(profs);
    const drafts: Record<string, ProfileDraft> = {};
    for (const p of profs) {
      drafts[p.id] = {
        max_concurrency: String(p.max_concurrency ?? 4),
        agent_max_steps:
          p.agent_max_steps === null || p.agent_max_steps === undefined
            ? ""
            : String(p.agent_max_steps),
        reasoning_effort: p.reasoning_effort,
      };
    }
    setProfileDrafts(drafts);
    return profs;
  };

  useEffect(() => {
    loadProfiles()
      .then((profs) => setFormOpen(profs.length === 0))
      .catch((err: unknown) => onError(err instanceof Error ? err.message : String(err)));
    api
      .getAgentSettings()
      .then((saved) => setAgentMaxSteps(String(saved.agent_max_steps)))
      .catch(() => {
        // The default stays shown.
      });
  }, []);

  const handleSaveAgentSteps = async () => {
    const parsed = Number.parseInt(agentMaxSteps, 10);
    const value = Number.isFinite(parsed) && parsed >= 0 ? Math.min(1000, parsed) : 12;
    setSavingAgentSteps(true);
    onError("");
    try {
      const saved = await api.updateAgentSettings({ agent_max_steps: value });
      setAgentMaxSteps(String(saved.agent_max_steps));
      onStatus(t("settings.agent.saved"));
    } catch (err: unknown) {
      onStatus("");
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingAgentSteps(false);
    }
  };

  const handleCreateProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !baseUrl.trim() || !apiKey.trim() || !model.trim()) return;
    let parsedAgentMaxSteps: number | null = null;
    if (newAgentMaxSteps.trim() !== "") {
      const parsed = Number.parseInt(newAgentMaxSteps.trim(), 10);
      if (Number.isFinite(parsed) && parsed >= 0) {
        parsedAgentMaxSteps = Math.min(1000, parsed);
      }
    }
    onError("");
    try {
      await api.createLLMProfile({
        name,
        base_url: baseUrl,
        api_key: apiKey,
        model,
        max_concurrency: maxConc,
        agent_max_steps: parsedAgentMaxSteps,
        supports_vision: supportsVision,
      });
      setName("");
      setApiKey("");
      setNewAgentMaxSteps("");
      setFormOpen(false);
      onStatus(t("settings.llm.added"));
      await loadProfiles();
    } catch (err: unknown) {
      onStatus("");
      onError(err instanceof Error ? err.message : String(err));
    }
  };

  const isProfileDirty = (p: LLMProfile): boolean => {
    const draft = profileDrafts[p.id];
    if (!draft) return false;
    const origConc = String(p.max_concurrency ?? 4);
    const origSteps =
      p.agent_max_steps === null || p.agent_max_steps === undefined
        ? ""
        : String(p.agent_max_steps);
    return (
      draft.max_concurrency.trim() !== origConc ||
      draft.agent_max_steps.trim() !== origSteps ||
      draft.reasoning_effort !== p.reasoning_effort
    );
  };

  const handleSaveProfileRow = async (p: LLMProfile) => {
    const draft = profileDrafts[p.id];
    if (!draft) return;
    const parsedConcRaw = Number.parseInt(draft.max_concurrency.trim(), 10);
    const parsedConc = Number.isFinite(parsedConcRaw)
      ? Math.max(1, Math.min(32, parsedConcRaw))
      : p.max_concurrency || 4;
    let parsedSteps: number | null = null;
    if (draft.agent_max_steps.trim() !== "") {
      const n = Number.parseInt(draft.agent_max_steps.trim(), 10);
      if (Number.isFinite(n) && n >= 0) {
        parsedSteps = Math.min(1000, n);
      }
    }
    setSavingProfileId(p.id);
    onError("");
    try {
      await api.updateLLMProfile(p.id, {
        max_concurrency: parsedConc,
        agent_max_steps: parsedSteps,
        reasoning_effort: draft.reasoning_effort,
      });
      onStatus(t("settings.llm.updated"));
      await loadProfiles();
    } catch (err: unknown) {
      onStatus("");
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingProfileId(null);
    }
  };

  const handleConfirmDeleteProfile = async () => {
    if (!pendingDeleteProfile) return;
    const id = pendingDeleteProfile.id;
    setPendingDeleteProfile(null);
    await api.deleteLLMProfile(id);
    await loadProfiles();
  };

  const handleTestProfile = async (id: string) => {
    setTestResults((prev) => ({ ...prev, [id]: t("common.testing") }));
    const res = await api.testLLMProfile(id);
    setTestResults((prev) => ({
      ...prev,
      [id]: res.ok ? `OK (${res.latency_ms} ms): ${res.reply}` : `FAIL: ${res.error}`,
    }));
  };

  const EnginePanel = ENGINE_PANELS[openEngineId];
  if (EnginePanel) {
    return (
      <div>
        <div className="llm-pool-header">
          <button type="button" onClick={() => setOpenEngineId("")}>
            {t("settings.llm.back")}
          </button>
          <h3>{engineName(openEngineId, null)}</h3>
        </div>
        <EnginePanel onDisabled={() => onEngineDisabled(openEngineId)} />
      </div>
    );
  }

  return (
    <div className="llm-pool">
      <label className="field" style={{ marginBottom: 12 }}>
        {t("settings.agent.defaultMaxSteps")}
        <div className="row" style={{ alignItems: "center", gap: 8 }}>
          <input
            type="number"
            min={0}
            max={1000}
            step={1}
            value={agentMaxSteps}
            style={{ width: 120, height: 36, boxSizing: "border-box", margin: 0 }}
            onChange={(e) => setAgentMaxSteps(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void handleSaveAgentSteps();
              }
            }}
          />
          <button
            type="button"
            className="primary"
            disabled={savingAgentSteps}
            style={{ height: 36, boxSizing: "border-box", margin: 0 }}
            onClick={() => void handleSaveAgentSteps()}
          >
            {t("common.save")}
          </button>
          <span className="muted" style={{ fontSize: 12 }}>
            {t("settings.agent.defaultMaxStepsHint")}
          </span>
        </div>
      </label>

      <h3>{t("settings.llm.local")}</h3>
      <LocalEngineList
        hasSettings={(id) => id in ENGINE_PANELS}
        onOpen={(id) => {
          onStatus("");
          onError("");
          setOpenEngineId(id);
        }}
      />

      <div className="llm-pool-header">
        <h3>{t("settings.llm.title")}</h3>
        <button type="button" aria-expanded={formOpen} onClick={() => setFormOpen(!formOpen)}>
          {t(formOpen ? "settings.llm.hideForm" : "settings.llm.showForm")}
        </button>
      </div>
      {formOpen && (
          <form onSubmit={handleCreateProfile} className="llm-add-form">
            <div className="grid-2">
              <label className="field">
                {t("settings.llm.name")}
                <input
                  type="text"
                  placeholder={t("settings.llm.namePlaceholder")}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
              </label>
              <label className="field">
                {t("settings.llm.model")}
                <input
                  type="text"
                  placeholder={t("settings.llm.modelPlaceholder")}
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  required
                />
              </label>
              <label className="field">
                {t("settings.llm.baseUrl")}
                <input
                  type="text"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  required
                />
              </label>
              <label className="field">
                {t("settings.llm.apiKey")}
                <input
                  type="password"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  required
                />
              </label>
            </div>
            <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 10 }}>
              <label className="field" style={{ width: 120, marginBottom: 0 }}>
                {t("settings.llm.maxConcurrency")}
                <input
                  type="number"
                  min={1}
                  max={32}
                  value={maxConc}
                  style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                  onChange={(e) => setMaxConc(Number(e.target.value))}
                />
              </label>
              <label className="field" style={{ width: 140, marginBottom: 0 }}>
                {t("settings.llm.agentMaxSteps")}
                <input
                  type="number"
                  min={0}
                  max={1000}
                  step={1}
                  placeholder={t("settings.llm.agentMaxStepsPlaceholder")}
                  value={newAgentMaxSteps}
                  style={{ height: 36, boxSizing: "border-box", margin: 0 }}
                  onChange={(e) => setNewAgentMaxSteps(e.target.value)}
                />
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: 6, height: 36 }}>
                <input
                  type="checkbox"
                  data-tick="single"
                  checked={supportsVision}
                  onChange={(e) => setSupportsVision(e.target.checked)}
                />
                {t("settings.llm.supportsVision")}
              </label>
              <button
                type="submit"
                className="primary"
                style={{ height: 36, boxSizing: "border-box", margin: 0 }}
              >
                {t("settings.llm.addBtn")}
              </button>
            </div>
          </form>
      )}

      <div className="llm-table-scroll">
        <table>
          <thead>
            <tr>
              <th>{t("settings.llm.col.name")}</th>
              <th>{t("settings.llm.col.model")}</th>
              <th>{t("settings.llm.col.baseUrl")}</th>
              <th>{t("settings.llm.col.key")}</th>
              <th>{t("settings.llm.col.vision")}</th>
              <th>{t("settings.llm.col.concurrency")}</th>
              <th>{t("settings.llm.col.maxSteps")}</th>
              <th>{t("effort.title")}</th>
              <th>{t("common.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {profiles.length === 0 ? (
              <tr>
                <td colSpan={9} className="muted">
                  {t("settings.llm.empty")}
                </td>
              </tr>
            ) : (
              profiles.map((p) => {
                const draft = profileDrafts[p.id] ?? {
                  max_concurrency: String(p.max_concurrency ?? 4),
                  agent_max_steps:
                    p.agent_max_steps === null || p.agent_max_steps === undefined
                      ? ""
                      : String(p.agent_max_steps),
                  reasoning_effort: p.reasoning_effort,
                };
                const dirty = isProfileDirty(p);
                return (
                  <tr key={p.id}>
                    <td>
                      <strong>{p.name}</strong>
                      <div className="path-ellipsis">{p.id}</div>
                    </td>
                    <td>{p.model}</td>
                    <td>
                      <div className="path-ellipsis" style={{ maxWidth: 140 }} title={p.base_url}>
                        {p.base_url}
                      </div>
                    </td>
                    <td className="path-ellipsis">{p.api_key_masked}</td>
                    <td>{p.supports_vision ? t("common.yes") : t("common.no")}</td>
                    <td>
                      <input
                        type="number"
                        min={1}
                        max={32}
                        step={1}
                        aria-label={`${p.name} ${t("settings.llm.col.concurrency")}`}
                        value={draft.max_concurrency}
                        style={{ width: 64, height: 30, padding: "2px 6px", boxSizing: "border-box", margin: 0 }}
                        onChange={(e) =>
                          setProfileDrafts((prev) => ({
                            ...prev,
                            [p.id]: { ...draft, max_concurrency: e.target.value },
                          }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && dirty) {
                            e.preventDefault();
                            void handleSaveProfileRow(p);
                          }
                        }}
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        max={1000}
                        step={1}
                        placeholder={t("settings.llm.agentMaxStepsPlaceholder")}
                        aria-label={`${p.name} ${t("settings.llm.col.maxSteps")}`}
                        value={draft.agent_max_steps}
                        style={{ width: 82, height: 30, padding: "2px 6px", boxSizing: "border-box", margin: 0 }}
                        onChange={(e) =>
                          setProfileDrafts((prev) => ({
                            ...prev,
                            [p.id]: { ...draft, agent_max_steps: e.target.value },
                          }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && dirty) {
                            e.preventDefault();
                            void handleSaveProfileRow(p);
                          }
                        }}
                      />
                    </td>
                    <td>
                      {p.efforts.length > 0 ? (
                        <CustomSelect
                          compact
                          value={draft.reasoning_effort}
                          ariaLabel={`${p.name} ${t("effort.title")}`}
                          options={[
                            { value: "", label: t("effort.modelDefault") },
                            ...p.efforts.map((effort) => ({
                              value: effort,
                              label: t(effortLabel(effort)),
                            })),
                          ]}
                          onChange={(value) =>
                            setProfileDrafts((prev) => ({
                              ...prev,
                              [p.id]: {
                                ...draft,
                                reasoning_effort: value as ProfileDraft["reasoning_effort"],
                              },
                            }))
                          }
                        />
                      ) : (
                        <span className="muted">--</span>
                      )}
                    </td>
                    <td>
                      <div className="action-bar-nowrap">
                        {dirty && (
                          <button
                            type="button"
                            className="primary"
                            disabled={savingProfileId === p.id}
                            style={{ boxShadow: "none", transform: "none" }}
                            onClick={() => void handleSaveProfileRow(p)}
                          >
                            {t("common.save")}
                          </button>
                        )}
                        <button
                          type="button"
                          style={{ boxShadow: "none", transform: "none" }}
                          onClick={() => handleTestProfile(p.id)}
                        >
                          {t("common.test")}
                        </button>
                        <button
                          type="button"
                          className="danger"
                          style={{ boxShadow: "none", transform: "none" }}
                          onClick={() => setPendingDeleteProfile(p)}
                        >
                          {t("common.delete")}
                        </button>
                      </div>
                      {testResults[p.id] && <div className="muted">{testResults[p.id]}</div>}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
      <p className="muted llm-pool-hint">{t("settings.llm.effortHint")}</p>

      <ConfirmModal
        open={pendingDeleteProfile !== null}
        title={t("settings.llm.deleteConfirmTitle")}
        message={t("settings.llm.deleteConfirmMsg")}
        detail={
          pendingDeleteProfile
            ? `${pendingDeleteProfile.name} (${pendingDeleteProfile.model})`
            : undefined
        }
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleConfirmDeleteProfile}
        onCancel={() => setPendingDeleteProfile(null)}
      />
    </div>
  );
};
