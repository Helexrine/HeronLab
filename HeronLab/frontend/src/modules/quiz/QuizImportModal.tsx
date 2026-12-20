import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  type QuizDraftRecord,
  type QuizValidationResult,
} from "../../api";
import { useI18n } from "../../i18n";
import { JetPunkImportPanel } from "./importers/JetPunkImportPanel";
import { WordbookImportPanel } from "./importers/WordbookImportPanel";

export type QuizImportModalTab = "json" | "jetpunk" | "wordbook" | "drafts";

interface QuizImportModalProps {
  open: boolean;
  initialTab?: QuizImportModalTab;
  onClose: () => void;
  onCommitted: (deckId: string) => void;
  onDraftsChanged: () => void;
}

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

type ConflictPolicy = "reject" | "create_new" | "new_version";

interface EditableItem {
  section_title: string;
  section_order: number;
  item_order: number;
  prompt: string;
  answer_canonical: string;
  aliases: string[];
  payload: Record<string, unknown>;
  asset_ref: string;
  card_id: string;
  card_ref: string;
  card_type: string;
  disambiguation_hint: string;
}

export const QuizImportModal: React.FC<QuizImportModalProps> = ({
  open,
  initialTab = "json",
  onClose,
  onCommitted,
  onDraftsChanged,
}) => {
  const { t } = useI18n();
  const [tab, setTab] = useState<QuizImportModalTab>(initialTab);
  const [rawJson, setRawJson] = useState("");
  const [conflictPolicy, setConflictPolicy] = useState<ConflictPolicy>("reject");
  const [validation, setValidation] = useState<QuizValidationResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // Drafts tab state
  const [drafts, setDrafts] = useState<QuizDraftRecord[]>([]);
  const [selectedDraftId, setSelectedDraftId] = useState<string>("");
  const [draftTitle, setDraftTitle] = useState("");
  const [draftItems, setDraftItems] = useState<EditableItem[]>([]);
  const [draftRawMode, setDraftRawMode] = useState(false);
  const [draftRawJson, setDraftRawJson] = useState("");
  const [draftPolicy, setDraftPolicy] = useState<ConflictPolicy>("reject");

  const loadDrafts = useCallback(async (preferredDraftId?: string) => {
    try {
      const res = await api.listQuizDrafts("pending");
      setDrafts(res.drafts);
      setSelectedDraftId((prev) => {
        if (preferredDraftId && res.drafts.some((d) => d.id === preferredDraftId)) {
          return preferredDraftId;
        }
        if (prev && res.drafts.some((d) => d.id === prev)) {
          return prev;
        }
        return res.drafts.length > 0 ? res.drafts[0].id : "";
      });
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const handleImporterDraftCreated = async (draftId: string) => {
    setErrorMsg("");
    setStatusMsg(`${t("quiz.import.savedDraft")}: ${draftId}`);
    await loadDrafts(draftId);
    setSelectedDraftId(draftId);
    setTab("drafts");
    onDraftsChanged();
  };

  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setErrorMsg("");
    setStatusMsg("");
    void loadDrafts();
  }, [open, initialTab, loadDrafts]);

  const activeDraft = drafts.find((d) => d.id === selectedDraftId) || null;

  useEffect(() => {
    if (!activeDraft) {
      setDraftTitle("");
      setDraftItems([]);
      setDraftRawJson("");
      return;
    }
    setDraftTitle(activeDraft.title);
    const payload = activeDraft.payload || {};
    const items = Array.isArray(payload.items) ? payload.items : [];
    setDraftItems(
      items.map((raw: Record<string, unknown>, idx: number) => ({
        section_title: String(raw.section_title ?? ""),
        section_order: Number(raw.section_order ?? 0),
        item_order: Number(raw.item_order ?? idx),
        prompt: String(raw.prompt ?? ""),
        answer_canonical: String(raw.answer_canonical ?? ""),
        aliases: Array.isArray(raw.aliases) ? raw.aliases.map(String) : [],
        payload:
          raw.payload && typeof raw.payload === "object"
            ? (raw.payload as Record<string, unknown>)
            : {},
        asset_ref: String(raw.asset_ref ?? ""),
        card_id: String(raw.card_id ?? ""),
        card_ref: String(raw.card_ref ?? ""),
        card_type: String(raw.card_type ?? ""),
        disambiguation_hint: String(raw.disambiguation_hint ?? ""),
      }))
    );
    setDraftRawJson(JSON.stringify(payload, null, 2));
  }, [activeDraft]);

  if (!open) return null;

  const parseJsonInput = (): Record<string, unknown> | null => {
    setErrorMsg("");
    setStatusMsg("");
    try {
      const parsed = JSON.parse(rawJson);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setErrorMsg(t("quiz.import.invalidJsonObject"));
        return null;
      }
      return parsed as Record<string, unknown>;
    } catch (err: unknown) {
      setErrorMsg(
        `${t("quiz.import.invalidJson")}: ${err instanceof Error ? err.message : String(err)}`
      );
      return null;
    }
  };

  const handleValidate = async () => {
    const parsed = parseJsonInput();
    if (!parsed) return;
    setBusy(true);
    try {
      const res = await api.validateQuizImport(parsed);
      setValidation(res);
      if (res.valid) {
        setStatusMsg(t("quiz.import.validOk"));
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleIngest = async (mode: "draft" | "commit") => {
    const parsed = parseJsonInput();
    if (!parsed) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const res = await api.ingestQuizImport({
        payload: parsed,
        mode,
        conflict_policy: conflictPolicy,
      });
      if (mode === "draft") {
        setStatusMsg(`${t("quiz.import.savedDraft")}: ${res.draft_id}`);
        onDraftsChanged();
        await loadDrafts();
        if (res.draft_id) {
          setSelectedDraftId(res.draft_id);
          setTab("drafts");
        }
      } else {
        onDraftsChanged();
        onCommitted(res.deck_id);
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleLoadFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setRawJson(reader.result);
        setValidation(null);
        setErrorMsg("");
      }
    };
    reader.readAsText(file, "utf-8");
    e.target.value = "";
  };

  const buildEditedDraftPayload = (): Record<string, unknown> | null => {
    if (!activeDraft) return null;
    if (draftRawMode) {
      try {
        const parsed = JSON.parse(draftRawJson);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setErrorMsg(t("quiz.import.invalidJsonObject"));
          return null;
        }
        return parsed as Record<string, unknown>;
      } catch (err: unknown) {
        setErrorMsg(
          `${t("quiz.import.invalidJson")}: ${err instanceof Error ? err.message : String(err)}`
        );
        return null;
      }
    }
    const base = activeDraft.payload || {};
    const deck =
      base.deck && typeof base.deck === "object"
        ? { ...(base.deck as Record<string, unknown>), title: draftTitle.trim() }
        : { title: draftTitle.trim() };
    return {
      ...base,
      deck,
      items: draftItems.map((it, idx) => ({ ...it, item_order: idx })),
    };
  };

  const handleSaveDraft = async () => {
    if (!activeDraft) return;
    const payload = buildEditedDraftPayload();
    if (!payload) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      await api.updateQuizDraft(activeDraft.id, {
        title: draftTitle.trim() || undefined,
        payload,
      });
      setStatusMsg(t("quiz.draft.saved"));
      await loadDrafts();
      onDraftsChanged();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCommitDraft = async () => {
    if (!activeDraft) return;
    const payload = buildEditedDraftPayload();
    if (!payload) return;
    setBusy(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      await api.updateQuizDraft(activeDraft.id, {
        title: draftTitle.trim() || undefined,
        payload,
      });
      const res = await api.commitQuizDraft(activeDraft.id, draftPolicy);
      onDraftsChanged();
      onCommitted(res.deck_id);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDiscardDraft = async () => {
    if (!activeDraft) return;
    setBusy(true);
    setErrorMsg("");
    try {
      await api.discardQuizDraft(activeDraft.id);
      onDraftsChanged();
      await loadDrafts();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card quiz-import-modal"
        onClick={(e) => e.stopPropagation()}
        style={{ width: "min(960px, 94vw)", maxHeight: "88vh", display: "flex", flexDirection: "column" }}
      >
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>{t("quiz.import.modalTitle")}</h3>
          <button type="button" className="quiz-compact-btn" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>

        <div className="quiz-segmented-bar" style={{ marginBottom: 12 }}>
          <button
            type="button"
            className={tab === "json" ? "active" : ""}
            onClick={() => {
              setTab("json");
              setErrorMsg("");
              setStatusMsg("");
            }}
          >
            {t("quiz.import.tabJson")}
          </button>
          <button
            type="button"
            className={tab === "jetpunk" ? "active" : ""}
            onClick={() => {
              setTab("jetpunk");
              setErrorMsg("");
              setStatusMsg("");
            }}
          >
            {t("quiz.import.tabJetpunk")}
          </button>
          <button
            type="button"
            className={tab === "wordbook" ? "active" : ""}
            onClick={() => {
              setTab("wordbook");
              setErrorMsg("");
              setStatusMsg("");
            }}
          >
            {t("quiz.import.tabWordbook")}
          </button>
          <button
            type="button"
            className={tab === "drafts" ? "active" : ""}
            onClick={() => {
              setTab("drafts");
              setErrorMsg("");
              setStatusMsg("");
              void loadDrafts();
            }}
          >
            {t("quiz.import.tabDrafts")} ({drafts.length})
          </button>
        </div>

        {errorMsg && <div className="status-inline status-inline--error" style={{ marginBottom: 10 }}>{errorMsg}</div>}
        {statusMsg && <div className="status-inline status-inline--ok" style={{ marginBottom: 10 }}>{statusMsg}</div>}

        {tab === "json" ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10, flex: 1, minHeight: 0, overflow: "auto" }}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
              <div className="row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="quiz-compact-btn"
                  onClick={() => {
                    setRawJson(JSON.stringify(SAMPLE_JSON_PAYLOAD, null, 2));
                    setValidation(null);
                    setErrorMsg("");
                  }}
                >
                  {t("quiz.import.loadSample")}
                </button>
                <label className="quiz-compact-btn" style={{ cursor: "pointer", display: "inline-flex", alignItems: "center" }}>
                  {t("quiz.import.loadFile")}
                  <input
                    type="file"
                    accept=".json,application/json"
                    style={{ display: "none" }}
                    onChange={handleLoadFile}
                  />
                </label>
              </div>
              <label className="row" style={{ gap: 6, alignItems: "center", fontSize: 13 }}>
                <span className="muted">{t("quiz.import.conflictPolicy")}</span>
                <select
                  value={conflictPolicy}
                  onChange={(e) => setConflictPolicy(e.target.value as ConflictPolicy)}
                  style={{ height: 32 }}
                >
                  <option value="reject">{t("quiz.import.policyReject")}</option>
                  <option value="create_new">{t("quiz.import.policyCreateNew")}</option>
                  <option value="new_version">{t("quiz.import.policyNewVersion")}</option>
                </select>
              </label>
            </div>

            <textarea
              value={rawJson}
              onChange={(e) => {
                setRawJson(e.target.value);
                setValidation(null);
              }}
              placeholder={t("quiz.import.jsonPlaceholder")}
              style={{
                width: "100%",
                minHeight: 260,
                fontFamily: "var(--font-mono, monospace)",
                fontSize: 12.5,
                resize: "vertical",
                boxSizing: "border-box",
              }}
            />

            {validation && (
              <div className="panel" style={{ padding: 10, fontSize: 13 }}>
                <div style={{ fontWeight: 600, marginBottom: 4 }}>
                  {validation.valid ? t("quiz.import.validOk") : t("quiz.import.validFail")}
                </div>
                {validation.errors.length > 0 && (
                  <ul style={{ margin: "4px 0", paddingLeft: 18, color: "var(--danger)" }}>
                    {validation.errors.map((err, i) => (
                      <li key={i}>
                        <code>{err.path || "payload"}</code>: {err.message}
                      </li>
                    ))}
                  </ul>
                )}
                {validation.warnings.length > 0 && (
                  <ul style={{ margin: "4px 0", paddingLeft: 18, color: "var(--warning, #d97706)" }}>
                    {validation.warnings.map((w, i) => (
                      <li key={i}>
                        <code>{w.path || "payload"}</code>: {w.message}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <div className="row" style={{ justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={busy || !rawJson.trim()}
                onClick={() => void handleValidate()}
              >
                {t("quiz.import.validateBtn")}
              </button>
              <button
                type="button"
                className="quiz-compact-btn"
                disabled={busy || !rawJson.trim()}
                onClick={() => void handleIngest("draft")}
              >
                {t("quiz.import.saveDraftBtn")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy || !rawJson.trim()}
                onClick={() => void handleIngest("commit")}
              >
                {t("quiz.import.commitNowBtn")}
              </button>
            </div>
          </div>
        ) : tab === "jetpunk" ? (
          <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
            <JetPunkImportPanel
              onDraftCreated={(draftId) => void handleImporterDraftCreated(draftId)}
            />
          </div>
        ) : tab === "wordbook" ? (
          <div style={{ flex: 1, minHeight: 0, overflow: "auto", display: "flex", flexDirection: "column" }}>
            <WordbookImportPanel
              onDraftCreated={(draftId) => void handleImporterDraftCreated(draftId)}
            />
          </div>
        ) : (
          <div className="quiz-drafts-layout">
            <div className="quiz-drafts-list">
              {drafts.length === 0 ? (
                <div className="muted" style={{ padding: 12, fontSize: 13 }}>
                  {t("quiz.draft.empty")}
                </div>
              ) : (
                drafts.map((d) => {
                  const count = Array.isArray(d.payload?.items) ? d.payload.items.length : 0;
                  return (
                    <button
                      key={d.id}
                      type="button"
                      className={`quiz-draft-list-item ${d.id === selectedDraftId ? "active" : ""}`}
                      onClick={() => setSelectedDraftId(d.id)}
                    >
                      <div style={{ fontWeight: 600, textAlign: "left" }}>{d.title}</div>
                      <div className="muted" style={{ fontSize: 12, textAlign: "left" }}>
                        {d.source_type} · {count} {t("quiz.itemsUnit")}
                        {d.warnings.length > 0 ? ` · ${d.warnings.length} !` : ""}
                      </div>
                    </button>
                  );
                })
              )}
            </div>

            <div className="quiz-drafts-editor">
              {!activeDraft ? (
                <div className="muted" style={{ padding: 16 }}>
                  {t("quiz.draft.selectHint")}
                </div>
              ) : (
                <>
                  <div className="row" style={{ justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                    <input
                      type="text"
                      value={draftTitle}
                      onChange={(e) => setDraftTitle(e.target.value)}
                      style={{ flex: "1 1 200px", height: 34 }}
                    />
                    <button
                      type="button"
                      className="quiz-compact-btn"
                      onClick={() => setDraftRawMode((v) => !v)}
                    >
                      {draftRawMode ? t("quiz.draft.tableView") : t("quiz.draft.jsonView")}
                    </button>
                  </div>

                  {activeDraft.warnings.length > 0 && (
                    <div className="panel" style={{ padding: 8, fontSize: 12, color: "var(--warning, #d97706)" }}>
                      {activeDraft.warnings.map((w, i) => (
                        <div key={i}>{w.path ? `${w.path}: ` : ""}{w.message}</div>
                      ))}
                    </div>
                  )}

                  {draftRawMode ? (
                    <textarea
                      value={draftRawJson}
                      onChange={(e) => setDraftRawJson(e.target.value)}
                      style={{
                        width: "100%",
                        flex: 1,
                        minHeight: 240,
                        fontFamily: "var(--font-mono, monospace)",
                        fontSize: 12,
                        boxSizing: "border-box",
                      }}
                    />
                  ) : (
                    <div className="quiz-draft-items-scroll">
                      <table className="quiz-draft-table">
                        <thead>
                          <tr>
                            <th style={{ width: 32 }}>#</th>
                            <th>{t("quiz.draft.colPrompt")}</th>
                            <th>{t("quiz.draft.colAnswer")}</th>
                            <th>{t("quiz.draft.colAliases")}</th>
                            <th style={{ width: 56 }} />
                          </tr>
                        </thead>
                        <tbody>
                          {draftItems.map((it, idx) => (
                            <tr key={idx}>
                              <td className="muted">{idx + 1}</td>
                              <td>
                                <input
                                  type="text"
                                  value={it.prompt}
                                  onChange={(e) =>
                                    setDraftItems((prev) =>
                                      prev.map((row, i) =>
                                        i === idx ? { ...row, prompt: e.target.value } : row
                                      )
                                    )
                                  }
                                />
                              </td>
                              <td>
                                <input
                                  type="text"
                                  value={it.answer_canonical}
                                  onChange={(e) =>
                                    setDraftItems((prev) =>
                                      prev.map((row, i) =>
                                        i === idx
                                          ? { ...row, answer_canonical: e.target.value }
                                          : row
                                      )
                                    )
                                  }
                                />
                              </td>
                              <td>
                                <input
                                  type="text"
                                  value={it.aliases.join(", ")}
                                  onChange={(e) =>
                                    setDraftItems((prev) =>
                                      prev.map((row, i) =>
                                        i === idx
                                          ? {
                                              ...row,
                                              aliases: e.target.value
                                                .split(",")
                                                .map((s) => s.trim())
                                                .filter(Boolean),
                                            }
                                          : row
                                      )
                                    )
                                  }
                                />
                              </td>
                              <td>
                                <button
                                  type="button"
                                  className="danger quiz-compact-btn"
                                  disabled={draftItems.length <= 1}
                                  onClick={() =>
                                    setDraftItems((prev) => prev.filter((_, i) => i !== idx))
                                  }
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

                  <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginTop: 8 }}>
                    <button
                      type="button"
                      className="danger quiz-compact-btn"
                      disabled={busy}
                      onClick={() => void handleDiscardDraft()}
                    >
                      {t("quiz.draft.discardBtn")}
                    </button>
                    <div className="row" style={{ gap: 8, alignItems: "center" }}>
                      <select
                        value={draftPolicy}
                        onChange={(e) => setDraftPolicy(e.target.value as ConflictPolicy)}
                        style={{ height: 32 }}
                      >
                        <option value="reject">{t("quiz.import.policyReject")}</option>
                        <option value="create_new">{t("quiz.import.policyCreateNew")}</option>
                        <option value="new_version">{t("quiz.import.policyNewVersion")}</option>
                      </select>
                      <button
                        type="button"
                        className="quiz-compact-btn"
                        disabled={busy}
                        onClick={() => void handleSaveDraft()}
                      >
                        {t("quiz.draft.saveBtn")}
                      </button>
                      <button
                        type="button"
                        className="primary"
                        disabled={busy}
                        onClick={() => void handleCommitDraft()}
                      >
                        {t("quiz.draft.commitBtn")}
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
