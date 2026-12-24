import React from "react";
import type { QuestionPaper, QuestionSummary } from "../../api";
import { CaretIcon } from "../../components/framework/icons";
import { MarkdownBody } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";
import { PaperImage } from "./PaperImage";
import { paperShortName, seriesName } from "./names";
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
}> = ({ papers, questions, images, cannotTranscribe, onOpen, onTranscribe }) => {
  const { t } = useI18n();
  const [closed, setClosed] = usePref<string[]>("closedPapers", []);

  return (
    <>
      {papers.map((paper) => {
        const own = questions.filter((q) => q.paper_id === paper.id);
        if (own.length === 0) return null;
        const open = !closed.includes(paper.id);
        const name = `${seriesName(paper.series, t)} · ${paperShortName(paper.paper_code)}`;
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
            </div>
            {open && (
              <ul className="pp-list">
                {own.map((q) => (
                  <li key={q.id}>
                    <button type="button" className="pp-row" onClick={() => onOpen(q.id)}>
                      <span className="pp-row-head">
                        <strong className="pp-number">
                          {t("papers.question", { number: q.number })}
                        </strong>
                        <span className="pp-marks">{t("papers.marks", { marks: q.marks })}</span>
                        {!images && (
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
                      </span>
                      {images && (
                        <PaperImage
                          paperId={q.paper_id}
                          name={`q${String(q.number).padStart(2, "0")}.png`}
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
