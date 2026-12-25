import React from "react";
import { useI18n } from "../../../i18n";
import type { ImportSource } from "./ImportDialog";
import { ImportSourcesTable } from "./ImportSourcesTable";
import { useImportSources } from "./useImportSources";

/** The sources of a module and their switches, for its settings page. */
export const ImportSourcesSettings: React.FC<{
  module: string;
  /** Null while they are being loaded. */
  sources: ImportSource[] | null;
  countText: (count: number) => string;
}> = ({ module, sources, countText }) => {
  const { t } = useI18n();
  const { states, error, setEnabled } = useImportSources(module);
  return (
    <section>
      <h3>{t("import.manage")}</h3>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {sources && states && (
        <ImportSourcesTable
          sources={sources}
          states={states}
          countText={countText}
          onSwitch={(id, enabled) => void setEnabled(id, enabled)}
        />
      )}
    </section>
  );
};
