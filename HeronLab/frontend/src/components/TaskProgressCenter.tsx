import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, JobRecord } from "../api";
import { TranslationKey, useI18n } from "../i18n";

const ACTIVE = new Set(["queued", "running"]);

export const isActiveJob = (j: JobRecord) => ACTIVE.has(j.status);

/** Polls the backend job list; fires onFinished when a tracked job leaves the running state. */
export function useJobs(
  workspaceId?: string,
  options?: { onFinished?: (job: JobRecord) => void; enabled?: boolean }
): { jobs: JobRecord[]; reload: () => Promise<void> } {
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const prevStatus = useRef<Record<string, string>>({});
  const onFinishedRef = useRef(options?.onFinished);
  onFinishedRef.current = options?.onFinished;
  const enabled = options?.enabled ?? true;

  const reload = useCallback(async () => {
    try {
      const list = await api.listJobs(workspaceId);
      for (const j of list) {
        const before = prevStatus.current[j.id];
        if (before && ACTIVE.has(before) && !ACTIVE.has(j.status)) {
          onFinishedRef.current?.(j);
        }
        prevStatus.current[j.id] = j.status;
      }
      setJobs(list);
    } catch {
      /* backend may be starting up; retry on next tick */
    }
  }, [workspaceId]);

  const hasActive = jobs.some(isActiveJob);

  useEffect(() => {
    if (!enabled) return;
    prevStatus.current = {};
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
  const { t } = useI18n();
  return (stage?: string) => {
    if (!stage) return "";
    const key = `job.stage.${stage}` as TranslationKey;
    const label = t(key);
    return label || stage;
  };
}

function elapsed(job: JobRecord): string {
  if (!job.started_at) return "";
  const start = Date.parse(job.started_at);
  const end = job.finished_at ? Date.parse(job.finished_at) : Date.now();
  const s = Math.max(0, Math.round((end - start) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

const ProgressBar: React.FC<{ value: number; status: JobRecord["status"] }> = ({ value, status }) => (
  <div className={`progress-track progress-${status}`} role="progressbar" aria-valuenow={Math.round(value * 100)}>
    <div className="progress-fill" style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
  </div>
);

const JobRow: React.FC<{ job: JobRecord; compact?: boolean }> = ({ job, compact }) => {
  const { t } = useI18n();
  const stageLabel = useStageLabel();
  const [showLogs, setShowLogs] = useState(false);
  const active = isActiveJob(job);
  const pct = Math.round(job.progress * 100);

  return (
    <div className="job-row">
      <div className="job-row-head">
        <span className={`badge ${job.status}`}>{job.status}</span>
        <strong className="job-row-title" title={job.title}>
          {job.title}
        </strong>
        <span className="muted job-row-meta">
          {active || job.status === "done" ? `${pct}%` : ""} {elapsed(job)}
        </span>
      </div>
      {(active || job.status === "failed") && <ProgressBar value={job.progress} status={job.status} />}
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
export const InlineJobProgress: React.FC<{ jobs: JobRecord[]; kinds: string[] }> = ({ jobs, kinds }) => {
  const relevant = jobs.filter((j) => kinds.includes(j.kind));
  const active = relevant.filter(isActiveJob);
  const shown = active.length > 0 ? active : relevant.slice(0, 1);
  if (shown.length === 0) return null;
  return (
    <div className="inline-progress">
      {shown.map((j) => (
        <JobRow key={j.id} job={j} compact />
      ))}
    </div>
  );
};

/** Topbar pill: always visible; expands into a drawer listing every job with progress and logs. */
export const TopbarTaskPill: React.FC = () => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const { jobs } = useJobs(undefined);
  const wrapRef = useRef<HTMLDivElement>(null);

  const active = jobs.filter(isActiveJob);
  const avg = active.length ? active.reduce((a, j) => a + j.progress, 0) / active.length : 0;

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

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
            <span className="task-pill-bar">
              <span style={{ width: `${Math.round(avg * 100)}%` }} />
            </span>
            <span>{Math.round(avg * 100)}%</span>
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
              jobs.slice(0, 20).map((j) => <JobRow key={j.id} job={j} />)
            )}
          </div>
        </div>
      )}
    </div>
  );
};
