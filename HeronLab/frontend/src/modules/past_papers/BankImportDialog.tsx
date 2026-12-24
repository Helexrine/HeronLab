import React, { useState } from "react";
import { api, type JobRecord, type QuestionPaper } from "../../api";
import { ImportDialog } from "../../components/framework/import/ImportDialog";
import { useI18n } from "../../i18n";
import { SetRow } from "./SetRow";
import { WebsiteImport } from "./WebsiteImport";
import { useBankSources } from "./bankSources";

/** The shared import window with the sources of the question bank. */
export const BankImportDialog: React.FC<{
  /** Collection shown in the page; its source comes first. */
  collection: string;
  jobs: JobRecord[];
  papers: QuestionPaper[];
  revision: number;
  onStarted: (collection: string) => Promise<void>;
  onOpen: (paper: QuestionPaper) => void;
  onChanged: () => void;
  onClose: () => void;
}> = ({ collection, jobs, papers, revision, onStarted, onOpen, onChanged, onClose }) => {
  const { t } = useI18n();
  const { sources, error } = useBankSources();
  const [dismissError, setDismissError] = useState("");
  const pending = papers.filter((paper) => paper.flagged_count > 0 || paper.warnings.length > 0);

  const dismiss = async (paper: QuestionPaper) => {
    try {
      await api.dismissPaperWarnings(paper.id);
      setDismissError("");
      onChanged();
    } catch (err) {
      setDismissError(err instanceof Error ? err.message : String(err));
    }
  };

  const panel = (id: string) => () => (
    <WebsiteImport
      collection={id}
      jobs={jobs}
      papers={papers}
      revision={revision}
      onStarted={onStarted}
      onOpen={onOpen}
      onClose={onClose}
    />
  );

  return (
    <ImportDialog
      title={t("papers.importTitle")}
      module="past_papers"
      sources={sources && sources.map((s) => (s.id === "mcp" ? s : { ...s, panel: panel(s.id) }))}
      preferred={collection}
      countText={(count) => t("papers.sets", { count })}
      error={error || dismissError}
      pending={{
        count: pending.length,
        content: (
          <ul className="pp-sets">
            {pending.map((paper) => (
              <SetRow key={paper.id} paper={paper} onOpen={onOpen} onDismiss={(p) => void dismiss(p)} />
            ))}
          </ul>
        ),
      }}
      onClose={onClose}
    />
  );
};
