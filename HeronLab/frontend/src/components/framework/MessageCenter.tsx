import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, type AgentActiveRun, type JobRecord } from "../../api";
import { hostBridge } from "../../api/hostBridge";
import { useI18n } from "../../i18n";
import type { HeronTabModule } from "../../moduleRegistry";
import {
  DEFAULT_NOTIFICATION_SETTINGS,
  type NotificationSettings,
} from "../../settings/appSettings";
import {
  CancelJobConfirmModal,
  isActiveJob,
  JobRow,
  useJobCancelAction,
  useJobs,
} from "../TaskProgressCenter";
import type { ModuleAttentionState } from "./ModuleAttention";
import { NotificationToasts, type ToastNotice } from "./NotificationToasts";
import "./messageCenter.css";

const STORE_KEY = "heron.messages.v1";
const KEPT = 200;
const TOAST_LIMIT = 3;
const NOTIFIED_LIMIT = 400;

function isAppBackgrounded(): boolean {
  if (typeof document === "undefined") return false;
  return document.hidden || (typeof document.hasFocus === "function" && !document.hasFocus());
}

/** A reply that ended while its chat was not on screen. */
interface Reply {
  runId: string;
  sessionId: string;
  moduleType: string;
  workspaceId: string;
  workspaceTitle: string;
  sessionTitle: string;
  failed: boolean;
}

/** What has to survive a restart; the backend forgets finished runs after a while. */
interface Stored {
  replies: Reply[];
  /** Runs already looked at or closed. */
  seen: string[];
  hiddenJobs: string[];
}

function loadStored(): Stored {
  const empty: Stored = { replies: [], seen: [], hiddenJobs: [] };
  try {
    return { ...empty, ...JSON.parse(window.localStorage.getItem(STORE_KEY) || "{}") };
  } catch {
    return empty;
  }
}

function markSeen(stored: Stored, runIds: string[]): Stored {
  const added = runIds.filter((id) => !stored.seen.includes(id));
  if (added.length === 0 && !stored.replies.some((r) => runIds.includes(r.runId))) return stored;
  return {
    ...stored,
    replies: stored.replies.filter((r) => !runIds.includes(r.runId)),
    seen: [...stored.seen, ...added].slice(-KEPT),
  };
}

/** Files the runs of one poll; returns `stored` itself when nothing changed. */
function fileRuns(stored: Stored, runs: AgentActiveRun[], focused: string | null): Stored {
  let next = stored;
  for (const run of runs) {
    const older = next.replies.filter((r) => r.sessionId === run.session_id && r.runId !== run.run_id);
    if (older.length > 0) next = markSeen(next, older.map((r) => r.runId));
    if (run.status !== "done" && run.status !== "error") continue;
    if (run.session_id === focused) {
      next = markSeen(next, [run.run_id]);
    } else if (!next.seen.includes(run.run_id) && !next.replies.some((r) => r.runId === run.run_id)) {
      const reply: Reply = {
        runId: run.run_id,
        sessionId: run.session_id,
        moduleType: run.module_type,
        workspaceId: run.workspace_id,
        workspaceTitle: run.workspace_title || run.workspace_id,
        sessionTitle: run.session_title,
        failed: run.status === "error",
      };
      next = { ...next, replies: [reply, ...next.replies].slice(0, KEPT) };
    }
  }
  return next;
}

const CloseButton: React.FC<{ onClick: () => void }> = ({ onClick }) => {
  const { t } = useI18n();
  return (
    <button
      type="button"
      className="job-stop-btn job-stop-btn--square"
      aria-label={t("common.close")}
      title={t("common.close")}
      onClick={onClick}
    >
      ×
    </button>
  );
};

const Row: React.FC<{
  tone: "warning" | "danger" | "success";
  title: string;
  sub?: string;
  children: React.ReactNode;
}> = ({ tone, title, sub, children }) => (
  <div className="message-row">
    <span className={`message-dot message-dot--${tone}`} aria-hidden="true" />
    <span className="message-text">
      <strong>{title}</strong>
      {sub && <span className="muted">{sub}</span>}
    </span>
    <span className="message-actions">{children}</span>
  </div>
);

