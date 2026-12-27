import React, { useEffect, useState } from "react";
import {
  api,
  type AgentCommandPolicy,
  type ChatEngineStatus,
  type ChatSession,
  type LLMProfile,
  type ReasoningTrace,
} from "../../api";
import { useI18n } from "../../i18n";
import { getModuleSupportedEngines, resolveEffectiveEngineId } from "../../moduleRegistry";
import { API_ENGINE_ID, engineName } from "./EngineOptions";
import { ChatComposer } from "./chat/ChatComposer";
import { ChatMessageList } from "./chat/ChatMessageList";
import { useHarnessChatStream } from "./chat/useHarnessChatStream";

const AI_TOOLS_CHANGED_EVENT = "heron:ai-tools-changed";

interface HarnessChatViewProps {
  moduleType: string;
  workspaceId: string;
  session: ChatSession | null;
  liveTrace?: ReasoningTrace | null;
  llmProfiles: LLMProfile[];
  selectedModelId: string;
  onSelectModelId: (id: string) => void;
  selectedEngineId: string;
  onSelectEngineId: (id: string) => void;
  commandPolicy: AgentCommandPolicy;
  onChangeCommandPolicy: (p: AgentCommandPolicy) => void;
  uiContext?: Record<string, unknown>;
  onSessionCreated?: (s: ChatSession) => void;
  onSessionUpdated?: () => void;
  onWorkspaceMutated?: (moduleType: string, workspaceId: string) => void;
}

