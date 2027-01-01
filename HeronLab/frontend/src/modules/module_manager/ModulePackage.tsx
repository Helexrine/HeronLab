import React, { useState } from "react";
import { api, RequestError, type InstalledModule, type ModuleChange } from "../../api";
import { useI18n } from "../../i18n";
import { pageErrors } from "../../installedModules";
import { packageError } from "./packageError";

/** On the card of a module that was installed on its own: its version, what is wrong, what can be done. */
export const ModulePackage: React.FC<{
  module: InstalledModule;
  onChanged: () => void;
  onError: (message: string) => void;
}> = ({ module, onChanged, onError }) => {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const { id, version, state, pending, previous_version: previous } = module;
  const error = packageError(module.error_code, module.error || pageErrors.get(id) || "", t);

  const run = async (change: () => Promise<unknown>) => {
    setBusy(true);
    onError("");
    try {
      await change();
      onChanged();
    } catch (err) {
      const code = err instanceof RequestError ? err.code : "";
      onError(packageError(code, err instanceof Error ? err.message : String(err), t));
    } finally {
      setBusy(false);
    }
  };
  const action = (change: ModuleChange, label: string) => (
    <button type="button" disabled={busy} onClick={() => void run(() => api.changeInstalledModule(id, change))}>
      {label}
    </button>
  );

  let text = "";
  if (state === "new") text = t("modules.install.pending.new");
  else if (pending) text = t(`modules.install.pending.${pending.action}`, { version: pending.version });
  else if (error) text = `${t("modules.install.failed")} ${error}`;
  else if (state === "unused") text = t("modules.install.unused");

  return (
    // The card around it opens the module when it is clicked.
    <div className="mm-package" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <span className="mm-mono-inline">{version}</span>
      <span className={`mm-package-state${error && !pending ? " mm-package-state--failed" : " muted"}`}>{text}</span>
      {pending ? (
        <button type="button" disabled={busy} onClick={() => void run(() => api.cancelModuleChange(id))}>
          {t("modules.install.cancel")}
        </button>
      ) : (
        <>
          {module.error_code === "crashed" && action("retry", t("modules.install.retry"))}
          {previous && action("rollback", t("modules.install.rollback", { version: previous }))}
          {action("remove", t("modules.install.remove"))}
        </>
      )}
    </div>
  );
};
