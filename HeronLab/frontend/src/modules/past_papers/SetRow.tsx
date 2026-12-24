import React from "react";
import type { QuestionPaper } from "../../api";
import { useI18n } from "../../i18n";
import { setName } from "./names";

/** One set in the import window: what came in, what the checks found, and the way to it. */
export const SetRow: React.FC<{
  paper: QuestionPaper;
  onOpen: (paper: QuestionPaper) => void;
  /** Takes the warnings about the set as a whole off; offered where given. */
  onDismiss?: (paper: QuestionPaper) => void;
}> = ({ paper, onOpen, onDismiss }) => {
  const { t } = useI18n();
  const problems = [
    ...paper.warnings,
    ...(paper.flagged_count ? [t("papers.setFlagged", { count: paper.flagged_count })] : []),
  ];
  const facts = [
    t("papers.count", { count: paper.question_count }),
    ...(paper.total_marks ? [t("papers.marks", { marks: paper.total_marks })] : []),
  ];
  return (
    <li>
      <div>
        <strong>{`${paper.collection_title} · ${setName(paper, t)}`}</strong>
        <span className="muted">{facts.join(" · ")}</span>
        <span className={problems.length ? "pp-problem" : "muted"}>
          {problems.join("；") || t("papers.setFine")}
        </span>
      </div>
      {onDismiss && paper.warnings.length > 0 && (
        <button type="button" className="pp-small" onClick={() => onDismiss(paper)}>
          {t("papers.dismissWarnings")}
        </button>
      )}
      <button type="button" className="pp-small" onClick={() => onOpen(paper)}>
        {t("papers.openSet")}
      </button>
    </li>
  );
};