/** A permission request: what is to be changed, in full, with the answer buttons. */
const Approval: React.FC<{
  run: AgentActiveRun;
  onView: (run: AgentActiveRun) => void;
  onAnswered: (approvalId: string) => void;
  onClose?: () => void;
}> = ({ run, onView, onAnswered, onClose }) => {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const asked = run.pending_approval;
  const workspace = run.workspace_title || run.workspace_id;
  const riskLevel = asked?.risk_level || "normal";
  const canDirectApprove = riskLevel === "normal";

  const answer = async (approved: boolean) => {
    if (!asked) return;
    setBusy(true);
    setFailed(false);
    try {
      await api.approveAgentCommand(run.session_id, asked.approval_id, approved);
      onAnswered(asked.approval_id);
    } catch {
      setFailed(true);
      setBusy(false);
    }
  };

  return (
    <div className="message-approval">
      <div className="message-approval-head">
        <span
          className={`message-dot message-dot--${canDirectApprove ? "warning" : "danger"}`}
          aria-hidden="true"
        />
        <span className="message-text">
          <strong>{`${workspace} · ${asked?.title || t("msg.approval")}`}</strong>
          <span className="muted">{run.session_title}</span>
        </span>
        {onClose && <CloseButton onClick={onClose} />}
      </div>
      {asked?.command ? (
        <div className="mono-box message-approval-body">
          {asked.command}
          {asked.cwd && <div className="muted">{asked.cwd}</div>}
        </div>
      ) : (
        asked?.summary && <div className="message-approval-body">{asked.summary}</div>
      )}
      {!canDirectApprove && (
        <div className="message-approval-body muted">{t("agent.approval.reviewInChatHint")}</div>
      )}
      {failed && <div className="message-error">{t("msg.approvalFailed")}</div>}
      <div className="message-actions">
        <button type="button" onClick={() => onView(run)}>
          {t("msg.detail")}
        </button>
        {asked && (
          <>
            <button type="button" disabled={busy} onClick={() => void answer(false)}>
              {t("msg.deny")}
            </button>
            {canDirectApprove && (
              <button type="button" className="primary" disabled={busy} onClick={() => void answer(true)}>
                {t("msg.allow")}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
};

const Group: React.FC<{ title: string; count: number; children: React.ReactNode }> = ({
  title,
  count,
  children,
}) =>
  count > 0 ? (
    <section className="message-group" aria-label={title}>
      <h3>{title}</h3>
      {children}
    </section>
  ) : null;

export interface MessageCenterProps {
  tabs: HeronTabModule[];
  attention: ModuleAttentionState;
  /** The chat on screen: its requests and replies are not repeated here. */
  focusedSessionId: string | null;
  notifications?: NotificationSettings;
  onNavigateToSession: (moduleType: string, workspaceId: string, sessionId: string) => void;
  onNavigateTab: (tabId: string, workspaceId?: string) => void;
  onActiveRunsChange: (runs: AgentActiveRun[]) => void;
}

/** Topbar "Messages": everything that asks for attention, and the background jobs. */
export const MessageCenter: React.FC<MessageCenterProps> = ({
  tabs,
  attention,
  focusedSessionId,
  notifications = DEFAULT_NOTIFICATION_SETTINGS,
  onNavigateToSession,
  onNavigateTab,
  onActiveRunsChange,
}) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [runs, setRuns] = useState<AgentActiveRun[]>([]);
  const [stored, setStored] = useState(loadStored);
  const [answered, setAnswered] = useState<string[]>([]);
  const [closedCards, setClosedCards] = useState<string[]>([]);
  const [toasts, setToasts] = useState<ToastNotice[]>([]);
  const wrapRef = useRef<HTMLDivElement>(null);
  const focusedRef = useRef(focusedSessionId);
  focusedRef.current = focusedSessionId;
  const notificationsRef = useRef(notifications);
  notificationsRef.current = notifications;
  const tabsRef = useRef(tabs);
  tabsRef.current = tabs;
  const tRef = useRef(t);
  tRef.current = t;
  const navSessionRef = useRef(onNavigateToSession);
  navSessionRef.current = onNavigateToSession;
  const navTabRef = useRef(onNavigateTab);
  navTabRef.current = onNavigateTab;
  const notifiedIdsRef = useRef<Set<string>>(new Set());
  const runsInitializedRef = useRef(false);
  const toastTimersRef = useRef<Map<string, number>>(new Map());

  const rememberNotified = useCallback((key: string): boolean => {
    const set = notifiedIdsRef.current;
    if (set.has(key)) return false;
    set.add(key);
    if (set.size > NOTIFIED_LIMIT) {
      const oldest = set.values().next().value;
      if (oldest) set.delete(oldest);
    }
    return true;
  }, []);

  const dismissToast = useCallback((id: string) => {
    const timer = toastTimersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (notice: ToastNotice) => {
      const prevTimer = toastTimersRef.current.get(notice.id);
      if (prevTimer !== undefined) window.clearTimeout(prevTimer);
      setToasts((prev) => {
        const next = [notice, ...prev.filter((item) => item.id !== notice.id)];
        const dropped = next.slice(TOAST_LIMIT);
        for (const item of dropped) {
          const timer = toastTimersRef.current.get(item.id);
          if (timer !== undefined) {
            window.clearTimeout(timer);
            toastTimersRef.current.delete(item.id);
          }
        }
        return next.slice(0, TOAST_LIMIT);
      });
      const delay = notice.tone === "danger" ? 8000 : 5000;
      const timer = window.setTimeout(() => dismissToast(notice.id), delay);
      toastTimersRef.current.set(notice.id, timer);
    },
    [dismissToast]
  );

  useEffect(() => {
    return () => {
      for (const timer of toastTimersRef.current.values()) {
        window.clearTimeout(timer);
      }
      toastTimersRef.current.clear();
    };
  }, []);

  const handleJobFinished = useCallback(
    (job: JobRecord) => {
      if (job.status !== "done" && job.status !== "failed") return;
      const key = `job:${job.id}:${job.status}`;
      if (!rememberNotified(key)) return;
      const notif = notificationsRef.current;
      const failed = job.status === "failed";
      const title = tRef.current(failed ? "msg.jobFailed" : "msg.jobDone", {
        title: job.title,
      });
      const body = job.message || "";
      if (isAppBackgrounded()) {
        if (notif.desktopSystem) {
          void hostBridge.sendNotification({ title, body });
        }
      } else if (notif.inAppToast) {
        pushToast({
          id: key,
          tone: failed ? "danger" : "success",
          title,
          sub: body || undefined,
          onView: () => {
            const tab = tabsRef.current.find((item) =>
              item.jobKinds?.some((prefix) => job.kind.startsWith(prefix))
            );
            if (!tab) {
              setOpen(true);
              return;
            }
            setOpen(false);
            navTabRef.current(
              tab.id,
              tab.navigationMode === "directory" ? job.workspace_id : undefined
            );
          },
        });
      }
    },
    [pushToast, rememberNotified]
  );

  const { jobs, reload } = useJobs(undefined, { onFinished: handleJobFinished });
  const cancel = useJobCancelAction(() => void reload());

  useEffect(() => {
    let stopped = false;
    const poll = async () => {
      try {
        const next = await api.listActiveAgentRuns();
        if (stopped) return;
        setRuns(next);
        onActiveRunsChange(next);
        setStored((prev) => fileRuns(prev, next, focusedRef.current));

        if (!runsInitializedRef.current) {
          runsInitializedRef.current = true;
          for (const run of next) {
            if (run.status === "waiting_approval" && run.pending_approval?.approval_id) {
              rememberNotified(`apr:${run.pending_approval.approval_id}`);
            } else if (run.status === "done" || run.status === "error") {
              rememberNotified(`run:${run.run_id}:${run.status}`);
            }
          }
          return;
        }

        const notif = notificationsRef.current;
        const backgrounded = isAppBackgrounded();
        for (const run of next) {
          const workspace = run.workspace_title || run.workspace_id;
          if (run.status === "waiting_approval" && run.pending_approval?.approval_id) {
            const key = `apr:${run.pending_approval.approval_id}`;
            if (rememberNotified(key) && backgrounded && notif.desktopSystem) {
              const title = tRef.current("msg.desktopApproval", {
                title: run.pending_approval.title || tRef.current("msg.approval"),
              });
              const body = run.pending_approval.summary || run.pending_approval.command || workspace;
              void hostBridge.sendNotification({ title, body });
            }
            continue;
          }
          if (run.status !== "done" && run.status !== "error") continue;
          const key = `run:${run.run_id}:${run.status}`;
          if (!rememberNotified(key)) continue;
          const failed = run.status === "error";
          const title = tRef.current(failed ? "msg.replyError" : "msg.replyDone", {
            title: run.session_title,
          });
          if (backgrounded) {
            if (notif.desktopSystem) {
              void hostBridge.sendNotification({ title, body: workspace });
            }
          } else if (run.session_id !== focusedRef.current && notif.inAppToast) {
            pushToast({
              id: key,
              tone: failed ? "danger" : "success",
              title,
              sub: workspace,
              onView: () => {
                setOpen(false);
                setStored((prev) => markSeen(prev, [run.run_id]));
                navSessionRef.current(run.module_type, run.workspace_id, run.session_id);
              },
            });
          }
        }
      } catch {
        // ignore transient polling errors
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 2500);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [onActiveRunsChange, pushToast, rememberNotified]);

  useEffect(() => {
    if (!focusedSessionId) return;
    setStored((prev) =>
      markSeen(prev, prev.replies.filter((r) => r.sessionId === focusedSessionId).map((r) => r.runId))
    );
  }, [focusedSessionId]);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify(stored));
    } catch {
      // ignore storage errors
    }
  }, [stored]);

  useEffect(() => {
    if (!open) return;
    void attention.refresh();
    const onDown = (e: MouseEvent) => {
      if (cancel.confirmJob) return;
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !cancel.confirmJob) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, cancel.confirmJob, attention.refresh]);

  const approvals = runs.filter(
    (r) =>
      r.status === "waiting_approval" &&
      r.session_id !== focusedSessionId &&
      !answered.includes(r.pending_approval?.approval_id ?? "")
  );
  const cards = approvals.filter((r) => !closedCards.includes(r.pending_approval?.approval_id ?? ""));
  const failedReplies = stored.replies.filter((r) => r.failed);
  const doneReplies = stored.replies.filter((r) => !r.failed);
  const listed = jobs.filter((j) => !stored.hiddenJobs.includes(j.id));
  const failedJobs = listed.filter((j) => j.status === "failed");
  const activeJobs = listed.filter(isActiveJob);
  const endedJobs = listed.filter((j) => !isActiveJob(j) && j.status !== "failed");
  const due = tabs.flatMap((tab) => {
    const status = attention.statuses.find((s) => s.module_id === tab.id);
    if (!tab.attention || !status?.remind || status.count <= 0) return [];
    return [{ tab, texts: tab.attention, count: status.count }];
  });

  const waitingCount = approvals.length + failedReplies.length + failedJobs.length;
  const doneCount = doneReplies.length + endedJobs.length;
  const total = waitingCount + activeJobs.length + due.length + doneCount;

  // Queued jobs have not started, so they do not pull the percentage down.
  const running = activeJobs.filter((j) => j.status === "running");
  const measured = running.filter((j) => !j.indeterminate);
  const average = measured.reduce((sum, j) => sum + j.progress, 0) / (measured.length || 1);

  const viewRun = (run: AgentActiveRun) => {
    setOpen(false);
    setClosedCards((prev) => [...prev, run.pending_approval?.approval_id ?? ""]);
    onNavigateToSession(run.module_type, run.workspace_id, run.session_id);
  };
  const viewReply = (reply: Reply) => {
    setOpen(false);
    setStored((prev) => markSeen(prev, [reply.runId]));
    onNavigateToSession(reply.moduleType, reply.workspaceId, reply.sessionId);
  };
  const answer = (approvalId: string) => setAnswered((prev) => [...prev, approvalId]);
  const moduleOf = (job: JobRecord) =>
    tabs.find((tab) => tab.jobKinds?.some((prefix) => job.kind.startsWith(prefix)));
  const viewJob = (job: JobRecord) => {
    const tab = moduleOf(job);
    if (!tab) return;
    setOpen(false);
    onNavigateTab(tab.id, tab.navigationMode === "directory" ? job.workspace_id : undefined);
  };
  const hideJob = (job: JobRecord) =>
    setStored((prev) => ({ ...prev, hiddenJobs: [...prev.hiddenJobs, job.id].slice(-KEPT) }));

  const jobRow = (job: JobRecord) => (
    <JobRow
      key={job.id}
      job={job}
      cancellingId={cancel.cancellingId}
      onStop={cancel.requestStop}
      onView={moduleOf(job) ? viewJob : undefined}
      onDismiss={hideJob}
    />
  );
  const replyRow = (reply: Reply) => (
    <Row
      key={reply.runId}
      tone={reply.failed ? "danger" : "success"}
      title={t(reply.failed ? "msg.replyError" : "msg.replyDone", { title: reply.sessionTitle })}
      sub={reply.workspaceTitle}
    >
      <button type="button" onClick={() => viewReply(reply)}>
        {t("msg.view")}
      </button>
      <CloseButton onClick={() => setStored((prev) => markSeen(prev, [reply.runId]))} />
    </Row>
  );

  return (
    <div className="message-center" ref={wrapRef}>
      <button
        type="button"
        className="message-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square" aria-hidden="true">
          <path d="M6 17V10a6 6 0 0 1 12 0v7M3.5 17h17M10 21h4" />
        </svg>
        <span>{t("msg.title")}</span>
        {running.length > 0 && (
          <span
            className={`message-trigger-bar${measured.length ? "" : " is-indeterminate"}`}
            role="progressbar"
            aria-valuenow={measured.length ? Math.round(average * 100) : undefined}
          >
            <span style={measured.length ? { width: `${Math.round(average * 100)}%` } : undefined} />
          </span>
        )}
        {waitingCount > 0 && <span className="message-count">{waitingCount}</span>}
      </button>

      {open && (
        <div className="message-panel" role="dialog" aria-label={t("msg.title")}>
          {total === 0 && <div className="message-empty muted">{t("msg.empty")}</div>}
          <Group title={t("msg.waiting")} count={waitingCount}>
            {approvals.map((run) => (
              <Approval key={run.run_id} run={run} onView={viewRun} onAnswered={answer} />
            ))}
            {failedReplies.map(replyRow)}
            {failedJobs.map(jobRow)}
          </Group>
          <Group title={t("msg.running")} count={activeJobs.length}>
            {activeJobs.map(jobRow)}
          </Group>
          <Group title={t("msg.today")} count={due.length}>
            {due.map(({ tab, texts, count }) => (
              <Row key={tab.id} tone="warning" title={t(texts.textKey, { count })} sub={t(tab.labelKey)}>
                <button
                  type="button"
                  className="primary"
                  onClick={() => {
                    setOpen(false);
                    onNavigateTab(tab.id, texts.opens);
                  }}
                >
                  {t(texts.actionKey)}
                </button>
              </Row>
            ))}
          </Group>
          <Group title={t("msg.done")} count={doneCount}>
            {doneReplies.map(replyRow)}
            {endedJobs.map(jobRow)}
          </Group>
        </div>
      )}

      {!open && cards.length > 0 && (
        <div className={`message-popup${cards.length > 1 ? " has-more" : ""}`} role="alertdialog" aria-label={t("msg.approval")}>
          <Approval
            key={cards[0].pending_approval?.approval_id}
            run={cards[0]}
            onView={viewRun}
            onAnswered={answer}
            onClose={() =>
              setClosedCards((prev) => [...prev, cards[0].pending_approval?.approval_id ?? ""])
            }
          />
        </div>
      )}

      {!open && cards.length === 0 && (
        <NotificationToasts items={toasts} onDismiss={dismissToast} />
      )}

      <CancelJobConfirmModal
        job={cancel.confirmJob}
        busy={cancel.confirmJob !== null && cancel.cancellingId === cancel.confirmJob.id}
        onKeepAndStop={(j) => void cancel.executeCancel(j, false)}
        onRollbackAndStop={(j) => void cancel.executeCancel(j, true)}
        onClose={cancel.closeConfirm}
      />
    </div>
  );
};
