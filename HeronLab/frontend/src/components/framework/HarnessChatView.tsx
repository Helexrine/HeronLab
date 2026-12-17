import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import { marked } from "marked";
import {
  api,
  type AgentCommandPolicy,
  type AgentPresetGoal,
  type ChatMessage,
  type ChatSession,
  type ChatToolCall,
  type LLMProfile,
  type ReasoningTrace,
} from "../../api";
import { useI18n } from "../../i18n";
import { CustomSelect } from "../CustomSelect";

interface HarnessChatViewProps {
  moduleType: string;
  workspaceId: string;
  session: ChatSession | null;
  liveTrace?: ReasoningTrace | null;
  llmProfiles: LLMProfile[];
  selectedModelId: string;
  onSelectModelId: (id: string) => void;
  commandPolicy: AgentCommandPolicy;
  onChangeCommandPolicy: (p: AgentCommandPolicy) => void;
  onSessionCreated?: (s: ChatSession) => void;
  onSessionUpdated?: () => void;
}

function renderMarkdownWithKatex(raw: string): string {
  const placeholders: string[] = [];
  const stash = (html: string) => {
    const idx = placeholders.length;
    placeholders.push(html);
    return `@@HERON_MATH_${idx}@@`;
  };

  const codeStash: string[] = [];
  let text = raw.replace(/```[\s\S]*?```|`[^`\n]+`/g, (m) => {
    const idx = codeStash.length;
    codeStash.push(m);
    return `@@HERON_CODE_${idx}@@`;
  });

  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) => {
    try {
      return stash(
        `<div class="md-math-block">${katex.renderToString(expr.trim(), {
          displayMode: true,
          throwOnError: false,
        })}</div>`
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  text = text.replace(/(?<!\\)\$([^\n$]+?)(?<!\\)\$/g, (_m, expr: string) => {
    if (!expr.trim()) return _m;
    try {
      return stash(
        katex.renderToString(expr.trim(), {
          displayMode: false,
          throwOnError: false,
        })
      );
    } catch {
      return stash(`<code>${expr}</code>`);
    }
  });

  text = text.replace(/@@HERON_CODE_(\d+)@@/g, (_m, i) => codeStash[Number(i)] || "");
  let html = marked.parse(text, { gfm: true, breaks: true, async: false }) as string;
  html = html.replace(/@@HERON_MATH_(\d+)@@/g, (_m, i) => placeholders[Number(i)] || "");
  return html
    .replace(/<script[\s\S]*?<\/script>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "");
}

function formatToolLabel(tc: ChatToolCall): string {
  const args = tc.arguments || {};
  const candidate =
    args.path ?? args.file ?? args.command ?? args.query ?? args.target ?? args.chapter_no;
  if (typeof candidate === "string" && candidate.trim()) {
    const short = candidate.trim().length > 42 ? `${candidate.trim().slice(0, 39)}...` : candidate.trim();
    return `${tc.name} · ${short}`;
  }
  if (tc.summary && tc.summary.trim()) {
    return `${tc.name} · ${tc.summary.trim()}`;
  }
  return tc.name;
}

const ReasoningBlock: React.FC<{ reasoning: string; isStreaming: boolean }> = ({
  reasoning,
  isStreaming,
}) => {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState<boolean>(isStreaming);
  const wasStreamingRef = useRef<boolean>(isStreaming);

  useEffect(() => {
    if (isStreaming && !wasStreamingRef.current) {
      setExpanded(true);
    } else if (!isStreaming && wasStreamingRef.current) {
      setExpanded(false);
    }
    wasStreamingRef.current = isStreaming;
  }, [isStreaming]);

  if (!reasoning.trim()) return null;

  return (
    <div className={`chat-reasoning-block ${expanded ? "is-expanded" : ""}`}>
      <button
        type="button"
        className="chat-reasoning-toggle"
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="chat-caret">{expanded ? "▾" : "▸"}</span>
        <span>{t("agent.thinking")}</span>
      </button>
      {expanded && <pre className="chat-reasoning-text">{reasoning}</pre>}
    </div>
  );
};

const ToolCallStrip: React.FC<{
  toolCall: ChatToolCall;
  pairedResult?: ChatMessage;
  approvalId?: string;
  onApprove?: (approvalId: string, approved: boolean) => void;
}> = ({ toolCall, pairedResult, approvalId, onApprove }) => {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState<boolean>(false);
  const status = toolCall.status || (pairedResult ? "done" : "pending");
  const output = toolCall.output ?? pairedResult?.content ?? "";
  const isAwaiting = status === "awaiting_approval";

  return (
    <div className={`chat-tool-block status-${status}`}>
      <button
        type="button"
        className="chat-tool-header"
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="chat-caret">{expanded ? "▾" : "▸"}</span>
        <span className="chat-tool-label">{formatToolLabel(toolCall)}</span>
        <span className={`chat-tool-status status-${status}`}>{status}</span>
      </button>

      {isAwaiting && approvalId && onApprove && (
        <div className="chat-approval-bar">
          <span className="chat-approval-hint">{t("agent.awaitingApproval")}</span>
          <div className="chat-approval-actions">
            <button
              type="button"
              className="primary"
              onClick={() => onApprove(approvalId, true)}
            >
              {t("agent.approveCmd")}
            </button>
            <button
              type="button"
              className="danger"
              onClick={() => onApprove(approvalId, false)}
            >
              {t("agent.denyCmd")}
            </button>
          </div>
        </div>
      )}

      {expanded && (
        <div className="chat-tool-body">
          {toolCall.arguments && Object.keys(toolCall.arguments).length > 0 && (
            <pre className="chat-tool-args">{JSON.stringify(toolCall.arguments, null, 2)}</pre>
          )}
          {output && <pre className="chat-tool-output">{output}</pre>}
        </div>
      )}
    </div>
  );
};

const MarkdownContent: React.FC<{ content: string; className?: string }> = ({
  content,
  className = "",
}) => {
  const html = useMemo(() => (content ? renderMarkdownWithKatex(content) : ""), [content]);
  if (!content) return null;
  return (
    <div
      className={`md-prose ${className}`.trim()}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
};

export const HarnessChatView: React.FC<HarnessChatViewProps> = ({
  moduleType,
  workspaceId,
  session,
  liveTrace,
  llmProfiles,
  selectedModelId,
  onSelectModelId,
  commandPolicy,
  onChangeCommandPolicy,
  onSessionCreated,
  onSessionUpdated,
}) => {
  const { t, lang } = useI18n();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [presets, setPresets] = useState<AgentPresetGoal[]>([]);
  const [inputText, setInputText] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [loadingMessages, setLoadingMessages] = useState<boolean>(false);
  const [approvalMap, setApprovalMap] = useState<Record<string, string>>({});
  const abortRef = useRef<AbortController | null>(null);
  const skipNextLoadSessionIdRef = useRef<string>("");
  const scrollEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!moduleType) {
      setPresets([]);
      return;
    }
    let cancelled = false;
    api
      .listAgentPresets(moduleType)
      .then((list) => {
        if (!cancelled) setPresets(list);
      })
      .catch(() => {
        if (!cancelled) setPresets([]);
      });
    return () => {
      cancelled = true;
    };
  }, [moduleType]);

  useEffect(() => {
    if (liveTrace || !session?.id) {
      if (!session?.id) setMessages([]);
      return;
    }
    if (skipNextLoadSessionIdRef.current === session.id) {
      skipNextLoadSessionIdRef.current = "";
      return;
    }
    let cancelled = false;
    setLoadingMessages(true);
    api
      .listAgentMessages(session.id)
      .then((list) => {
        if (!cancelled) setMessages(list);
      })
      .catch(() => {
        if (!cancelled) setMessages([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingMessages(false);
      });
    return () => {
      cancelled = true;
    };
  }, [session?.id, liveTrace]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, liveTrace?.reasoning, liveTrace?.content_preview]);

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

  const effectiveModelId =
    selectedModelId || session?.model_profile_id || llmProfiles[0]?.id || "";

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleApproveCommand = async (approvalId: string, approved: boolean) => {
    if (!session?.id) return;
    try {
      await api.approveAgentCommand(session.id, approvalId, approved);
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

  const sendMessage = async (text: string, presetGoalId?: string) => {
    const trimmed = text.trim();
    if (!trimmed || !workspaceId || !moduleType || isStreaming || liveTrace) return;

    let activeSession = session;
    if (!activeSession) {
      const created = await api.createAgentSession({
        module_type: moduleType,
        workspace_id: workspaceId,
        title: trimmed.slice(0, 36),
        model_profile_id: effectiveModelId,
      });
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

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    if (!presetGoalId) setInputText("");

    const controller = new AbortController();
    abortRef.current = controller;
    setIsStreaming(true);

    try {
      await api.streamAgentChat(
        activeSession.id,
        {
          message: trimmed,
          model_profile_id: effectiveModelId,
          command_policy: commandPolicy,
          ...(presetGoalId ? { preset_goal_id: presetGoalId } : {}),
        },
        (ev) => {
          if (ev.type === "message_start" && ev.message_id) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, id: ev.message_id || m.id } : m
              )
            );
            return;
          }
          if (ev.type === "reasoning_delta" && ev.delta) {
            setMessages((prev) =>
              prev.map((m) =>
                m.status === "streaming" && m.role === "assistant"
                  ? { ...m, reasoning: `${m.reasoning}${ev.delta}` }
                  : m
              )
            );
            return;
          }
          if (ev.type === "content_delta" && ev.delta) {
            setMessages((prev) =>
              prev.map((m) =>
                m.status === "streaming" && m.role === "assistant"
                  ? { ...m, content: `${m.content}${ev.delta}` }
                  : m
              )
            );
            return;
          }
          if (ev.type === "tool_call" && ev.tool_call) {
            const tc = ev.tool_call;
            setMessages((prev) =>
              prev.map((m) => {
                if (m.status !== "streaming" || m.role !== "assistant") return m;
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
          if (ev.type === "command_approval_required") {
            const approvalId = ev.approval_id || ev.tool_call?.id || "";
            const callId = ev.tool_call?.id || approvalId;
            if (approvalId && callId) {
              setApprovalMap((prev) => ({ ...prev, [callId]: approvalId }));
            }
            setMessages((prev) =>
              prev.map((m) => {
                if (m.status !== "streaming" || m.role !== "assistant") return m;
                const exists = m.tool_calls.some((item) => item.id === callId);
                const nextTc: ChatToolCall = ev.tool_call || {
                  id: callId,
                  name: "run_command",
                  arguments: { command: ev.command || "", cwd: ev.cwd || "" },
                  status: "awaiting_approval",
                };
                return {
                  ...m,
                  tool_calls: exists
                    ? m.tool_calls.map((item) =>
                        item.id === callId ? { ...item, ...nextTc, status: "awaiting_approval" } : item
                      )
                    : [...m.tool_calls, { ...nextTc, status: "awaiting_approval" }],
                };
              })
            );
            return;
          }
          if (ev.type === "done") {
            setMessages((prev) =>
              prev.map((m) =>
                m.status === "streaming" && m.role === "assistant" ? { ...m, status: "done" } : m
              )
            );
            onSessionUpdated?.();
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
        },
        controller.signal
      );

      if (activeSession?.id) {
        const refreshed = await api.listAgentMessages(activeSession.id);
        setMessages(refreshed);
        onSessionUpdated?.();
      }
    } catch (err: unknown) {
      if ((err as { name?: string })?.name === "AbortError") {
        setMessages((prev) =>
          prev.map((m) =>
            m.status === "streaming" && m.role === "assistant" ? { ...m, status: "done" } : m
          )
        );
      } else {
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
      setIsStreaming(false);
      abortRef.current = null;
    }
  };

  return (
    <div className="harness-chat-view">
      <div className="harness-topbar">
        <div className="harness-controls-row">
          <div className="harness-control-group">
            <span className="harness-control-label">{t("agent.modelLabel")}</span>
            <CustomSelect
              compact
              className="harness-select"
              value={effectiveModelId}
              disabled={llmProfiles.length === 0 || isStreaming}
              placeholder={t("agent.noModel")}
              ariaLabel={t("agent.modelLabel")}
              options={
                llmProfiles.length === 0
                  ? [{ value: "", label: t("agent.noModel"), disabled: true }]
                  : llmProfiles.map((p) => ({
                      value: p.id,
                      label: `${p.name} (${p.model})`,
                    }))
              }
              onChange={(val) => onSelectModelId(val)}
            />
          </div>

          <CustomSelect
            compact
            className="harness-select harness-select--policy"
            value={commandPolicy}
            disabled={isStreaming}
            ariaLabel={t("agent.cmdPolicy.ask")}
            options={[
              { value: "ask", label: t("agent.cmdPolicy.ask") },
              { value: "auto", label: t("agent.cmdPolicy.auto") },
              { value: "disabled", label: t("agent.cmdPolicy.disabled") },
            ]}
            onChange={(val) => onChangeCommandPolicy(val as AgentCommandPolicy)}
          />
        </div>

        {presets.length > 0 && !liveTrace && (
          <div className="harness-presets-row" aria-label={t("agent.presets")}>
            {presets.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="harness-preset-chip"
                disabled={isStreaming || !workspaceId || llmProfiles.length === 0}
                onClick={() => void sendMessage(preset.prompt, preset.id)}
                title={preset.prompt}
              >
                {lang === "zh" ? preset.label_zh : preset.label_en}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="harness-messages">
        {liveTrace ? (
          <div className="harness-live-trace">
            <div className="harness-live-trace-header">
              <span className="harness-live-trace-title">{liveTrace.label}</span>
              <span className={`reasoning-status-badge status-${liveTrace.status}`}>
                {t(`reasoning.status.${liveTrace.status}` as const)}
              </span>
            </div>
            <div className="harness-live-trace-meta">
              {liveTrace.profile_name} · {liveTrace.model}
            </div>
            {liveTrace.reasoning ? (
              <pre className="chat-reasoning-text">{liveTrace.reasoning}</pre>
            ) : (
              <div className="muted">{t("reasoning.waiting")}</div>
            )}
            {liveTrace.content_preview && (
              <div className="harness-live-trace-preview">
                <div className="harness-live-trace-preview-label">
                  {t("reasoning.outputPreview")}
                </div>
                <MarkdownContent content={liveTrace.content_preview} className="chat-output-text" />
              </div>
            )}
            {liveTrace.error && <div className="chat-error-text">{liveTrace.error}</div>}
          </div>
        ) : loadingMessages ? (
          <div className="harness-empty muted">{t("common.loading")}</div>
        ) : messages.length === 0 ? (
          <div className="harness-empty muted">{t("agent.emptyMessages")}</div>
        ) : (
          messages.map((msg) => {
            if (msg.role === "tool") return null;

            if (msg.role === "user") {
              return (
                <div key={msg.id} className="chat-msg chat-msg--user">
                  <div className="chat-user-bubble">{msg.content}</div>
                </div>
              );
            }

            if (msg.role === "system_event") {
              return (
                <div key={msg.id} className="chat-msg chat-msg--system">
                  <span className="muted">{msg.content}</span>
                </div>
              );
            }

            const msgStreaming = msg.status === "streaming";
            return (
              <div key={msg.id} className="chat-msg chat-msg--assistant">
                <ReasoningBlock reasoning={msg.reasoning || ""} isStreaming={msgStreaming} />
                {(msg.tool_calls || []).length > 0 && (
                  <div className="chat-tool-list">
                    {msg.tool_calls.map((tc) => (
                      <ToolCallStrip
                        key={tc.id}
                        toolCall={tc}
                        pairedResult={toolResultByCallId.get(tc.id)}
                        approvalId={approvalMap[tc.id] || tc.id}
                        onApprove={handleApproveCommand}
                      />
                    ))}
                  </div>
                )}
                {msg.content && (
                  <MarkdownContent content={msg.content} className="chat-output-text" />
                )}
                {msg.error && <div className="chat-error-text">{msg.error}</div>}
              </div>
            );
          })
        )}
        <div ref={scrollEndRef} />
      </div>

      {!liveTrace && (
        <div className="harness-composer">
          <textarea
            className="harness-input"
            rows={2}
            value={inputText}
            disabled={!workspaceId || llmProfiles.length === 0}
            placeholder={t("agent.inputPlaceholder")}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void sendMessage(inputText);
              }
            }}
          />
          {isStreaming ? (
            <button type="button" className="harness-stop-btn danger" onClick={handleStop}>
              {t("agent.stop")}
            </button>
          ) : (
            <button
              type="button"
              className="harness-send-btn primary"
              disabled={!inputText.trim() || !workspaceId || llmProfiles.length === 0}
              onClick={() => void sendMessage(inputText)}
            >
              {t("agent.send")}
            </button>
          )}
        </div>
      )}
    </div>
  );
};
