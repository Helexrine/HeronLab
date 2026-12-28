import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePlaceState } from "../../components/framework/place";
import {
  api,
  type AgentActiveRun,
  type AgentRunStatus,
  type ChatSession,
  type LLMProfile,
  type SessionTreeModule,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { API_ENGINE_ID, engineName } from "../../components/framework/EngineOptions";
import { HarnessChatView } from "../../components/framework/HarnessChatView";
import { SidebarFrame } from "../../components/framework/SidebarFrame";
import { useI18n, type TranslationKey } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { AgentsMdEditor } from "./AgentsMdEditor";
import { SessionList, type SessionBatchAction } from "./SessionList";
import { moduleWorkspaces, type SessionScope } from "./sessionListData";
import "./sessions.css";

const NO_RUNS: AgentActiveRun[] = [];

/** The workspace or folder shown on the right. */
interface Target {
  kind: "workspace" | "folder";
  moduleType: string;
  id: string;
  title: string;
}

interface PendingDelete {
  sessions: ChatSession[];
  settle: (confirmed: boolean) => void;
}

interface LeftOpen {
  kind: "workspace" | "folder";
  moduleType: string;
  id: string;
  sessionId: string;
  tab: "chat" | "agentsMd";
}

export const SessionManagerPage: React.FC<HeronModuleProps> = ({
  place,
  settings,
  onUpdateSettings,
  activeRuns = NO_RUNS,
  initialSessionId,
  onConsumeInitialSession,
  onActiveSessionChange,
}) => {
  const { t } = useI18n();
  const [tree, setTree] = useState<SessionTreeModule[] | null>(null);
  const [scope, setScope] = usePlaceState<SessionScope>(place, "scope", "chats");
  const [loadFailed, setLoadFailed] = useState(false);
  const [actionFailed, setActionFailed] = useState(false);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [target, setTarget] = useState<Target | null>(null);
  /** `null` is a new chat, which is stored once its first message is sent. */
  const [session, setSession] = useState<ChatSession | null>(null);
  const [detailTab, setDetailTab] = useState<"chat" | "agentsMd">("chat");
  const [pendingDelete, setPendingDelete] = useState<PendingDelete | null>(null);

  const requestRef = useRef(0);
  const loadTree = useCallback(async () => {
    const request = ++requestRef.current;
    try {
      const data = await api.getAgentTree(scope !== "chats");
      if (requestRef.current !== request) return;
      setTree(data);
      setLoadFailed(false);
      const sessions = data.flatMap(moduleWorkspaces).flatMap((ws) => ws.sessions);
      setSession((prev) => prev && (sessions.find((s) => s.id === prev.id) ?? null));
    } catch {
      if (requestRef.current === request) setLoadFailed(true);
    }
  }, [scope]);

  // A run that starts or ends changes titles and the order.
  const runsKey = activeRuns.map((run) => `${run.run_id}:${run.status}`).join();
  useEffect(() => {
    void loadTree();
  }, [loadTree, runsKey]);

  useEffect(() => {
    api
      .listLLMProfiles()
      .then(setLlmProfiles)
      .catch(() => setLlmProfiles([]));
  }, []);

  const runStatuses = useMemo(() => {
    const map: Record<string, AgentRunStatus> = {};
    for (const run of activeRuns) map[run.session_id] = run.status;
    return map;
  }, [activeRuns]);

  const showsChat = target?.kind === "workspace" && detailTab === "chat";
  const viewedSessionId = showsChat && session ? session.id : null;
  useEffect(() => {
    onActiveSessionChange?.(viewedSessionId);
    return () => onActiveSessionChange?.(null);
  }, [viewedSessionId, onActiveSessionChange]);

  const openWorkspace = useCallback(
    (
      moduleType: string,
      workspace: { id: string; title: string },
      nextSession: ChatSession | null,
      tab: "chat" | "agentsMd" = "chat"
    ) => {
      setTarget({ kind: "workspace", moduleType, id: workspace.id, title: workspace.title });
      setSession(nextSession);
      setDetailTab(tab);
      setActionFailed(false);
    },
    []
  );

  const openSession = useCallback(
    (next: ChatSession) => {
      const workspace = tree
        ?.filter((mod) => mod.module_type === next.module_type)
        .flatMap(moduleWorkspaces)
        .find((ws) => ws.id === next.workspace_id);
      if (workspace) openWorkspace(next.module_type, workspace, next);
    },
    [tree, openWorkspace]
  );

  useEffect(() => {
    if (!initialSessionId || !tree) return;
    const next = tree
      .flatMap(moduleWorkspaces)
      .flatMap((ws) => ws.sessions)
      .find((s) => s.id === initialSessionId);
    if (next) openSession(next);
    onConsumeInitialSession?.();
  }, [initialSessionId, tree, openSession, onConsumeInitialSession]);

  // The chat or the instructions left open come back, unless another page asked for a chat.
  const resumed = useRef(Boolean(initialSessionId));
  useEffect(() => {
    if (resumed.current || !tree) return;
    resumed.current = true;
    const left = place.read<LeftOpen | null>("open", null);
    const module = left && tree.find((m) => m.module_type === left.moduleType);
    if (!left || !module) return;
    if (left.kind === "folder") {
      const folder = module.folders.find((f) => f.id === left.id);
      if (folder) setTarget({ kind: "folder", moduleType: left.moduleType, id: folder.id, title: folder.name });
      return;
    }
    const workspace = moduleWorkspaces(module).find((ws) => ws.id === left.id);
    if (!workspace) return;
    const chat = workspace.sessions.find((s) => s.id === left.sessionId) ?? null;
    openWorkspace(left.moduleType, workspace, chat, left.tab);
  }, [tree, place, openWorkspace]);

  useEffect(() => {
    if (!target) return;
    const { kind, moduleType, id } = target;
    place.write("open", { kind, moduleType, id, sessionId: session?.id ?? "", tab: detailTab });
  }, [target, session?.id, detailTab, place]);

  const moduleLabel = (moduleType: string) =>
    t(`tab.${moduleType}` as TranslationKey) || moduleType;

  const modelName = (s: ChatSession) =>
    s.engine_id === API_ENGINE_ID
      ? llmProfiles.find((p) => p.id === s.model_profile_id)?.name || ""
      : [engineName(s.engine_id, null), s.engine_model.replace(/^claude-/, "")]
          .filter(Boolean)
          .join(" ");

  const change = async (action: () => Promise<unknown>): Promise<boolean> => {
    setActionFailed(false);
    try {
      await action();
      return true;
    } catch {
      setActionFailed(true);
      return false;
    } finally {
      void loadTree();
    }
  };

  const handleBatch = async (sessions: ChatSession[], action: SessionBatchAction) => {
    if (action === "delete") {
      const confirmed = await new Promise<boolean>((settle) =>
        setPendingDelete({ sessions, settle })
      );
      setPendingDelete(null);
      if (!confirmed) return false;
    }
    return change(() => api.batchAgentSessions(sessions.map((s) => s.id), action));
  };

  const isTrace = session?.kind === "pipeline_trace";
  const deleting = pendingDelete?.sessions ?? [];

  return (
    <div
      className={`sessions-page-split ${
        settings.directorySidebarCollapsed ? "is-sidebar-collapsed" : ""
      }`}
    >
      <SidebarFrame
        title={t("sessions.title")}
        collapsed={settings.directorySidebarCollapsed}
        width={settings.sidebarWidth}
        hoverExpand={settings.directorySidebarHoverExpand}
        onToggleCollapsed={() =>
          onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })
        }
        onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
        actions={
          <button type="button" className="sessions-refresh" onClick={() => void loadTree()}>
            {t("common.refresh")}
          </button>
        }
      >
        <div className="sessions-sidebar-body">
          {loadFailed && (
            <div className="status-inline status-inline--error" role="alert">
              {t("sessions.loadFailed")}
            </div>
          )}
          {actionFailed && (
            <div className="status-inline status-inline--error" role="alert">
              {t("sessions.actionFailed")}
            </div>
          )}
          {tree && (
            <SessionList
              tree={tree}
              scope={scope}
              runStatuses={runStatuses}
              selectedSessionId={viewedSessionId ?? ""}
              selectedAgentsMdKey={
                target && !showsChat ? `${target.kind}:${target.moduleType}:${target.id}` : ""
              }
              moduleLabel={moduleLabel}
              modelName={modelName}
              onChangeScope={setScope}
              onOpen={openSession}
              onNewSession={(moduleType, ws) => openWorkspace(moduleType, ws, null)}
              onOpenWorkspaceAgentsMd={(moduleType, ws) => {
                const same = target?.moduleType === moduleType && target.id === ws.id;
                openWorkspace(moduleType, ws, same ? session : null, "agentsMd");
              }}
              onOpenFolderAgentsMd={(moduleType, folder) => {
                setTarget({ kind: "folder", moduleType, id: folder.id, title: folder.name });
                setSession(null);
              }}
              onRename={(s, title) => void change(() => api.updateAgentSession(s.id, { title }))}
              onBatch={handleBatch}
            />
          )}
        </div>
      </SidebarFrame>

      <section className="sessions-detail-pane">
        {!target ? (
          <div className="sessions-empty-detail muted">{t("sessions.selectSession")}</div>
        ) : (
          <>
            <header className="sessions-detail-header">
              <div className="sessions-detail-title-group">
                <h2 className="sessions-detail-title">
                  {showsChat ? session?.title || t("agent.newSession") : target.title}
                </h2>
                {showsChat && <span className="sessions-detail-badge">{target.title}</span>}
                <span className="sessions-detail-badge">{moduleLabel(target.moduleType)}</span>
                {target.kind === "folder" && (
                  <span className="sessions-detail-badge">{t("sessions.folderBadge")}</span>
                )}
                {showsChat && isTrace && (
                  <span className="sessions-detail-badge">{t("sessions.readOnly")}</span>
                )}
              </div>

              {target.kind === "workspace" && (
                <div className="sessions-detail-actions">
                  {showsChat && session && (
                    <button type="button" onClick={() => setSession(null)}>
                      {t("agent.newSession")}
                    </button>
                  )}
                  <div className="sessions-subtabs" role="tablist">
                    {(["chat", "agentsMd"] as const).map((tab) => (
                      <button
                        key={tab}
                        type="button"
                        role="tab"
                        aria-selected={detailTab === tab}
                        className={`sessions-subtab-btn ${detailTab === tab ? "active" : ""}`}
                        onClick={() => setDetailTab(tab)}
                      >
                        {t(`sessions.tab.${tab}`)}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </header>

            {showsChat ? (
              <div className="sessions-chat-tab">
                <HarnessChatView
                  // A new chat in another workspace must not keep the previous one's state.
                  key={`${target.moduleType}:${target.id}`}
                  moduleType={target.moduleType}
                  workspaceId={target.id}
                  session={session}
                  llmProfiles={llmProfiles}
                  selectedModelId={settings.agentDefaultModelId}
                  onSelectModelId={(id) => onUpdateSettings({ agentDefaultModelId: id })}
                  selectedEngineId={settings.agentDefaultEngineId}
                  onSelectEngineId={(id) => onUpdateSettings({ agentDefaultEngineId: id })}
                  commandPolicy={settings.agentCommandPolicy}
                  onChangeCommandPolicy={(policy) =>
                    onUpdateSettings({ agentCommandPolicy: policy })
                  }
                  onSessionCreated={(created) => {
                    setSession(created);
                    void loadTree();
                  }}
                  onSessionUpdated={() => void loadTree()}
                />
              </div>
            ) : (
              <AgentsMdEditor
                key={`${target.kind}:${target.moduleType}:${target.id}`}
                kind={target.kind}
                moduleType={target.moduleType}
                targetId={target.id}
                onSaved={() => void loadTree()}
              />
            )}
          </>
        )}
      </section>

      <ConfirmModal
        open={pendingDelete !== null}
        title={t("agent.deleteSession")}
        message={
          deleting.length > 1
            ? t("sessions.deleteManyMsg", { count: deleting.length })
            : t("agent.deleteSessionMsg")
        }
        detail={deleting.length === 1 ? deleting[0].title : undefined}
        confirmLabel={t("common.delete")}
        onConfirm={() => pendingDelete?.settle(true)}
        onCancel={() => pendingDelete?.settle(false)}
      />
    </div>
  );
};
