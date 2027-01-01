import React, { useState } from "react";
import { quizApi, type QuizDeckSummary, type QuizPlayModeId } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { useI18n } from "../../i18n";

export interface QuizCreateFormProps {
  /** Returns a message when the title cannot be used. */
  checkTitle: (title: string) => string;
  onCreated: (deck: QuizDeckSummary) => void | Promise<void>;
  onCancel: () => void;
}

export const QuizCreateForm: React.FC<QuizCreateFormProps> = ({
  checkTitle,
  onCreated,
  onCancel,
}) => {
  const { t } = useI18n();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [playMode, setPlayMode] = useState<"" | QuizPlayModeId>("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = title.trim();
    if (!trimmed || creating) return;
    const problem = checkTitle(trimmed);
    setError(problem);
    if (problem) return;
    setCreating(true);
    try {
      const deck = await quizApi.createQuizDeck({
        title: trimmed,
        description: description.trim(),
        tags: tagsText.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
        meta: playMode ? { default_play_mode: playMode } : undefined,
      });
      await onCreated(deck);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
      setCreating(false);
    }
  };

  return (
    <form className="ws-create-box quiz-create-form" onSubmit={(e) => void handleSubmit(e)}>
      <div className="quiz-create-form-fields">
        <label className="field">
          <span className="field-label">{t("quiz.create.titleLabel")}</span>
          <input
            type="text"
            value={title}
            placeholder={t("quiz.create.titlePlaceholder")}
            disabled={creating}
            autoFocus
            onChange={(e) => {
              setTitle(e.target.value);
              if (error) setError("");
            }}
          />
        </label>
        <label className="field">
          <span className="field-label">{t("quiz.create.descLabel")}</span>
          <input
            type="text"
            value={description}
            placeholder={t("quiz.create.descPlaceholder")}
            disabled={creating}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <label className="field">
          <span className="field-label">{t("quiz.create.tagsLabel")}</span>
          <input
            type="text"
            value={tagsText}
            placeholder={t("quiz.create.tagsPlaceholder")}
            disabled={creating}
            onChange={(e) => setTagsText(e.target.value)}
          />
        </label>
        <div className="field">
          <span className="field-label">{t("quiz.create.defaultPlayModeLabel")}</span>
          <CustomSelect
            value={playMode}
            onChange={(val) => setPlayMode(val as "" | QuizPlayModeId)}
            ariaLabel={t("quiz.create.defaultPlayModeLabel")}
            options={[
              { value: "", label: t("quiz.create.defaultPlayModeGlobal") },
              { value: "sequential_card", label: t("quiz.player.styleCard") },
              { value: "list_fill", label: t("quiz.player.styleList") },
              { value: "visual_grid_match", label: t("quiz.player.styleVisualGrid") },
              { value: "visual_grid_recall", label: t("quiz.player.styleVisualGridRecall") },
              { value: "flash", label: t("quiz.player.styleFlash") },
            ]}
          />
        </div>
      </div>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button type="button" disabled={creating} onClick={onCancel}>
          {t("common.cancel")}
        </button>
        <button type="submit" className="primary" disabled={creating || !title.trim()}>
          {t("quiz.create.submit")}
        </button>
      </div>
    </form>
  );
};
