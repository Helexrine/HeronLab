import React, { useCallback, useEffect, useState } from "react";
import { api, type QuestionDetail, type QuestionPart } from "../../api";
import { PageHeader } from "../../components/framework/PageHeader";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { PaperImage } from "./PaperImage";
import { paperShortName, seriesName } from "./names";

/** One question: the printed page, its mark scheme on demand, and proofreading. */
export const QuestionView: React.FC<{
  questionId: string;
  previousId: string;
  nextId: string;
  ocrName: string;
  busy: boolean;
  banner?: React.ReactNode;
  revision: number;
  /** An empty id goes back to the list. */
  onOpen: (id: string) => void;
  onChanged: () => void;
  onStarted: () => void;
}> = ({
  questionId,
  previousId,
  nextId,
  ocrName,
  busy,
  banner,
  revision,
  onOpen,
  onChanged,
  onStarted,
}) => {
  const { t } = useI18n();
  const [question, setQuestion] = useState<QuestionDetail | null>(null);
  const [draft, setDraft] = useState<QuestionDetail | null>(null);
  const [asText, setAsText] = useState(false);
  const [showScheme, setShowScheme] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");

  const fail = useCallback(
    (err: unknown) => setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`),
    []
  );

  useEffect(() => {
    api.getQuestion(questionId).then(setQuestion).catch(fail);
  }, [questionId, revision, fail]);

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      setQuestion(await api.saveQuestion(draft.id, draft));
      setDraft(null);
      setMsg(t("papers.saved"));
      onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setSaving(false);
    }
  };

  const recognise = async () => {
    if (!question) return;
    try {
      await api.recognisePaper(question.paper_id);
      onStarted();
    } catch (err) {
      fail(err);
    }
  };

  const editPart = (id: string, patch: Partial<QuestionPart>) =>
    setDraft(
      (current) =>
        current && {
          ...current,
          parts: current.parts.map((p) => (p.id === id ? { ...p, ...patch } : p)),
        }
    );

  const title = question
    ? `${seriesName(question.series, t)} ${paperShortName(question.paper_code)} · ${t("papers.question", { number: question.number })}`
    : t("papers.title");

  return (
    <>
      <PageHeader
        title={title}
        meta={question ? [t("papers.marks", { marks: question.marks })] : []}
        back={{ label: t("papers.back"), onClick: () => onOpen("") }}
        actions={
          <>
            <button type="button" disabled={!previousId} onClick={() => onOpen(previousId)}>
              {t("papers.prev")}
            </button>
            <button type="button" disabled={!nextId} onClick={() => onOpen(nextId)}>
              {t("papers.next")}
            </button>
            <button
              type="button"
              disabled={!question || draft !== null}
              onClick={() => setDraft(question)}
            >
              {t("papers.check")}
            </button>
          </>
        }
        menuItems={
          ocrName
            ? [
                {
                  id: "recognise",
                  label: t("papers.recognise", { name: ocrName }),
                  disabled: busy,
                  onSelect: () => void recognise(),
                },
              ]
            : []
        }
        banner={banner}
        msg={msg}
      />

      {question && (
        <div className={draft ? "pp-proof" : undefined}>
          <div className="panel">
            {question.warnings.length > 0 && !question.reviewed && (
              <div className="status-inline status-inline--error">
                {question.warnings.join("；")}
              </div>
            )}
            {question.markdown && !draft && (
              <div className="pp-switch">
                <button type="button" aria-pressed={!asText} onClick={() => setAsText(false)}>
                  {t("papers.viewPage")}
                </button>
                <button type="button" aria-pressed={asText} onClick={() => setAsText(true)}>
                  {t("papers.viewText")}
                </button>
              </div>
            )}
            {asText && question.markdown && !draft ? (
              <MarkdownBody markdown={question.markdown} />
            ) : (
              <PaperImage paperId={question.paper_id} name={question.image} alt={question.stem} />
            )}
          </div>

          {draft ? (
            <div className="panel">
              <label className="field">
                <span className="field-label">{t("papers.stem")}</span>
                <textarea
                  rows={3}
                  value={draft.stem}
                  onChange={(e) => setDraft({ ...draft, stem: e.target.value })}
                />
              </label>
              {draft.parts.map((part) => (
                <div key={part.id} className="pp-part">
                  <label className="field pp-part-label">
                    <span className="field-label">{t("papers.partLabel")}</span>
                    <input
                      type="text"
                      value={part.label}
                      onChange={(e) => editPart(part.id, { label: e.target.value })}
                    />
                  </label>
                  <label className="field pp-part-marks">
                    <span className="field-label">{t("papers.partMarks")}</span>
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={part.marks}
                      onChange={(e) =>
                        editPart(part.id, { marks: Math.max(0, Math.min(100, Number(e.target.value) || 0)) })
                      }
                    />
                  </label>
                  <label className="field pp-part-text">
                    <span className="field-label">{t("papers.partText")}</span>
                    <textarea
                      rows={3}
                      value={part.text}
                      onChange={(e) => editPart(part.id, { text: e.target.value })}
                    />
                  </label>
                </div>
              ))}
              {draft.markdown && (
                <>
                  <label className="field">
                    <span className="field-label">{t("papers.markdown")}</span>
                    <textarea
                      rows={8}
                      value={draft.markdown}
                      onChange={(e) => setDraft({ ...draft, markdown: e.target.value })}
                    />
                  </label>
                  <MarkdownBody markdown={draft.markdown} />
                </>
              )}
              <div className="pp-actions">
                <label className="pp-check">
                  <input
                    type="checkbox"
                    checked={draft.reviewed}
                    onChange={(e) => setDraft({ ...draft, reviewed: e.target.checked })}
                  />
                  {t("papers.reviewed")}
                </label>
                <button type="button" onClick={() => setDraft(null)}>
                  {t("papers.cancel")}
                </button>
                <button type="button" disabled={saving} onClick={() => void save()}>
                  {t("papers.save")}
                </button>
              </div>
            </div>
          ) : (
            <div className="panel">
              {question.ms_images.length === 0 ? (
                <p className="muted">{t("papers.noScheme")}</p>
              ) : (
                <button type="button" onClick={() => setShowScheme((v) => !v)}>
                  {t(showScheme ? "papers.hideScheme" : "papers.showScheme")}
                </button>
              )}
              {showScheme &&
                question.ms_images.map((name) => (
                  <PaperImage key={name} paperId={question.paper_id} name={name} alt={name} />
                ))}
            </div>
          )}
        </div>
      )}
    </>
  );
};
