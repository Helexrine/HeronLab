import React, { useEffect, useRef, useState } from "react";
import { api, type AgentActiveRun } from "../../api";
import { useI18n } from "../../i18n";

interface GlobalNoticeBarProps {
  activeSessionId?: string | null;
  onNavigateToSession: (moduleType: string, workspaceId: string, sessionId: string) => void;
  onActiveRunsChange?: (runs: AgentActiveRun[]) => void;
}

interface NoticeItem {
  key: string;
  run: AgentActiveRun;
  kind: "waiting_approval" | "done" | "error";
}

export const GlobalNoticeBar: React.FC<GlobalNoticeBarProps> = ({
  activeSessionId,
  onNavigateToSession,
  onActiveRunsChange,
}) => {
  const { t } = useI18n();
  const [notices, setNotices] = useState<NoticeItem[]>([]);
  const dismissedKeysRef = useRef<Set<string>>(new Set());
  const prevStatusRef = useRef<Map<string, string>>(new Map());
  const initializedRef = useRef<boolean>(false);
  const activeSessionRef = useRef<string | null | undefined>(activeSessionId);
  const onRunsRef = useRef(onActiveRunsChange);

  activeSessionRef.current = activeSessionId;
  onRunsRef.current = onActiveRunsChange;

  useEffect(() => {
    // Auto-clear notices for the session the user is currently viewing.
    if (!activeSessionId) return;
    setNotices((prev) => prev.filter((item) => item.run.session_id !== activeSessionId));
  }, [activeSessionId]);

  useEffect(() => {
    let cancelled = false;

    const poll = async () => {
      try {
        const runs = await api.listActiveAgentRuns();
        if (cancelled) return;
        onRunsRef.current?.(runs);

        const nextNotices: NoticeItem[] = [];
        const currentActive = activeSessionRef.current;

        for (const run of runs) {
          const prevStatus = prevStatusRef.current.get(run.run_id);
          prevStatusRef.current.set(run.run_id, run.status);

          const isCurrent = Boolean(currentActive && run.session_id === currentActive);
          if (isCurrent) {
            if (run.status === "done" || run.status === "error") {
              dismissedKeysRef.current.add(`${run.run_id}:${run.status}`);
            }
            continue;
          }

          if (run.status === "waiting_approval") {
            const key = `${run.run_id}:waiting_approval:${run.pending_approval?.approval_id || ""}`;
            if (!dismissedKeysRef.current.has(key)) {
              nextNotices.push({ key, run, kind: "waiting_approval" });
            }
          } else if (run.status === "done" || run.status === "error") {
            const key = `${run.run_id}:${run.status}`;
            if (!initializedRef.current) {
              // Suppress already-completed runs present on cold app boot.
              dismissedKeysRef.current.add(key);
            } else if (
              !dismissedKeysRef.current.has(key) &&
              (prevStatus === "running" || prevStatus === "waiting_approval" || prevStatus === undefined)
            ) {
              nextNotices.push({ key, run, kind: run.status });
            }
          }
        }

        initializedRef.current = true;
        setNotices(nextNotices);
      } catch {
        // ignore transient polling errors
      }
    };

    void poll();
    const timer = window.setInterval(() => void poll(), 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  if (notices.length === 0) return null;

  const handleDismiss = (key: string) => {
    dismissedKeysRef.current.add(key);
    setNotices((prev) => prev.filter((item) => item.key !== key));
  };

  const handleView = (item: NoticeItem) => {
    dismissedKeysRef.current.add(item.key);
    setNotices((prev) => prev.filter((n) => n.key !== item.key));
    onNavigateToSession(item.run.module_type, item.run.workspace_id, item.run.session_id);
  };

  return (
    <div className="global-notice-bar" role="status" aria-live="polite">
      {notices.map((item) => {
        const wsLabel = item.run.workspace_title || item.run.workspace_id;
        const statusLabel =
          item.kind === "waiting_approval"
            ? t("notice.waitingApproval")
            : item.kind === "error"
              ? t("notice.error")
              : t("notice.done");
        return (
          <div key={item.key} className={`global-notice-item status-${item.kind}`}>
            <span className={`session-run-dot status-${item.kind}`} aria-hidden="true" />
            <span className="global-notice-text">
              <strong>{wsLabel}</strong>
              {item.run.session_title ? ` · ${item.run.session_title}` : ""}
              {` — ${statusLabel}`}
            </span>
            <div className="global-notice-actions">
              <button
                type="button"
                className="global-notice-view-btn"
                onClick={() => handleView(item)}
              >
                {t("notice.view")}
              </button>
              <button
                type="button"
                className="global-notice-close-btn"
                aria-label={t("common.close")}
                title={t("common.close")}
                onClick={() => handleDismiss(item.key)}
              >
                ×
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
};
