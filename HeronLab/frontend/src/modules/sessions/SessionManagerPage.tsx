import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type AgentCommandPolicy,
  type AgentRunStatus,
  type AgentsMdPayload,
  type ChatSession,
  type FolderAgentsMdPayload,
  type LLMProfile,
  type SessionTreeFolder,
  type SessionTreeModule,
  type SessionTreeWorkspace,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { MarkdownReader } from "../../components/MarkdownReader";
import { HarnessChatView } from "../../components/framework/HarnessChatView";
import { SessionCardStrip } from "../../components/framework/SessionCardStrip";
import { useI18n, type TranslationKey } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { clampSidebarWidth } from "../../settings/appSettings";

const AGENTS_MD_TEMPLATE = `# Workspace Agent Instructions

## Context
- Describe the textbook, syllabus, or study goals in this workspace.

## Rules & Preferences
- Prefer concise, structured explanations with step-by-step derivations.
- Cite chapter or syllabus point codes when referencing workspace files.
`;

const SESSIONS_SIDEBAR_STORAGE_KEY = "heron.sessionsSidebar.v1";
const SESSIONS_TREE_EXPANDED_STORAGE_KEY = "heron.sessionsTreeExpanded.v1";
const SESSIONS_SIDEBAR_COLLAPSED_WIDTH = 48;
const SESSIONS_SIDEBAR_DEFAULT_WIDTH = 300;

interface SessionsSidebarPrefs {
  width: number;
  collapsed: boolean;
}

interface SessionsTreeExpandedPrefs {
  modules: Record<string, boolean>;
  folders: Record<string, boolean>;
  workspaces: Record<string, boolean>;
}

const DEFAULT_EXPANDED_MODULES: Record<string, boolean> = {
  textbook: true,
  syllabus: true,
};

function sanitizeBooleanMap(
  value: unknown,
  fallback: Record<string, boolean> = {}
): Record<string, boolean> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { ...fallback };
  }
  const result: Record<string, boolean> = { ...fallback };
  for (const [key, entry] of Object.entries(value as Record<string, unknown>)) {
    if (typeof entry === "boolean") {
      result[key] = entry;
    }
  }
  return result;
}

function loadSessionsTreeExpandedPrefs(): SessionsTreeExpandedPrefs {
  try {
    const raw = window.localStorage.getItem(SESSIONS_TREE_EXPANDED_STORAGE_KEY);
    if (raw) {
      const parsed: unknown = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
        const record = parsed as Record<string, unknown>;
        return {
          modules: sanitizeBooleanMap(record.modules, DEFAULT_EXPANDED_MODULES),
          folders: sanitizeBooleanMap(record.folders),
          workspaces: sanitizeBooleanMap(record.workspaces),
        };
      }
    }
  } catch {
    // ignore storage errors
  }
  return {
    modules: { ...DEFAULT_EXPANDED_MODULES },
    folders: {},
    workspaces: {},
  };
}

function loadSessionsSidebarPrefs(): SessionsSidebarPrefs {
  try {
    const raw = window.localStorage.getItem(SESSIONS_SIDEBAR_STORAGE_KEY);
    if (raw) {
      const parsed: unknown = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        const record = parsed as Record<string, unknown>;
        const width =
          typeof record.width === "number"
            ? clampSidebarWidth(record.width)
            : SESSIONS_SIDEBAR_DEFAULT_WIDTH;
        const collapsed =
          typeof record.collapsed === "boolean" ? record.collapsed : false;
        return { width, collapsed };
      }
    }
  } catch {
    // ignore storage errors
  }
  return { width: SESSIONS_SIDEBAR_DEFAULT_WIDTH, collapsed: false };
}

interface SelectedWorkspaceTarget {
  kind: "workspace";
  moduleType: string;
  workspace: SessionTreeWorkspace;
}

interface SelectedFolderTarget {
  kind: "folder";
  moduleType: string;
  folder: SessionTreeFolder;
}

