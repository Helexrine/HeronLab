import React, { useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import { marked } from "marked";
import {
  api,
  type AgentCommandPolicy,
  type AgentStreamEvent,
  type ChatEngineStatus,
  type ChatMessage,
  type ChatSession,
  type ChatToolCall,
  type LLMProfile,
  type ReasoningTrace,
} from "../../api";
import { useI18n } from "../../i18n";
import { renderChemFenceToHtml } from "../../utils/chemRenderer";
import { EffortMenu } from "./EffortMenu";
import { API_ENGINE_ID, EngineOptions, engineName } from "./EngineOptions";

interface ApprovalMeta {
  approvalId: string;
  toolName: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
}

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
  onSessionCreated?: (s: ChatSession) => void;
  onSessionUpdated?: () => void;
  onWorkspaceMutated?: (moduleType: string, workspaceId: string) => void;
}

function renderMarkdownWithKatex(raw: string): string {
  const placeholders: string[] = [];
  const stash = (html: string) => {
    const idx = placeholders.length;
    placeholders.push(html);
    return `@@HERON_MATH_${idx}@@`;
  };

  const codeStash: string[] = [];
  let text = raw.replace(/```([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)```|`[^`\n]+`/g, (m, fenceLang?: string, fenceBody?: string) => {
    if (fenceLang && typeof fenceBody === "string") {
      const chemHtml = renderChemFenceToHtml(fenceLang, fenceBody);
      if (chemHtml) {
        return stash(chemHtml);
      }
    }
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

interface UsageTotals {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  cache_hit_tokens: number | null;
  cache_miss_tokens: number | null;
}

const EMPTY_TOKEN_VALUE = "--";
const SCROLL_STICKY_THRESHOLD = 48;

function normalizeTokenCount(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return null;
  return Math.round(value);
}

function aggregateMessagesUsage(messages: ChatMessage[]): UsageTotals | null {
  const totals: UsageTotals = {
    prompt_tokens: null,
    completion_tokens: null,
    total_tokens: null,
    cache_hit_tokens: null,
    cache_miss_tokens: null,
  };
  let sawUsage = false;

  for (const message of messages) {
    if (message.role !== "assistant" || !message.usage) continue;
    sawUsage = true;

    const prompt = normalizeTokenCount(message.usage.prompt_tokens);
    const completion = normalizeTokenCount(message.usage.completion_tokens);
    const reportedTotal = normalizeTokenCount(message.usage.total_tokens);
    const total =
      reportedTotal !== null
        ? reportedTotal
        : prompt !== null && completion !== null
          ? prompt + completion
          : null;
    const cacheHit = normalizeTokenCount(message.usage.cache_hit_tokens);
    const cacheMiss = normalizeTokenCount(message.usage.cache_miss_tokens);

    if (prompt !== null) totals.prompt_tokens = (totals.prompt_tokens ?? 0) + prompt;
    if (completion !== null) {
      totals.completion_tokens = (totals.completion_tokens ?? 0) + completion;
    }
    if (total !== null) totals.total_tokens = (totals.total_tokens ?? 0) + total;
    if (cacheHit !== null) {
      totals.cache_hit_tokens = (totals.cache_hit_tokens ?? 0) + cacheHit;
    }
    if (cacheMiss !== null) {
      totals.cache_miss_tokens = (totals.cache_miss_tokens ?? 0) + cacheMiss;
    }
  }

  if (!sawUsage) return null;
  if (
    totals.total_tokens === null &&
    totals.prompt_tokens !== null &&
    totals.completion_tokens !== null
  ) {
    totals.total_tokens = totals.prompt_tokens + totals.completion_tokens;
  }
  return Object.values(totals).some((value) => value !== null) ? totals : null;
}

function buildTurnUsageByMessageId(messages: ChatMessage[]): Map<string, UsageTotals> {
  const map = new Map<string, UsageTotals>();
  let turnAssistants: ChatMessage[] = [];

  const flushTurn = () => {
    if (turnAssistants.length === 0) return;
    const lastAsst = turnAssistants[turnAssistants.length - 1];
    if (lastAsst.status === "streaming") return;
    const totals = aggregateMessagesUsage(turnAssistants);
    if (totals) {
      map.set(lastAsst.id, totals);
    }
  };

  for (const msg of messages) {
    if (msg.role === "user") {
      flushTurn();
      turnAssistants = [];
    } else if (msg.role === "assistant") {
      turnAssistants.push(msg);
    }
  }
  flushTurn();
  return map;
}

function isStepLimitMessage(content: string | undefined): boolean {
  if (!content) return false;
  return content.includes("已达到单轮最大执行步数上限");
}

function computeCacheHitRate(totals: UsageTotals | null): number | null {
  if (!totals) return null;
  const hit = totals.cache_hit_tokens;
  if (hit === null) return null;
  const miss = totals.cache_miss_tokens;
  if (miss !== null && hit + miss > 0) return hit / (hit + miss);
  const prompt = totals.prompt_tokens;
  if (prompt !== null && prompt > 0 && hit <= prompt) return hit / prompt;
  return null;
}

function formatTokenCount(value: number | null): string {
  return value === null ? EMPTY_TOKEN_VALUE : value.toLocaleString("en-US");
}

function formatCompactTokens(value: number | null): string {
  if (value === null) return EMPTY_TOKEN_VALUE;
  if (value < 1000) return String(value);
  if (value < 999_950) {
    return `${(value / 1000).toFixed(1).replace(/\.0$/, "")}K`;
  }
  return `${(value / 1_000_000).toFixed(2).replace(/\.?0+$/, "")}M`;
}

function formatCacheHitRate(rate: number | null): string {
  if (rate === null || !Number.isFinite(rate)) return EMPTY_TOKEN_VALUE;
  return `${(rate * 100).toFixed(1)}%`;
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
  approvalMeta?: ApprovalMeta;
  onApprove?: (approvalId: string, approved: boolean) => void;
}> = ({ toolCall, pairedResult, approvalId, approvalMeta, onApprove }) => {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState<boolean>(false);
  const status = toolCall.status || (pairedResult ? "done" : "pending");
  const output = toolCall.output ?? pairedResult?.content ?? "";
  const isAwaiting = status === "awaiting_approval";
  const isCommand = (approvalMeta?.toolName || toolCall.name) === "run_command";
  const approvalTitle =
    approvalMeta?.title || (isCommand ? t("agent.awaitingApproval") : t("agent.awaitingToolApproval"));
  const approvalSummary = approvalMeta?.summary || "";
  const hasExtraDetails =
    !isCommand &&
    approvalMeta?.details &&
    Object.keys(approvalMeta.details).length > 0;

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
          <div className="chat-approval-meta">
            <span className="chat-approval-hint">{approvalTitle}</span>
            {approvalSummary && (
              <span className="chat-approval-summary">{approvalSummary}</span>
            )}
            {hasExtraDetails && (
              <pre className="chat-approval-details">
                {JSON.stringify(approvalMeta?.details, null, 2)}
              </pre>
            )}
          </div>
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
  selectedEngineId,
  onSelectEngineId,
  commandPolicy,
  onChangeCommandPolicy,
  onSessionCreated,
  onSessionUpdated,
  onWorkspaceMutated,
}) => {
  const { t, lang } = useI18n();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputText, setInputText] = useState<string>("");
  const [isStreaming, setIsStreaming] = useState<boolean>(false);
  const [loadingMessages, setLoadingMessages] = useState<boolean>(false);
  const [approvalMap, setApprovalMap] = useState<Record<string, string>>({});
  const [approvalMetaMap, setApprovalMetaMap] = useState<Record<string, ApprovalMeta>>({});
  const [stepLimitSessionId, setStepLimitSessionId] = useState<string>("");
  const [composerHeight, setComposerHeight] = useState<number>(84);
  const [modelMenuOpen, setModelMenuOpen] = useState<boolean>(false);
  const [effortMenuOpen, setEffortMenuOpen] = useState<boolean>(false);
  // The latest pick, shown before the session list is reloaded; "" is the chat not yet created.
  const [effortPick, setEffortPick] = useState<{
    sessionId: string;
    effort: ChatSession["reasoning_effort"];
  } | null>(null);
  const [policyMenuOpen, setPolicyMenuOpen] = useState<boolean>(false);
  const [engines, setEngines] = useState<ChatEngineStatus[] | null>(null);
  const [tokenMenuOpen, setTokenMenuOpen] = useState<boolean>(false);
  const [showScrollBottom, setShowScrollBottom] = useState<boolean>(false);
  const [hasNewContentBelow, setHasNewContentBelow] = useState<boolean>(false);
  const abortRef = useRef<AbortController | null>(null);
  const activeSessionIdRef = useRef<string>(session?.id || "");
  const skipNextLoadSessionIdRef = useRef<string>("");
  const messagesContainerRef = useRef<HTMLDivElement | null>(null);
  const isStickyBottomRef = useRef<boolean>(true);
  const modelMenuRef = useRef<HTMLDivElement | null>(null);
  const effortMenuRef = useRef<HTMLDivElement | null>(null);
  const policyMenuRef = useRef<HTMLDivElement | null>(null);
  const tokenMenuRef = useRef<HTMLDivElement | null>(null);
  const composerDragRef = useRef<{ startY: number; startH: number } | null>(null);
  const onWorkspaceMutatedRef = useRef(onWorkspaceMutated);
  const onSessionUpdatedRef = useRef(onSessionUpdated);
  onWorkspaceMutatedRef.current = onWorkspaceMutated;
  onSessionUpdatedRef.current = onSessionUpdated;
  activeSessionIdRef.current = session?.id || "";

  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (modelMenuOpen && modelMenuRef.current && !modelMenuRef.current.contains(target)) {
        setModelMenuOpen(false);
      }
      if (effortMenuOpen && effortMenuRef.current && !effortMenuRef.current.contains(target)) {
        setEffortMenuOpen(false);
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
  }, [modelMenuOpen, effortMenuOpen, policyMenuOpen, tokenMenuOpen]);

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
            ev.details ||
            (ev.command ? { command: ev.command, cwd: ev.cwd || "" } : {}),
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

  const isNearBottom = (el: HTMLDivElement) =>
    el.scrollHeight - el.scrollTop - el.clientHeight <= SCROLL_STICKY_THRESHOLD;

  const handleMessagesScroll = () => {
    const el = messagesContainerRef.current;
    if (!el) return;
    const nearBottom = isNearBottom(el);
    isStickyBottomRef.current = nearBottom;
    if (nearBottom) {
      setShowScrollBottom(false);
      setHasNewContentBelow(false);
    } else if (isStreaming || Boolean(liveTrace)) {
      setShowScrollBottom(true);
    }
  };

  const handleScrollToBottom = () => {
    isStickyBottomRef.current = true;
    setShowScrollBottom(false);
    setHasNewContentBelow(false);
    const el = messagesContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  };

  useEffect(() => {
    isStickyBottomRef.current = true;
    setShowScrollBottom(false);
    setHasNewContentBelow(false);
    const el = messagesContainerRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [session?.id]);

  useEffect(() => {
    const el = messagesContainerRef.current;
    if (!el) return;
    if (isStickyBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    } else if (!isNearBottom(el)) {
      setHasNewContentBelow(true);
      setShowScrollBottom(true);
    }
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

  const effectiveModelId =
    selectedModelId || session?.model_profile_id || llmProfiles[0]?.id || "";
  const effectiveProfile = llmProfiles.find((p) => p.id === effectiveModelId) || null;

  const engineId = session?.engine_id || selectedEngineId;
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

  const handleToggleEffortMenu = () => {
    // The default may have been changed in the settings meanwhile.
    if (!effortMenuOpen && !usesApi) loadEngines();
    setEffortMenuOpen(!effortMenuOpen);
  };

  const handleSelectEffort = async (effort: ChatSession["reasoning_effort"]) => {
    setEffortMenuOpen(false);
    setEffortPick({ sessionId: session?.id ?? "", effort });
    if (!session) return;
    try {
      await api.updateAgentSession(session.id, { reasoning_effort: effort });
      onSessionUpdated?.();
    } catch {
      setEffortPick(null);
    }
  };

  const handleToggleModelMenu = () => {
    setModelMenuOpen((open) => !open);
    if (modelMenuOpen) return;
    // Don't show an outdated problem, e.g. right after signing in.
    setEngines((prev) => (prev?.every((e) => e.state === "ready") ? prev : null));
    api
      .checkChatEngines()
      .then(setEngines)
      .catch(() => setEngines([]));
  };

  const handleSelectEngine = async (nextEngineId: string) => {
    setModelMenuOpen(false);
    if (nextEngineId !== engineId) setEffortPick(null);
    onSelectEngineId(nextEngineId);
    if (!session || session.engine_id === nextEngineId) return;
    // A started conversation keeps its engine, so switching opens a new one.
    if (messages.length === 0) {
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

  const handleStop = () => {
    const sid = activeSessionIdRef.current;
    abortRef.current?.abort();
    if (sid) {
      void api.cancelAgentRun(sid).catch(() => {
        // ignore cancel failure if run already completed
      });
    }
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
        engine_id: engineId,
        reasoning_effort: chatEffort,
      });
      setEffortPick(null);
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

    isStickyBottomRef.current = true;
    setShowScrollBottom(false);
    setHasNewContentBelow(false);
    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    if (!presetGoalId) setInputText("");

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
          ...(presetGoalId ? { preset_goal_id: presetGoalId } : {}),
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

  return (
    <div className="harness-chat-view">
      <div
        style={{
          position: "relative",
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
        }}
      >
        <div
          ref={messagesContainerRef}
          className="harness-messages"
          onScroll={handleMessagesScroll}
        >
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
            const msgTurnUsage = turnUsageByMsgId.get(msg.id) || null;
            const usageParts: string[] = [];
            if (msgTurnUsage) {
              if (msgTurnUsage.prompt_tokens !== null) {
                usageParts.push(
                  `${t("agent.turnUsage.input")} ${formatCompactTokens(msgTurnUsage.prompt_tokens)}`
                );
              }
              if (msgTurnUsage.completion_tokens !== null) {
                usageParts.push(
                  `${t("agent.turnUsage.output")} ${formatCompactTokens(msgTurnUsage.completion_tokens)}`
                );
              }
              if (msgTurnUsage.cache_hit_tokens !== null) {
                usageParts.push(
                  `${t("agent.turnUsage.cacheHit")} ${formatCompactTokens(msgTurnUsage.cache_hit_tokens)}`
                );
              }
              if (msgTurnUsage.total_tokens !== null) {
                usageParts.push(
                  `${t("agent.turnUsage.total")} ${formatCompactTokens(msgTurnUsage.total_tokens)}`
                );
              }
            }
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
                        approvalMeta={approvalMetaMap[tc.id]}
                        onApprove={handleApproveCommand}
                      />
                    ))}
                  </div>
                )}
                {msg.content && (
                  <MarkdownContent content={msg.content} className="chat-output-text" />
                )}
                {msg.error && <div className="chat-error-text">{msg.error}</div>}
                {usageParts.length > 0 && (
                  <div className="chat-turn-usage">
                    {`${t("agent.turnUsage.prefix")} · ${usageParts.join(" · ")}`}
                  </div>
                )}
              </div>
            );
          })
        )}
        {isStepLimitPaused && (
          <div className="chat-step-continue-bar">
            <button
              type="button"
              className="chat-step-continue-btn primary"
              onClick={() => void sendMessage("继续")}
            >
              {t("agent.continueRun")}
            </button>
          </div>
        )}
        </div>
        {showScrollBottom && (isStreaming || Boolean(liveTrace) || hasNewContentBelow) && (
          <div
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              bottom: 10,
              display: "flex",
              justifyContent: "center",
              pointerEvents: "none",
              zIndex: 5,
            }}
          >
            <button
              type="button"
              onClick={handleScrollToBottom}
              aria-label={lang === "zh" ? "回到底部" : "Back to bottom"}
              style={{
                pointerEvents: "auto",
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                margin: 0,
                padding: "4px 10px",
                fontSize: 12,
                lineHeight: 1.2,
                background: "var(--bg-surface-alt)",
                color: "var(--text-primary)",
                border: "1px solid var(--color-border)",
                borderRadius: 0,
                boxShadow: "none",
                transform: "none",
                cursor: "pointer",
              }}
            >
              <svg viewBox="0 0 24 24" width="10" height="10" fill="currentColor" aria-hidden="true">
                <polygon points="4,7 20,7 12,18" />
              </svg>
              <span>{lang === "zh" ? "回到底部" : "Back to bottom"}</span>
            </button>
          </div>
        )}
      </div>

      {session?.kind === "pipeline_trace" ? (
        <div className="harness-readonly-note muted">{t("sessions.traceNotice")}</div>
      ) : !liveTrace && (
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
                disabled={isStreaming || loadingMessages}
                aria-expanded={modelMenuOpen}
                onClick={handleToggleModelMenu}
                title={
                  usesApi && effectiveProfile
                    ? `${effectiveProfile.name} (${effectiveProfile.model})`
                    : engineLabel
                }
              >
                <span className="harness-trigger-text">
                  {engineLabel}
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
                        className={`harness-model-option ${usesApi && p.id === effectiveModelId ? "is-selected" : ""}`}
                        onClick={() => {
                          onSelectModelId(p.id);
                          void handleSelectEngine(API_ENGINE_ID);
                        }}
                      >
                        <span className="harness-model-option-name">{p.name}</span>
                        <span className="harness-model-option-id">
                          {!usesApi && messages.length > 0
                            ? `${p.model} · ${t("agent.engine.newSession")}`
                            : p.model}
                        </span>
                      </button>
                    ))
                  )}
                  <EngineOptions
                    engines={engines}
                    currentId={engineId}
                    startsNewSession={messages.length > 0}
                    onSelect={(id) => void handleSelectEngine(id)}
                  />
                </div>
              )}
            </div>

            {efforts.length > 0 && (
              <EffortMenu
                efforts={efforts}
                value={chatEffort}
                fallback={defaultEffort}
                open={effortMenuOpen}
                disabled={isStreaming || loadingMessages}
                anchorRef={effortMenuRef}
                onToggle={handleToggleEffortMenu}
                onSelect={(effort) => void handleSelectEffort(effort)}
              />
            )}

            {!usesApi ? (
              <span className="harness-engine-access">{t("agent.engine.readOnly")}</span>
            ) : (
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
            )}

            <div className="harness-popover-anchor harness-token-anchor" ref={tokenMenuRef}>
              <button
                type="button"
                className="harness-compact-trigger harness-compact-trigger--token"
                aria-expanded={tokenMenuOpen}
                aria-label={lang === "zh" ? "会话累计 Token 用量" : "Session total token usage"}
                title={lang === "zh" ? "会话累计 Token 用量" : "Session total token usage"}
                onClick={() => setTokenMenuOpen((v) => !v)}
              >
                <span>
                  {`${t("agent.sessionTotal")} ${formatCompactTokens(sessionUsage?.total_tokens ?? null)}`}
                </span>
                <svg viewBox="0 0 24 24" width="10" height="10" fill="currentColor" aria-hidden="true">
                  <polygon points="4,7 20,7 12,18" />
                </svg>
              </button>
              {tokenMenuOpen && (
                <div className="harness-popover-menu harness-popover-menu--right harness-token-popover" role="dialog">
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "累计输入" : "Input Tokens"}</span>
                    <span>{formatTokenCount(sessionUsage?.prompt_tokens ?? null)}</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "累计输出" : "Output Tokens"}</span>
                    <span>{formatTokenCount(sessionUsage?.completion_tokens ?? null)}</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存命中" : "Cache Hit"}</span>
                    <span>{formatTokenCount(sessionUsage?.cache_hit_tokens ?? null)}</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存未命中写入" : "Cache Miss / Write"}</span>
                    <span>{formatTokenCount(sessionUsage?.cache_miss_tokens ?? null)}</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "缓存命中率" : "Cache Hit Rate"}</span>
                    <span>{formatCacheHitRate(cacheHitRate)}</span>
                  </div>
                  <div className="harness-token-row">
                    <span>{lang === "zh" ? "累计合计" : "Total"}</span>
                    <span>{formatTokenCount(sessionUsage?.total_tokens ?? null)}</span>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="harness-composer" style={{ height: `${composerHeight}px` }}>
            <textarea
              className="harness-input"
              value={inputText}
              disabled={!canChat}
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
                disabled={!inputText.trim() || !canChat}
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
