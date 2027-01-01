import React, { useState } from "react";
import { pastPapersApi, type QuestionPaper } from "./api";
import { ImportStep } from "../../components/framework/import/ImportDialog";
import { LocalPathField } from "../../components/LocalPathField";
import { useI18n } from "../../i18n";
import { ImportedSets } from "./ImportResult";

/** Questions an AI has written down as a JSON file. */
export const QuestionFileImport: React.FC<{
  papers: QuestionPaper[];
  onChanged: () => void;
  onOpen: (paper: QuestionPaper) => void;
  onClose: () => void;
}> = ({ papers, onChanged, onOpen, onClose }) => {
  const { t } = useI18n();
  const [path, setPath] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [added, setAdded] = useState("");

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  if (added) {
    return (
      <ImportedSets
        papers={papers}
        ids={[added]}
        onOpen={onOpen}
        onAgain={() => setAdded("")}
        onClose={onClose}
      />
    );
  }

  return (
    <ImportStep
      step={1}
      footer={
        <>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await navigator.clipboard.writeText((await pastPapersApi.getQuestionFileFormat()).text);
                setCopied(true);
              })
            }
          >
            {t(copied ? "import.mcpCopied" : "papers.fileFormat")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={busy || !(path.trim() || text.trim())}
            onClick={() =>
              void run(async () => {
                const { set_id } = await pastPapersApi.importQuestionFile(path.trim() ? { path } : { text });
                setPath("");
                setText("");
                setAdded(set_id);
                onChanged();
              })
            }
          >
            {t("papers.importFile")}
          </button>
        </>
      }
    >
      <p className="muted">{t("papers.fileHint")}</p>
      {error && (
        <div className="status-inline status-inline--error pp-issues">
          {t("papers.fileRefused")}
          {"\n"}
          {error}
        </div>
      )}
      <LocalPathField
        label={t("papers.fileLabel")}
        accept=".json"
        path={path}
        disabled={busy}
        onChange={setPath}
      />
      <label className="field">
        <span className="field-label">{t("papers.fileText")}</span>
        <textarea
          rows={12}
          className="pp-file-text"
          value={text}
          disabled={busy || Boolean(path.trim())}
          onChange={(e) => setText(e.target.value)}
        />
      </label>
    </ImportStep>
  );
};
