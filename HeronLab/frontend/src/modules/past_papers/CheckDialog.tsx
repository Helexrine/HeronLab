import React, { useEffect, useState } from "react";
import { api, type LLMProfile } from "../../api";
import { pastPapersApi } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { useNoteModels } from "../../components/textModels";
import { useI18n } from "../../i18n";

export interface CheckTarget {
  paperId: string;
  /** Empty for the whole paper. */
  questionId: string;
  title: string;
  questions: number;
  calls: number;
  /** Checks a question that has been checked before. */
  again?: boolean;
  /** Decisions have been made that checking again throws away. */
  discards?: boolean;
}

/** Says what checking will cost and with which model, before any model is asked. */
export const CheckDialog: React.FC<{
  target: CheckTarget | null;
  onClose: () => void;
  onStart: (target: CheckTarget, profileId: string) => void;
}> = ({ target, onClose, onStart }) => {
  const { t } = useI18n();
  const open = target !== null;
  const [profiles, setProfiles] = useState<LLMProfile[] | null>(null);
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState("");
  const models = useNoteModels(profiles ?? [], open);

  useEffect(() => {
    if (!open) return;
    setError("");
    Promise.all([api.listLLMProfiles(), pastPapersApi.getQuestionBankSettings()])
      .then(([list, settings]) => {
        setProfiles(list);
        setChosen(settings.check_model);
      })
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [open]);

  if (!target) return null;
  const usable = models.filter((m) => !m.disabled);
  // A chosen model that has since been removed falls back to the first one.
  const model = usable.some((m) => m.value === chosen) ? chosen : (usable[0]?.value ?? "");

  return (
    <ModalDialog
      open
      title={t(
        target.again
          ? "papers.aiCheckAgain"
          : target.questionId
            ? "papers.aiCheck"
            : "papers.aiCheckPaper"
      )}
      className="modal-dialog--narrow"
      onClose={onClose}
      onSubmit={() => {
        if (!model) return;
        // The last one used is the default next time; the module settings show the same choice.
        void pastPapersApi.saveQuestionBankSettings({ check_model: model }).catch(() => {});
        onStart(target, model);
      }}
      footer={
        <>
          <button type="button" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="submit" className="primary" disabled={!model}>
            {t("papers.aiCheckStart")}
          </button>
        </>
      }
    >
      <p>
        <strong>{target.title}</strong>
      </p>
      <p>{t("papers.aiCheckPlan", { questions: target.questions, calls: target.calls })}</p>
      <div className="field">
        <span className="field-label">{t("papers.aiCheckModel")}</span>
        <CustomSelect
          ariaLabel={t("papers.aiCheckModel")}
          value={model}
          options={models}
          onChange={setChosen}
        />
      </div>
      {profiles !== null && usable.length === 0 && (
        <div className="status-inline status-inline--error">{t("papers.aiCheckNoModel")}</div>
      )}
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {target.discards && (
        <div className="status-inline status-inline--error">{t("papers.aiCheckDiscards")}</div>
      )}
      <p className="muted">{t("papers.aiCheckNote")}</p>
    </ModalDialog>
  );
};
