import React, { useCallback, useEffect, useState } from "react";
import type { JobRecord } from "../../api";
import { quizApi, type QuizDraftRecord } from "./api";
import { ImportDialog, ImportStep } from "../../components/framework/import/ImportDialog";
import { McpImport } from "../../components/framework/import/McpImport";
import { useI18n } from "../../i18n";
import { JetPunkImportPanel } from "./importers/JetPunkImportPanel";
import { JsonImportPanel } from "./importers/JsonImportPanel";
import { WordbookImportPanel } from "./importers/WordbookImportPanel";
import { commitDraft, errorText, type ImportResultHandlers } from "./importers/shared";
import { QuizDraftEditor } from "./QuizDraftEditor";
import { useQuizSources } from "./quizSources";

interface Deck {
  id: string;
  title: string;
}

type Stage =
  | { at: "pick" }
  | { at: "check"; draft: QuizDraftRecord; error: string }
  | { at: "done"; deck: Deck };

/** One source from its form to the deck: what needs no look goes in at once, the rest is shown first. */
const QuizImportFlow: React.FC<{
  form: (handlers: ImportResultHandlers) => React.ReactNode;
  onDraftsChanged: () => void;
  onOpen: (deckId: string) => void;
}> = ({ form, onDraftsChanged, onOpen }) => {
  const { t } = useI18n();
  const [stage, setStage] = useState<Stage>({ at: "pick" });
  const [error, setError] = useState("");

  const onDraft = async (draftId: string, clean: boolean) => {
    setError("");
    try {
      const draft = await quizApi.getQuizDraft(draftId);
      let problem = "";
      if (clean) {
        try {
          const { deck_id } = await commitDraft(draftId, "reject", t);
          setStage({ at: "done", deck: { id: deck_id, title: draft.title } });
          return;
        } catch (err) {
          problem = errorText(err);
        }
      }
      setStage({ at: "check", draft, error: problem });
    } catch (err) {
      setError(errorText(err));
    } finally {
      onDraftsChanged();
    }
  };

  if (stage.at === "check") {
    return (
      <ImportStep step={2}>
        <QuizDraftEditor
          key={stage.draft.id}
          draft={stage.draft}
          initialError={stage.error}
          onSaved={(draft) => {
            setStage({ ...stage, draft });
            onDraftsChanged();
          }}
          onCommitted={(id, title) => {
            setStage({ at: "done", deck: { id, title } });
            onDraftsChanged();
          }}
          onDiscarded={() => {
            setStage({ at: "pick" });
            onDraftsChanged();
          }}
        />
      </ImportStep>
    );
  }
  if (stage.at === "done") {
    return (
      <ImportStep
        step={3}
        footer={
          <>
            <button type="button" onClick={() => setStage({ at: "pick" })}>
              {t("import.more")}
            </button>
            <button type="button" className="primary" onClick={() => onOpen(stage.deck.id)}>
              {t("quiz.import.showDeck")}
            </button>
          </>
        }
      >
        <div className="status-inline status-inline--success">
          {t("quiz.import.added", { title: stage.deck.title })}
        </div>
      </ImportStep>
    );
  }
  return (
    <>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {form({
        onDraft: (draftId, clean) => void onDraft(draftId, clean),
        onImported: (deckId, title) => {
          setStage({ at: "done", deck: { id: deckId, title } });
          onDraftsChanged();
        },
      })}
    </>
  );
};

/** Drafts that wait for a look: the list, and the chosen one to edit. */
const PendingDrafts: React.FC<{
  drafts: QuizDraftRecord[];
  onChanged: () => Promise<void>;
  onOpen: (deckId: string) => void;
}> = ({ drafts, onChanged, onOpen }) => {
  const { t } = useI18n();
  const [chosen, setChosen] = useState("");
  const [added, setAdded] = useState<Deck | null>(null);
  const draft = drafts.find((d) => d.id === chosen) ?? drafts[0];
  return (
    <>
      {added && (
        <div className="status-inline status-inline--success">
          {t("quiz.import.added", { title: added.title })}{" "}
          <button type="button" className="quiz-compact-btn" onClick={() => onOpen(added.id)}>
            {t("quiz.import.showDeck")}
          </button>
        </div>
      )}
      <div className="quiz-drafts-layout">
        <div className="quiz-drafts-list">
          {drafts.map((d) => (
            <button
              key={d.id}
              type="button"
              className={`quiz-draft-list-item ${d.id === draft.id ? "active" : ""}`}
              onClick={() => setChosen(d.id)}
            >
              <strong>{d.title}</strong>
              <span className="muted">
                {Array.isArray(d.payload.items) ? d.payload.items.length : 0} {t("quiz.itemsUnit")}
                {d.warnings.length > 0 && ` · ${d.warnings.length} !`}
              </span>
            </button>
          ))}
        </div>
        <QuizDraftEditor
          key={draft.id}
          draft={draft}
          onSaved={() => void onChanged()}
          onCommitted={(id, title) => {
            if (drafts.length === 1) onOpen(id);
            else setAdded({ id, title });
            void onChanged();
          }}
          onDiscarded={() => void onChanged()}
        />
      </div>
    </>
  );
};

/** The shared import window with the sources of the quiz module. */
export const QuizImportDialog: React.FC<{
  /** Source shown first. */
  preferred?: string;
  /** Import jobs, newest first. */
  jobs: JobRecord[];
  onReloadJobs: () => Promise<void>;
  /** Decks or drafts were added, changed or removed. */
  onChanged: () => void;
  /** Shows a deck in the page. */
  onOpen: (deckId: string) => void;
  onClose: () => void;
}> = ({ preferred, jobs, onReloadJobs, onChanged, onOpen, onClose }) => {
  const { t } = useI18n();
  const sources = useQuizSources();
  const [drafts, setDrafts] = useState<QuizDraftRecord[]>([]);
  const [error, setError] = useState("");

  const loadDrafts = useCallback(async () => {
    try {
      setDrafts((await quizApi.listQuizDrafts("pending")).drafts);
      setError("");
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void loadDrafts();
  }, [loadDrafts]);

  const changed = async () => {
    onChanged();
    await loadDrafts();
  };

  const forms: Record<string, (handlers: ImportResultHandlers) => React.ReactNode> = {
    json: (handlers) => <JsonImportPanel {...handlers} />,
    jetpunk: (handlers) => <JetPunkImportPanel {...handlers} />,
    wordbook: (handlers) => (
      <WordbookImportPanel {...handlers} jobs={jobs} onReloadJobs={onReloadJobs} />
    ),
  };

  return (
    <ImportDialog
      title={t("quiz.import.title")}
      module="quiz"
      sources={sources.map((source) => {
        if (source.id === "mcp") {
          return {
            ...source,
            panel: () => (
              <McpImport module="quiz" intro={t("quiz.import.mcpIntro")} onReturn={() => void changed()} />
            ),
          };
        }
        const form = forms[source.id];
        return form
          ? {
              ...source,
              panel: () => (
                <QuizImportFlow form={form} onDraftsChanged={() => void changed()} onOpen={onOpen} />
              ),
            }
          : source;
      })}
      preferred={preferred}
      countText={(count) => t("quiz.home.deckCount", { count })}
      error={error}
      pending={{
        count: drafts.length,
        content: <PendingDrafts drafts={drafts} onChanged={changed} onOpen={onOpen} />,
      }}
      onClose={onClose}
    />
  );
};
