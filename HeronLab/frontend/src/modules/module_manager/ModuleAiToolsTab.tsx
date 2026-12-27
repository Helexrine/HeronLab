import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  type AgentCommandPolicy,
  type ModuleAgentToolItem,
  type ModuleAiToolsResponse,
  type ModuleMcpToolItem,
} from "../../api";
import { Switch } from "../../components/Switch";
import { useI18n } from "../../i18n";

export interface ModuleAiToolsTabProps {
  moduleId: string;
  commandPolicy: AgentCommandPolicy;
  reloadToken?: number;
}

export const AI_TOOLS_CHANGED_EVENT = "heron:ai-tools-changed";

function notifyAiToolsChanged(moduleId: string) {
  window.dispatchEvent(new CustomEvent(AI_TOOLS_CHANGED_EVENT, { detail: { moduleId } }));
}

export const ModuleAiToolsTab: React.FC<ModuleAiToolsTabProps> = ({
  moduleId,
  commandPolicy,
  reloadToken,
}) => {
  const { t, lang } = useI18n();
  const [data, setData] = useState<ModuleAiToolsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [busyKey, setBusyKey] = useState<string>("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [mcpConfigJson, setMcpConfigJson] = useState<string>("");
  const [showMcpConfig, setShowMcpConfig] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const next = await api.getModuleAiTools(moduleId, commandPolicy);
      setData(next);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [moduleId, commandPolicy]);

  useEffect(() => {
    void load();
  }, [load, reloadToken]);

  useEffect(() => {
    setMcpConfigJson("");
    setShowMcpConfig(false);
    setNotice("");
  }, [moduleId]);

  useEffect(() => {
    const onChanged = (ev: Event) => {
      const detail = (ev as CustomEvent<{ moduleId?: string }>).detail;
      if (!detail || detail.moduleId === moduleId) {
        void load();
      }
    };
    window.addEventListener(AI_TOOLS_CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(AI_TOOLS_CHANGED_EVENT, onChanged);
  }, [moduleId, load]);

  const handleToggleAgentTool = async (item: ModuleAgentToolItem, enabled: boolean) => {
    setBusyKey(`agent:${item.name}`);
    setError("");
    setNotice("");
    try {
      const next = await api.updateModuleAiTool(
        moduleId,
        { kind: "agent", name: item.name, enabled },
        commandPolicy
      );
      setData(next);
      notifyAiToolsChanged(moduleId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t("modules.aiTools.saveFailed"));
    } finally {
      setBusyKey("");
    }
  };

  const handleChangeAgentPolicy = async (
    item: ModuleAgentToolItem,
    policy: "auto" | "ask"
  ) => {
    setBusyKey(`agent:${item.name}`);
    setError("");
    setNotice("");
    try {
      const next = await api.updateModuleAiTool(
        moduleId,
        { kind: "agent", name: item.name, policy },
        commandPolicy
      );
      setData(next);
      notifyAiToolsChanged(moduleId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t("modules.aiTools.saveFailed"));
    } finally {
      setBusyKey("");
    }
  };

  const handleToggleMcpTool = async (item: ModuleMcpToolItem, enabled: boolean) => {
    setBusyKey(`mcp:${item.name}`);
    setError("");
    setNotice("");
    try {
      const next = await api.updateModuleAiTool(
        moduleId,
        { kind: "mcp", name: item.name, enabled },
        commandPolicy
      );
      setData(next);
      notifyAiToolsChanged(moduleId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t("modules.aiTools.saveFailed"));
    } finally {
      setBusyKey("");
    }
  };

  const handleReset = async () => {
    setBusyKey("reset");
    setError("");
    setNotice("");
    try {
      const next = await api.resetModuleAiTools(moduleId, commandPolicy);
      setData(next);
      setNotice(t("modules.aiTools.resetDone"));
      notifyAiToolsChanged(moduleId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t("modules.aiTools.saveFailed"));
    } finally {
      setBusyKey("");
    }
  };

  const ensureMcpConfig = async (): Promise<string> => {
    if (mcpConfigJson) return mcpConfigJson;
    const cfg = await api.getMcpConfig(moduleId);
    const json = JSON.stringify(cfg, null, 2);
    setMcpConfigJson(json);
    return json;
  };

  const handleCopyMcpConfig = async () => {
    setError("");
    setNotice("");
    try {
      const json = await ensureMcpConfig();
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(json);
        setNotice(t("modules.aiTools.mcp.copied"));
      } else {
        setShowMcpConfig(true);
        setError(t("modules.aiTools.mcp.copyFailed"));
      }
    } catch {
      try {
        await ensureMcpConfig();
      } catch {
        // leave config empty
      }
      setShowMcpConfig(true);
      setError(t("modules.aiTools.mcp.copyFailed"));
    }
  };

  const handleToggleMcpPreview = async () => {
    if (showMcpConfig) {
      setShowMcpConfig(false);
      return;
    }
    setError("");
    try {
      await ensureMcpConfig();
      setShowMcpConfig(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  if (loading && !data) {
    return <div className="muted mm-empty-box">{t("common.loading")}</div>;
  }

  const moduleTools = (data?.agent_tools || []).filter((item) => item.group === "module");
  const sharedTools = (data?.agent_tools || []).filter((item) => item.group !== "module");
  const mcpTools = data?.mcp_tools || [];
  const hasAnything = moduleTools.length > 0 || sharedTools.length > 0 || mcpTools.length > 0;

  const renderAgentRow = (item: ModuleAgentToolItem) => {
    const label = lang === "zh" ? item.label_zh || item.name : item.label_en || item.name;
    const desc = lang === "zh" ? item.description_zh : item.description_en;
    const isStrong = item.min_policy === "ask" || item.destructive;
    const busy = busyKey === `agent:${item.name}` || busyKey === "reset";
    const showMonoName = label !== item.name;

    return (
      <div
        key={item.name}
        className={`mm-ai-tool-row${item.enabled ? "" : " is-disabled"}`}
        data-tool-name={item.name}
        data-tool-group={item.group}
      >
        <div className="mm-ai-tool-info">
          <div className="mm-ai-tool-title-row">
            <strong className="mm-ai-tool-label">{label}</strong>
            {showMonoName && <span className="mm-ai-tool-code">{item.name}</span>}
            <span className={`mm-ai-badge mm-ai-badge--${item.access}`}>
              {item.access === "read" ? t("modules.aiTools.tag.read") : t("modules.aiTools.tag.write")}
            </span>
            {item.group === "shared_material" && (
              <span className="mm-ai-badge mm-ai-badge--group">
                {t("modules.aiTools.tag.material")}
              </span>
            )}
            {item.group === "shared_file" && (
              <span className="mm-ai-badge mm-ai-badge--group">
                {t("modules.aiTools.tag.file")}
              </span>
            )}
            {isStrong && (
              <span className="mm-ai-badge mm-ai-badge--strong">
                {t("modules.aiTools.tag.strongApproval")}
              </span>
            )}
          </div>
          {desc && <div className="mm-ai-tool-desc muted">{desc}</div>}
        </div>

        <div className="mm-ai-tool-controls">
          <select
            className="mm-ai-policy-select"
            aria-label={`${item.name} policy`}
            value={item.policy}
            disabled={busy || !item.enabled || item.min_policy === "ask"}
            title={item.min_policy === "ask" ? t("modules.aiTools.policy.lockedHint") : undefined}
            onChange={(e) =>
              void handleChangeAgentPolicy(item, e.target.value === "auto" ? "auto" : "ask")
            }
          >
            <option value="auto">{t("modules.aiTools.policy.auto")}</option>
            <option value="ask">{t("modules.aiTools.policy.ask")}</option>
          </select>
          <Switch
            checked={item.enabled}
            disabled={busy}
            label={item.name}
            onChange={(checked) => void handleToggleAgentTool(item, checked)}
          />
        </div>
      </div>
    );
  };

  return (
    <div className="mm-ai-tools">
      <div className="mm-ai-tools-toolbar">
        <span className="mm-ai-tools-summary muted">{t("modules.aiTools.summary")}</span>
        <button
          type="button"
          className="mm-ai-reset-btn"
          disabled={busyKey === "reset"}
          onClick={() => void handleReset()}
        >
          {t("modules.aiTools.reset")}
        </button>
      </div>

      {error && <div className="status-inline status-inline--error">{error}</div>}
      {notice && <div className="status-inline status-inline--success">{notice}</div>}

      {!hasAnything ? (
        <div className="muted mm-empty-box">{t("modules.aiTools.empty")}</div>
      ) : (
        <>
          {moduleTools.length > 0 && (
            <section className="mm-ai-section" aria-label={t("modules.aiTools.group.module")}>
              <h3 className="mm-section-title">{t("modules.aiTools.group.module")}</h3>
              <div className="mm-ai-tool-list">{moduleTools.map(renderAgentRow)}</div>
            </section>
          )}

          {sharedTools.length > 0 && (
            <section className="mm-ai-section" aria-label={t("modules.aiTools.group.shared")}>
              <h3 className="mm-section-title">{t("modules.aiTools.group.shared")}</h3>
              <div className="mm-ai-tool-list">{sharedTools.map(renderAgentRow)}</div>
            </section>
          )}

          {data?.has_mcp && (
            <section className="mm-ai-section" aria-label={t("modules.aiTools.group.mcp")}>
              <div className="mm-ai-section-head">
                <h3 className="mm-section-title">{t("modules.aiTools.group.mcp")}</h3>
                <div className="mm-ai-mcp-actions">
                  <button type="button" onClick={() => void handleToggleMcpPreview()}>
                    {showMcpConfig
                      ? t("modules.aiTools.mcp.hideConfig")
                      : t("modules.aiTools.mcp.showConfig")}
                  </button>
                  <button
                    type="button"
                    className="primary"
                    onClick={() => void handleCopyMcpConfig()}
                  >
                    {t("modules.aiTools.mcp.copyConfig")}
                  </button>
                </div>
              </div>
              {showMcpConfig && mcpConfigJson && (
                <pre className="mm-ai-mcp-config">{mcpConfigJson}</pre>
              )}
              <div className="mm-ai-tool-list">
                {mcpTools.map((tool) => {
                  const busy = busyKey === `mcp:${tool.name}` || busyKey === "reset";
                  return (
                    <div
                      key={tool.name}
                      className={`mm-ai-tool-row${tool.enabled ? "" : " is-disabled"}`}
                      data-mcp-tool-name={tool.name}
                    >
                      <div className="mm-ai-tool-info">
                        <div className="mm-ai-tool-title-row">
                          <strong className="mm-ai-tool-label mm-ai-tool-code">{tool.name}</strong>
                          <span className="mm-ai-badge mm-ai-badge--group">MCP</span>
                        </div>
                        {tool.description && (
                          <div className="mm-ai-tool-desc muted">{tool.description}</div>
                        )}
                      </div>
                      <div className="mm-ai-tool-controls">
                        <Switch
                          checked={tool.enabled}
                          disabled={busy}
                          label={tool.name}
                          onChange={(checked) => void handleToggleMcpTool(tool, checked)}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
};
