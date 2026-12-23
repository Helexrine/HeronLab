import React, { useCallback, useEffect, useState } from "react";
import { api, type QuestionDetail, type QuestionPart } from "../../api";
import { PageHeader } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { PaperImage } from "./PaperImage";
import { Transcript } from "./Transcript";
import { paperShortName, seriesName } from "./names";
import { usePref } from "./usePref";

type ViewMode = "text" | "page" | "both";

/**
 * The recognised text of one side of a question, its printed page, or both.
 * Without text only the page can be shown, with a way to transcribe it.
 */
const Side: React.FC<{
  paperId: string;
  markdown: string;
  images: string[];
  alt: string;
  mode: ViewMode;
  cannotTranscribe: boolean;
  onTranscribe: () => void;
}> = ({ paperId, markdown, images, alt, mode, cannotTranscribe, onTranscribe }) => {
  const { t } = useI18n();
  const pages = (
    <div>
      {images.map((name) => (
        <PaperImage key={name} paperId={paperId} name={name} alt={alt} />
      ))}
    </div>
  );
  if (!markdown) {
    return (
      <>
        <div className="pp-missing">
          <span className="pp-tag">{t("papers.untranscribed")}</span>
          <button type="button" disabled={cannotTranscribe} onClick={onTranscribe}>
            {t("papers.transcribe")}
          </button>
        </div>
        {pages}
      </>
    );
  }
  if (mode === "page") return pages;
  const text = <Transcript paperId={paperId} markdown={markdown} />;
  if (mode === "text") return text;
  return (
    <div className="pp-both">
      {text}
      {pages}
    </div>
  );
};

/** One question: its text and printed page, the mark scheme on demand, and proofreading. */
export const QuestionView: React.FC<{
  questionId: string;
  previousId: string;
  nextId: string;
  engineSelect: React.ReactNode;
  cannotTranscribe: boolean;
  banner?: React.ReactNode;
  /** Errors of jobs, which the list page collects. */
  pageMessage: string;
  revision: number;
  /** An empty id goes back to the list. */
  onOpen: (id: string) => void;
  onChanged: () => void;
  onTranscribe: (paperId: string, questionId: string) => Promise<void>;
}> = ({
  questionId,
  previousId,
  nextId,
  engineSelect,
  cannotTranscribe,
  banner,
  pageMessage,
  revision,
  onOpen,
  onChanged,
  onTranscribe,
}) => {
  const { t } = useI18n();
  const [question, setQuestion] = useState<QuestionDetail | null>(null);
  const [draft, setDraft] = useState<QuestionDetail | null>(null);
  const [mode, setMode] = usePref<ViewMode>("mode", "text");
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

  const transcribe = () => {
    if (question) void onTranscribe(question.paper_id, question.id);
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
            {engineSelect}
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
        menuItems={[
          {
            id: "retranscribe",
            label: t("papers.retranscribe"),
            disabled: cannotTranscribe || !question || draft !== null,
            onSelect: transcribe,
          },
        ]}
        banner={banner}
        msg={msg || pageMessage}
      />

      {question && (
        <div className={draft ? "pp-proof" : undefined}>
          <div className="panel">
            {question.warnings.length > 0 && !question.reviewed && (
              <div className="status-inline status-inline--error">
                {question.warnings.join("；")}
              </div>
            )}
            {!draft && (question.markdown || question.ms_markdown) && (
              <div className="pp-switch pp-modes">
                {(["text", "page", "both"] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={mode === value}
                    onClick={() => setMode(value)}
                  >
                    {t(
                      value === "text"
                        ? "papers.viewText"
                        : value === "page"
                          ? "papers.viewPage"
                          : "papers.viewBoth"
                    )}
                  </button>
                ))}
              </div>
            )}
            {draft ? (
              <PaperImage paperId={question.paper_id} name={question.image} alt={question.stem} />
            ) : (
              <Side
                paperId={question.paper_id}
                markdown={question.markdown}
                images={[question.image]}
                alt={question.stem}
                mode={mode}
                cannotTranscribe={cannotTranscribe}
                onTranscribe={transcribe}
              />
            )}
            {!draft && question.markdown && mode !== "page" && (
              <p className="muted">
                {question.parts
                  .map((part) => `${part.label} ${t("papers.marks", { marks: part.marks })}`.trim())
                  .join(" · ")}
              </p>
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
              {(["markdown", "ms_markdown"] as const).map(
                (field) =>
                  question[field] && (
                    <React.Fragment key={field}>
                      <label className="field">
                        <span className="field-label">
                          {t(field === "markdown" ? "papers.markdown" : "papers.schemeText")}
                        </span>
                        <textarea
                          rows={8}
                          value={draft[field]}
                          onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                        />
                      </label>
                      <Transcript paperId={question.paper_id} markdown={draft[field]} />
                    </React.Fragment>
                  )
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
              {showScheme && question.ms_images.length > 0 && (
                <Side
                  paperId={question.paper_id}
                  markdown={question.ms_markdown}
                  images={question.ms_images}
                  alt={t("papers.scheme")}
                  mode={mode}
                  cannotTranscribe={cannotTranscribe}
                  onTranscribe={transcribe}
                />
              )}
            </div>
          )}
        </div>
      )}
    </>
  );
};
