import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ChatMessage, ChatToolCall, ReasoningTrace } from "../../../api";
import { useI18n } from "../../../i18n";
import {
  formatCompactTokens,
  formatToolLabel,
  renderMarkdownWithKatex,
  SCROLL_STICKY_THRESHOLD,
  type ApprovalMeta,
  type UsageTotals,
} from "./chatFormatters";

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
    approvalMeta?.title ||
    (isCommand ? t("agent.awaitingApproval") : t("agent.awaitingToolApproval"));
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

export interface ChatMessageListProps {
  sessionId?: string;
  liveTrace?: ReasoningTrace | null;
  loadingMessages: boolean;
  isStreaming: boolean;
  messages: ChatMessage[];
  toolResultByCallId: Map<string, ChatMessage>;
  turnUsageByMsgId: Map<string, UsageTotals>;
  approvalMap: Record<string, string>;
  approvalMetaMap: Record<string, ApprovalMeta>;
  isStepLimitPaused: boolean;
  scrollSignal: number;
  onApproveCommand: (approvalId: string, approved: boolean) => void;
  onContinue: () => void;
}

/** Scrollable message feed with live trace preview, tool approvals, and sticky-bottom tracking. */
export const ChatMessageList: React.FC<ChatMessageListProps> = ({
  sessionId,
  liveTrace,
  loadingMessages,
  isStreaming,
  messages,
  toolResultByCallId,
  turnUsageByMsgId,
  approvalMap,
  approvalMetaMap,
  isStepLimitPaused,
  scrollSignal,
  onApproveCommand,
  onContinue,
}) => {
  const { t, lang } = useI18n();
  const [showScrollBottom, setShowScrollBottom] = useState<boolean>(false);
  const [hasNewContentBelow, setHasNewContentBelow] = useState<boolean>(false);
  const messagesContainerRef = useRef<HTMLDivElement | null>(null);
  const isStickyBottomRef = useRef<boolean>(true);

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
  }, [sessionId, scrollSignal]);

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

  return (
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
                        onApprove={onApproveCommand}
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
              onClick={onContinue}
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
  );
};
