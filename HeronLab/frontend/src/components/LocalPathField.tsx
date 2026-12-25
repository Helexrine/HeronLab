import React from "react";
import { hostBridge } from "../api/hostBridge";
import { useI18n } from "../i18n";
import { FilePickerInput } from "./FilePickerInput";

/**
 * A file the backend reads by its path: picked with the system's dialog in the app,
 * typed in a browser, which does not tell paths.
 */
export const LocalPathField: React.FC<{
  label: string;
  /** Extensions, e.g. ".pdf,.md". */
  accept: string;
  path: string;
  onChange: (path: string) => void;
  disabled?: boolean;
  placeholder?: string;
}> = ({ label, accept, path, onChange, disabled, placeholder }) => {
  const { t } = useI18n();
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      {hostBridge.isDesktop() ? (
        <FilePickerInput
          file={null}
          accept={accept}
          disabled={disabled}
          path={path}
          onChange={() => {}}
          onPathChange={(next) => onChange(next ?? "")}
        />
      ) : (
        <input
          type="text"
          value={path}
          disabled={disabled}
          aria-label={label}
          placeholder={placeholder ?? t("common.localPath")}
          onChange={(e) => onChange(e.target.value)}
        />
      )}
    </div>
  );
};
