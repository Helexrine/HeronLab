import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type AgentActiveRun,
  type AgentCommandPolicy,
  type AgentRunStatus,
  type ChatSession,
  type LLMProfile,
  type ReasoningTrace,
} from "../../api";
import { useI18n } from "../../i18n";
import { resolveEffectiveEngineId } from "../../moduleRegistry";
import { clampAgentDockWidth } from "../../settings/appSettings";
import { HarnessChatView } from "./HarnessChatView";
import { SessionCardStrip } from "./SessionCardStrip";
import type { ActiveWorkspaceRef } from "./types";

interface AgentDockPanelProps {
  open: boolean;
  width: number;
  activeWorkspace: ActiveWorkspaceRef | null;
  liveTraces: ReasoningTrace[];
  activeRuns?: AgentActiveRun[];
  llmProfiles: LLMProfile[];
  defaultModelId: string;
  defaultEngineId: string;
  commandPolicy: AgentCommandPolicy;
  initialSessionId?: string;
  onConsumeInitialSession?: () => void;
  onActiveSessionChange?: (sessionId: string | null) => void;
  onWorkspaceMutated?: (moduleType: string, workspaceId: string) => void;
  onToggleOpen: () => void;
  onWidthChange: (w: number) => void;
  onChangeDefaultModel: (id: string) => void;
  onChangeDefaultEngine: (id: string) => void;
  onChangeCommandPolicy: (p: AgentCommandPolicy) => void;
}