export const HarnessChatView: React.FC<HarnessChatViewProps> = ({
  moduleType,
  workspaceId,
  session,
  liveTrace,
  llmProfiles,
  selectedModelId,
  onSelectModelId,
  selectedEngineId,
  onSelectEngineId,
  commandPolicy,
  onChangeCommandPolicy: _onChangeCommandPolicy,
  uiContext,
  onSessionCreated,
  onSessionUpdated,
  onWorkspaceMutated,
}) => {
  const { t } = useI18n();
  const [inputText, setInputText] = useState<string>("");
  const [scrollSignal, setScrollSignal] = useState<number>(0);
  // The latest pick, shown before the session list is reloaded; "" is the chat not yet created.
  const [effortPick, setEffortPick] = useState<{
    sessionId: string;
    effort: ChatSession["reasoning_effort"];
  } | null>(null);
  const [engines, setEngines] = useState<ChatEngineStatus[] | null>(null);
  const [moduleCommandPolicy, setModuleCommandPolicy] = useState<AgentCommandPolicy | null>(null);

  useEffect(() => {
    let cancelled = false;
    setModuleCommandPolicy(null);
    if (!moduleType) return;
    const loadPolicy = () => {
      api
        .getModuleAiTools(moduleType, commandPolicy)
        .then((res) => {
          if (!cancelled && res.effective_command_policy) {
            setModuleCommandPolicy(res.effective_command_policy);
          }
        })
        .catch(() => {
          // keep fallback commandPolicy until reachable
        });
    };
    loadPolicy();
    const onChanged = (ev: Event) => {
      const detail = (ev as CustomEvent<{ moduleId?: string }>).detail;
      if (!detail || detail.moduleId === moduleType) {
        loadPolicy();
      }
    };
    window.addEventListener(AI_TOOLS_CHANGED_EVENT, onChanged);
    return () => {
      cancelled = true;
      window.removeEventListener(AI_TOOLS_CHANGED_EVENT, onChanged);
    };
  }, [moduleType, commandPolicy]);

  const effectiveCommandPolicy: AgentCommandPolicy = moduleCommandPolicy ?? commandPolicy;

  const handleChangeModuleCommandPolicy = (nextPolicy: AgentCommandPolicy) => {
    setModuleCommandPolicy(nextPolicy);
    if (!moduleType) return;
    const updateBody =
      nextPolicy === "disabled"
        ? { kind: "agent" as const, name: "run_command", enabled: false }
        : { kind: "agent" as const, name: "run_command", enabled: true, policy: nextPolicy };
    api
      .updateModuleAiTool(moduleType, updateBody, commandPolicy)
      .then((res) => {
        if (res.effective_command_policy) {
          setModuleCommandPolicy(res.effective_command_policy);
        }
        window.dispatchEvent(
          new CustomEvent(AI_TOOLS_CHANGED_EVENT, { detail: { moduleId: moduleType } })
        );
      })
      .catch(() => {
        // leave optimistic selection visible; next reload reconciles with backend
      });
  };

  const effectiveModelId =
    selectedModelId || session?.model_profile_id || llmProfiles[0]?.id || "";
  const effectiveProfile = llmProfiles.find((p) => p.id === effectiveModelId) || null;

  const supportedEngines = getModuleSupportedEngines(moduleType);
  const engineId = resolveEffectiveEngineId(moduleType, session?.engine_id || selectedEngineId);
  const usesApi = engineId === API_ENGINE_ID;
  const engineLabel = usesApi
    ? effectiveProfile?.name || t("agent.noModel")
    : [engineName(engineId, engines), session?.engine_model?.replace(/^claude-/, "")]
        .filter(Boolean)
        .join(" · ");
  const canChat = Boolean(workspaceId) && (!usesApi || llmProfiles.length > 0);

  const engine = engines?.find((e) => e.id === engineId);
  const efforts = (usesApi ? effectiveProfile?.efforts : engine?.efforts) ?? [];
  const defaultEffort =
    (usesApi ? effectiveProfile?.reasoning_effort : engine?.settings.effort) || "";
  const chosenEffort =
    effortPick?.sessionId === (session?.id ?? "")
      ? effortPick.effort
      : session?.reasoning_effort || "";
  // A level chosen for another model may not exist here; the backend then uses the default too.
  const chatEffort = chosenEffort && efforts.includes(chosenEffort) ? chosenEffort : "";

  const stream = useHarnessChatStream({
    moduleType,
    workspaceId,
    session,
    liveTrace,
    effectiveModelId,
    engineId,
    chatEffort,
    commandPolicy,
    uiContext,
    onSessionCreated,
    onSessionUpdated,
    onWorkspaceMutated,
    onEffortReset: () => setEffortPick(null),
    onBeforeSendScroll: () => setScrollSignal((n) => n + 1),
  });

  const loadEngines = () => {
    api
      .listChatEngines()
      .then(setEngines)
      .catch(() => {
        // The model menu checks again and shows the problem.
      });
  };

  useEffect(() => {
    if (!usesApi) loadEngines();
  }, [usesApi]);

  const handleSelectEffort = async (effort: ChatSession["reasoning_effort"]) => {
    setEffortPick({ sessionId: session?.id ?? "", effort });
    if (!session) return;
    try {
      await api.updateAgentSession(session.id, { reasoning_effort: effort });
      onSessionUpdated?.();
    } catch {
      setEffortPick(null);
    }
  };

  const handleCheckEngines = () => {
    // Don't show an outdated problem, e.g. right after signing in.
    setEngines((prev) => (prev?.every((e) => e.state === "ready") ? prev : null));
    api
      .checkChatEngines()
      .then(setEngines)
      .catch(() => setEngines([]));
  };

  const handleSelectEngine = async (nextEngineId: string) => {
    if (supportedEngines && !supportedEngines.includes(nextEngineId)) return;
    if (nextEngineId !== engineId) setEffortPick(null);
    onSelectEngineId(nextEngineId);
    if (!session || session.engine_id === nextEngineId) return;
    // A started conversation keeps its engine, so switching opens a new one.
    if (stream.messages.length === 0) {
      await api.updateAgentSession(session.id, { engine_id: nextEngineId });
      onSessionUpdated?.();
    } else {
      const created = await api.createAgentSession({
        module_type: moduleType,
        workspace_id: workspaceId,
        model_profile_id: effectiveModelId,
        engine_id: nextEngineId,
      });
      onSessionCreated?.(created);
    }
  };

  return (
    <div className="harness-chat-view">
      <ChatMessageList
        sessionId={session?.id}
        moduleType={moduleType}
        workspaceId={workspaceId}
        liveTrace={liveTrace}
        loadingMessages={stream.loadingMessages}
        isStreaming={stream.isStreaming}
        messages={stream.messages}
        toolResultByCallId={stream.toolResultByCallId}
        turnUsageByMsgId={stream.turnUsageByMsgId}
        approvalMap={stream.approvalMap}
        approvalMetaMap={stream.approvalMetaMap}
        isStepLimitPaused={stream.isStepLimitPaused}
        scrollSignal={scrollSignal}
        onApproveCommand={stream.handleApproveCommand}
        onWorkspaceMutated={onWorkspaceMutated}
        onContinue={() => void stream.sendMessage("继续")}
      />

      {session?.kind === "pipeline_trace" ? (
        <div className="harness-readonly-note muted">{t("sessions.traceNotice")}</div>
      ) : (
        !liveTrace && (
          <ChatComposer
            inputText={inputText}
            onChangeInput={setInputText}
            canChat={canChat}
            isStreaming={stream.isStreaming}
            loadingMessages={stream.loadingMessages}
            hasMessages={stream.messages.length > 0}
            llmProfiles={llmProfiles}
            effectiveModelId={effectiveModelId}
            effectiveProfile={effectiveProfile}
            engineId={engineId}
            engineLabel={engineLabel}
            usesApi={usesApi}
            supportedEngines={supportedEngines}
            engines={engines}
            efforts={efforts}
            chatEffort={chatEffort}
            defaultEffort={defaultEffort}
            commandPolicy={effectiveCommandPolicy}
            sessionUsage={stream.sessionUsage}
            cacheHitRate={stream.cacheHitRate}
            onSelectModelId={onSelectModelId}
            onSelectEngine={handleSelectEngine}
            onSelectEffort={handleSelectEffort}
            onCheckEngines={handleCheckEngines}
            onRefreshEnginesIfNeeded={() => {
              // The default may have been changed in the settings meanwhile.
              if (!usesApi) loadEngines();
            }}
            onChangeCommandPolicy={handleChangeModuleCommandPolicy}
            onSend={() =>
              void stream.sendMessage(inputText, {
                onClearInput: () => setInputText(""),
              })
            }
            onStop={stream.handleStop}
          />
        )
      )}
    </div>
  );
};
