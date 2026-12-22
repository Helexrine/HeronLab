import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, JobRecord } from "../api";
import { TranslationKey, useI18n } from "../i18n";
import "./TaskProgressCenter.css";

const ACTIVE = new Set(["queued", "running", "cancelling"]);

export const isActiveJob = (j: JobRecord) => ACTIVE.has(j.status);

/** Ticks every second while `enabled` is true so elapsed timers stay live. */
export function useTickNow(enabled: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!enabled) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [enabled]);
  return now;
}

/** Polls the backend job list; fires onFinished when a tracked job leaves the running state. */
export function useJobs(
  workspaceId?: string,
  options?: { onFinished?: (job: JobRecord) => void; enabled?: boolean }
): { jobs: JobRecord[]; reload: () => Promise<void> } {
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  /** Null until the first list has arrived. */
  const prevStatus = useRef<Record<string, string> | null>(null);
  const onFinishedRef = useRef(options?.onFinished);
  onFinishedRef.current = options?.onFinished;
  const workspaceRef = useRef(workspaceId);
  workspaceRef.current = workspaceId;
  const enabled = options?.enabled ?? true;

  const reload = useCallback(async () => {
    try {
      const list = await api.listJobs(workspaceId);
      if (workspaceRef.current !== workspaceId) return;
      const previous = prevStatus.current;
      prevStatus.current = Object.fromEntries(list.map((j) => [j.id, j.status]));
      for (const j of list) {
        // A job can also start and finish between two polls.
        const wasOpen = previous !== null && (!previous[j.id] || ACTIVE.has(previous[j.id]));
        if (wasOpen && !ACTIVE.has(j.status)) onFinishedRef.current?.(j);
      }
      setJobs(list);
    } catch {
      /* backend may be starting up; retry on next tick */
    }
  }, [workspaceId]);

  const hasActive = jobs.some(isActiveJob);

  useEffect(() => {
    if (!enabled) return;
    prevStatus.current = null;
    reload();
  }, [reload, enabled]);

  useEffect(() => {
    if (!enabled) return;
    const timer = setInterval(reload, hasActive ? 1500 : 5000);
    return () => clearInterval(timer);
  }, [reload, hasActive, enabled]);

  return { jobs, reload };
}

function useStageLabel() {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";
  return (stage?: string) => {
    if (!stage) return "";
    const fallbacks: Record<string, string> = isZh
      ? {
          refining: "章节精炼",
          extracting_part: "拆解模块",
          coarse_mapping: "粗映射",
          refined_mapping: "精映射",
          recompute_stale: "重算过期映射",
          stage1_signals: "分析文档结构",
          stage1_llm: "识别模块",
          stage2_extract: "提取考点",
          stage2_appendix: "整理附录",
          cancelled: "已终止",
        }
      : {
          refining: "Refining chapters",
          extracting_part: "Extracting part",
          coarse_mapping: "Coarse mapping",
          refined_mapping: "Refined mapping",
          recompute_stale: "Recomputing stale mappings",
          stage1_signals: "Analyzing structure",
          stage1_llm: "Detecting parts",
          stage2_extract: "Extracting points",
          stage2_appendix: "Cleaning appendix",
          cancelled: "Cancelled",
        };
    if (stage in fallbacks) return fallbacks[stage];
    const key = `job.stage.${stage}` as TranslationKey;
    const label = t(key);
    return label || stage;
  };
}

