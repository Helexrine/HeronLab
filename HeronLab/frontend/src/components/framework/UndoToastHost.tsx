import React, { useSyncExternalStore } from "react";
import { useI18n } from "../../i18n";
import { dismissUndo, getUndoEntries, runUndo, subscribeUndo, type UndoEntry } from "./undo";
import "./undoToast.css";

/** Stays until it is closed or its change is undone. */
const UndoToast: React.FC<{ entry: UndoEntry }> = ({ entry }) => {
  const { t } = useI18n();

  return (
    <div className="undo-toast">
      <span className="undo-toast-text">
        {entry.message(entry.count)}
        {entry.error && <span className="undo-toast-error">{entry.error}</span>}
      </span>
      <button
        type="button"
        className="primary"
        disabled={entry.busy}
        onClick={() => void runUndo(entry.groupKey)}
      >
        {t("common.undo")}
      </button>
      <button
        type="button"
        aria-label={t("common.close")}
        title={t("common.close")}
        disabled={entry.busy}
        onClick={() => dismissUndo(entry.groupKey)}
      >
        ×
      </button>
    </div>
  );
};

export const UndoToastHost: React.FC = () => {
  const entries = useSyncExternalStore(subscribeUndo, getUndoEntries);
  return (
    <div className="undo-toast-host" role="status" aria-live="polite">
      {entries.map((entry) => (
        <UndoToast key={entry.groupKey} entry={entry} />
      ))}
    </div>
  );
};
