import React, { useEffect, useRef, useState } from "react";
import type { JobRecord, SyllabusDetail } from "../../api";
import {
  CancelJobConfirmModal,
  formatJobElapsed,
  formatJobProgressSummary,
  isActiveJob,
  useJobCancelAction,
  useTickNow,
} from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";

export interface SyllabusHeaderBarProps {
  detail: SyllabusDetail | null;
  mode: "browse" | "maintain";
  jobs: JobRecord[];
  msg: string;
  onToggleMode: () => void;
  onRefresh: () => void;
  onRenameClick: () => void;
  onViewLogsClick: () => void;
  onResetLayout: () => void;
  onDeleteClick: () => void;
  onEnterMaintain: () => void;
}

export const SyllabusHeaderBar: React.FC<SyllabusHeaderBarProps> = ({
  detail,
  mode,
  jobs,
  msg,
  onToggleMode,
  onRefresh,
  onRenameClick,
  onViewLogsClick,
  onResetLayout,
  onDeleteClick,
  onEnterMaintain,
}) => {
  const { lang, t } = useI18n();
  const isZh = lang === "zh";
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const activeJobs = jobs.filter(isActiveJob);
  const nowMs = useTickNow(activeJobs.length > 0);
  const cancel = useJobCancelAction(onRefresh);
  const latestJob = jobs[0];
  const failedJob = activeJobs.length === 0 && latestJob?.status === "failed" ? latestJob : null;
  const showJobBanner = mode === "browse" && (activeJobs.length > 0 || failedJob !== null);
  const primaryActive = activeJobs[0] ?? null;
  const primaryActiveProgress = primaryActive ? formatJobProgressSummary(primaryActive) : "";
  const primaryActiveElapsed = primaryActive ? formatJobElapsed(primaryActive, nowMs) : "";
  const primaryStopping =
    primaryActive !== null &&
    (primaryActive.status === "cancelling" || cancel.cancellingId === primaryActive.id);

  const metaChunks: string[] = [];
  if (detail) {
    if (detail.exam_board) metaChunks.push(detail.exam_board);
    if (detail.spec_code) metaChunks.push(detail.spec_code);
    if (detail.spec_version) metaChunks.push(detail.spec_version);
    metaChunks.push(detail.status);
    metaChunks.push(`${detail.point_count} ${t("textbook.stepA.points")}`);
  }

  return (
    <div className="panel syl-header-panel">
      <div className="panel-header-bar" style={{ marginBottom: msg || showJobBanner ? 8 : 0, paddingBottom: msg || showJobBanner ? 10 : 0, borderBottom: msg || showJobBanner ? undefined : "none" }}>
        <div style={{ minWidth: 0 }}>
          <div className="ws-title-row">
            <h2 style={{ border: "none", padding: 0, margin: 0 }}>
              {detail ? detail.title : t("tab.syllabus")}
            </h2>
            {detail && (
              <button
                type="button"
                className="ws-rename-btn"
                onClick={onRenameClick}
                title={t("common.rename")}
                aria-label={t("common.rename")}
              >
                <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
                  <path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z" strokeLinejoin="round" />
                </svg>
              </button>
            )}
          </div>
          {detail && (
            <div className="path-ellipsis">
              {metaChunks.join(" · ")}
            </div>
          )}
        </div>

        {detail && (
          <div className="action-bar-nowrap syl-header-actions">
            <button
              type="button"
              onClick={onRefresh}
              title={t("common.refresh")}
              aria-label={t("common.refresh")}
            >
              {t("common.refresh")}
            </button>
            <button
              type="button"
              className={mode === "maintain" ? "primary" : ""}
              onClick={onToggleMode}
            >
              {mode === "maintain" ? t("syllabus.mode.backToBrowse") : t("syllabus.mode.maintain")}
            </button>
            <div className="syl-more-wrap" ref={menuRef}>
              <button
                type="button"
                className="syl-more-trigger"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                aria-label={t("syllabus.menu.more")}
                title={t("syllabus.menu.more")}
                onClick={() => setMenuOpen((v) => !v)}
              >
                ⋯
              </button>
              {menuOpen && (
                <div className="syl-more-menu" role="menu">
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    onClick={() => {
                      setMenuOpen(false);
                      onRenameClick();
                    }}
                  >
                    {t("syllabus.menu.rename")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    onClick={() => {
                      setMenuOpen(false);
                      onViewLogsClick();
                    }}
                  >
                    {t("syllabus.menu.viewLogs")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    disabled={mode !== "maintain"}
                    title={mode !== "maintain" ? t("syllabus.menu.resetLayoutMaintainOnly") : t("syllabus.menu.resetLayout")}
                    onClick={() => {
                      setMenuOpen(false);
                      onResetLayout();
                    }}
                  >
                    {t("syllabus.menu.resetLayout")}
                  </button>
                  <div className="syl-more-divider" role="separator" />
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item syl-more-item--danger"
                    onClick={() => {
                      setMenuOpen(false);
                      onDeleteClick();
                    }}
                  >
                    {t("syllabus.menu.delete")}
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {showJobBanner && primaryActive && (
        <div className="syl-job-banner syl-job-banner--running">
          <span className={`badge ${primaryActive.status}`}>
            {primaryActive.status === "cancelling"
              ? isZh
                ? "终止中"
                : "Stopping"
              : t("syllabus.jobBanner.running")}
          </span>
          <span className="syl-job-banner-text" title={primaryActive.message}>
            {primaryActive.title}
            {primaryActiveProgress ? ` · ${primaryActiveProgress}` : ""}
            {primaryActiveElapsed ? ` · ${primaryActiveElapsed}` : ""}
            {primaryActive.message ? ` — ${primaryActive.message}` : ""}
          </span>
          {primaryActive.cancellable !== false && (
            <button
              type="button"
              className="job-stop-btn"
              disabled={primaryStopping}
              onClick={() => cancel.requestStop(primaryActive)}
            >
              {primaryStopping ? (isZh ? "终止中…" : "Stopping…") : isZh ? "终止" : "Stop"}
            </button>
          )}
        </div>
      )}

      {showJobBanner && failedJob && (
        <div className="syl-job-banner syl-job-banner--failed">
          <span className="badge failed">{t("syllabus.jobBanner.failed")}</span>
          <span className="syl-job-banner-text" title={failedJob.error || failedJob.message}>
            {failedJob.title}
            {failedJob.error || failedJob.message ? ` — ${failedJob.error || failedJob.message}` : ""}
          </span>
          <button type="button" onClick={onEnterMaintain}>
            {t("syllabus.jobBanner.openMaintain")}
          </button>
        </div>
      )}

      {msg && (
        <div
          className={`status-inline ${
            msg.startsWith("Error:") ? "status-inline--error" : ""
          }`}
        >
          {msg}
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
