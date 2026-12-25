import React, { createContext, useContext, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../../i18n";
import { ModalDialog } from "../../ModalDialog";
import { ImportSourcesTable } from "./ImportSourcesTable";
import { useImportSources } from "./useImportSources";
import "./import.css";

/*
 * The one window through which content is brought in (``agents_documents/frameworks/import_sources.md``).
 * The module says which sources it has and draws the panel of each; the window lists them, shows
 * the step a panel is at, keeps what needs a look, and lets sources be switched off.
 */

export interface ImportSource {
  /** As in the module's ``import_sources`` in the backend. */
  id: string;
  title: string;
  note?: string;
  /** Sources with the same group stand together under this heading. */
  group: string;
  /** Draws an ``ImportStep``. A source without a panel is only listed among the switches. */
  panel?: () => React.ReactNode;
}

interface Frame {
  footer: HTMLElement | null;
  pending: number;
  showPending: () => void;
}

const FrameContext = createContext<Frame>({ footer: null, pending: 0, showPending: () => {} });

const STEPS = ["import.stepPick", "import.stepCheck", "import.stepDone"] as const;

/** Buttons for the bottom bar of the window, from a panel or from what waits under "pending". */
export const ImportFooter: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { footer } = useContext(FrameContext);
  return footer && createPortal(children, footer);
};

const PendingButton: React.FC = () => {
  const { t } = useI18n();
  const { pending, showPending } = useContext(FrameContext);
  if (pending === 0) return null;
  return (
    <button type="button" onClick={showPending}>
      {t("import.pending", { count: pending })}
    </button>
  );
};

/** What a panel shows at one step; ``footer`` goes to the bottom bar of the window. */
export const ImportStep: React.FC<{
  step: 1 | 2 | 3;
  footer?: React.ReactNode;
  children: React.ReactNode;
}> = ({ step, footer, children }) => {
  const { t } = useI18n();
  return (
    <>
      <div className="import-steps">
        <ol>
          {STEPS.map((key, index) => (
            <li key={key} aria-current={index + 1 === step ? "step" : undefined}>
              {`${index + 1} ${t(key)}`}
            </li>
          ))}
        </ol>
        <PendingButton />
      </div>
      {children}
      {footer && <ImportFooter>{footer}</ImportFooter>}
    </>
  );
};

export const ImportDialog: React.FC<{
  title: string;
  /** Id of the module the content goes to. */
  module: string;
  /** Null while they are being loaded. */
  sources: ImportSource[] | null;
  /** The source shown first, if it is switched on. */
  preferred?: string;
  countText: (count: number) => string;
  /** What was brought in and still needs a look. */
  pending?: { count: number; content: React.ReactNode };
  error?: string;
  onClose: () => void;
}> = ({ title, module, sources, preferred, countText, pending, error, onClose }) => {
  const { t } = useI18n();
  const [footer, setFooter] = useState<HTMLElement | null>(null);
  const [view, setView] = useState<"import" | "manage" | "pending">("import");
  const [chosen, setChosen] = useState("");
  const { states, error: stateError, setEnabled } = useImportSources(module);

  const offered = (sources ?? []).filter((s) => s.panel && states?.find((state) => state.id === s.id)?.enabled);
  const current =
    offered.find((s) => s.id === chosen) ?? offered.find((s) => s.id === preferred) ?? offered[0];
  const groups = [...new Set(offered.map((s) => s.group))];
  const loading = sources === null || states === null;
  const problem = error || stateError;
  const back = (
    <button type="button" onClick={() => setView("import")}>
      {t("import.back")}
    </button>
  );

  return (
    <ModalDialog
      open
      title={title}
      className="import-dialog"
      onClose={onClose}
      footer={
        <>
          {view !== "import" && back}
          <div className="import-footer" ref={setFooter} />
        </>
      }
    >
      <nav className="import-nav" aria-label={t("import.source")}>
        {groups.map((group) => (
          <React.Fragment key={group}>
            <span className="muted">{group}</span>
            {offered
              .filter((s) => s.group === group)
              .map((source) => (
                <button
                  key={source.id}
                  type="button"
                  aria-pressed={view === "import" && source.id === current?.id}
                  onClick={() => {
                    setChosen(source.id);
                    setView("import");
                  }}
                >
                  <strong>{source.title}</strong>
                  {source.note && <span>{source.note}</span>}
                </button>
              ))}
          </React.Fragment>
        ))}
        <button
          type="button"
          className="import-manage"
          aria-pressed={view === "manage"}
          onClick={() => setView("manage")}
        >
          <strong>{t("import.manage")}</strong>
        </button>
      </nav>
      <section className="import-panel">
        {problem && <div className="status-inline status-inline--error">{problem}</div>}
        {loading && !problem && <p className="muted">{t("common.loading")}</p>}
        {view === "manage" && states && (
          <>
            <h3>{t("import.manage")}</h3>
            <ImportSourcesTable
              sources={sources ?? []}
              states={states}
              countText={countText}
              onSwitch={(id, enabled) => void setEnabled(id, enabled)}
            />
          </>
        )}
        <FrameContext.Provider
          value={{ footer, pending: pending?.count ?? 0, showPending: () => setView("pending") }}
        >
          {view === "pending" && (
            <>
              <h3>{t("import.pending", { count: pending?.count ?? 0 })}</h3>
              {pending?.count ? pending.content : <p className="muted">{t("import.nothingPending")}</p>}
            </>
          )}
          {view === "import" && !loading && !current && (
            <>
              <p className="muted">{t("import.allOff")}</p>
              <PendingButton />
            </>
          )}
          {view === "import" && current && (
            <React.Fragment key={current.id}>{current.panel?.()}</React.Fragment>
          )}
        </FrameContext.Provider>
      </section>
    </ModalDialog>
  );
};
