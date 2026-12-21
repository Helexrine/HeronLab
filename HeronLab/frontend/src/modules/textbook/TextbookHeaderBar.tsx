import React, { useEffect, useRef, useState } from "react";
import { api, JobRecord } from "../../api";
import { isActiveJob } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";

export interface TextbookHeaderBarProps {
  title: string;
  subject?: string;
  hasWorkspace: boolean;
  totalChapters: number;
  refinedChapters: number;
  mode: "browse" | "maintain";
  jobs: JobRecord[];
  msg: string;
  onToggleMode: () => void;
  onRefresh: () => void;
  onRenameClick: () => void;
  onOpenSettings: () => void;
  onPublishObsidian: () => void;
  onResetLayout: () => void;
  onDeleteClick: () => void;
  onEnterMaintain: () => void;
  onJobCancelled?: () => void;
}

export const TextbookHeaderBar: React.FC<TextbookHeaderBarProps> = ({
  title,
  subject,
  hasWorkspace,
  totalChapters,
  refinedChapters,
  mode,
  jobs,
  msg,
  onToggleMode,
  onRefresh,
  onRenameClick,
  onOpenSettings,
  onPublishObsidian,
  onResetLayout,
  onDeleteClick,
  onEnterMaintain,
  onJobCancelled,
}) => {
  const { t, lang } = useI18n();
  const [menuOpen, setMenuOpen] = useState(false);
  const [stoppingJobId, setStoppingJobId] = useState<string | null>(null);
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
  const activeJob = activeJobs[0] ?? null;
  const latestJob = jobs[0];
  const failedJob = activeJobs.length === 0 && latestJob?.status === "failed" ? latestJob : null;
  const showJobBanner = mode === "browse" && (activeJob !== null || failedJob !== null);

  const metaChunks: string[] = [];
  if (hasWorkspace) {
    if (subject) metaChunks.push(subject);
    metaChunks.push(lang === "zh" ? `${totalChapters} 章` : `${totalChapters} chapters`);
    metaChunks.push(lang === "zh" ? `${refinedChapters} 已精炼` : `${refinedChapters} refined`);
  }

  const handleStopActiveJob = async () => {
    if (!activeJob || stoppingJobId) return;
    setStoppingJobId(activeJob.id);
    try {
      await api.cancelJob(activeJob.id, false);
      onJobCancelled?.();
    } catch {
      // Keep UI responsive; next poll refreshes job state
    } finally {
      setStoppingJobId(null);
    }
  };

  return (
    <div className="panel syl-header-panel">
      <div
        className="panel-header-bar"
        style={{
          marginBottom: msg || showJobBanner ? 8 : 0,
          paddingBottom: msg || showJobBanner ? 10 : 0,
          borderBottom: msg || showJobBanner ? undefined : "none",
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div className="ws-title-row">
            <h2 style={{ border: "none", padding: 0, margin: 0 }}>
              {hasWorkspace ? title : t("tab.textbook")}
            </h2>
            {hasWorkspace && (
              <button
                type="button"
                className="ws-rename-btn"
                onClick={onRenameClick}
                title={t("common.rename")}
                aria-label={t("common.rename")}
              >
                <svg
                  viewBox="0 0 16 16"
                  width="14"
                  height="14"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  aria-hidden="true"
                >
                  <path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z" strokeLinejoin="round" />
                </svg>
              </button>
            )}
          </div>
          {hasWorkspace && metaChunks.length > 0 && (
            <div className="path-ellipsis">{metaChunks.join(" · ")}</div>
          )}
        </div>

        {hasWorkspace && (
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
              {mode === "maintain"
                ? t("syllabus.mode.backToBrowse")
                : t("syllabus.mode.maintain")}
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
                    {t("common.rename")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    onClick={() => {
                      setMenuOpen(false);
                      onOpenSettings();
                    }}
                  >
                    {t("textbook.toolSettings")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    disabled={refinedChapters === 0}
                    title={
                      refinedChapters === 0
                        ? lang === "zh"
                          ? "暂无已精炼章节"
                          : "No refined chapters yet"
                        : t("textbook.syncObsidian")
                    }
                    onClick={() => {
                      setMenuOpen(false);
                      onPublishObsidian();
                    }}
                  >
                    {t("textbook.syncObsidian")}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="syl-more-item"
                    disabled={mode !== "maintain"}
                    title={
                      mode !== "maintain"
                        ? t("syllabus.menu.resetLayoutMaintainOnly")
                        : t("layout.reset")
                    }
                    onClick={() => {
                      setMenuOpen(false);
                      onResetLayout();
                    }}
                  >
                    {t("layout.reset")}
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

      {showJobBanner && activeJob && (
        <div className="syl-job-banner syl-job-banner--running">
          <span className="badge running">{t("syllabus.jobBanner.running")}</span>
          <span className="syl-job-banner-text" title={activeJob.message}>
            {activeJob.title} · {Math.round(activeJob.progress * 100)}%
            {activeJob.message ? ` — ${activeJob.message}` : ""}
          </span>
          <button
            type="button"
            className="tb-job-stop-btn"
            disabled={stoppingJobId === activeJob.id}
            onClick={() => void handleStopActiveJob()}
          >
            {stoppingJobId === activeJob.id
              ? lang === "zh"
                ? "停止中…"
                : "Stopping…"
              : lang === "zh"
                ? "停止"
                : "Stop"}
          </button>
        </div>
      )}

      {showJobBanner && failedJob && (
        <div className="syl-job-banner syl-job-banner--failed">
          <span className="badge failed">{t("syllabus.jobBanner.failed")}</span>
          <span className="syl-job-banner-text" title={failedJob.error || failedJob.message}>
            {failedJob.title}
            {failedJob.error || failedJob.message
              ? ` — ${failedJob.error || failedJob.message}`
              : ""}
          </span>
          <button type="button" onClick={onEnterMaintain}>
            {t("syllabus.jobBanner.openMaintain")}
          </button>
        </div>
      )}

      {msg && (
        <div
          className={`status-inline ${msg.startsWith("Error:") ? "status-inline--error" : ""}`}
        >
          {msg}
        </div>
      )}
    </div>
  );
};
