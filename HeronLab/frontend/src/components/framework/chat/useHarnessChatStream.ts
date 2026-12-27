import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type AgentCommandPolicy,
  type AgentStreamEvent,
  type ChatMessage,
  type ChatSession,
  type ChatToolCall,
  type ReasoningTrace,
} from "../../../api";
import {
  aggregateMessagesUsage,
  buildTurnUsageByMessageId,
  computeCacheHitRate,
  isStepLimitMessage,
  type ApprovalMeta,
} from "./chatFormatters";

interface UseHarnessChatStreamOptions {
  moduleType: string;
  workspaceId: string;
  session: ChatSession | null;
  liveTrace?: ReasoningTrace | null;
  effectiveModelId: string;
  engineId: string;
  chatEffort: ChatSession["reasoning_effort"];
  commandPolicy: AgentCommandPolicy;
  uiContext?: Record<string, unknown>;
  onSessionCreated?: (s: ChatSession) => void;
  onSessionUpdated?: () => void;
  onWorkspaceMutated?: (moduleType: string, workspaceId: string) => void;
  onEffortReset?: () => void;
  onBeforeSendScroll?: () => void;
}

/** Manages loading, live SSE streaming/resuming, tool approvals, and usage aggregation for one chat. */
export function useHarnessChatStream({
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
  onEffortReset,
  onBeforeSendScroll,
}: UseHarnessChatStreamOptions) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [loadingMessages, setLoadingMessages] = useState<boolean>(false);
  const [approvalMap, setApprovalMap] = useState<Record<string, string>>({});
  const [approvalMetaMap, setApprovalMetaMap] = useState<Record<string, ApprovalMeta>>({});
  const [stepLimitSessionId, setStepLimitSessionId] = useState<string>("");

  const abortRef = useRef<AbortController | null>(null);
  const activeSessionIdRef = useRef<string>(session?.id || "");
  const skipNextLoadSessionIdRef = useRef<string>("");
  const onWorkspaceMutatedRef = useRef(onWorkspaceMutated);
  const onSessionUpdatedRef = useRef(onSessionUpdated);
  onWorkspaceMutatedRef.current = onWorkspaceMutated;
  onSessionUpdatedRef.current = onSessionUpdated;
  activeSessionIdRef.current = session?.id || "";

  const applyStreamEvent = (
    targetSessionId: string,
    ev: AgentStreamEvent,
    assistantPlaceholderId?: string
  ) => {
    // Strictly isolate events per session so switching sessions never leaks deltas.
    if (activeSessionIdRef.current !== targetSessionId) return;

    if (ev.type === "workspace_mutated") {
      onWorkspaceMutatedRef.current?.(
        ev.module_type || moduleType,
        ev.workspace_id || workspaceId
      );
      return;
    }

    if (ev.type === "message_start" && ev.message_id) {
      const startedMessageId = ev.message_id;
      setMessages((prev) => {
        if (prev.some((m) => m.id === startedMessageId)) return prev;
        let replacedPlaceholder = false;
        const renamed = prev.map((m) => {
          if (
            assistantPlaceholderId &&
            !replacedPlaceholder &&
            m.id === assistantPlaceholderId
          ) {
            replacedPlaceholder = true;
            return { ...m, id: startedMessageId };
          }
          return m;
        });
        if (replacedPlaceholder) return renamed;
        const nextMessage: ChatMessage = {
          id: startedMessageId,
          session_id: targetSessionId,
          role: "assistant",
          content: "",
          reasoning: "",
          tool_calls: [],
          status: "streaming",
          created_at: new Date().toISOString(),
        };
        return [
          ...renamed.map((m) =>
            m.role === "assistant" && m.status === "streaming" ? { ...m, status: "done" } : m
          ),
          nextMessage,
        ];
      });
      return;
    }
    if (ev.type === "reasoning_delta" && ev.delta) {
      const delta = ev.delta;
      setMessages((prev) =>
        prev.map((m) => {
          if (m.role !== "assistant") return m;
          if (ev.message_id ? m.id === ev.message_id : m.status === "streaming") {
            return { ...m, reasoning: `${m.reasoning}${delta}` };
          }
          return m;
        })
      );
      return;
    }
    if (ev.type === "content_delta" && ev.delta) {
      const delta = ev.delta;
      setMessages((prev) =>
        prev.map((m) => {
          if (m.role !== "assistant") return m;
          if (ev.message_id ? m.id === ev.message_id : m.status === "streaming") {
            return { ...m, content: `${m.content}${delta}` };
          }
          return m;
        })
      );
      return;
    }
    if (ev.type === "usage" && ev.usage) {
      const eventUsage = ev.usage;
      setMessages((prev) => {
        if (ev.message_id) {
          return prev.map((m) => (m.id === ev.message_id ? { ...m, usage: eventUsage } : m));
        }
        for (let i = prev.length - 1; i >= 0; i -= 1) {
          if (prev[i].role === "assistant") {
            const next = [...prev];
            next[i] = { ...next[i], usage: eventUsage };
            return next;
          }
        }
        return prev;
      });
      return;
    }
    if (ev.type === "tool_call" && ev.tool_call) {
      const tc = ev.tool_call;
      setMessages((prev) =>
        prev.map((m) => {
          if (m.role !== "assistant") return m;
          const matches = ev.message_id ? m.id === ev.message_id : m.status === "streaming";
          if (!matches) return m;
          const exists = m.tool_calls.some((item) => item.id === tc.id);
          return {
            ...m,
            tool_calls: exists
              ? m.tool_calls.map((item) => (item.id === tc.id ? { ...item, ...tc } : item))
              : [...m.tool_calls, tc],
          };
        })
      );
      return;
    }
    if (ev.type === "tool_result" && ev.tool_call) {
      const tc = ev.tool_call;
      setMessages((prev) =>
        prev.map((m) => {
          if (m.role !== "assistant") return m;
          return {
            ...m,
            tool_calls: m.tool_calls.map((item) =>
              item.id === tc.id ? { ...item, ...tc } : item
            ),
          };
        })
      );
      return;
    }
    if (ev.type === "command_approval_required" || ev.type === "tool_approval_required") {
      const approvalId = ev.approval_id || ev.tool_call?.id || "";
      const callId = ev.tool_call?.id || approvalId;
      const toolName =
        ev.tool_name ||
        ev.tool_call?.name ||
        (ev.type === "command_approval_required" ? "run_command" : "tool");
      if (approvalId && callId) {
        setApprovalMap((prev) => ({ ...prev, [callId]: approvalId }));
        setApprovalMetaMap((prev) => ({
          ...prev,
          [callId]: {
            approvalId,
            toolName,
            title: ev.title,
            summary: ev.summary || ev.command,
            details: ev.details,
            riskLevel: ev.risk_level || "normal",
            warnings: ev.warnings || [],
            operations: ev.operations || [],
            diffs: ev.diffs || [],
            command: ev.command,
            cwd: ev.cwd,
          },
        }));
      }
      setMessages((prev) => {
        const targetIdx = (() => {
          if (ev.message_id) {
            const idx = prev.findIndex((m) => m.id === ev.message_id);
            if (idx !== -1) return idx;
          }
          for (let i = prev.length - 1; i >= 0; i -= 1) {
            if (prev[i].role === "assistant") return i;
          }
          return -1;
        })();
        if (targetIdx === -1) return prev;
        const nextTc: ChatToolCall = ev.tool_call || {
          id: callId,
          name: toolName,
          arguments:
            ev.details || (ev.command ? { command: ev.command, cwd: ev.cwd || "" } : {}),
          status: "awaiting_approval",
        };
        const targetMsg = prev[targetIdx];
        const exists = targetMsg.tool_calls.some((item) => item.id === callId);
        const updatedMsg: ChatMessage = {
          ...targetMsg,
          tool_calls: exists
            ? targetMsg.tool_calls.map((item) =>
                item.id === callId ? { ...item, ...nextTc, status: "awaiting_approval" } : item
              )
            : [...targetMsg.tool_calls, { ...nextTc, status: "awaiting_approval" }],
        };
        const next = [...prev];
        next[targetIdx] = updatedMsg;
        return next;
      });
      return;
    }
    if (ev.type === "done") {
      setMessages((prev) =>
        prev.map((m) =>
          m.status === "streaming" && m.role === "assistant" ? { ...m, status: "done" } : m
        )
      );
      if (ev.step_limit_reached) {
        setStepLimitSessionId(targetSessionId);
      } else {
        setStepLimitSessionId((prev) => (prev === targetSessionId ? "" : prev));
      }
      onSessionUpdatedRef.current?.();
      return;
    }
    if (ev.type === "error") {
      setMessages((prev) =>
        prev.map((m) =>
          m.status === "streaming" && m.role === "assistant"
            ? { ...m, status: "error", error: ev.error || "Unknown error" }
            : m
        )
      );
    }
  };

  useEffect(() => {
    // The first message just created this session and is already streaming into it.
    if (session?.id && skipNextLoadSessionIdRef.current === session.id) {
      skipNextLoadSessionIdRef.current = "";
      return;
    }
    // Switching session or unmounting only aborts local fetch reader; NEVER calls /cancel.
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);

    if (liveTrace || !session?.id) {
      if (!session?.id) setMessages([]);
      return;
    }
    const targetSessionId = session.id;
    activeSessionIdRef.current = targetSessionId;

    let cancelled = false;
    setLoadingMessages(true);
    setApprovalMap({});
    setApprovalMetaMap({});

    Promise.all([
      api.listAgentMessages(targetSessionId),
      api.listActiveAgentRuns().catch(() => []),
    ])
      .then(async ([list, activeRuns]) => {
        if (cancelled || activeSessionIdRef.current !== targetSessionId) return;
        const activeRun = activeRuns.find(
          (r) =>
            r.session_id === targetSessionId &&
            (r.status === "running" || r.status === "waiting_approval")
        );
        if (!activeRun) {
          setMessages(list);
          setLoadingMessages(false);
          return;
        }

        // Seed history up through the last user message and replay the active run from seq=0
        // so live deltas and approval cards resume cleanly without duplication.
        let lastUserIdx = -1;
        for (let i = list.length - 1; i >= 0; i -= 1) {
          if (list[i].role === "user") {
            lastUserIdx = i;
            break;
          }
        }
        const baseHistory = lastUserIdx >= 0 ? list.slice(0, lastUserIdx + 1) : list;
        setMessages(baseHistory);
        if (activeRun.pending_approval?.approval_id) {
          const pa = activeRun.pending_approval;
          const callId = pa.tool_call?.id || pa.approval_id;
          setApprovalMap({ [callId]: pa.approval_id });
          setApprovalMetaMap({
            [callId]: {
              approvalId: pa.approval_id,
              toolName: pa.tool_name || "tool",
              title: pa.title,
              summary: pa.summary || pa.command,
              details: pa.details,
              riskLevel: pa.risk_level || "normal",
              warnings: pa.warnings || [],
              operations: pa.operations || [],
              diffs: pa.diffs || [],
              command: pa.command,
              cwd: pa.cwd,
            },
          });
        }
        setLoadingMessages(false);

        const controller = new AbortController();
        abortRef.current = controller;
        setIsStreaming(true);
        try {
          await api.resumeAgentStream(
            targetSessionId,
            0,
            (ev) => applyStreamEvent(targetSessionId, ev),
            controller.signal
          );
          if (!cancelled && activeSessionIdRef.current === targetSessionId) {
            const refreshed = await api.listAgentMessages(targetSessionId);
            if (!cancelled && activeSessionIdRef.current === targetSessionId) {
              setMessages(refreshed);
              onSessionUpdatedRef.current?.();
            }
          }
        } catch (err: unknown) {
          if ((err as { name?: string })?.name !== "AbortError" && !cancelled) {
            const refreshed = await api.listAgentMessages(targetSessionId).catch(() => null);
            if (refreshed && !cancelled && activeSessionIdRef.current === targetSessionId) {
              setMessages(refreshed);
            }
          }
        } finally {
          if (!cancelled && activeSessionIdRef.current === targetSessionId) {
            setIsStreaming(false);
            abortRef.current = null;
          }
        }
      })
      .catch(() => {
        if (!cancelled && activeSessionIdRef.current === targetSessionId) {
          setMessages([]);
          setLoadingMessages(false);
        }
      });

    return () => {
      cancelled = true;
      abortRef.current?.abort();
      abortRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.id, liveTrace]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const toolResultByCallId = useMemo(() => {
    const map = new Map<string, ChatMessage>();
    for (const msg of messages) {
      if (msg.role === "tool" && msg.tool_call_id) {
        map.set(msg.tool_call_id, msg);
      }
    }
    return map;
  }, [messages]);

  const turnUsageByMsgId = useMemo(() => buildTurnUsageByMessageId(messages), [messages]);
  const sessionUsage = useMemo(() => aggregateMessagesUsage(messages), [messages]);
  const cacheHitRate = useMemo(() => computeCacheHitRate(sessionUsage), [sessionUsage]);

  const isStepLimitPaused = useMemo(() => {
    if (!session?.id || isStreaming || liveTrace) return false;
    if (stepLimitSessionId === session.id) return true;
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const m = messages[i];
      if (m.role === "tool") continue;
      if (m.role === "assistant") return isStepLimitMessage(m.content);
      return false;
    }
    return false;
  }, [session?.id, isStreaming, liveTrace, stepLimitSessionId, messages]);

  const handleStop = () => {
    const sid = activeSessionIdRef.current;
    abortRef.current?.abort();
    if (sid) {
      void api.cancelAgentRun(sid).catch(() => {
        // ignore cancel failure if run already completed
      });
    }
  };

  const handleApproveCommand = async (
    approvalId: string,
    approved: boolean,
    reason?: string
  ) => {
    if (!session?.id) return;
    try {
      await api.approveAgentCommand(session.id, approvalId, approved, reason);
      setMessages((prev) =>
        prev.map((m) => ({
          ...m,
          tool_calls: (m.tool_calls || []).map((tc) => {
            const matchedId = approvalMap[tc.id] || tc.id;
            if (matchedId === approvalId || tc.id === approvalId) {
              return { ...tc, status: approved ? "running" : "denied" };
            }
            return tc;
          }),
        }))
      );
    } catch {
      // ignore approval failure; stream will report if any
    }
  };

  const sendMessage = async (
    text: string,
    options?: { presetGoalId?: string; onClearInput?: () => void }
  ) => {
    const trimmed = text.trim();
    if (!trimmed || !workspaceId || !moduleType || isStreaming || liveTrace) return;

    let activeSession = session;
    if (!activeSession) {
      const created = await api.createAgentSession({
        module_type: moduleType,
        workspace_id: workspaceId,
        title: trimmed.slice(0, 36),
        model_profile_id: effectiveModelId,
        engine_id: engineId,
        reasoning_effort: chatEffort,
      });
      onEffortReset?.();
      skipNextLoadSessionIdRef.current = created.id;
      activeSession = created;
      onSessionCreated?.(created);
    }

    const nowIso = new Date().toISOString();
    const userMsgId = `local-user-${Date.now()}`;
    const assistantMsgId = `local-asst-${Date.now()}`;

    const userMsg: ChatMessage = {
      id: userMsgId,
      session_id: activeSession.id,
      role: "user",
      content: trimmed,
      reasoning: "",
      tool_calls: [],
      status: "done",
      created_at: nowIso,
    };
    const assistantPlaceholder: ChatMessage = {
      id: assistantMsgId,
      session_id: activeSession.id,
      role: "assistant",
      content: "",
      reasoning: "",
      tool_calls: [],
      status: "streaming",
      created_at: nowIso,
    };

    const targetSessionId = activeSession.id;
    activeSessionIdRef.current = targetSessionId;
    setStepLimitSessionId((prev) => (prev === targetSessionId ? "" : prev));

    onBeforeSendScroll?.();
    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    if (!options?.presetGoalId) options?.onClearInput?.();

    const controller = new AbortController();
    abortRef.current = controller;
    setIsStreaming(true);

    try {
      await api.streamAgentChat(
        targetSessionId,
        {
          message: trimmed,
          model_profile_id: effectiveModelId,
          command_policy: commandPolicy,
          ...(options?.presetGoalId ? { preset_goal_id: options.presetGoalId } : {}),
          ...(uiContext ? { ui_context: uiContext } : {}),
        },
        (ev) => applyStreamEvent(targetSessionId, ev, assistantMsgId),
        controller.signal
      );

      if (activeSessionIdRef.current === targetSessionId) {
        const refreshed = await api.listAgentMessages(targetSessionId);
        if (activeSessionIdRef.current === targetSessionId) {
          setMessages(refreshed);
          onSessionUpdated?.();
        }
      }
    } catch (err: unknown) {
      if ((err as { name?: string })?.name === "AbortError") {
        if (activeSessionIdRef.current === targetSessionId) {
          setMessages((prev) =>
            prev.map((m) =>
              m.status === "streaming" && m.role === "assistant" ? { ...m, status: "done" } : m
            )
          );
        }
      } else if (activeSessionIdRef.current === targetSessionId) {
        const errMsg = err instanceof Error ? err.message : String(err);
        setMessages((prev) =>
          prev.map((m) =>
            m.status === "streaming" && m.role === "assistant"
              ? { ...m, status: "error", error: errMsg }
              : m
          )
        );
      }
    } finally {
      if (activeSessionIdRef.current === targetSessionId) {
        setIsStreaming(false);
        abortRef.current = null;
      }
    }
  };

  return {
    messages,
    isStreaming,
    loadingMessages,
    approvalMap,
    approvalMetaMap,
    toolResultByCallId,
    turnUsageByMsgId,
    sessionUsage,
    cacheHitRate,
    isStepLimitPaused,
    handleStop,
    handleApproveCommand,
    sendMessage,
  };
}
