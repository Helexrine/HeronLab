import React, { useState } from "react";
import type { JobRecord } from "../../api";
import { pastPapersApi, type QuestionPaper } from "./api";
import { ImportDialog } from "../../components/framework/import/ImportDialog";
import { McpImport } from "../../components/framework/import/McpImport";
import { useI18n } from "../../i18n";
import { ManualEntry } from "./ManualEntry";
import { PdfImport } from "./PdfImport";
import { QuestionFileImport } from "./QuestionFileImport";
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
      await pastPapersApi.dismissPaperWarnings(paper.id);
      setDismissError("");
      onChanged();
    } catch (err) {
      setDismissError(err instanceof Error ? err.message : String(err));
    }
  };

  const pushed = papers
    .filter((paper) => paper.source_type === "mcp")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 10);

  const own: Record<string, () => React.ReactNode> = {
    pdf: () => (
      <PdfImport jobs={jobs} papers={papers} onStarted={onStarted} onOpen={onOpen} onClose={onClose} />
    ),
    file: () => (
      <QuestionFileImport papers={papers} onChanged={onChanged} onOpen={onOpen} onClose={onClose} />
    ),
    manual: () => <ManualEntry papers={papers} onChanged={onChanged} onOpen={onOpen} />,
    mcp: () => (
      <McpImport module="past_papers" intro={t("papers.mcpIntro")} onReturn={onChanged}>
        <h3>{t("import.received")}</h3>
        {pushed.length === 0 && <p className="muted">{t("import.receivedNone")}</p>}
        <ul className="pp-sets">
          {pushed.map((paper) => (
            <SetRow key={paper.id} paper={paper} onOpen={onOpen} />
          ))}
        </ul>
      </McpImport>
    ),
  };
  const website = (id: string) => () => (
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
      sources={sources && sources.map((s) => ({ ...s, panel: own[s.id] ?? website(s.id) }))}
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
