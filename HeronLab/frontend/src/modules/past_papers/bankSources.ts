import { useEffect, useState } from "react";
import { pastPapersApi, type QuestionCollection } from "./api";
import type { ImportSource } from "../../components/framework/import/ImportDialog";
import { useI18n } from "../../i18n";

/** The ways questions come in; each subject of a website is a source of its own. */
export function useBankSources(): { sources: ImportSource[] | null; error: string } {
  const { t } = useI18n();
  const [subjects, setSubjects] = useState<QuestionCollection[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    pastPapersApi
      .listPaperSources()
      .then((data) => setSubjects(data.sources))
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);
  const sources = subjects && [
    ...subjects.map((s) => ({
      id: s.id,
      title: s.title,
      note: s.subject,
      group: t("papers.sourceWebsites"),
    })),
    { id: "pdf", title: t("papers.sourcePdf"), note: t("papers.sourcePdfNote"), group: t("papers.sourceFiles") },
    { id: "file", title: t("papers.sourceFile"), note: t("papers.sourceFileNote"), group: t("papers.sourceFiles") },
    { id: "manual", title: t("papers.sourceManual"), note: t("papers.sourceManualNote"), group: t("papers.sourceOther") },
    { id: "mcp", title: t("papers.sourceMcp"), note: "MCP", group: t("papers.sourceOther") },
  ];
  return { sources, error };
}
