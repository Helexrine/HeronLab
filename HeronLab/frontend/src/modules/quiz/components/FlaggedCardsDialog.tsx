import React, { useCallback, useEffect, useState } from "react";
import { quizApi, type QuizFlashExport, type QuizFlashState, type QuizItemRecord } from "../api";
import { ModalDialog } from "../../../components/ModalDialog";
import { useI18n } from "../../../i18n";
import { notifyQuizMutated } from "../quizEvents";
import { QuizAssetViewer } from "./QuizAssetViewer";

interface FlaggedCardsDialogProps {
  deckId: string;
  items: QuizItemRecord[];
  states: Map<string, QuizFlashState>;
  onUnflag: (itemId: string) => Promise<void>;
  onClose: () => void;
}

/** The deck's flagged cards: look at them, unflag, export, and take fixes back. */
export const FlaggedCardsDialog: React.FC<FlaggedCardsDialogProps> = ({
  deckId,
  items,
  states,
  onUnflag,
  onClose,
}) => {
  const { t } = useI18n();
  const [exports, setExports] = useState<QuizFlashExport[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const flagged = items.filter((item) => states.get(item.id)?.flagged);

  const loadExports = useCallback(async () => {
    const res = await quizApi.listQuizFlashExports(deckId);
    setExports(res.exports);
  }, [deckId]);

  useEffect(() => {
    loadExports().catch((err: unknown) =>
      setErrorMsg(err instanceof Error ? err.message : String(err))
    );
  }, [loadExports]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setMessage("");
    setErrorMsg("");
    try {
      await action();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalDialog
      open
      busy={busy}
      title={t("quiz.flash.flaggedTitle")}
      onClose={onClose}
      footer={
        <button
          type="button"
          className="primary"
          disabled={busy || flagged.length === 0}
          onClick={() =>
            void run(async () => {
              const res = await quizApi.exportQuizFlagged(deckId);
              await loadExports();
              setMessage(t("quiz.flash.exported", { count: res.count }));
              await quizApi.openQuizFlashExport(deckId, res.name);
            })
          }
        >
          {t("quiz.flash.exportAll")}
        </button>
      }
    >
      <div className="quiz-flash-list">
        {message && <div className="status-inline status-inline--success">{message}</div>}
        {errorMsg && <div className="status-inline status-inline--error">{errorMsg}</div>}
        {flagged.length === 0 && <div className="muted">{t("quiz.flash.noFlagged")}</div>}
        {flagged.map((item) => {
          const state = states.get(item.id)!;
          return (
            <div key={item.id} className="quiz-summary-row quiz-flash-flagged-row">
              <div className="quiz-summary-thumb">
                <QuizAssetViewer assetRef={item.asset_ref} deckId={deckId} compact hideErrorRef />
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600 }}>{item.answer_canonical}</div>
                <div className="muted" style={{ fontSize: 12.5 }}>
                  {[
                    item.section_title !== item.answer_canonical ? item.section_title : "",
                    ...state.reasons.map((r) => t(`quiz.flash.reason.${r}`)),
                    state.note,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={busy}
                onClick={() => void run(() => onUnflag(item.id))}
              >
                {t("quiz.flash.unflag")}
              </button>
            </div>
          );
        })}

        {exports.map((entry) => (
          <div key={entry.name} className="quiz-summary-row">
            <span className="muted" style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
              {entry.name}
            </span>
            <button
              type="button"
              className="quiz-compact-btn"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await quizApi.openQuizFlashExport(deckId, entry.name);
                })
              }
            >
              {t("quiz.flash.openFolder")}
            </button>
            <button
              type="button"
              className="quiz-compact-btn"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  const res = await quizApi.applyQuizFlashFixes(deckId, entry.name);
                  setMessage(t("quiz.flash.applied", { count: res.updated }));
                  if (res.updated > 0) notifyQuizMutated(deckId);
                })
              }
            >
              {t("quiz.flash.applyFixes")}
            </button>
          </div>
        ))}
      </div>
    </ModalDialog>
  );
};
