import React, { useState } from "react";
import { useI18n } from "../i18n";

interface Props {
  placeholder: string;
  onCreate: (title: string) => Promise<void> | void;
  onCancel: () => void;
}

/**
 * The name field of a new workspace in the directory sidebar. It keeps its own
 * text: the sidebar receives the form through an effect, so a value held by the
 * page arrives one render late and the caret jumps to the end.
 */
export const TitleCreateForm: React.FC<Props> = ({ placeholder, onCreate, onCancel }) => {
  const { t } = useI18n();
  const [title, setTitle] = useState("");

  return (
    <form
      className="ws-create-box"
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim()) void onCreate(title.trim());
      }}
    >
      <input
        type="text"
        placeholder={placeholder}
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        autoFocus
        required
      />
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button type="button" onClick={onCancel}>
          {t("common.cancel")}
        </button>
        <button type="submit" className="primary">
          {t("textbook.createBtn")}
        </button>
      </div>
    </form>
  );
};
