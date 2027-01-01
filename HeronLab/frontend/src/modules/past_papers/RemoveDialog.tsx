import React, { useEffect, useState } from "react";
import { pastPapersApi, type StoredWork } from "./api";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import { notifyBankChanged, offerRestore } from "./restore";

export interface RemoveTarget {
  action: "deleteSet" | "deleteQuestion" | "cutAgain";
  paperId: string;
  /** Only for ``deleteQuestion``. */
  questionId?: string;
  /** Name of the set or question. */
  title: string;
}

/** Says what would be lost before a set or question is deleted or a paper is cut again. */
export const RemoveDialog: React.FC<{
  target: RemoveTarget;
  onClose: () => void;
  onDeleted: () => void;
  /** A job that cuts a paper again was started. */
  onStarted: () => void;
}> = ({ target, onClose, onDeleted, onStarted }) => {
  const { t } = useI18n();
  const [work, setWork] = useState<StoredWork | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { action, paperId, questionId = "", title } = target;
  const cutting = action === "cutAgain";

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    pastPapersApi.getStoredWork(paperId, questionId).then(setWork).catch(fail);
  }, [paperId, questionId]);

  const confirm = async () => {
    setBusy(true);
    try {
      if (cutting) {
        await pastPapersApi.cutPaperAgain(paperId);
        onStarted();
      } else {
        const { removed } = questionId
          ? await pastPapersApi.deleteQuestion(questionId)
          : await pastPapersApi.deletePaper(paperId);
        offerRestore(removed, t("papers.deleted", { title }));
        onDeleted();
        notifyBankChanged();
      }
      onClose();
    } catch (err) {
      fail(err);
      setBusy(false);
    }
  };

  const losses = work && [
    ...(work.worked_on.length > 0
      ? [
          questionId
            ? t("papers.workOnThis")
            : t("papers.workOn", { count: work.worked_on.length, labels: work.worked_on.join("、") }),
        ]
      : []),
    ...(work.in_review > 0 ? [t("papers.workReview", { count: work.in_review })] : []),
    ...(work.links > 0 ? [t("papers.workLinks", { count: work.links })] : []),
  ];

  return (
    <ModalDialog
      open
      title={t(cutting ? "papers.cutAgain" : questionId ? "papers.deleteQuestion" : "papers.deleteSet")}
      className="modal-dialog--narrow"
      onClose={onClose}
      footer={
        <>
          <button type="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            className={cutting ? "primary" : "danger"}
            disabled={!work || busy}
            onClick={() => void confirm()}
          >
            {t(cutting ? "papers.cutAgain" : "papers.delete")}
          </button>
        </>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <p>
        <strong>{title}</strong>
        {work && !questionId && ` · ${t("papers.count", { count: work.questions })}`}
      </p>
      {losses && losses.length > 0 && (
        <>
          <p>{t(cutting ? "papers.workHere" : "papers.workLost")}</p>
          <ul>
            {losses.map((loss) => (
              <li key={loss}>{loss}</li>
            ))}
          </ul>
        </>
      )}
      {losses?.length === 0 && <p className="muted">{t("papers.workNone")}</p>}
      {cutting && <p>{t("papers.cutAgainHint")}</p>}
      <p className="muted">{t("papers.canUndo")}</p>
    </ModalDialog>
  );
};
