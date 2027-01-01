import React, { useState } from "react";
import { ConfirmModal } from "../../components/ConfirmModal";
import { api, RequestError, type InstalledModule, type ModuleChange } from "../../api";
import { useI18n } from "../../i18n";
import { pageErrors } from "../../installedModules";
import { packageError } from "./packageError";

/** For a module that was installed on its own: its version, what is wrong, what can be done. */
export const ModulePackage: React.FC<{
  module: InstalledModule;
  /** On the page of the module, where its version can be changed back and it can be uninstalled. */
  manage?: boolean;
  /** ``waits``: it takes a restart. */
  onChanged: (waits: boolean) => void;
  onError: (message: string) => void;
}> = ({ module, manage = false, onChanged, onError }) => {
  const { t, lang } = useI18n();
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState<"rollback" | "remove" | null>(null);
  const { id, version, state, pending, previous_version: previous } = module;
  const error = packageError(module.error_code, module.error || pageErrors.get(id) || "", t);

  const run = async (change: () => Promise<unknown>, waits = true) => {
    setBusy(true);
    onError("");
    try {
      await change();
      onChanged(waits);
    } catch (err) {
      const code = err instanceof RequestError ? err.code : "";
      onError(packageError(code, err instanceof Error ? err.message : String(err), t));
    } finally {
      setBusy(false);
    }
  };
  const request = (change: ModuleChange) => void run(() => api.changeInstalledModule(id, change));
  const labels = {
    rollback: t("modules.install.rollback", { version: previous }),
    remove: t("modules.install.remove"),
  };

  let text = "";
  if (state === "new") text = t("modules.install.pending.new");
  else if (pending) text = t(`modules.install.pending.${pending.action}`, { version: pending.version });
  else if (error) text = `${t("modules.install.failed")} ${error}`;
  else if (state === "unused") text = t("modules.install.unused");
  else if (manage && !previous) text = t("modules.install.noPrevious");

  return (
    // The card around it opens the module when it is clicked.
    <div className="mm-package" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <span className="mm-mono-inline">{version}</span>
      <span className={`mm-package-state${error && !pending ? " mm-package-state--failed" : " muted"}`}>{text}</span>
      {pending ? (
        <button type="button" disabled={busy} onClick={() => void run(() => api.cancelModuleChange(id), false)}>
          {t("modules.install.cancel")}
        </button>
      ) : (
        <>
          {module.error_code === "crashed" && (
            <button type="button" disabled={busy} onClick={() => request("retry")}>
              {t("modules.install.retry")}
            </button>
          )}
          {manage && previous && (
            <button type="button" disabled={busy} onClick={() => setAsking("rollback")}>
              {labels.rollback}
            </button>
          )}
          {manage && (
            <button type="button" className="danger" disabled={busy} onClick={() => setAsking("remove")}>
              {labels.remove}
            </button>
          )}
        </>
      )}
      {asking && (
        <ConfirmModal
          open
          title={labels[asking]}
          message={
            asking === "remove"
              ? t("modules.install.removeConfirm", { name: module.name[lang] })
              : t("modules.install.rollbackConfirm", { name: module.name[lang], version, previous })
          }
          confirmLabel={labels[asking]}
          danger={asking === "remove"}
          onConfirm={() => {
            setAsking(null);
            request(asking);
          }}
          onCancel={() => setAsking(null)}
        />
      )}
    </div>
  );
};
