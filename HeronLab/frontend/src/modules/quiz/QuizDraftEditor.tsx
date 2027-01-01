import React, { useState } from "react";
import { quizApi, type QuizDraftRecord } from "./api";
import { ImportFooter } from "../../components/framework/import/ImportDialog";
import { useI18n } from "../../i18n";
import {
  commitDraft,
  errorText,
  IssueList,
  parseJsonObject,
  parseTags,
  PolicySelect,
  type ConflictPolicy,
} from "./importers/shared";

interface EditableItem {
  section_title: string;
  section_order: number;
  item_order: number;
  prompt: string;
  answer_canonical: string;
  aliases: string[];
  aliasesText: string;
  payload: Record<string, unknown>;
  asset_ref: string;
  card_id: string;
  card_ref: string;
  card_type: string;
  disambiguation_hint: string;
}

function mapRawDraftItems(rawItems: unknown[]): EditableItem[] {
  return rawItems.map((entry, idx: number) => {
    const raw = (entry && typeof entry === "object" ? entry : {}) as Record<string, unknown>;
    const aliases = Array.isArray(raw.aliases) ? raw.aliases.map(String) : [];
    return {
      section_title: String(raw.section_title ?? ""),
      section_order: Number(raw.section_order ?? 0),
      item_order: Number(raw.item_order ?? idx),
      prompt: String(raw.prompt ?? ""),
      answer_canonical: String(raw.answer_canonical ?? ""),
      aliases,
      aliasesText: aliases.join(", "),
      payload:
        raw.payload && typeof raw.payload === "object"
          ? (raw.payload as Record<string, unknown>)
          : {},
      asset_ref: String(raw.asset_ref ?? ""),
      card_id: String(raw.card_id ?? ""),
      card_ref: String(raw.card_ref ?? ""),
      card_type: String(raw.card_type ?? ""),
      disambiguation_hint: String(raw.disambiguation_hint ?? ""),
    };
  });
}

function itemsOf(payload: Record<string, unknown>): EditableItem[] {
  return mapRawDraftItems(Array.isArray(payload.items) ? payload.items : []);
}

function titleOf(payload: Record<string, unknown>): string {
  const title = (payload.deck as { title?: unknown } | undefined)?.title;
  return typeof title === "string" ? title : "";
}

/** A pending draft inside the import window. Give it the draft's id as ``key``. */
export const QuizDraftEditor: React.FC<{
  draft: QuizDraftRecord;
  /** Why the draft could not be brought in without a look. */
  initialError?: string;
  onSaved: (draft: QuizDraftRecord) => void;
  onCommitted: (deckId: string, title: string) => void;
  onDiscarded: () => void;
}> = ({ draft, initialError = "", onSaved, onCommitted, onDiscarded }) => {
  const { t } = useI18n();
  const [title, setTitle] = useState(draft.title);
  const [items, setItems] = useState(() => itemsOf(draft.payload));
  /** The JSON being edited; null while the table is shown. */
  const [rawJson, setRawJson] = useState<string | null>(null);
  const [policy, setPolicy] = useState<ConflictPolicy>("reject");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialError);
  const [saved, setSaved] = useState(false);

  const missingPictures = Number(
    (draft.payload.source_meta as { missing_pictures?: unknown } | undefined)?.missing_pictures ?? 0
  );

  const editedPayload = (): Record<string, unknown> => {
    if (rawJson !== null) return parseJsonObject(rawJson, t);
    return {
      ...draft.payload,
      deck: { ...(draft.payload.deck as object | undefined), title: title.trim() },
      items: items.map(({ aliasesText, ...rest }, index) => ({
        ...rest,
        aliases: parseTags(aliasesText),
        item_order: index,
      })),
    };
  };

  const toggleRaw = () => {
    setError("");
    if (rawJson === null) {
      setRawJson(JSON.stringify(editedPayload(), null, 2));
      return;
    }
    try {
      const payload = editedPayload();
      setTitle(titleOf(payload) || title);
      setItems(itemsOf(payload));
      setRawJson(null);
    } catch (err) {
      setError(errorText(err));
    }
  };

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      await work();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    const payload = editedPayload();
    const updated = await quizApi.updateQuizDraft(draft.id, { title: titleOf(payload) || undefined, payload });
    onSaved(updated);
    return updated;
  };

  const commit = async () => {
    const updated = await save();
    const { deck_id } = await commitDraft(draft.id, policy, t);
    onCommitted(deck_id, updated.title);
  };

  const discard = async () => {
    await quizApi.discardQuizDraft(draft.id);
    onDiscarded();
  };

  const patchItem = (idx: number, patch: Partial<EditableItem>) =>
    setItems((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));

  return (
    <div className="quiz-drafts-editor">
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {saved && <div className="status-inline status-inline--success">{t("quiz.draft.saved")}</div>}
      <div className="row">
        <input
          type="text"
          className="quiz-row-grow"
          value={title}
          disabled={rawJson !== null}
          aria-label={t("quiz.create.titleLabel")}
          onChange={(e) => setTitle(e.target.value)}
        />
        <button type="button" onClick={toggleRaw}>
          {rawJson !== null ? t("quiz.draft.tableView") : t("quiz.draft.jsonView")}
        </button>
      </div>

      {missingPictures > 0 && (
        <div className="quiz-warning-inline">
          {t("quiz.jetpunk.missingPictures", { count: missingPictures })}
        </div>
      )}
      {draft.warnings.length > 0 && (
        <div className="quiz-warning-inline">
          <IssueList issues={draft.warnings} />
        </div>
      )}

      {rawJson !== null ? (
        <textarea
          className="quiz-json-editor"
          value={rawJson}
          aria-label={t("quiz.draft.jsonView")}
          onChange={(e) => setRawJson(e.target.value)}
        />
      ) : (
        <div className="quiz-table-scroll">
          <table className="quiz-edit-table">
            <thead>
              <tr>
                <th>#</th>
                <th>{t("quiz.draft.colPrompt")}</th>
                <th>{t("quiz.draft.colAnswer")}</th>
                <th>{t("quiz.draft.colAliases")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((it, idx) => (
                <tr key={idx}>
                  <td className="muted">{idx + 1}</td>
                  <td>
                    <input
                      type="text"
                      value={it.prompt}
                      onChange={(e) => patchItem(idx, { prompt: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      type="text"
                      value={it.answer_canonical}
                      onChange={(e) =>
                        patchItem(idx, { answer_canonical: e.target.value })
                      }
                    />
                  </td>
                  <td>
                    <input
                      type="text"
                      value={it.aliasesText}
                      onChange={(e) => patchItem(idx, { aliasesText: e.target.value })}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="danger quiz-compact-btn"
                      disabled={items.length <= 1}
                      aria-label={t("common.remove")}
                      onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
                    >
                      ×
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ImportFooter>
        <button type="button" className="danger" disabled={busy} onClick={() => void run(discard)}>
          {t("quiz.draft.discardBtn")}
        </button>
        <PolicySelect value={policy} onChange={setPolicy} />
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await save();
              setSaved(true);
            })
          }
        >
          {t("quiz.draft.saveBtn")}
        </button>
        <button type="button" className="primary" disabled={busy} onClick={() => void run(commit)}>
          {t("quiz.draft.commitBtn")}
        </button>
      </ImportFooter>
    </div>
  );
};