export function formatJobElapsed(job: JobRecord, nowMs: number): string {
  if (!job.started_at) return "";
  const start = Date.parse(job.started_at);
  if (Number.isNaN(start)) return "";
  const end = job.finished_at ? Date.parse(job.finished_at) : nowMs;
  const s = Math.max(0, Math.round((end - start) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

export function formatJobProgressSummary(job: JobRecord): string {
  const active = isActiveJob(job);
  if (active && job.indeterminate) return "";
  const pct = `${Math.round(Math.max(0, Math.min(1, job.progress)) * 100)}%`;
  if (job.progress_current != null && job.progress_total != null && job.progress_total > 0) {
    return `${job.progress_current}/${job.progress_total} · ${pct}`;
  }
  return active || job.status === "done" ? pct : "";
}

export const CancelJobConfirmModal: React.FC<{
  job: JobRecord | null;
  busy?: boolean;
  onKeepAndStop: (job: JobRecord) => void;
  onRollbackAndStop: (job: JobRecord) => void;
  onClose: () => void;
}> = ({ job, busy, onKeepAndStop, onRollbackAndStop, onClose }) => {
  const { lang } = useI18n();
  const isZh = lang === "zh";

  useEffect(() => {
    if (!job) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [job, busy, onClose]);

  if (!job) return null;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={isZh ? "终止任务" : "Stop task"}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="modal-dialog modal-dialog--narrow">
        <div className="modal-header">
          <span className="modal-title-badge">{isZh ? "终止任务" : "Stop Task"}</span>
          <button
            type="button"
            className="modal-close-btn"
            aria-label={isZh ? "关闭" : "Close"}
            disabled={busy}
            onClick={onClose}
          >
            {"\u00D7"}
          </button>
        </div>
        <div className="job-cancel-modal-body">
          <strong>{job.title}</strong>
          <div className="muted">
            {isZh
              ? "此任务支持回滚。请选择如何处理本次已完成的映射结果："
              : "This task supports rollback. Choose how to handle already completed mapping changes:"}
          </div>
        </div>
        <div className="job-cancel-modal-actions">
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={() => onKeepAndStop(job)}
          >
            {isZh ? "保留目前已有结果并终止" : "Keep completed results & stop"}
          </button>
          <button
            type="button"
            className="is-danger"
            disabled={busy}
            onClick={() => onRollbackAndStop(job)}
          >
            {isZh ? "不保留，回滚本次结果并终止" : "Discard & rollback changes"}
          </button>
          <button type="button" disabled={busy} onClick={onClose}>
            {isZh ? "继续运行" : "Continue running"}
          </button>
        </div>
      </div>
    </div>
  );
};

export function useJobCancelAction(onCancelled?: () => void) {
  const [confirmJob, setConfirmJob] = useState<JobRecord | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);

  const executeCancel = useCallback(
    async (job: JobRecord, rollback: boolean) => {
      setCancellingId(job.id);
      try {
        await api.cancelJob(job.id, rollback);
        setConfirmJob(null);
        onCancelled?.();
      } catch {
        /* polling will refresh authoritative job state */
      } finally {
        setCancellingId(null);
      }
    },
    [onCancelled]
  );

  const requestStop = useCallback(
    (job: JobRecord) => {
      if (job.supports_rollback) {
        setConfirmJob(job);
      } else {
        void executeCancel(job, false);
      }
    },
    [executeCancel]
  );

  return {
    confirmJob,
    cancellingId,
    requestStop,
    executeCancel,
    closeConfirm: () => setConfirmJob(null),
  };
}

const ProgressBar: React.FC<{
  value: number;
  status: JobRecord["status"];
  indeterminate?: boolean;
}> = ({ value, status, indeterminate }) => {
  const isIndeterminate = Boolean(indeterminate) && (status === "queued" || status === "running");
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  return (
    <div
      className={`progress-track progress-${status}${isIndeterminate ? " progress-indeterminate" : ""}`}
      role="progressbar"
      aria-valuenow={isIndeterminate ? undefined : pct}
    >
      <div className="progress-fill" style={isIndeterminate ? undefined : { width: `${pct}%` }} />
    </div>
  );
};

const JobRow: React.FC<{
  job: JobRecord;
  nowMs: number;
  compact?: boolean;
  cancellingId: string | null;
  onStop: (job: JobRecord) => void;
}> = ({ job, nowMs, compact, cancellingId, onStop }) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";
  const stageLabel = useStageLabel();
  const [showLogs, setShowLogs] = useState(false);
  const active = isActiveJob(job);
  const isStopping = job.status === "cancelling" || cancellingId === job.id;
  const elapsedText = formatJobElapsed(job, nowMs);
  const pct = Math.round(Math.max(0, Math.min(1, job.progress)) * 100);
  const showCount =
    !(active && job.indeterminate) &&
    job.progress_current != null &&
    job.progress_total != null &&
    job.progress_total > 0;

  return (
    <div className="job-row">
      <div className="job-row-head">
        <span className={`badge ${job.status}`}>{job.status}</span>
        <strong className="job-row-title" title={job.title}>
          {job.title}
        </strong>
        <span className="muted job-row-meta">
          {showCount ? <span className="job-row-count">{job.progress_current}/{job.progress_total}</span> : null}
          {active && job.indeterminate ? "" : active || job.status === "done" ? `${pct}%` : ""}{" "}
          {elapsedText}
        </span>
        {active && job.cancellable !== false && (
          <button
            type="button"
            className="job-stop-btn"
            disabled={isStopping}
            onClick={() => onStop(job)}
          >
            {isStopping ? (isZh ? "终止中…" : "Stopping…") : isZh ? "终止" : "Stop"}
          </button>
        )}
      </div>
      {(active || job.status === "failed") && (
        <ProgressBar value={job.progress} status={job.status} indeterminate={job.indeterminate} />
      )}
      <div className="job-row-msg muted" title={job.message}>
        {active && job.stage ? `${stageLabel(job.stage)} · ` : ""}
        {job.message}
      </div>
      {!compact || job.status === "failed" ? (
        <>
          <button type="button" className="job-log-toggle" onClick={() => setShowLogs((v) => !v)}>
            {showLogs ? t("job.hideLogs") : t("job.logs")}
          </button>
          {showLogs && <div className="mono-box job-log-box">{job.logs.join("\n")}</div>}
        </>
      ) : null}
    </div>
  );
};

/** Embedded in a step card: shows the latest relevant job (active / failed / last finished). */
export const InlineJobProgress: React.FC<{
  jobs: JobRecord[];
  kinds: string[];
  onReload?: () => void;
}> = ({ jobs, kinds, onReload }) => {
  const relevant = jobs.filter((j) => kinds.includes(j.kind));
  const active = relevant.filter(isActiveJob);
  const shown = active.length > 0 ? active : relevant.slice(0, 1);
  const nowMs = useTickNow(active.length > 0);
  const cancel = useJobCancelAction(onReload);
  if (shown.length === 0) return null;
  return (
    <div className="inline-progress">
      {shown.map((j) => (
        <JobRow
          key={j.id}
          job={j}
          nowMs={nowMs}
          compact
          cancellingId={cancel.cancellingId}
          onStop={cancel.requestStop}
        />
      ))}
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

/** Topbar pill: always visible; expands into a drawer listing every job with progress and logs. */
export const TopbarTaskPill: React.FC = () => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const { jobs, reload } = useJobs(undefined);
  const wrapRef = useRef<HTMLDivElement>(null);

  const active = jobs.filter(isActiveJob);
  const nowMs = useTickNow(active.length > 0);
  const cancel = useJobCancelAction(() => {
    void reload();
  });

  const determinateActive = active.filter((j) => !j.indeterminate);
  const pillIndeterminate = active.length > 0 && determinateActive.length === 0;
  const avg = determinateActive.length
    ? determinateActive.reduce((a, j) => a + j.progress, 0) / determinateActive.length
    : 0;
  const leadElapsed = active.length > 0 ? formatJobElapsed(active[0], nowMs) : "";

  useEffect(() => {
    if (!open) return;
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
  }, [open, cancel.confirmJob]);

  return (
    <div className="task-pill-wrap" ref={wrapRef}>
      <button
        type="button"
        className={`task-pill ${active.length ? "is-active" : ""}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span aria-hidden="true">{active.length ? "\u25D4" : "\u2630"}</span>
        {active.length ? (
          <>
            <span className="task-pill-count">{active.length}</span>
            <span className={`task-pill-bar${pillIndeterminate ? " is-indeterminate" : ""}`}>
              <span style={pillIndeterminate ? undefined : { width: `${Math.round(avg * 100)}%` }} />
            </span>
            <span>{pillIndeterminate ? leadElapsed || "…" : `${Math.round(avg * 100)}%`}</span>
          </>
        ) : (
          <span>{t("job.pill.idle")}</span>
        )}
      </button>
      {open && (
        <div className="task-drawer" role="dialog" aria-label={t("job.drawer.title")}>
          <div className="task-drawer-head">
            <strong>{t("job.drawer.title")}</strong>
            <button type="button" className="modal-close-btn" aria-label={t("common.close")} onClick={() => setOpen(false)}>
              {"\u00D7"}
            </button>
          </div>
          <div className="task-drawer-body">
            {jobs.length === 0 ? (
              <div className="muted">{t("job.empty")}</div>
            ) : (
              jobs.slice(0, 20).map((j) => (
                <JobRow
                  key={j.id}
                  job={j}
                  nowMs={nowMs}
                  cancellingId={cancel.cancellingId}
                  onStop={cancel.requestStop}
                />
              ))
            )}
          </div>
        </div>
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