type SelectedTarget = SelectedWorkspaceTarget | SelectedFolderTarget;

type AgentsMdState = AgentsMdPayload | FolderAgentsMdPayload;

export const SessionManagerPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
}) => {
  const { t } = useI18n();
  const [tree, setTree] = useState<SessionTreeModule[]>([]);
  const [showArchived, setShowArchived] = useState<boolean>(false);
  const [loadingTree, setLoadingTree] = useState<boolean>(false);

  const [treeExpanded, setTreeExpanded] = useState<SessionsTreeExpandedPrefs>(
    loadSessionsTreeExpandedPrefs
  );
  const expandedModules = treeExpanded.modules;
  const expandedFolders = treeExpanded.folders;
  const expandedWorkspaces = treeExpanded.workspaces;

  const [selectedTarget, setSelectedTarget] = useState<SelectedTarget | null>(null);
  const [selectedSessionId, setSelectedSessionId] = useState<string>("");
  const [detailTab, setDetailTab] = useState<"chat" | "agentsMd">("chat");

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sessionStatusMap, setSessionStatusMap] = useState<Record<string, AgentRunStatus>>({});
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [deleteTarget, setDeleteTarget] = useState<ChatSession | null>(null);

  const [agentsMd, setAgentsMd] = useState<AgentsMdState | null>(null);
  const [agentsMdDraft, setAgentsMdDraft] = useState<string>("");
  const [creatingAgentsMd, setCreatingAgentsMd] = useState<boolean>(false);
  const [savingAgentsMd, setSavingAgentsMd] = useState<boolean>(false);
  const [agentsMdSavedNotice, setAgentsMdSavedNotice] = useState<boolean>(false);

  const [sidebarPrefs, setSidebarPrefs] = useState<SessionsSidebarPrefs>(
    loadSessionsSidebarPrefs
  );
  const [resizingSidebar, setResizingSidebar] = useState<boolean>(false);
  const sidebarRef = useRef<HTMLElement | null>(null);
  const sidebarResizeCleanupRef = useRef<(() => void) | null>(null);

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

  useEffect(() => {
    let cancelled = false;
    const pollRuns = async () => {
      try {
        const runs = await api.listActiveAgentRuns();
        if (cancelled) return;
        const map: Record<string, AgentRunStatus> = {};
        for (const r of runs) {
          map[r.session_id] = r.status;
        }
        setSessionStatusMap(map);
      } catch {
        // ignore transient polling errors
      }
    };
    void pollRuns();
    const timer = window.setInterval(() => void pollRuns(), 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        SESSIONS_SIDEBAR_STORAGE_KEY,
        JSON.stringify(sidebarPrefs)
      );
    } catch {
      // ignore storage errors
    }
  }, [sidebarPrefs]);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        SESSIONS_TREE_EXPANDED_STORAGE_KEY,
        JSON.stringify(treeExpanded)
      );
    } catch {
      // ignore storage errors
    }
  }, [treeExpanded]);

  useEffect(() => {
    return () => {
      sidebarResizeCleanupRef.current?.();
    };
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

  const loadAgentsMd = useCallback(async (target: SelectedTarget) => {
    setCreatingAgentsMd(false);
    setAgentsMdSavedNotice(false);
    try {
      const payload =
        target.kind === "workspace"
          ? await api.getAgentsMd(target.moduleType, target.workspace.id)
          : await api.getFolderAgentsMd(target.moduleType, target.folder.id);
      setAgentsMd(payload);
      setAgentsMdDraft(payload.content || "");
    } catch {
      setAgentsMd(null);
      setAgentsMdDraft("");
    }
  }, []);

  useEffect(() => {
    if (!selectedTarget) return;
    if (selectedTarget.kind === "folder") {
      setSessions([]);
      setSelectedSessionId("");
      void loadAgentsMd(selectedTarget);
      return;
    }
    void loadWorkspaceSessions(selectedTarget.moduleType, selectedTarget.workspace.id);
    void loadAgentsMd(selectedTarget);
  }, [selectedTarget, loadWorkspaceSessions, loadAgentsMd]);

  const selectedSession = useMemo(
    () => sessions.find((s) => s.id === selectedSessionId) || null,
    [sessions, selectedSessionId]
  );

  const selectedWorkspace = selectedTarget?.kind === "workspace" ? selectedTarget : null;
  const sidebarCollapsed = sidebarPrefs.collapsed;

  const getModuleLabel = (moduleType: string) => {
    if (moduleType === "textbook") return t("tab.textbook");
    if (moduleType === "syllabus") return t("tab.syllabus");
    return moduleType;
  };

  const handleSelectWorkspace = (moduleType: string, ws: SessionTreeWorkspace, sessionId?: string) => {
    setSelectedTarget({ kind: "workspace", moduleType, workspace: ws });
    if (sessionId) {
      setSelectedSessionId(sessionId);
      setDetailTab("chat");
    }
  };

  const handleSelectFolder = (moduleType: string, folder: SessionTreeFolder) => {
    setSelectedTarget({ kind: "folder", moduleType, folder });
  };

  const handleCreateSession = async () => {
    if (!selectedWorkspace) return;
    const created = await api.createAgentSession({
      module_type: selectedWorkspace.moduleType,
      workspace_id: selectedWorkspace.workspace.id,
      model_profile_id: settings.agentDefaultModelId || llmProfiles[0]?.id || "",
      engine_id: settings.agentDefaultEngineId,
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
    if (selectedWorkspace) {
      await loadWorkspaceSessions(selectedWorkspace.moduleType, selectedWorkspace.workspace.id);
    }
    void loadTree();
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    const targetId = deleteTarget.id;
    setDeleteTarget(null);
    await api.deleteAgentSession(targetId);
    if (selectedWorkspace) {
      await loadWorkspaceSessions(selectedWorkspace.moduleType, selectedWorkspace.workspace.id);
    }
    void loadTree();
  };

  const handleSaveAgentsMd = async () => {
    if (!selectedTarget) return;
    setSavingAgentsMd(true);
    setAgentsMdSavedNotice(false);
    try {
      const saved =
        selectedTarget.kind === "workspace"
          ? await api.saveAgentsMd({
              module_type: selectedTarget.moduleType,
              workspace_id: selectedTarget.workspace.id,
              content: agentsMdDraft,
            })
          : await api.saveFolderAgentsMd({
              module_type: selectedTarget.moduleType,
              folder_id: selectedTarget.folder.id,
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

  const toggleSidebarCollapsed = () => {
    setSidebarPrefs((prev) => ({ ...prev, collapsed: !prev.collapsed }));
  };

  const startSidebarResize = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    sidebarResizeCleanupRef.current?.();
    const startX = e.clientX;
    const startWidth =
      sidebarRef.current?.getBoundingClientRect().width ?? sidebarPrefs.width;
    setResizingSidebar(true);

    function onMouseMove(ev: MouseEvent) {
      const nextWidth = clampSidebarWidth(startWidth + (ev.clientX - startX));
      setSidebarPrefs((prev) =>
        prev.width === nextWidth ? prev : { ...prev, width: nextWidth }
      );
    }

    function removeListeners() {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", stopResize);
      window.removeEventListener("blur", stopResize);
    }

    function stopResize() {
      removeListeners();
      sidebarResizeCleanupRef.current = null;
      setResizingSidebar(false);
    }

    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", stopResize);
    window.addEventListener("blur", stopResize);
    sidebarResizeCleanupRef.current = removeListeners;
  };

  const renderAgentsMdEditor = (emptyKey: TranslationKey) => (
    <div className="sessions-agents-tab">
      {agentsMd && !agentsMd.exists && !creatingAgentsMd ? (
        <div className="sessions-agents-empty">
          <p className="muted">{t(emptyKey)}</p>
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
              <button type="button" onClick={() => setAgentsMdDraft(AGENTS_MD_TEMPLATE)}>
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
  );

  const renderWorkspaceChat = (target: SelectedWorkspaceTarget) => (
    <div className="sessions-chat-tab">
      <SessionCardStrip
        sessions={sessions}
        selectedId={selectedSessionId}
        sessionStatuses={sessionStatusMap}
        layout="grid"
        collapsible
        onSelect={setSelectedSessionId}
        onCreateSession={() => void handleCreateSession()}
        onRename={handleRenameSession}
        onArchive={handleArchiveToggle}
        onDelete={setDeleteTarget}
      />

      <HarnessChatView
        moduleType={target.moduleType}
        workspaceId={target.workspace.id}
        session={selectedSession}
        llmProfiles={llmProfiles}
        selectedModelId={settings.agentDefaultModelId}
        onSelectModelId={(id) => onUpdateSettings({ agentDefaultModelId: id })}
        selectedEngineId={settings.agentDefaultEngineId}
        onSelectEngineId={(id) => onUpdateSettings({ agentDefaultEngineId: id })}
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
          void loadWorkspaceSessions(target.moduleType, target.workspace.id);
          void loadTree();
        }}
      />
    </div>
  );

  const renderWorkspaceNode = (moduleType: string, ws: SessionTreeWorkspace) => {
    const wsKey = `${moduleType}:${ws.id}`;
    const isWsExpanded = expandedWorkspaces[wsKey] ?? true;
    const isSelectedWs =
      selectedTarget?.kind === "workspace" &&
      selectedTarget.moduleType === moduleType &&
      selectedTarget.workspace.id === ws.id;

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
              setTreeExpanded((prev) => ({
                ...prev,
                workspaces: { ...prev.workspaces, [wsKey]: !isWsExpanded },
              }));
            }}
            aria-label={ws.title}
          >
            <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
              {isWsExpanded ? (
                <polygon points="4,7 20,7 12,18" />
              ) : (
                <polygon points="7,4 18,12 7,20" />
              )}
            </svg>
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
              const runStatus = sessionStatusMap[s.id];
              const showRunDot = runStatus === "running" || runStatus === "waiting_approval";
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
                  {showRunDot && (
                    <span
                      className={`session-run-dot status-${runStatus}`}
                      aria-hidden="true"
                    />
                  )}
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
    <div
      className={`sessions-page-split ${sidebarCollapsed ? "is-sidebar-collapsed" : ""} ${
        resizingSidebar ? "is-resizing-sidebar" : ""
      }`}
      style={
        {
          "--sessions-sidebar-width": `${
            sidebarCollapsed ? SESSIONS_SIDEBAR_COLLAPSED_WIDTH : sidebarPrefs.width
          }px`,
        } as React.CSSProperties
      }
    >
      <aside
        ref={sidebarRef}
        className={`sessions-tree-pane ${sidebarCollapsed ? "is-collapsed" : ""}`}
        aria-label={t("sessions.title")}
      >
        {sidebarCollapsed && (
          <button
            type="button"
            className="dir-collapse-btn sessions-sidebar-toggle"
            title={t("dir.expand")}
            aria-label={t("dir.expand")}
            aria-expanded={false}
            onClick={toggleSidebarCollapsed}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
              <polygon points="7,4 18,12 7,20" />
            </svg>
          </button>
        )}

        <div className="sessions-tree-header">
          <div className="sessions-tree-header-left">
            <button
              type="button"
              className="dir-collapse-btn sessions-sidebar-toggle"
              title={t("dir.collapse")}
              aria-label={t("dir.collapse")}
              aria-expanded={true}
              onClick={toggleSidebarCollapsed}
            >
              <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
                <polygon points="17,4 6,12 17,20" />
              </svg>
            </button>
            <h2 className="sessions-tree-title">{t("sessions.title")}</h2>
          </div>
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
                      setTreeExpanded((prev) => ({
                        ...prev,
                        modules: {
                          ...prev.modules,
                          [mod.module_type]: !isModExpanded,
                        },
                      }))
                    }
                  >
                    <span className="sessions-tree-caret" aria-hidden="true">
                      <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor">
                        {isModExpanded ? (
                          <polygon points="4,7 20,7 12,18" />
                        ) : (
                          <polygon points="7,4 18,12 7,20" />
                        )}
                      </svg>
                    </span>
                    <span>{getModuleLabel(mod.module_type)}</span>
                  </button>

                  {isModExpanded && (
                    <div className="sessions-tree-module-children">
                      {mod.folders.map((folder) => {
                        const fKey = `${mod.module_type}:${folder.id}`;
                        const isFolderExpanded = expandedFolders[fKey] ?? true;
                        const isSelectedFolder =
                          selectedTarget?.kind === "folder" &&
                          selectedTarget.moduleType === mod.module_type &&
                          selectedTarget.folder.id === folder.id;
                        return (
                          <div key={fKey} className="sessions-tree-folder">
                            <div
                              role="button"
                              tabIndex={0}
                              className={`sessions-tree-folder-row ${
                                isSelectedFolder ? "is-selected" : ""
                              }`}
                              onClick={() => handleSelectFolder(mod.module_type, folder)}
                              onKeyDown={(e) => {
                                if (e.target !== e.currentTarget) return;
                                if (e.key === "Enter" || e.key === " ") {
                                  e.preventDefault();
                                  handleSelectFolder(mod.module_type, folder);
                                }
                              }}
                            >
                              <button
                                type="button"
                                className="sessions-tree-caret"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setTreeExpanded((prev) => ({
                                    ...prev,
                                    folders: {
                                      ...prev.folders,
                                      [fKey]: !isFolderExpanded,
                                    },
                                  }));
                                }}
                                aria-label={folder.name}
                                aria-expanded={isFolderExpanded}
                              >
                                <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                                  {isFolderExpanded ? (
                                    <polygon points="4,7 20,7 12,18" />
                                  ) : (
                                    <polygon points="7,4 18,12 7,20" />
                                  )}
                                </svg>
                              </button>
                              <span className="sessions-tree-ws-title" title={folder.name}>
                                {folder.name}
                              </span>
                              {folder.has_agents_md && (
                                <span className="sessions-agents-badge">Agents.md</span>
                              )}
                            </div>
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

      {!sidebarCollapsed && (
        <div
          role="separator"
          aria-orientation="vertical"
          className={`split-resizer sessions-sidebar-resizer ${
            resizingSidebar ? "is-dragging" : ""
          }`}
          onMouseDown={startSidebarResize}
        />
      )}

      <section className="sessions-detail-pane">
        {!selectedTarget ? (
          <div className="sessions-empty-detail muted">{t("sessions.selectWorkspace")}</div>
        ) : (
          <>
            <header className="sessions-detail-header">
              <div className="sessions-detail-title-group">
                <h2 className="sessions-detail-title">
                  {selectedTarget.kind === "workspace"
                    ? selectedTarget.workspace.title
                    : selectedTarget.folder.name}
                </h2>
                <span className="sessions-detail-badge">
                  {getModuleLabel(selectedTarget.moduleType)}
                </span>
                {selectedTarget.kind === "folder" && (
                  <span className="sessions-detail-badge">{t("sessions.folderBadge")}</span>
                )}
              </div>

              {selectedTarget.kind === "workspace" && (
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
              )}
            </header>

            {selectedTarget.kind === "folder" ? (
              renderAgentsMdEditor("sessions.agentsMd.folderEmpty")
            ) : detailTab === "chat" ? (
              renderWorkspaceChat(selectedTarget)
            ) : (
              renderAgentsMdEditor("sessions.agentsMd.empty")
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
