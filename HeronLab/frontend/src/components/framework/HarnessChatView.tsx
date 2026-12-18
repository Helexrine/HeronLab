import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import { marked } from "marked";
import {
  api,
  type AgentCommandPolicy,
  type ChatMessage,
  type ChatSession,
  type ChatToolCall,
  type LLMProfile,
  type ReasoningTrace,
} from "../../api";
import { useI18n } from "../../i18n";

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

const PolicyIcon: React.FC<{ policy: AgentCommandPolicy }> = ({ policy }) => {
  if (policy === "auto") {
    return (
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <path d="M9 1.5L3.5 9H8l-1 5.5L12.5 7H8l1-5.5z" strokeLinejoin="round" />
      </svg>
    );
  }
  if (policy === "disabled") {
    return (
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <circle cx="8" cy="8" r="5.5" />
        <line x1="4.2" y1="4.2" x2="11.8" y2="11.8" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M8 1.8l5 2v4c0 3.2-2.1 5.3-5 6.4-2.9-1.1-5-3.2-5-6.4v-4l5-2z" strokeLinejoin="round" />
      <path d="M8 5.2v3.3M8 10.6v.2" strokeLinecap="round" />
    </svg>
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
  const [inputText, setInputText] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [loadingMessages, setLoadingMessages] = useState<boolean>(false);
  const [approvalMap, setApprovalMap] = useState<Record<string, string>>({});
  const [composerHeight, setComposerHeight] = useState<number>(84);
  const [modelMenuOpen, setModelMenuOpen] = useState<boolean>(false);
  const [policyMenuOpen, setPolicyMenuOpen] = useState<boolean>(false);
  const [tokenMenuOpen, setTokenMenuOpen] = useState<boolean>(false);
  const abortRef = useRef<AbortController | null>(null);
  const skipNextLoadSessionIdRef = useRef<string>("");
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const modelMenuRef = useRef<HTMLDivElement | null>(null);
  const policyMenuRef = useRef<HTMLDivElement | null>(null);
  const tokenMenuRef = useRef<HTMLDivElement | null>(null);
  const composerDragRef = useRef<{ startY: number; startH: number } | null>(null);

  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (modelMenuOpen && modelMenuRef.current && !modelMenuRef.current.contains(target)) {
        setModelMenuOpen(false);
      }
      if (policyMenuOpen && policyMenuRef.current && !policyMenuRef.current.contains(target)) {
        setPolicyMenuOpen(false);
      }
      if (tokenMenuOpen && tokenMenuRef.current && !tokenMenuRef.current.contains(target)) {
        setTokenMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onMouseDown);
    return () => window.removeEventListener("mousedown", onMouseDown);
  }, [modelMenuOpen, policyMenuOpen, tokenMenuOpen]);

  useEffect(() => {
    const onMouseMove = (ev: MouseEvent) => {
      const st = composerDragRef.current;
      if (!st) return;
      const next = Math.max(54, Math.min(260, st.startH + (st.startY - ev.clientY)));
      setComposerHeight(next);
    };
    const onMouseUp = () => {
      composerDragRef.current = null;
    };
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
    return () => {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
    };
  }, []);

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
  const effectiveProfile = llmProfiles.find((p) => p.id === effectiveModelId) || null;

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
        <div className="harness-composer-shell">
          <div
            className="harness-composer-resizer"
            role="separator"
            aria-orientation="horizontal"
            title={lang === "zh" ? "拖动调整输入框高度" : "Drag to resize input"}
            onMouseDown={(e) => {
              e.preventDefault();
              composerDragRef.current = { startY: e.clientY, startH: composerHeight };
            }}
          />

          <div className="harness-composer-toolbar">
            <div className="harness-popover-anchor" ref={modelMenuRef}>
              <button
                type="button"
                className="harness-compact-trigger"
                disabled={llmProfiles.length === 0 || isStreaming}
                aria-expanded={modelMenuOpen}
                onClick={() => setModelMenuOpen((v) => !v)}
                title={effectiveProfile ? `${effectiveProfile.name} (${effectiveProfile.model})` : t("agent.noModel")}
              >
                <span className="harness-trigger-text">
                  {effectiveProfile?.name || t("agent.noModel")}
                </span>
                <svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true">
                  <polygon points="4,7 20,7 12,18" />
                </svg>
              </button>
              {modelMenuOpen && (
                <div className="harness-popover-menu" role="menu">
                  {llmProfiles.length === 0 ? (
                    <div className="harness-popover-empty muted">{t("agent.noModel")}</div>
                  ) : (
                    llmProfiles.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        role="menuitem"
                        className={`harness-model-option ${p.id === effectiveModelId ? "is-selected" : ""}`}
                        onClick={() => {
                          onSelectModelId(p.id);
                          setModelMenuOpen(false);
                        }}
                      >
                        <span className="harness-model-option-name">{p.name}</span>
                        <span className="harness-model-option-id">{p.model}</span>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>

            <div className="harness-popover-anchor" ref={policyMenuRef}>
              <button
                type="button"
                className="harness-compact-trigger harness-compact-trigger--icon"
                disabled={isStreaming}
                aria-expanded={policyMenuOpen}
                title={t(`agent.cmdPolicy.${commandPolicy}` as const)}
                aria-label={t(`agent.cmdPolicy.${commandPolicy}` as const)}
                onClick={() => setPolicyMenuOpen((v) => !v)}
              >
                <PolicyIcon policy={commandPolicy} />
                <svg viewBox="0 0 24 24" width="11" height="11" fill="currentColor" aria-hidden="true">
                  <polygon points="4,7 20,7 12,18" />
                </svg>
              </button>
              {policyMenuOpen && (
                <div className="harness-popover-menu harness-popover-menu--narrow" role="menu">
                  {(["ask", "auto", "disabled"] as AgentCommandPolicy[]).map((pol) => (
                    <button
                      key={pol}
                      type="button"
                      role="menuitem"
                      className={`harness-policy-option ${pol === commandPolicy ? "is-selected" : ""}`}
                      onClick={() => {
                        onChangeCommandPolicy(pol);
                        setPolicyMenuOpen(false);
                      }}
                    >
                      <PolicyIcon policy={pol} />
                      <span>{t(`agent.cmdPolicy.${pol}` as const)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="harness-popover-anchor harness-token-anchor" ref={tokenMenuRef}>
              <button
                type="button"
                className="harness-compact-trigger harness-compact-trigger--token"
                aria-expanded={tokenMenuOpen}
                title={lang === "zh" ? "本轮 Token 用量（预留）" : "Turn token usage (reserved)"}
                onClick={() => setTokenMenuOpen((v) => !v)}
              >
                <span>--</span>
                <svg viewBox="0 0 24 24" width="10" height="10" fill="currentColor" aria-hidden="true">
                  <polygon points="4,7 20,7 12,18" />
                </svg>
              </button>
              {tokenMenuOpen && (
                <div className="harness-popover-menu harness-popover-menu--right harness-token-popover" role="dialog">
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存命中" : "Cache Hit"}</span>
                    <span>--</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存未命中写入" : "Cache Miss / Write"}</span>
                    <span>--</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "输出 Token" : "Output Tokens"}</span>
                    <span>--</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存命中率" : "Cache Hit Rate"}</span>
                    <span>--</span>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="harness-composer" style={{ height: `${composerHeight}px` }}>
            <textarea
              className="harness-input"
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
        </div>
      )}
    </div>
  );
};
