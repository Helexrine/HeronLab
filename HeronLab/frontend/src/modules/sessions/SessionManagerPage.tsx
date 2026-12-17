import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type AgentCommandPolicy,
  type AgentsMdPayload,
  type ChatSession,
  type LLMProfile,
  type SessionTreeModule,
  type SessionTreeWorkspace,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { MarkdownReader } from "../../components/MarkdownReader";
import { HarnessChatView } from "../../components/framework/HarnessChatView";
import { SessionCardStrip } from "../../components/framework/SessionCardStrip";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";

const AGENTS_MD_TEMPLATE = `# Workspace Agent Instructions

## Context
- Describe the textbook, syllabus, or study goals in this workspace.

## Rules & Preferences
- Prefer concise, structured explanations with step-by-step derivations.
- Cite chapter or syllabus point codes when referencing workspace files.
`;

interface SelectedWorkspaceRef {
  moduleType: string;
  workspace: SessionTreeWorkspace;
}

export const SessionManagerPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
}) => {
  const { t } = useI18n();
  const [tree, setTree] = useState<SessionTreeModule[]>([]);
  const [showArchived, setShowArchived] = useState<boolean>(false);
  const [loadingTree, setLoadingTree] = useState<boolean>(false);

  const [expandedModules, setExpandedModules] = useState<Record<string, boolean>>({
    textbook: true,
    syllabus: true,
  });
  const [expandedFolders, setExpandedFolders] = useState<Record<string, boolean>>({});
  const [expandedWorkspaces, setExpandedWorkspaces] = useState<Record<string, boolean>>({});

  const [selectedWs, setSelectedWs] = useState<SelectedWorkspaceRef | null>(null);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");
  const [detailTab, setDetailTab] = useState<"chat" | "agentsMd">("chat");

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [deleteTarget, setDeleteTarget] = useState<ChatSession | null>(null);

  const [agentsMd, setAgentsMd] = useState<AgentsMdPayload | null>(null);
  const [agentsMdDraft, setAgentsMdDraft] = useState<string>("");
  const [creatingAgentsMd, setCreatingAgentsMd] = useState<boolean>(false);
  const [savingAgentsMd, setSavingAgentsMd] = useState<boolean>(false);
  const [agentsMdSavedNotice, setAgentsMdSavedNotice] = useState<boolean>(false);

  const loadTree = useCallback(async () => {
    setLoadingTree(true);
    try {
      const data = await api.getAgentTree(showArchived);
      setTree(data);
    } catch {
      setTree([]);
    } finally {
      setLoadingTree(false);
    }
  }, [showArchived]);

  useEffect(() => {
    void loadTree();
  }, [loadTree]);

  useEffect(() => {
    api
      .listLLMProfiles()
      .then(setLlmProfiles)
      .catch(() => setLlmProfiles([]));
  }, []);

  const loadWorkspaceSessions = useCallback(
    async (moduleType: string, workspaceId: string) => {
      try {
        const list = await api.listAgentSessions(moduleType, workspaceId, showArchived);
        setSessions(list);
        setSelectedSessionId((prev) => {
          if (prev && list.some((s) => s.id === prev)) return prev;
          return list[0]?.id || "";
        });
      } catch {
        setSessions([]);
      }
    },
    [showArchived]
  );

  const loadAgentsMd = useCallback(async (moduleType: string, workspaceId: string) => {
    setCreatingAgentsMd(false);
    setAgentsMdSavedNotice(false);
    try {
      const payload = await api.getAgentsMd(moduleType, workspaceId);
      setAgentsMd(payload);
      setAgentsMdDraft(payload.content || "");
    } catch {
      setAgentsMd(null);
      setAgentsMdDraft("");
    }
  }, []);

  useEffect(() => {
    if (!selectedWs) return;
    void loadWorkspaceSessions(selectedWs.moduleType, selectedWs.workspace.id);
    void loadAgentsMd(selectedWs.moduleType, selectedWs.workspace.id);
  }, [selectedWs, loadWorkspaceSessions, loadAgentsMd]);

  const selectedSession = useMemo(
    () => sessions.find((s) => s.id === selectedSessionId) || null,
    [sessions, selectedSessionId]
  );

  const getModuleLabel = (moduleType: string) => {
    if (moduleType === "textbook") return t("tab.textbook");
    if (moduleType === "syllabus") return t("tab.syllabus");
    return moduleType;
  };

  const handleSelectWorkspace = (moduleType: string, ws: SessionTreeWorkspace, sessionId?: string) => {
    setSelectedWs({ moduleType, workspace: ws });
    if (sessionId) {
      setSelectedSessionId(sessionId);
      setDetailTab("chat");
    }
  };

  const handleCreateSession = async () => {
    if (!selectedWs) return;
    const created = await api.createAgentSession({
      module_type: selectedWs.moduleType,
      workspace_id: selectedWs.workspace.id,
      model_profile_id: settings.agentDefaultModelId || llmProfiles[0]?.id || "",
    });
    setSessions((prev) => [created, ...prev]);
    setSelectedSessionId(created.id);
    void loadTree();
  };

  const handleRenameSession = async (sessionId: string, newTitle: string) => {
    const updated = await api.updateAgentSession(sessionId, { title: newTitle });
    setSessions((prev) => prev.map((s) => (s.id === sessionId ? updated : s)));
    void loadTree();
  };

  const handleArchiveToggle = async (session: ChatSession) => {
    await api.updateAgentSession(session.id, { archived: !session.archived });
    if (selectedWs) {
      await loadWorkspaceSessions(selectedWs.moduleType, selectedWs.workspace.id);
    }
    void loadTree();
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    const targetId = deleteTarget.id;
    setDeleteTarget(null);
    await api.deleteAgentSession(targetId);
    if (selectedWs) {
      await loadWorkspaceSessions(selectedWs.moduleType, selectedWs.workspace.id);
    }
    void loadTree();
  };

  const handleSaveAgentsMd = async () => {
    if (!selectedWs) return;
    setSavingAgentsMd(true);
    setAgentsMdSavedNotice(false);
    try {
      const saved = await api.saveAgentsMd({
        module_type: selectedWs.moduleType,
        workspace_id: selectedWs.workspace.id,
        content: agentsMdDraft,
      });
      setAgentsMd(saved);
      setCreatingAgentsMd(false);
      setAgentsMdSavedNotice(true);
      void loadTree();
    } finally {
      setSavingAgentsMd(false);
    }
  };

  const renderWorkspaceNode = (moduleType: string, ws: SessionTreeWorkspace) => {
    const wsKey = `${moduleType}:${ws.id}`;
    const isWsExpanded = expandedWorkspaces[wsKey] ?? true;
    const isSelectedWs =
      selectedWs?.moduleType === moduleType && selectedWs?.workspace.id === ws.id;

    return (
      <div key={wsKey} className="sessions-tree-ws">
        <div
          className={`sessions-tree-ws-row ${isSelectedWs ? "is-selected" : ""}`}
          onClick={() => handleSelectWorkspace(moduleType, ws)}
        >
          <button
            type="button"
            className="sessions-tree-caret"
            onClick={(e) => {
              e.stopPropagation();
              setExpandedWorkspaces((prev) => ({ ...prev, [wsKey]: !isWsExpanded }));
            }}
            aria-label={ws.title}
          >
            {isWsExpanded ? "▾" : "▸"}
          </button>
          <span className="sessions-tree-ws-title" title={ws.title}>
            {ws.title}
          </span>
          {ws.has_agents_md && <span className="sessions-agents-badge">Agents.md</span>}
        </div>

        {isWsExpanded && ws.sessions.length > 0 && (
          <div className="sessions-tree-session-list">
            {ws.sessions.map((s) => {
              const isSessionActive = isSelectedWs && selectedSessionId === s.id;
              return (
                <button
                  key={s.id}
                  type="button"
                  className={`sessions-tree-session-item ${isSessionActive ? "is-selected" : ""} ${
                    s.archived ? "is-archived" : ""
                  }`}
                  onClick={() => handleSelectWorkspace(moduleType, ws, s.id)}
                  title={s.title || t("agent.newSession")}
                >
                  <span className="sessions-tree-session-title">
                    {s.title || t("agent.newSession")}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="sessions-page-split">
      <aside className="sessions-tree-pane">
        <div className="sessions-tree-header">
          <h2 className="sessions-tree-title">{t("sessions.title")}</h2>
          <div className="sessions-tree-actions">
            <button type="button" onClick={() => void loadTree()} disabled={loadingTree}>
              {t("common.refresh")}
            </button>
          </div>
        </div>

        <label className="sessions-archived-toggle">
          <input
            type="checkbox"
            checked={showArchived}
            onChange={(e) => setShowArchived(e.target.checked)}
          />
          <span>{t("sessions.showArchived")}</span>
        </label>

        <div className="sessions-tree-list">
          {tree.length === 0 ? (
            <div className="sessions-tree-empty muted">{t("sessions.emptyTree")}</div>
          ) : (
            tree.map((mod) => {
              const isModExpanded = expandedModules[mod.module_type] ?? true;
              return (
                <div key={mod.module_type} className="sessions-tree-module">
                  <button
                    type="button"
                    className="sessions-tree-module-row"
                    onClick={() =>
                      setExpandedModules((prev) => ({
                        ...prev,
                        [mod.module_type]: !isModExpanded,
                      }))
                    }
                  >
                    <span className="sessions-tree-caret">{isModExpanded ? "▾" : "▸"}</span>
                    <span>{getModuleLabel(mod.module_type)}</span>
                  </button>

                  {isModExpanded && (
                    <div className="sessions-tree-module-children">
                      {mod.folders.map((folder) => {
                        const fKey = `${mod.module_type}:${folder.id}`;
                        const isFolderExpanded = expandedFolders[fKey] ?? true;
                        return (
                          <div key={fKey} className="sessions-tree-folder">
                            <button
                              type="button"
                              className="sessions-tree-folder-row"
                              onClick={() =>
                                setExpandedFolders((prev) => ({
                                  ...prev,
                                  [fKey]: !isFolderExpanded,
                                }))
                              }
                            >
                              <span className="sessions-tree-caret">
                                {isFolderExpanded ? "▾" : "▸"}
                              </span>
                              <span>{folder.name}</span>
                            </button>
                            {isFolderExpanded && (
                              <div className="sessions-tree-folder-children">
                                {folder.workspaces.map((ws) =>
                                  renderWorkspaceNode(mod.module_type, ws)
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}

                      {mod.ungrouped_workspaces.length > 0 && (
                        <div className="sessions-tree-folder">
                          <div className="sessions-tree-folder-row sessions-tree-folder-row--ungrouped">
                            <span>{t("dir.ungrouped")}</span>
                          </div>
                          <div className="sessions-tree-folder-children">
                            {mod.ungrouped_workspaces.map((ws) =>
                              renderWorkspaceNode(mod.module_type, ws)
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>

      <section className="sessions-detail-pane">
        {!selectedWs ? (
          <div className="sessions-empty-detail muted">{t("sessions.selectWorkspace")}</div>
        ) : (
          <>
            <header className="sessions-detail-header">
              <div className="sessions-detail-title-group">
                <h2 className="sessions-detail-title">{selectedWs.workspace.title}</h2>
                <span className="sessions-detail-badge">
                  {getModuleLabel(selectedWs.moduleType)}
                </span>
              </div>

              <div className="sessions-subtabs" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={detailTab === "chat"}
                  className={`sessions-subtab-btn ${detailTab === "chat" ? "active" : ""}`}
                  onClick={() => setDetailTab("chat")}
                >
                  {t("sessions.tab.chat")}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={detailTab === "agentsMd"}
                  className={`sessions-subtab-btn ${detailTab === "agentsMd" ? "active" : ""}`}
                  onClick={() => setDetailTab("agentsMd")}
                >
                  {t("sessions.tab.agentsMd")}
                </button>
              </div>
            </header>

            {detailTab === "chat" ? (
              <div className="sessions-chat-tab">
                <SessionCardStrip
                  sessions={sessions}
                  selectedId={selectedSessionId}
                  layout="grid"
                  onSelect={setSelectedSessionId}
                  onCreateSession={() => void handleCreateSession()}
                  onRename={handleRenameSession}
                  onArchive={handleArchiveToggle}
                  onDelete={setDeleteTarget}
                />

                <HarnessChatView
                  moduleType={selectedWs.moduleType}
                  workspaceId={selectedWs.workspace.id}
                  session={selectedSession}
                  llmProfiles={llmProfiles}
                  selectedModelId={settings.agentDefaultModelId}
                  onSelectModelId={(id) => onUpdateSettings({ agentDefaultModelId: id })}
                  commandPolicy={settings.agentCommandPolicy}
                  onChangeCommandPolicy={(p: AgentCommandPolicy) =>
                    onUpdateSettings({ agentCommandPolicy: p })
                  }
                  onSessionCreated={(created) => {
                    setSessions((prev) => [created, ...prev]);
                    setSelectedSessionId(created.id);
                    void loadTree();
                  }}
                  onSessionUpdated={() => {
                    void loadWorkspaceSessions(selectedWs.moduleType, selectedWs.workspace.id);
                    void loadTree();
                  }}
                />
              </div>
            ) : (
              <div className="sessions-agents-tab">
                {agentsMd && !agentsMd.exists && !creatingAgentsMd ? (
                  <div className="sessions-agents-empty">
                    <p className="muted">{t("sessions.agentsMd.empty")}</p>
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        setCreatingAgentsMd(true);
                        if (!agentsMdDraft.trim()) {
                          setAgentsMdDraft(AGENTS_MD_TEMPLATE);
                        }
                      }}
                    >
                      {t("sessions.agentsMd.create")}
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="sessions-agents-toolbar">
                      <span className="path-ellipsis muted" title={agentsMd?.path || "Agents.md"}>
                        {agentsMd?.path || "Agents.md"}
                      </span>
                      <div className="sessions-agents-toolbar-actions">
                        {agentsMdSavedNotice && (
                          <span className="sessions-agents-saved">{t("sessions.agentsMd.saved")}</span>
                        )}
                        <button
                          type="button"
                          onClick={() => setAgentsMdDraft(AGENTS_MD_TEMPLATE)}
                        >
                          {t("sessions.agentsMd.template")}
                        </button>
                        <button
                          type="button"
                          className="primary"
                          disabled={savingAgentsMd}
                          onClick={() => void handleSaveAgentsMd()}
                        >
                          {t("common.save")}
                        </button>
                      </div>
                    </div>

                    <div className="sessions-agents-editor-split">
                      <textarea
                        className="sessions-agents-textarea"
                        value={agentsMdDraft}
                        onChange={(e) => {
                          setAgentsMdDraft(e.target.value);
                          setAgentsMdSavedNotice(false);
                        }}
                      />
                      <div className="sessions-agents-preview">
                        <MarkdownReader markdown={agentsMdDraft} title="Agents.md" maxHeight={640} />
                      </div>
                    </div>
                  </>
                )}
              </div>
            )}
          </>
        )}
      </section>

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title={t("agent.deleteSession")}
        message={t("agent.deleteSessionMsg")}
        detail={deleteTarget?.title}
        confirmLabel={t("common.delete")}
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
};
