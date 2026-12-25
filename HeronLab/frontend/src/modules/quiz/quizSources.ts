import type { ImportSource } from "../../components/framework/import/ImportDialog";
import { useI18n } from "../../i18n";

/** The ways decks come in, as in ``backend/modules/quiz/sources.py``. */
export function useQuizSources(): ImportSource[] {
  const { t } = useI18n();
  const files = t("quiz.import.groupFiles");
  const other = t("quiz.import.groupOther");
  return [
    { id: "wordbook", title: t("quiz.import.sourceWordbook"), note: "PDF / Markdown", group: files },
    { id: "json", title: t("quiz.import.sourceJson"), note: "JSON", group: files },
    { id: "jetpunk", title: "JetPunk", note: t("quiz.import.sourceJetpunkNote"), group: other },
    { id: "mcp", title: t("papers.sourceMcp"), note: "MCP", group: other },
  ];
}
