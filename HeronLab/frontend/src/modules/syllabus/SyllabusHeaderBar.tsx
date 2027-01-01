import React from "react";
import type { JobRecord } from "../../api";
import type { SyllabusDetail } from "./api";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { PageHeader } from "../../components/framework/PageHeader";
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
  /** Buttons before the one that switches the mode. */
  extraActions?: React.ReactNode;
  /** Module-wide buttons, there whether or not a syllabus is open. */
  moduleActions?: React.ReactNode;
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
  extraActions,
  moduleActions,
}) => {
  const { t } = useI18n();
  const isMaintain = mode === "maintain";
  const banner = !isMaintain && hasJobBanner(jobs) && (
    <JobBanner
      jobs={jobs}
      onCancelled={onRefresh}
      failedAction={{ label: t("syllabus.jobBanner.openMaintain"), onClick: onEnterMaintain }}
    />
  );

  if (!detail) {
    return (
      <PageHeader title={t("tab.syllabus")} actions={moduleActions} banner={banner} msg={msg} />
    );
  }

  return (
    <PageHeader
      title={detail.title}
      meta={[
        detail.exam_board ?? "",
        detail.spec_code ?? "",
        detail.spec_version ?? "",
        detail.status,
        `${detail.point_count} ${t("syllabus.stepA.points")}`,
      ].filter(Boolean)}
      onRename={onRenameClick}
      onRefresh={onRefresh}
      actions={
        <>
          {extraActions}
          <button type="button" className={isMaintain ? "primary" : ""} onClick={onToggleMode}>
            {isMaintain ? t("syllabus.mode.backToBrowse") : t("syllabus.mode.maintain")}
          </button>
          {moduleActions}
        </>
      }
      menuItems={[
        { id: "rename", label: t("syllabus.menu.rename"), onSelect: onRenameClick },
        { id: "logs", label: t("syllabus.menu.viewLogs"), onSelect: onViewLogsClick },
        {
          id: "reset-layout",
          label: t("syllabus.menu.resetLayout"),
          disabled: !isMaintain,
          title: isMaintain
            ? t("syllabus.menu.resetLayout")
            : t("syllabus.menu.resetLayoutMaintainOnly"),
          onSelect: onResetLayout,
        },
        {
          id: "delete",
          label: t("syllabus.menu.delete"),
          danger: true,
          onSelect: onDeleteClick,
        },
      ]}
      banner={banner}
      msg={msg}
    />
  );
};
