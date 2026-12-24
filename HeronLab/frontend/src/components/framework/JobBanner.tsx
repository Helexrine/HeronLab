import React from "react";
import type { JobRecord } from "../../api";
import { useI18n } from "../../i18n";
import {
  CancelJobConfirmModal,
  formatJobElapsed,
  formatJobProgressSummary,
  isActiveJob,
  useJobCancelAction,
  useJobWaitText,
} from "../TaskProgressCenter";

export interface JobBannerProps {
  /** Newest first. */
  jobs: JobRecord[];
  onCancelled: () => void;
  /** Where the details of a failed job can be seen. */
  failedAction?: { label: string; onClick: () => void };
}

/** Whether `JobBanner` has something to show: a running job, or a failed last one. */
export function hasJobBanner(jobs: JobRecord[]): boolean {
  return jobs.some(isActiveJob) || jobs[0]?.status === "failed";
}

/** Progress of the running job with a stop button, or the error of the last one. */
export const JobBanner: React.FC<JobBannerProps> = ({ jobs, onCancelled, failedAction }) => {
  const { t } = useI18n();
  const active = jobs.find(isActiveJob) ?? null;
  const waitText = useJobWaitText();
  const cancel = useJobCancelAction(onCancelled);

  if (!active) {
    const failed = jobs[0]?.status === "failed" ? jobs[0] : null;
    if (!failed) return null;
    const reason = failed.error || failed.message;
    return (
      <div className="job-banner job-banner--failed">
        <span className="badge failed">{t("syllabus.jobBanner.failed")}</span>
        <span className="job-banner-text" title={reason}>
          {[failed.title, reason].filter(Boolean).join(" — ")}
        </span>
        {failedAction && (
          <button type="button" onClick={failedAction.onClick}>
            {failedAction.label}
          </button>
        )}
      </div>
    );
  }

  const stopping = active.status === "cancelling" || cancel.cancellingId === active.id;
  const facts = [
    active.title,
    ...(active.status === "queued"
      ? [waitText(active)]
      : [formatJobProgressSummary(active), formatJobElapsed(active)]),
  ].filter(Boolean);

  return (
    <>
      <div className="job-banner job-banner--running">
        <span className={`badge ${active.status}`}>
          {active.status === "cancelling"
            ? t("common.stopping")
            : active.status === "queued"
              ? t("job.status.queued")
              : t("syllabus.jobBanner.running")}
        </span>
        <span className="job-banner-text" title={active.message}>
          {facts.join(" · ")}
          {active.message ? ` — ${active.message}` : ""}
        </span>
        {active.cancellable !== false && (
          <button
            type="button"
            className="job-stop-btn"
            disabled={stopping}
            onClick={() => cancel.requestStop(active)}
          >
            {stopping ? t("common.stopping") : t("common.stop")}
          </button>
        )}
      </div>
      <CancelJobConfirmModal
        job={cancel.confirmJob}
        busy={cancel.confirmJob !== null && cancel.cancellingId === cancel.confirmJob.id}
        onKeepAndStop={(j) => void cancel.executeCancel(j, false)}
        onRollbackAndStop={(j) => void cancel.executeCancel(j, true)}
        onClose={cancel.closeConfirm}
      />
    </>
  );
};
