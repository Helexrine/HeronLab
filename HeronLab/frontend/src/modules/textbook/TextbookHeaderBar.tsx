import React from "react";
import type { JobRecord } from "../../api";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { PageHeader } from "../../components/framework/PageHeader";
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
  onJobCancelled: () => void;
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
  const { t } = useI18n();
  const isMaintain = mode === "maintain";
  const banner = !isMaintain && hasJobBanner(jobs) && (
    <JobBanner
      jobs={jobs}
      onCancelled={onJobCancelled}
      failedAction={{ label: t("syllabus.jobBanner.openMaintain"), onClick: onEnterMaintain }}
    />
  );

  if (!hasWorkspace) {
    return <PageHeader title={t("tab.textbook")} banner={banner} msg={msg} />;
  }

  return (
    <PageHeader
      title={title}
      meta={[
        subject ?? "",
        t("textbook.header.chapters", { count: totalChapters }),
        t("textbook.header.refined", { count: refinedChapters }),
      ].filter(Boolean)}
      onRename={onRenameClick}
      onRefresh={onRefresh}
      actions={
        <button type="button" className={isMaintain ? "primary" : ""} onClick={onToggleMode}>
          {isMaintain ? t("syllabus.mode.backToBrowse") : t("syllabus.mode.maintain")}
        </button>
      }
      menuItems={[
        { id: "rename", label: t("common.rename"), onSelect: onRenameClick },
        { id: "settings", label: t("textbook.toolSettings"), onSelect: onOpenSettings },
        {
          id: "obsidian",
          label: t("textbook.syncObsidian"),
          disabled: refinedChapters === 0,
          title:
            refinedChapters === 0
              ? t("textbook.header.noRefined")
              : t("textbook.syncObsidian"),
          onSelect: onPublishObsidian,
        },
        {
          id: "reset-layout",
          label: t("layout.reset"),
          disabled: !isMaintain,
          title: isMaintain
            ? t("layout.reset")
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
