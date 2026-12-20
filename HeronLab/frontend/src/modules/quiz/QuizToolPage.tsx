import React, { useCallback, useEffect, useState } from "react";
import { api, type QuizDeckSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";

export const QuizToolPage: React.FC<HeronModuleProps> = ({
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t } = useI18n();
  const [decks, setDecks] = useState<QuizDeckSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [archiveTarget, setArchiveTarget] = useState<QuizDeckSummary | null>(null);

  const loadDecks = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const list = await api.listQuizDecks();
      setDecks(list);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDecks();
  }, [loadDecks, reloadToken]);

  useEffect(() => {
    if (!initialWorkspaceId) return;
    if (decks.some((d) => d.id === initialWorkspaceId)) {
      setSelectedId(initialWorkspaceId);
      onConsumeInitialWorkspace?.();
    }
  }, [initialWorkspaceId, decks, onConsumeInitialWorkspace]);

  useEffect(() => {
    const selected = decks.find((d) => d.id === selectedId) || null;
    if (selected) {
      onActiveWorkspaceChange?.({
        moduleType: "quiz",
        workspaceId: selected.id,
        workspaceTitle: selected.title,
      });
    } else {
      onActiveWorkspaceChange?.(null);
    }
  }, [decks, selectedId, onActiveWorkspaceChange]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = title.trim();
    if (!trimmed) return;
    setCreating(true);
    setErrorMsg("");
    try {
      const created = await api.createQuizDeck({
        title: trimmed,
        description: description.trim(),
      });
      setTitle("");
      setDescription("");
      await loadDecks();
      setSelectedId(created.id);
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  const handleConfirmArchive = async () => {
    if (!archiveTarget) return;
    const target = archiveTarget;
    setArchiveTarget(null);
    setErrorMsg("");
    try {
      await api.deleteQuizDeck(target.id);
      if (selectedId === target.id) {
        setSelectedId(null);
      }
      await loadDecks();
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="panel" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0 }}>{t("quiz.title")}</h2>
        </div>
        <button type="button" onClick={() => void loadDecks()} disabled={loading}>
          {t("common.refresh")}
        </button>
      </div>

      <form
        onSubmit={(e) => void handleCreate(e)}
        className="row form-row-aligned"
        style={{ gap: 8, flexWrap: "wrap" }}
      >
        <label className="field" style={{ flex: "1 1 200px", marginBottom: 0 }}>
          <span className="field-label">{t("quiz.create.titleLabel")}</span>
          <input
            type="text"
            value={title}
            placeholder={t("quiz.create.titlePlaceholder")}
            disabled={creating}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label className="field" style={{ flex: "1 1 240px", marginBottom: 0 }}>
          <span className="field-label">{t("quiz.create.descLabel")}</span>
          <input
            type="text"
            value={description}
            placeholder={t("quiz.create.descPlaceholder")}
            disabled={creating}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="primary form-row-btn"
          disabled={creating || !title.trim()}
        >
          {t("quiz.create.submit")}
        </button>
      </form>

      {errorMsg && (
        <div className="status-inline status-inline--error">{errorMsg}</div>
      )}

      {loading && decks.length === 0 ? (
        <div className="muted">{t("common.loading")}</div>
      ) : decks.length === 0 ? (
        <div className="muted">{t("quiz.empty")}</div>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
            gap: 12,
          }}
        >
          {decks.map((deck) => {
            const isSelected = deck.id === selectedId;
            return (
              <div
                key={deck.id}
                className="panel"
                onClick={() => setSelectedId(deck.id)}
                style={{
                  cursor: "pointer",
                  borderColor: isSelected ? "var(--accent)" : undefined,
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                  <strong style={{ wordBreak: "break-word" }}>{deck.title}</strong>
                  <span className="badge">{deck.question_type}</span>
                </div>
                {deck.description && (
                  <div className="muted" style={{ fontSize: 13 }}>
                    {deck.description}
                  </div>
                )}
                <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginTop: "auto" }}>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {deck.item_count} {t("quiz.itemsUnit")}
                  </span>
                  <button
                    type="button"
                    className="danger"
                    onClick={(e) => {
                      e.stopPropagation();
                      setArchiveTarget(deck);
                    }}
                  >
                    {t("quiz.archiveBtn")}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <ConfirmModal
        open={Boolean(archiveTarget)}
        title={t("quiz.archiveConfirmTitle")}
        message={
          archiveTarget
            ? `${t("quiz.archiveConfirmMsg")} "${archiveTarget.title}"`
            : ""
        }
        confirmLabel={t("quiz.archiveBtn")}
        danger
        onConfirm={() => void handleConfirmArchive()}
        onCancel={() => setArchiveTarget(null)}
      />
    </div>
  );
};
