import React from "react";
import type { QuestionPaper, QuestionSummary } from "../../api";
import { CaretIcon } from "../../components/framework/icons";
import { MoreMenu } from "../../components/framework/PageHeader";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import type { CheckTarget } from "./CheckDialog";
import { PaperImage } from "./PaperImage";
import type { RemoveTarget } from "./RemoveDialog";
import { setName } from "./names";
import { usePref } from "./usePref";

/** One line of the transcription; a formula cut off at the end is left out. */
function previewOf(markdown: string): string {
  // Display maths and full-size fractions would not fit in one line.
  const line = markdown.replace(/\$\$/g, "$").replace(/\\dfrac/g, "\\tfrac").replace(/<[^>]*>|!\[[^\]]*\]\([^)]*\)/g, "").replace(/\s+/g, " ");
  return line.split("$").length % 2 === 0 ? line.slice(0, line.lastIndexOf("$")) : line;
}

/** Questions under their sitting and paper, as short rows or as page images. */
export const QuestionList: React.FC<{
  papers: QuestionPaper[];
  questions: QuestionSummary[];
  images: boolean;
  /** Set while a job runs or when there is no OCR model. */
  cannotTranscribe: boolean;
  onOpen: (id: string) => void;
  onTranscribe: (paperId: string) => void;
  /** A job is running. */
  busy: boolean;
  onCheck: (target: CheckTarget) => void;
  onRemove: (target: RemoveTarget) => void;
}> = ({ papers, questions, images, cannotTranscribe, onOpen, onTranscribe, busy, onCheck, onRemove }) => {
  const { t } = useI18n();
  const [closed, setClosed] = usePref<string[]>("closedPapers", []);

  return (
    <>
      {papers.map((paper) => {
        const own = questions.filter((q) => q.paper_id === paper.id);
        // A set without any question is still shown, so that it can be deleted.
        if (own.length === 0 && paper.question_count > 0) return null;
        const open = !closed.includes(paper.id);
        const name = setName(paper, t);
        return (
          <section key={paper.id} className="pp-group">
            <div className="pp-group-head">
              <button
                type="button"
                className="pp-group-toggle"
                aria-expanded={open}
                onClick={() =>
                  setClosed(open ? [...closed, paper.id] : closed.filter((id) => id !== paper.id))
                }
              >
                <CaretIcon direction={open ? "down" : "right"} />
                <strong>{name}</strong>
                <span className="muted">{t("papers.count", { count: own.length })}</span>
              </button>
              {paper.source_type === "mcp" && <span className="pp-tag">{t("papers.pushed")}</span>}
              {paper.unrecognised_count > 0 && (
                <>
                  <span className="muted">
                    {t("papers.untranscribedCount", { count: paper.unrecognised_count })}
                  </span>
                  <button
                    type="button"
                    className="pp-small"
                    disabled={cannotTranscribe}
                    onClick={() => onTranscribe(paper.id)}
                  >
                    {t("papers.transcribePaper")}
                  </button>
                </>
              )}
              {paper.unchecked_count > 0 && (
                <button
                  type="button"
                  className="pp-small"
                  disabled={busy}
                  onClick={() =>
                    onCheck({
                      paperId: paper.id,
                      questionId: "",
                      title: name,
                      questions: paper.unchecked_count,
                      calls: paper.check_calls,
                    })
                  }
                >
                  {t("papers.aiCheckPaper")}
                </button>
              )}
              <MoreMenu
                items={[
                  ...(paper.can_cut_again
                    ? [
                        {
                          id: "cut",
                          label: t("papers.cutAgain"),
                          disabled: busy,
                          onSelect: () => onRemove({ action: "cutAgain", paperId: paper.id, title: name }),
                        },
                      ]
                    : []),
                  {
                    id: "delete",
                    label: t("papers.deleteSet"),
                    danger: true,
                    disabled: busy,
                    onSelect: () => onRemove({ action: "deleteSet", paperId: paper.id, title: name }),
                  },
                ]}
              />
            </div>
            {open && (
              <ul className="pp-list">
                {own.map((q) => (
                  <li key={q.id}>
                    <button type="button" className="pp-row" onClick={() => onOpen(q.id)}>
                      <span className="pp-row-head">
                        <strong className="pp-number">
                          {t("papers.question", { number: q.label })}
                        </strong>
                        {q.marks > 0 && (
                          <span className="pp-marks">{t("papers.marks", { marks: q.marks })}</span>
                        )}
                        {!(images && q.image) && (
                          <span className="pp-preview">
                            {q.markdown ? (
                              <MarkdownBody markdown={previewOf(q.markdown)} />
                            ) : (
                              q.preview
                            )}
                          </span>
                        )}
                        {q.matched_parts.length > 0 && (
                          <span>{t("papers.matched", { parts: q.matched_parts.join(" ") })}</span>
                        )}
                        {!q.recognised && (
                          <span className="pp-tag">{t("papers.untranscribed")}</span>
                        )}
                        {q.warnings.length > 0 && !q.reviewed && (
                          <span className="badge failed">{t("papers.suspicious")}</span>
                        )}
                        {q.open_doubts > 0 && (
                          <span className="badge running">
                            {t("papers.openDoubts", { count: q.open_doubts })}
                          </span>
                        )}
                      </span>
                      {images && q.image && (
                        <PaperImage
                          paperId={q.paper_id}
                          name={q.image}
                          alt={q.preview}
                          className="pp-thumb"
                        />
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </>
  );
};
