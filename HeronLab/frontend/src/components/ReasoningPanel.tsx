import React, { useEffect, useMemo, useRef, useState } from "react";
import type { ReasoningTrace } from "../api";
import { useI18n } from "../i18n";
import { clampReasoningPanelWidth } from "../settings/appSettings";

interface ReasoningPanelProps {
  open: boolean;
  width: number;
  traces: ReasoningTrace[];
  onWidthChange: (width: number) => void;
  onClear: () => void;
  onClose: () => void;
}

export const ReasoningPanel: React.FC<ReasoningPanelProps> = ({
  open,
  width,
  traces,
  onWidthChange,
  onClear,
  onClose,
}) => {
  const { t } = useI18n();
  const [selectedId, setSelectedId] = useState<string>("");
  const [autoScroll, setAutoScroll] = useState<boolean>(true);
  const [copied, setCopied] = useState<boolean>(false);
  const streamRef = useRef<HTMLPreElement | null>(null);
  const dragStateRef = useRef<{ startX: number; startWidth: number } | null>(null);

  const activeTrace = useMemo(() => {
    if (!traces.length) return null;
    return traces.find((tr) => tr.id === selectedId) || traces[0];
  }, [traces, selectedId]);

  // Auto-select newly started thinking trace when user is on latest
  useEffect(() => {
    if (!traces.length) {
      setSelectedId("");
      return;
    }
    if (!selectedId || !traces.some((tr) => tr.id === selectedId)) {
      setSelectedId(traces[0].id);
    } else if (traces[0].status === "thinking" && traces[0].id !== selectedId) {
      const current = traces.find((tr) => tr.id === selectedId);
      if (!current || current.status === "done" || current.status === "failed") {
        setSelectedId(traces[0].id);
      }
    }
  }, [traces, selectedId]);

  useEffect(() => {
    if (!open || !autoScroll || !streamRef.current) return;
    streamRef.current.scrollTop = streamRef.current.scrollHeight;
  }, [open, autoScroll, activeTrace?.reasoning, activeTrace?.id]);

  useEffect(() => {
    const handleMouseMove = (ev: MouseEvent) => {
      const st = dragStateRef.current;
      if (!st) return;
      const delta = st.startX - ev.clientX;
      onWidthChange(clampReasoningPanelWidth(st.startWidth + delta));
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
  }, [onWidthChange]);

  if (!open) return null;

  const statusKey = activeTrace
    ? (`reasoning.status.${activeTrace.status}` as const)
    : ("reasoning.status.done" as const);

  const handleCopy = async () => {
    if (!activeTrace?.reasoning) return;
    try {
      await navigator.clipboard.writeText(activeTrace.reasoning);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <aside
      className="reasoning-panel"
      style={{ width: `${clampReasoningPanelWidth(width)}px` }}
      aria-label={t("reasoning.title")}
    >
      <div
        className="reasoning-resizer"
        role="separator"
        aria-orientation="vertical"
        onMouseDown={(e) => {
          e.preventDefault();
          dragStateRef.current = { startX: e.clientX, startWidth: width };
        }}
      />

      <div className="reasoning-panel-inner">
        <header className="reasoning-header">
          <div className="reasoning-title-row">
            <span className="reasoning-title">{t("reasoning.title")}</span>
            {activeTrace && (
              <span className={`reasoning-status-badge status-${activeTrace.status}`}>
                {t(statusKey)}
              </span>
            )}
          </div>
          <div className="reasoning-header-actions">
            <button
              type="button"
              className={`reasoning-icon-btn ${autoScroll ? "is-active" : ""}`}
              title={t("reasoning.autoScroll")}
              onClick={() => setAutoScroll((v) => !v)}
            >
              ↓
            </button>
            <button
              type="button"
              className="reasoning-icon-btn"
              title={t("reasoning.copy")}
              disabled={!activeTrace?.reasoning}
              onClick={handleCopy}
            >
              {copied ? t("reasoning.copied") : t("reasoning.copy")}
            </button>
            <button
              type="button"
              className="reasoning-icon-btn"
              title={t("reasoning.clear")}
              disabled={!traces.length}
              onClick={onClear}
            >
              {t("reasoning.clear")}
            </button>
            <button
              type="button"
              className="reasoning-icon-btn"
              aria-label={t("common.close")}
              onClick={onClose}
            >
              ×
            </button>
          </div>
        </header>

        {traces.length > 0 && (
          <div className="reasoning-trace-bar">
            <select
              className="reasoning-trace-select"
              value={activeTrace?.id || ""}
              onChange={(e) => setSelectedId(e.target.value)}
            >
              {traces.map((tr) => (
                <option key={tr.id} value={tr.id}>
                  [{t(`reasoning.status.${tr.status}` as const)}] {tr.model}
                  {tr.label ? ` — ${tr.label}` : ""}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="reasoning-body">
          {!activeTrace ? (
            <div className="reasoning-empty">{t("reasoning.empty")}</div>
          ) : (
            <>
              <div className="reasoning-meta-row">
                <span className="reasoning-model-badge">{activeTrace.profile_name || activeTrace.model}</span>
                {activeTrace.label && (
                  <span className="reasoning-label-text" title={activeTrace.label}>
                    {activeTrace.label}
                  </span>
                )}
              </div>
              <pre ref={streamRef} className="reasoning-stream-body">
                {activeTrace.reasoning
                  ? activeTrace.reasoning
                  : activeTrace.status === "thinking"
                    ? t("reasoning.waiting")
                    : t("reasoning.noReasoning")}
              </pre>
              {activeTrace.error && (
                <div className="reasoning-error-box">{activeTrace.error}</div>
              )}
              {activeTrace.content_preview && (
                <div className="reasoning-preview-box">
                  <div className="reasoning-preview-label">{t("reasoning.outputPreview")}</div>
                  <div className="reasoning-preview-text">{activeTrace.content_preview}</div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </aside>
  );
};
