import React from "react";
import type { JobRecord } from "../../api";
import type { QuestionPaper } from "./api";
import { ImportStep } from "../../components/framework/import/ImportDialog";
import { InlineJobProgress, isActiveJob } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { SetRow } from "./SetRow";

/** The last step of an import: the sets that came in and what the checks found. */
export const ImportedSets: React.FC<{
  papers: QuestionPaper[];
  ids: string[];
  onOpen: (paper: QuestionPaper) => void;
  onAgain: () => void;
  onClose: () => void;
  /** What went wrong, shown above the sets. */
  children?: React.ReactNode;
}> = ({ papers, ids, onOpen, onAgain, onClose, children }) => {
  const { t } = useI18n();
  const added = papers.filter((paper) => ids.includes(paper.id));
  return (
    <ImportStep
      step={3}
      footer={
        <>
          <button type="button" onClick={onAgain}>
            {t("import.more")}
          </button>
          <button type="button" className="primary" onClick={onClose}>
            {t("common.close")}
          </button>
        </>
      }
    >
      {children}
      {added.length > 0 && (
        <>
          <p>{t("papers.importAdded", { count: added.length })}</p>
          <ul className="pp-sets">
            {added.map((paper) => (
              <SetRow key={paper.id} paper={paper} onOpen={onOpen} />
            ))}
          </ul>
        </>
      )}
    </ImportStep>
  );
};

/** An import job while it runs, and what it brought in. */
export const ImportJob: React.FC<{
  job: JobRecord;
  papers: QuestionPaper[];
  onOpen: (paper: QuestionPaper) => void;
  onAgain: () => void;
  onClose: () => void;
}> = ({ job, ...result }) => {
  const { t } = useI18n();
  if (isActiveJob(job)) {
    return (
      <ImportStep
        step={2}
        footer={
          <button type="button" className="primary" onClick={result.onClose}>
            {t("common.close")}
          </button>
        }
      >
        <InlineJobProgress jobs={[job]} kinds={[job.kind]} />
        <p className="muted">{t("papers.importRunning")}</p>
      </ImportStep>
    );
  }
  const ids = Array.isArray(job.result?.paper_ids) ? job.result.paper_ids : [];
  const note = typeof job.result?.note === "string" ? job.result.note : "";
  return (
    <ImportedSets ids={ids} {...result}>
      {job.status !== "done" && <InlineJobProgress jobs={[job]} kinds={[job.kind]} />}
      {note && <div className="status-inline status-inline--error">{note}</div>}
    </ImportedSets>
  );
};
