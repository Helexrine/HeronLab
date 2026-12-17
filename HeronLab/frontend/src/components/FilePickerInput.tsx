import React, { useRef } from "react";
import { useI18n } from "../i18n";

export interface FilePickerInputProps {
  file: File | null;
  accept?: string;
  disabled?: boolean;
  onChange: (file: File | null) => void;
}

export const FilePickerInput: React.FC<FilePickerInputProps> = ({
  file,
  accept,
  disabled = false,
  onChange,
}) => {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement | null>(null);

  return (
    <div className={`file-picker ${disabled ? "is-disabled" : ""}`}>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        disabled={disabled}
        className="file-picker-native"
        onChange={(e) => {
          onChange(e.target.files?.[0] || null);
          // Allow re-picking the same file cleanly after clear
          e.target.value = "";
        }}
      />
      <button
        type="button"
        className="file-picker-btn"
        disabled={disabled}
        onClick={(e) => {
          e.preventDefault();
          inputRef.current?.click();
        }}
      >
        {t("common.chooseFile")}
      </button>
      <span
        className={`file-picker-name ${file ? "has-file" : ""}`}
        title={file ? file.name : t("common.noFileChosen")}
      >
        {file ? file.name : t("common.noFileChosen")}
      </span>
      {file && !disabled && (
        <button
          type="button"
          className="file-picker-clear"
          title={t("common.remove")}
          aria-label={t("common.remove")}
          onClick={(e) => {
            e.preventDefault();
            onChange(null);
          }}
        >
          ×
        </button>
      )}
    </div>
  );
};
