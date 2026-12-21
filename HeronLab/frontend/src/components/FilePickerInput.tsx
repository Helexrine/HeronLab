import React, { useRef, useState } from "react";
import { hostBridge } from "../api/hostBridge";
import { useI18n } from "../i18n";

export interface FilePickerInputProps {
  file: File | null;
  accept?: string;
  disabled?: boolean;
  onChange: (file: File | null) => void;
  path?: string;
  onPathChange?: (path: string | null) => void;
}

const parseAcceptExtensions = (accept?: string): string[] | undefined => {
  if (!accept) return undefined;
  const extensions = Array.from(
    new Set(
      accept
        .split(",")
        .map((entry) => entry.trim())
        .filter((entry) => entry.startsWith(".") && entry.length > 1)
        .map((entry) => entry.slice(1))
    )
  );
  return extensions.length > 0 ? extensions : undefined;
};

const basenameOf = (path: string): string => {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] || path;
};

export const FilePickerInput: React.FC<FilePickerInputProps> = ({
  file,
  accept,
  disabled = false,
  onChange,
  path,
  onPathChange,
}) => {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const pickingRef = useRef(false);
  const [picking, setPicking] = useState(false);
  const isDesktop = hostBridge.isDesktop();
  const selectedPath = path?.trim() ? path : "";
  const displayName = isDesktop
    ? selectedPath
      ? basenameOf(selectedPath)
      : ""
    : file
      ? file.name
      : "";
  const titleText = isDesktop
    ? selectedPath || t("common.noFileChosen")
    : file
      ? file.name
      : t("common.noFileChosen");

  const handleChoose = async (e: React.MouseEvent<HTMLButtonElement>) => {
    e.preventDefault();
    if (disabled || pickingRef.current) return;
    if (isDesktop) {
      pickingRef.current = true;
      setPicking(true);
      try {
        const picked = await hostBridge.pickFile({
          title: t("common.chooseFile"),
          extensions: parseAcceptExtensions(accept),
        });
        if (picked) onPathChange?.(picked);
      } catch {
        // keep the current selection if the native dialog fails
      } finally {
        pickingRef.current = false;
        setPicking(false);
      }
      return;
    }
    inputRef.current?.click();
  };

  const handleClear = (e: React.MouseEvent<HTMLButtonElement>) => {
    e.preventDefault();
    if (file) onChange(null);
    onPathChange?.(null);
  };

  return (
    <div className={`file-picker ${disabled ? "is-disabled" : ""}`}>
      {!isDesktop && (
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
      )}
      <button type="button" className="file-picker-btn" disabled={disabled || picking} onClick={handleChoose}>
        {t("common.chooseFile")}
      </button>
      <span className={`file-picker-name ${displayName ? "has-file" : ""}`} title={titleText}>
        {displayName || t("common.noFileChosen")}
      </span>
      {(file || selectedPath) && !disabled && (
        <button
          type="button"
          className="file-picker-clear"
          title={t("common.remove")}
          aria-label={t("common.remove")}
          onClick={handleClear}
        >
          ×
        </button>
      )}
    </div>
  );
};
