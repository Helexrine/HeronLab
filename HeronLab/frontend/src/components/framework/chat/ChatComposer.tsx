import React, { useEffect, useRef, useState } from "react";
import type {
  AgentCommandPolicy,
  ChatEngineStatus,
  ChatSession,
  LLMProfile,
} from "../../../api";
import { useI18n } from "../../../i18n";
import { EffortMenu } from "../EffortMenu";
import { API_ENGINE_ID, EngineOptions } from "../EngineOptions";
import {
  formatCacheHitRate,
  formatCompactTokens,
  formatTokenCount,
  type UsageTotals,
} from "./chatFormatters";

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

export interface ChatComposerProps {
  inputText: string;
  onChangeInput: (text: string) => void;
  canChat: boolean;
  isStreaming: boolean;
  loadingMessages: boolean;
  hasMessages: boolean;
  llmProfiles: LLMProfile[];
  effectiveModelId: string;
  effectiveProfile: LLMProfile | null;
  engineId: string;
  engineLabel: string;
  usesApi: boolean;
  supportedEngines?: readonly string[];
  engines: ChatEngineStatus[] | null;
  efforts: NonNullable<ChatEngineStatus["efforts"]>;
  chatEffort: ChatSession["reasoning_effort"];
  defaultEffort: ChatSession["reasoning_effort"];
  commandPolicy: AgentCommandPolicy;
  sessionUsage: UsageTotals | null;
  cacheHitRate: number | null;
  onSelectModelId: (id: string) => void;
  onSelectEngine: (id: string) => Promise<void>;
  onSelectEffort: (effort: ChatSession["reasoning_effort"]) => Promise<void>;
  onCheckEngines: () => void;
  onRefreshEnginesIfNeeded: () => void;
  onChangeCommandPolicy: (p: AgentCommandPolicy) => void;
  onSend: () => void;
  onStop: () => void;
}

/** Resizable chat composer with model, effort, command policy, and token usage popovers. */
export const ChatComposer: React.FC<ChatComposerProps> = ({
  inputText,
  onChangeInput,
  canChat,
  isStreaming,
  loadingMessages,
  hasMessages,
  llmProfiles,
  effectiveModelId,
  effectiveProfile,
  engineId,
  engineLabel,
  usesApi,
  supportedEngines,
  engines,
  efforts,
  chatEffort,
  defaultEffort,
  commandPolicy,
  sessionUsage,
  cacheHitRate,
  onSelectModelId,
  onSelectEngine,
  onSelectEffort,
  onCheckEngines,
  onRefreshEnginesIfNeeded,
  onChangeCommandPolicy,
  onSend,
  onStop,
}) => {
  const { t, lang } = useI18n();
  const [composerHeight, setComposerHeight] = useState<number>(84);
  const [modelMenuOpen, setModelMenuOpen] = useState<boolean>(false);
  const [effortMenuOpen, setEffortMenuOpen] = useState<boolean>(false);
  const [policyMenuOpen, setPolicyMenuOpen] = useState<boolean>(false);
  const [tokenMenuOpen, setTokenMenuOpen] = useState<boolean>(false);

  const modelMenuRef = useRef<HTMLDivElement | null>(null);
  const effortMenuRef = useRef<HTMLDivElement | null>(null);
  const policyMenuRef = useRef<HTMLDivElement | null>(null);
  const tokenMenuRef = useRef<HTMLDivElement | null>(null);
  const composerDragRef = useRef<{ startY: number; startH: number } | null>(null);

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

  const handleToggleModelMenu = () => {
    const wasOpen = modelMenuOpen;
    setModelMenuOpen((open) => !open);
    if (wasOpen) return;
    onCheckEngines();
  };

  const handleToggleEffortMenu = () => {
    if (!effortMenuOpen && !usesApi) onRefreshEnginesIfNeeded();
    setEffortMenuOpen(!effortMenuOpen);
  };

  return (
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
            <span className="harness-trigger-text">{engineLabel}</span>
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
                      setModelMenuOpen(false);
                      void onSelectEngine(API_ENGINE_ID);
                    }}
                  >
                    <span className="harness-model-option-name">{p.name}</span>
                    <span className="harness-model-option-id">
                      {!usesApi && hasMessages
                        ? `${p.model} · ${t("agent.engine.newSession")}`
                        : p.model}
                    </span>
                  </button>
                ))
              )}
              <EngineOptions
                engines={engines}
                currentId={engineId}
                supportedEngines={supportedEngines}
                startsNewSession={hasMessages}
                onSelect={(id) => {
                  setModelMenuOpen(false);
                  void onSelectEngine(id);
                }}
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
            onSelect={(effort) => {
              setEffortMenuOpen(false);
              void onSelectEffort(effort);
            }}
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
          onChange={(e) => onChangeInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              onSend();
            }
          }}
        />
        {isStreaming ? (
          <button type="button" className="harness-stop-btn danger" onClick={onStop}>
            {t("agent.stop")}
          </button>
        ) : (
          <button
            type="button"
            className="harness-send-btn primary"
            disabled={!inputText.trim() || !canChat}
            onClick={onSend}
          >
            {t("agent.send")}
          </button>
        )}
      </div>
    </div>
  );
};
