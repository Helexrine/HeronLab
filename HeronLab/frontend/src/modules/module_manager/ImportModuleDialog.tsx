import React, { useState } from "react";
import { api, RequestError, type ModulePackageInfo } from "../../api";
import { FilePickerInput } from "../../components/FilePickerInput";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import { packageError } from "./packageError";

/** Choose a package, see what it is, and have it installed at the next start. */
export const ImportModuleDialog: React.FC<{ onClose: () => void; onImported: () => void }> = ({
  onClose,
  onImported,
}) => {
  const { t, lang } = useI18n();
  const [source, setSource] = useState<File | string | null>(null);
  const [info, setInfo] = useState<ModulePackageInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (err) {
      const code = err instanceof RequestError ? err.code : "";
      setError(packageError(code, err instanceof Error ? err.message : String(err), t));
    } finally {
      setBusy(false);
    }
  };
  const choose = (next: File | string | null) => {
    setSource(next);
    setInfo(null);
    setError("");
    if (next) void run(async () => setInfo(await api.inspectModulePackage(next)));
  };

  return (
    <ModalDialog
      open
      title={t("modules.install.import")}
      className="modal-dialog--narrow"
      busy={busy}
      onClose={onClose}
      footer={
        <>
          <button type="button" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={busy || !info}
            onClick={() =>
              void run(async () => {
                if (!source) return;
                await api.importModulePackage(source);
                onImported();
              })
            }
          >
            {t("modules.install.confirm")}
          </button>
        </>
      }
    >
      <p>{t("modules.install.hint")}</p>
      <FilePickerInput
        accept=".heronmod"
        disabled={busy}
        file={source instanceof File ? source : null}
        onChange={choose}
        path={typeof source === "string" ? source : ""}
        onPathChange={choose}
      />
      {info && (
        <p>
          <strong>
            {info.name[lang]} {info.version}
          </strong>
          <br />
          {info.installed_version
            ? t("modules.install.replace", { installed: info.installed_version, version: info.version })
            : t("modules.install.new")}
        </p>
      )}
      {error && <div className="status-inline status-inline--error">{error}</div>}
    </ModalDialog>
  );
};
