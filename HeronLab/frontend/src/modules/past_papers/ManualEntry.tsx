import React, { useState } from "react";
import { pastPapersApi, type QuestionPaper } from "./api";
import { ImportStep } from "../../components/framework/import/ImportDialog";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";

/** Picture type → file ending; what the question bank stores. */
const PICTURES: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/gif": "gif",
  "image/webp": "webp",
};

const readDataUrl = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });

/** "3" → "4", "12.3" → "12.4"; anything else has no next number. */
const nextLabel = (label: string) =>
  label.replace(/\d+$/, (digits) => String(Number(digits) + 1)).replace(/^.*\D$/, "");

/** Questions typed in one after the other. */
export const ManualEntry: React.FC<{
  papers: QuestionPaper[];
  onChanged: () => void;
  onOpen: (paper: QuestionPaper) => void;
}> = ({ papers, onChanged, onOpen }) => {
  const { t } = useI18n();
  const own = papers.filter((paper) => paper.title);
  const latest = own
    .filter((paper) => paper.source_type === "manual")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const [collection, setCollection] = useState(latest?.collection_title ?? "");
  const [set, setSet] = useState(latest?.title ?? "");
  const [label, setLabel] = useState("1");
  const [marks, setMarks] = useState("");
  const [markdown, setMarkdown] = useState("");
  const [answer, setAnswer] = useState("");
  /** Name in the text → the picture as a data address. */
  const [pictures, setPictures] = useState<Record<string, string>>({});
  const [added, setAdded] = useState<{ paperId: string; label: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  const paste = (e: React.ClipboardEvent<HTMLTextAreaElement>, change: (text: string) => void) => {
    const file = [...e.clipboardData.files].find((f) => PICTURES[f.type]);
    if (!file) return;
    e.preventDefault();
    const { value, selectionStart, selectionEnd } = e.currentTarget;
    const name = `${Date.now().toString(36)}-${Object.keys(pictures).length + 1}.${PICTURES[file.type]}`;
    readDataUrl(file)
      .then((url) => {
        setPictures((before) => ({ ...before, [name]: url }));
        change(`${value.slice(0, selectionStart)}![](${name})${value.slice(selectionEnd)}`);
      })
      .catch(fail);
  };

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const used = Object.entries(pictures).filter(([name]) => `${markdown}${answer}`.includes(name));
      const { paper_id } = await pastPapersApi.addManualQuestion({
        collection,
        set,
        label: label.trim(),
        marks: marks ? Number(marks) : null,
        markdown,
        answer,
        assets: used.map(([name, url]) => ({ name, content_base64: url.slice(url.indexOf(",") + 1) })),
      });
      setAdded({ paperId: paper_id, label: label.trim() });
      setLabel(nextLabel(label.trim()));
      setMarks("");
      setMarkdown("");
      setAnswer("");
      setPictures({});
      onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };

  const preview = (text: string) =>
    text.replace(/\]\(([^)\s]+)\)/g, (whole, name) => (pictures[name] ? `](${pictures[name]})` : whole));

  const into = added && papers.find((paper) => paper.id === added.paperId);
  const text = (
    key: "papers.manualText" | "papers.answerText",
    value: string,
    change: (next: string) => void,
    rows: number
  ) => (
    <label className="field">
      <span className="field-label">{t(key)}</span>
      <textarea
        rows={rows}
        value={value}
        disabled={busy}
        onPaste={(e) => paste(e, change)}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );

  return (
    <ImportStep
      step={1}
      footer={
        <button
          type="button"
          className="primary"
          disabled={busy || ![collection, set, label, markdown].every((value) => value.trim())}
          onClick={() => void save()}
        >
          {t("papers.manualAdd")}
        </button>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {added && (
        <div className="status-inline status-inline--success pp-actions">
          {t("papers.manualAdded", { set: into?.title ?? "", number: added.label })}
          {into && (
            <button type="button" className="pp-small" onClick={() => onOpen(into)}>
              {t("papers.openSet")}
            </button>
          )}
        </div>
      )}
      <p className="muted">{t("papers.manualHint")}</p>
      <div className="pp-fields">
        <label className="field">
          <span className="field-label">{t("papers.manualCollection")}</span>
          <input
            type="text"
            list="pp-manual-collections"
            maxLength={120}
            value={collection}
            onChange={(e) => setCollection(e.target.value)}
          />
          <datalist id="pp-manual-collections">
            {[...new Set(own.map((paper) => paper.collection_title))].map((title) => (
              <option key={title} value={title} />
            ))}
          </datalist>
        </label>
        <label className="field">
          <span className="field-label">{t("papers.manualSet")}</span>
          <input
            type="text"
            list="pp-manual-sets"
            maxLength={120}
            value={set}
            onChange={(e) => setSet(e.target.value)}
          />
          <datalist id="pp-manual-sets">
            {own
              .filter((paper) => paper.collection_title === collection.trim())
              .map((paper) => (
                <option key={paper.id} value={paper.title} />
              ))}
          </datalist>
        </label>
        <label className="field">
          <span className="field-label">{t("papers.manualLabel")}</span>
          <input type="text" maxLength={20} value={label} onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label className="field">
          <span className="field-label">{t("papers.manualMarks")}</span>
          <input
            type="text"
            inputMode="numeric"
            value={marks}
            onChange={(e) => setMarks(e.target.value.replace(/\D/g, "").slice(0, 3))}
          />
        </label>
      </div>
      {text("papers.manualText", markdown, setMarkdown, 6)}
      {text("papers.answerText", answer, setAnswer, 4)}
      {(markdown || answer) && (
        <div className="pp-preview-box">
          <MarkdownBody className="pp-text" markdown={preview(markdown)} />
          {answer && <hr />}
          <MarkdownBody className="pp-text" markdown={preview(answer)} />
        </div>
      )}
    </ImportStep>
  );
};
