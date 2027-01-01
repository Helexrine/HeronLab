import React, { useCallback, useEffect, useState } from "react";
import { pastPapersApi, type QuestionDetail, type QuestionPart, type QuestionSide } from "./api";
import { PageHeader } from "../../components/framework/PageHeader";
import { TextDoubtList } from "../../components/framework/TextDoubtList";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import type { CheckTarget } from "./CheckDialog";
import { doubtWords } from "../../components/framework/doubtWords";
import { ZoomPane } from "../../components/framework/ZoomPane";
import { PaperImage } from "./PaperImage";
import type { RemoveTarget } from "./RemoveDialog";
import { Transcript, type TranscriptMarks } from "./Transcript";
import { setName } from "./names";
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
  check?: TranscriptMarks;
}> = ({ paperId, markdown, images, alt, mode, cannotTranscribe, onTranscribe, check }) => {
  const { t } = useI18n();
  const pages = (
    <ZoomPane className="pp-zoom">
      {images.map((name) => (
        <PaperImage key={name} paperId={paperId} name={name} alt={alt} />
      ))}
    </ZoomPane>
  );
  if (markdown && images.length === 0) mode = "text"; // handed in without a picture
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
  const text = <Transcript paperId={paperId} markdown={markdown} check={check} />;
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
  onTranscribe: (paperId: string, questionId: string, discard?: boolean) => Promise<void>;
  /** A job is running. */
  busy: boolean;
  onCheck: (target: CheckTarget) => void;
  onRemove: (target: RemoveTarget) => void;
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
  busy,
  onCheck,
  onRemove,
}) => {
  const { t } = useI18n();
  const [question, setQuestion] = useState<QuestionDetail | null>(null);
  const [draft, setDraft] = useState<QuestionDetail | null>(null);
  /** The question as it was when proofreading started. */
  const [opened, setOpened] = useState<QuestionDetail | null>(null);
  const [mode, setMode] = usePref<ViewMode>("mode", "text");
  const [pickedMode, setPickedMode] = useState<ViewMode | null>(null);
  const [focused, setFocused] = useState({ side: "markdown" as QuestionSide, id: "" });
  const [deciding, setDeciding] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [showScheme, setShowScheme] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");

  const fail = useCallback(
    (err: unknown) => setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`),
    []
  );

  useEffect(() => {
    pastPapersApi.getQuestion(questionId).then(setQuestion).catch(fail);
  }, [questionId, revision, fail]);

  const save = async () => {
    if (!draft || !opened) return;
    setSaving(true);
    // A text the user did not touch is not sent, so a check that finished meanwhile is kept.
    const edited = (side: QuestionSide) => (draft[side] === opened[side] ? "" : draft[side]);
    try {
      const saved = await pastPapersApi.saveQuestion(draft.id, {
        ...draft,
        markdown: edited("markdown"),
        ms_markdown: edited("ms_markdown"),
      });
      setQuestion(saved);
      setDraft(null);
      setMsg(
        saved.dropped_doubts
          ? t("papers.savedDropped", { count: saved.dropped_doubts })
          : t("papers.saved")
      );
      onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setSaving(false);
    }
  };

  const transcribe = () => {
    if (!question) return;
    if (question.has_user_work) setConfirmDiscard(true);
    else void onTranscribe(question.paper_id, question.id);
  };

  const decide = async (action: () => Promise<QuestionDetail>) => {
    setDeciding(true);
    try {
      setQuestion(await action());
      setMsg("");
      onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setDeciding(false);
    }
  };

  // Where there are doubts the printed page stands beside the text, unless the user picks otherwise.
  const hasPages = question !== null && (question.image !== "" || question.ms_images.length > 0);
  const hasScheme = question !== null && (question.ms_images.length > 0 || question.ms_markdown !== "");
  const isPaper = question?.kind === "past_paper";
  const modeOf = (side: QuestionSide): ViewMode =>
    pickedMode ?? (question?.text_check[side]?.doubts.length ? "both" : mode);

  const marksOf = (side: QuestionSide): TranscriptMarks | undefined => {
    const check = question?.text_check[side];
    return (
      check && {
        marks: check.marks,
        doubts: check.doubts,
        focused: focused.side === side ? focused.id : "",
        onPick: (id) => {
          setFocused({ side, id });
          document
            .querySelector(`[data-doubts="${side}"] [data-doubt="${id}"]`)
            ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
        },
      }
    );
  };

  const doubtsOf = (side: QuestionSide) => {
    const check = question?.text_check[side];
    if (!question || !check) return null;
    return (
      <div className="pp-doubts" data-doubts={side}>
        <h3>{t(side === "markdown" ? "papers.questionDoubts" : isPaper ? "papers.schemeDoubtsTitle" : "papers.answerDoubtsTitle")}</h3>
        {check.doubts.length === 0 ? (
          <p className="muted">{t("papers.noDoubts")}</p>
        ) : (
          <TextDoubtList
            key={check.checked_at} // a new check reuses the ids, so old ticks must not stay
            doubts={check.doubts}
            busy={deciding}
            confidentIsDone
            focused={focused.side === side ? focused.id : ""}
            onFocus={(doubt) => {
              setFocused({ side, id: doubt.id });
              document
                .querySelector(`.pp-text [data-marks~="${doubt.id}"]`)
                ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
            }}
            onDecide={(doubt, decision, custom) =>
              void decide(() => pastPapersApi.decidePaperDoubt(question.id, side, doubt.id, decision, custom))
            }
            onDecideMany={(chosen, decision) =>
              void decide(() =>
                pastPapersApi.decidePaperDoubts(question.id, side, chosen.map((d) => d.id), decision)
              )
            }
            onAcceptConfident={() => void decide(() => pastPapersApi.acceptPaperDoubts(question.id, side))}
            renderSource={() => null}
            renderText={doubtWords}
          />
        )}
        {check.discarded > 0 && (
          <p className="muted">{t("papers.discarded", { count: check.discarded })}</p>
        )}
      </div>
    );
  };

  const unchecked = (["markdown", "ms_markdown"] as const).filter(
    (side) => question?.[side] && !question.text_check[side]
  );
  const checkAgain = () => {
    if (!question) return;
    const transcribed = (["markdown", "ms_markdown"] as const).filter((side) => question[side]);
    onCheck({
      paperId: question.paper_id,
      questionId: question.id,
      title,
      questions: 1,
      calls: transcribed.length,
      again: true,
      discards: Object.values(question.text_check).some((c) => c.doubts.some((d) => d.decision)),
    });
  };
  const hiddenDoubts =
    question?.text_check.ms_markdown?.doubts.filter((d) => !d.confident && !d.decision).length ?? 0;

  const editPart = (id: string, patch: Partial<QuestionPart>) =>
    setDraft(
      (current) =>
        current && {
          ...current,
          parts: current.parts.map((p) => (p.id === id ? { ...p, ...patch } : p)),
        }
    );

  const title = question
    ? `${setName({ ...question, title: question.set_title }, t)} · ${t("papers.question", { number: question.label })}`
    : t("papers.title");

  return (
    <>
      <PageHeader
        title={title}
        meta={[
          ...(question?.collection_title ? [question.collection_title] : []),
          ...(question?.marks ? [t("papers.marks", { marks: question.marks })] : []),
        ]}
        back={{ label: t("papers.back"), onClick: () => onOpen("") }}
        actions={
          <>
            {engineSelect}
            {question && unchecked.length > 0 && (
              <button
                type="button"
                disabled={busy || draft !== null}
                onClick={() =>
                  onCheck({
                    paperId: question.paper_id,
                    questionId: question.id,
                    title,
                    questions: 1,
                    calls: unchecked.length,
                  })
                }
              >
                {t("papers.aiCheck")}
              </button>
            )}
            <button type="button" disabled={!previousId} onClick={() => onOpen(previousId)}>
              {t("papers.prev")}
            </button>
            <button type="button" disabled={!nextId} onClick={() => onOpen(nextId)}>
              {t("papers.next")}
            </button>
            <button
              type="button"
              disabled={!question || draft !== null}
              onClick={() => {
                setDraft(question);
                setOpened(question);
              }}
            >
              {t("papers.check")}
            </button>
          </>
        }
        menuItems={[
          ...(question?.pdfs ?? []).map((name) => ({
            id: name,
            label: t(name === "ms.pdf" ? "papers.openSchemePdf" : "papers.openPaperPdf"),
            onSelect: () => void pastPapersApi.openPaperPdf(question!.paper_id, name).catch(fail),
          })),
          ...(question && Object.keys(question.text_check).length > 0
            ? [
                {
                  id: "recheck",
                  label: t("papers.aiCheckAgain"),
                  disabled: busy || draft !== null,
                  onSelect: checkAgain,
                },
              ]
            : []),
          {
            id: "retranscribe",
            label: t("papers.retranscribe"),
            disabled: cannotTranscribe || !question || !hasPages || draft !== null,
            onSelect: transcribe,
          },
          {
            id: "delete",
            label: t("papers.deleteQuestion"),
            danger: true,
            disabled: busy || !question || draft !== null,
            onSelect: () =>
              question &&
              onRemove({ action: "deleteQuestion", paperId: question.paper_id, questionId: question.id, title }),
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
            {!draft && hasPages && (question.markdown || question.ms_markdown) && (
              <div className="pp-switch pp-modes">
                {(["text", "page", "both"] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={modeOf("markdown") === value}
                    onClick={() => {
                      setMode(value);
                      setPickedMode(value);
                    }}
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
              question.image ? (
                <ZoomPane className="pp-zoom" key={question.id}>
                  <PaperImage paperId={question.paper_id} name={question.image} alt={question.stem} />
                </ZoomPane>
              ) : (
                <Transcript paperId={question.paper_id} markdown={question.markdown} />
              )
            ) : (
              <Side
                paperId={question.paper_id}
                markdown={question.markdown}
                images={question.image ? [question.image] : []}
                alt={question.stem}
                mode={modeOf("markdown")}
                cannotTranscribe={cannotTranscribe}
                onTranscribe={transcribe}
                check={marksOf("markdown")}
              />
            )}
            {!draft && question.markdown && modeOf("markdown") !== "page" && (
              <p className="muted">
                {question.parts
                  .filter((part) => part.marks > 0)
                  .map((part) => `${part.label} ${t("papers.marks", { marks: part.marks })}`.trim())
                  .join(" · ")}
              </p>
            )}
            {!draft && doubtsOf("markdown")}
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
                          {t(field === "markdown" ? "papers.markdown" : isPaper ? "papers.schemeText" : "papers.answerText")}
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
                    data-tick="single"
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
              {!hasScheme ? (
                <p className="muted">{t(isPaper ? "papers.noScheme" : "papers.noAnswer")}</p>
              ) : (
                <button type="button" onClick={() => setShowScheme((v) => !v)}>
                  {t(
                    isPaper
                      ? showScheme ? "papers.hideScheme" : "papers.showScheme"
                      : showScheme ? "papers.hideAnswer" : "papers.showAnswer"
                  )}
                </button>
              )}
              {!showScheme && hiddenDoubts > 0 && (
                <p className="muted">{t(isPaper ? "papers.schemeDoubts" : "papers.answerDoubts", { count: hiddenDoubts })}</p>
              )}
              {showScheme && hasScheme && (
                <Side
                  paperId={question.paper_id}
                  markdown={question.ms_markdown}
                  images={question.ms_images}
                  alt={t(isPaper ? "papers.scheme" : "papers.answer")}
                  mode={modeOf("ms_markdown")}
                  cannotTranscribe={cannotTranscribe}
                  onTranscribe={transcribe}
                  check={marksOf("ms_markdown")}
                />
              )}
              {showScheme && doubtsOf("ms_markdown")}
            </div>
          )}
        </div>
      )}
      <ModalDialog
        open={confirmDiscard}
        title={t("papers.discardTitle")}
        className="modal-dialog--narrow"
        onClose={() => setConfirmDiscard(false)}
        footer={
          <>
            <button type="button" onClick={() => setConfirmDiscard(false)}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="primary"
              disabled={cannotTranscribe}
              onClick={() => {
                setConfirmDiscard(false);
                if (question) void onTranscribe(question.paper_id, question.id, true);
              }}
            >
              {t("papers.discardConfirm")}
            </button>
          </>
        }
      >
        <p>{t("papers.discardText")}</p>
      </ModalDialog>
    </>
  );
};
