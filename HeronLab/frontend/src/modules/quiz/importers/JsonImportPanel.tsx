import React, { useState } from "react";
import { RequestError } from "../../../api";
import { quizApi, type QuizValidationResult } from "../api";
import { FilePickerInput } from "../../../components/FilePickerInput";
import { ImportStep } from "../../../components/framework/import/ImportDialog";
import { useI18n } from "../../../i18n";
import { errorText, IssueList, parseJsonObject, type ImportResultHandlers, existingTitle } from "./shared";

const SAMPLE_JSON_PAYLOAD = {
  schema_version: 1,
  deck: {
    title: "Sample Vocabulary Deck",
    description: "Demo deck with linked private word cards",
    question_type: "text_recall",
    source_type: "json_package",
    tags: ["vocab", "demo"],
  },
  items: [
    {
      section_title: "Unit 1",
      section_order: 0,
      item_order: 0,
      prompt: "lasting for a very short time",
      answer_canonical: "ephemeral",
      aliases: ["transient", "fleeting"],
      payload: { hint: "starts with e" },
      card_ref: "ephemeral",
      card_type: "word",
    },
    {
      section_title: "Unit 1",
      section_order: 0,
      item_order: 1,
      prompt: "present, appearing, or found everywhere",
      answer_canonical: "ubiquitous",
      aliases: ["omnipresent"],
      payload: { hint: "starts with u" },
      card_ref: "ubiquitous",
      card_type: "word",
    },
  ],
  cards: [
    {
      card_type: "word",
      canonical_name: "ephemeral",
      disambiguation_hint: "adjective",
      aliases: ["ephemerally"],
      structured: {
        senses: [
          {
            pos: "adj.",
            meaning: "lasting for a very short time",
            examples: ["Fashions are ephemeral."],
            synonyms: ["transient", "fleeting"],
            antonyms: ["permanent"],
          },
        ],
      },
      body_md: "Short-lived; lasting only a brief period.",
    },
    {
      card_type: "word",
      canonical_name: "ubiquitous",
      disambiguation_hint: "adjective",
      structured: {
        senses: [
          {
            pos: "adj.",
            meaning: "present, appearing, or found everywhere",
            examples: ["Smartphones have become ubiquitous."],
            synonyms: ["omnipresent", "pervasive"],
            antonyms: ["rare"],
          },
        ],
      },
    },
  ],
};

const isZip = (name: string) => name.toLowerCase().endsWith(".zip");

/** A deck written as JSON: from a file, or pasted. */
export const JsonImportPanel: React.FC<ImportResultHandlers> = ({ onDraft, onImported }) => {
  const { t } = useI18n();
  const [raw, setRaw] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [path, setPath] = useState("");
  /** A chosen zip goes to the backend as it is; its text is never loaded here. */
  const [zip, setZip] = useState<File | string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [validation, setValidation] = useState<QuizValidationResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const change = (text: string) => {
    setRaw(text);
    setValidation(null);
    setError("");
  };

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const chooseFile = (next: File | null) => {
    setFile(next);
    setZip(null);
    setConflict(false);
    if (!next) return;
    setPath("");
    if (isZip(next.name)) {
      change("");
      setZip(next);
      return;
    }
    void run(async () => change(await next.text()));
  };

  const choosePath = (next: string | null) => {
    const cleaned = (next || "").trim();
    setPath(cleaned);
    setZip(null);
    setConflict(false);
    if (!cleaned) return;
    setFile(null);
    if (isZip(cleaned)) {
      change("");
      setZip(cleaned);
      return;
    }
    void run(async () => change((await quizApi.readLocalQuizJson(cleaned)).content));
  };

  const validate = async () => {
    const payload = parseJsonObject(raw, t);
    const result = await quizApi.validateQuizImport(payload);
    setValidation(result);
    return { payload, result };
  };

  const send = (goOn: boolean) =>
    run(async () => {
      const { payload, result } = await validate();
      if (!result.valid) return;
      const { draft_id } = await quizApi.ingestQuizImport({ payload, mode: "draft" });
      onDraft(draft_id, goOn && result.warnings.length === 0);
    });

  const sendZip = (policy: "reject" | "create_new") =>
    run(async () => {
      if (!zip) return;
      try {
        const res =
          typeof zip === "string"
            ? await quizApi.importLocalQuizZip(zip, policy)
            : await quizApi.uploadQuizZip(zip, policy);
        const deck = await quizApi.getQuizDeck(res.deck_id);
        onImported(res.deck_id, deck.title);
      } catch (err) {
        if (!(err instanceof RequestError) || err.code !== "DECK_CONFLICT") throw err;
        setConflict(true);
        throw new Error(t("quiz.import.zipDeckExists", { title: existingTitle(err) }));
      }
    });

  const nothing = busy || !raw.trim();
  return (
    <ImportStep
      step={1}
      footer={
        zip ? (
          <>
            {conflict && (
              <button type="button" disabled={busy} onClick={() => void sendZip("create_new")}>
                {t("quiz.import.asNewDeck")}
              </button>
            )}
            <button type="button" className="primary" disabled={busy} onClick={() => void sendZip("reject")}>
              {t("quiz.import.importBtn")}
            </button>
          </>
        ) : (
        <>
          <button type="button" disabled={nothing} onClick={() => void run(async () => void (await validate()))}>
            {t("quiz.import.validateBtn")}
          </button>
          <button type="button" disabled={nothing} onClick={() => void send(false)}>
            {t("quiz.import.checkFirstBtn")}
          </button>
          <button type="button" className="primary" disabled={nothing} onClick={() => void send(true)}>
            {t("quiz.import.importBtn")}
          </button>
        </>
        )
      }
    >
      <div className="quiz-dialog-body">
        {error && <div className="status-inline status-inline--error">{error}</div>}
        <div className="row">
          <button type="button" onClick={() => change(JSON.stringify(SAMPLE_JSON_PAYLOAD, null, 2))}>
            {t("quiz.import.loadSample")}
          </button>
          <div className="quiz-row-grow">
            <FilePickerInput
              file={file}
              path={path}
              accept=".json,.zip"
              disabled={busy}
              onChange={chooseFile}
              onPathChange={choosePath}
            />
          </div>
        </div>
        {validation && !validation.valid && (
          <div className="status-inline status-inline--error">
            {t("quiz.import.validFail")}
            <IssueList issues={validation.errors} />
          </div>
        )}
        {validation?.valid && (
          <div className="status-inline status-inline--success">{t("quiz.import.validOk")}</div>
        )}
        {validation && validation.warnings.length > 0 && (
          <div className="quiz-warning-inline">
            <IssueList issues={validation.warnings} />
          </div>
        )}
        {!zip && (
        <textarea
          className="quiz-json-editor"
          value={raw}
          aria-label={t("quiz.import.sourceJson")}
          placeholder={t("quiz.import.jsonPlaceholder")}
          onChange={(e) => change(e.target.value)}
        />
        )}
      </div>
    </ImportStep>
  );
};