export const AgentDockPanel: React.FC<AgentDockPanelProps> = ({
  open,
  width,
  activeWorkspace,
  liveTraces,
  activeRuns = [],
  llmProfiles,
  defaultModelId,
  defaultEngineId,
  commandPolicy,
  initialSessionId,
  onConsumeInitialSession,
  onActiveSessionChange,
  onWorkspaceMutated,
  onToggleOpen,
  onWidthChange,
  onChangeDefaultModel,
  onChangeDefaultEngine,
  onChangeCommandPolicy,
}) => {
  const { t } = useI18n();
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const dragStateRef = useRef<{ startX: number; startWidth: number } | null>(null);
  const panelRef = useRef<HTMLElement | null>(null);

  const workspaceTraces = useMemo(() => {
    if (!activeWorkspace) return [];
    const matching = liveTraces.filter(
      (tr) =>
        (!tr.workspace_id || tr.workspace_id === activeWorkspace.workspaceId) &&
        (!tr.module_type || tr.module_type === activeWorkspace.moduleType)
    );
    return matching;
  }, [liveTraces, activeWorkspace]);

  const sessionStatusMap = useMemo(() => {
    const map: Record<string, AgentRunStatus> = {};
    for (const run of activeRuns) {
      map[run.session_id] = run.status;
    }
    return map;
  }, [activeRuns]);

  const hasActiveRun = useMemo(
    () =>
      activeRuns.some(
        (r) =>
          (r.status === "running" || r.status === "waiting_approval") &&
          (!activeWorkspace ||
            (r.module_type === activeWorkspace.moduleType &&
              r.workspace_id === activeWorkspace.workspaceId))
      ),
    [activeRuns, activeWorkspace]
  );

  const hasActiveThinking = useMemo(
    () =>
      hasActiveRun ||
      liveTraces.some((tr) => tr.status === "thinking" || tr.status === "answering"),
    [liveTraces, hasActiveRun]
  );

  const requestRef = useRef(0);
  const loadSessions = useCallback(async () => {
    const request = ++requestRef.current;
    if (!activeWorkspace) {
      setSessions([]);
      setSelectedId("");
      return;
    }
    try {
      const all = await api.listAgentSessions(
        activeWorkspace.moduleType,
        activeWorkspace.workspaceId,
        false
      );
      if (requestRef.current !== request) return; // the workspace changed meanwhile
      const list = all.filter((s) => s.kind !== "pipeline_trace");
      setSessions(list);
      setSelectedId((prev) => {
        if (prev === "__live__") return prev;
        if (prev && list.some((s) => s.id === prev)) return prev;
        return list[0]?.id || "";
      });
    } catch {
      if (requestRef.current === request) setSessions([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeWorkspace?.moduleType, activeWorkspace?.workspaceId]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  useEffect(() => {
    if (!open) return;
    const handleMouseMove = (ev: MouseEvent) => {
      const st = dragStateRef.current;
      if (!st) return;
      const delta = st.startX - ev.clientX;
      onWidthChange(clampAgentDockWidth(st.startWidth + delta));
    };
    const handleMouseUp = () => {
      dragStateRef.current = null;
    };
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [open, onWidthChange]);

  const activeLiveTrace = useMemo(() => {
    if (selectedId !== "__live__" || workspaceTraces.length === 0) return null;
    return (
      workspaceTraces.find((tr) => tr.status === "thinking" || tr.status === "answering") || null
    );
  }, [selectedId, workspaceTraces]);

  useEffect(() => {
    if (selectedId === "__live__" && !hasActiveThinking) {
      setSelectedId(sessions[0]?.id || "");
    }
  }, [selectedId, hasActiveThinking, sessions]);

  const selectedSession = useMemo(() => {
    if (selectedId === "__live__") return null;
    return sessions.find((s) => s.id === selectedId) || null;
  }, [sessions, selectedId]);

  useEffect(() => {
    if (!initialSessionId || !activeWorkspace) return;
    if (sessions.some((s) => s.id === initialSessionId)) {
      setSelectedId(initialSessionId);
      onConsumeInitialSession?.();
    }
  }, [initialSessionId, activeWorkspace, sessions, onConsumeInitialSession]);

  useEffect(() => {
    onActiveSessionChange?.(open && selectedSession ? selectedSession.id : null);
  }, [open, selectedSession, onActiveSessionChange]);

  const handleCreateSession = async () => {
    if (!activeWorkspace) return;
    const created = await api.createAgentSession({
      module_type: activeWorkspace.moduleType,
      workspace_id: activeWorkspace.workspaceId,
      model_profile_id: defaultModelId || llmProfiles[0]?.id || "",
      engine_id: resolveEffectiveEngineId(activeWorkspace.moduleType, defaultEngineId),
    });
    setSessions((prev) => [created, ...prev]);
    setSelectedId(created.id);
  };

  const handleRenameSession = async (sessionId: string, newTitle: string) => {
    const updated = await api.updateAgentSession(sessionId, { title: newTitle });
    setSessions((prev) => prev.map((s) => (s.id === sessionId ? updated : s)));
  };

  const handleArchiveSession = async (session: ChatSession) => {
    await api.updateAgentSession(session.id, { archived: true });
    setSessions((prev) => {
      const next = prev.filter((s) => s.id !== session.id);
      if (selectedId === session.id) {
        setSelectedId(next[0]?.id || "");
      }
      return next;
    });
  };

  if (!open) {
    return (
      <button
        type="button"
        className="agent-dock-collapsed-handle"
        onClick={onToggleOpen}
        title={t("agent.openPanel")}
        aria-label={t("agent.openPanel")}
      >
        <span className="agent-dock-handle-caret" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor">
            <polygon points="17,4 6,12 17,20" />
          </svg>
        </span>
        {hasActiveThinking && <span className="agent-dock-live-dot" />}
      </button>
    );
  }

  return (
    <aside
      className="agent-dock-panel"
      ref={panelRef}
      style={{ width: `${clampAgentDockWidth(width)}px` }}
      aria-label={t("agent.title")}
    >
      <div
        className="agent-dock-resizer"
        role="separator"
        aria-orientation="vertical"
        onMouseDown={(e) => {
          e.preventDefault();
          dragStateRef.current = {
            startX: e.clientX,
            startWidth: panelRef.current?.getBoundingClientRect().width ?? width,
          };
        }}
      />

      <div className="agent-dock-inner">
        <header className="agent-dock-header">
          <button
            type="button"
            className="agent-dock-collapse-btn"
            onClick={onToggleOpen}
            title={t("agent.closePanel")}
            aria-label={t("agent.closePanel")}
          >
            <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
              <polygon points="7,4 18,12 7,20" />
            </svg>
          </button>
          <div className="agent-dock-title-group">
            <span className="agent-dock-title">{t("agent.title")}</span>
            {activeWorkspace && (
              <span className="agent-dock-workspace-label" title={activeWorkspace.workspaceTitle}>
                {activeWorkspace.workspaceTitle}
              </span>
            )}
          </div>
        </header>

        {!activeWorkspace ? (
          <div className="agent-dock-empty muted">{t("agent.selectWorkspaceFirst")}</div>
        ) : (
          <>
            <SessionCardStrip
              sessions={sessions}
              selectedId={selectedId}
              liveTraces={workspaceTraces}
              sessionStatuses={sessionStatusMap}
              onSelect={setSelectedId}
              onCreateSession={() => void handleCreateSession()}
              onRename={handleRenameSession}
              onArchive={handleArchiveSession}
            />

            <HarnessChatView
              moduleType={activeWorkspace.moduleType}
              workspaceId={activeWorkspace.workspaceId}
              session={selectedSession}
              liveTrace={activeLiveTrace}
              llmProfiles={llmProfiles}
              selectedModelId={defaultModelId}
              onSelectModelId={onChangeDefaultModel}
              selectedEngineId={defaultEngineId}
              onSelectEngineId={onChangeDefaultEngine}
              commandPolicy={commandPolicy}
              onChangeCommandPolicy={onChangeCommandPolicy}
              uiContext={activeWorkspace.uiContext}
              onSessionCreated={(created) => {
                setSessions((prev) => [created, ...prev]);
                setSelectedId(created.id);
              }}
              onSessionUpdated={() => void loadSessions()}
              onWorkspaceMutated={onWorkspaceMutated}
            />
          </>
        )}
      </div>
    </aside>
  );
};
