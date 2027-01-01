import React, { useEffect, useState } from "react";
import { api, type InstalledModule } from "../../api";
import { useI18n } from "../../i18n";
import { pageErrors } from "../../installedModules";

/** The modules installed on their own, and why one is not in use. Nothing if there are none. */
export const InstalledModules: React.FC<{ reloadToken?: number }> = ({ reloadToken }) => {
  const { t, lang } = useI18n();
  const [modules, setModules] = useState<InstalledModule[]>([]);
  useEffect(() => {
    api.listInstalledModules().then(setModules, () => setModules([]));
  }, [reloadToken]);
  if (modules.length === 0) return null;
  return (
    <section className="mm-section">
      <h3 className="mm-section-title">{t("modules.installed.title")}</h3>
      <ul className="mm-installed">
        {modules.map((module) => {
          const error = module.error || pageErrors.get(module.id) || "";
          const state = error ? "failed" : module.state;
          return (
            <li key={module.id}>
              <strong>{module.name[lang]}</strong>
              <span className="mm-mono-inline">{module.version}</span>
              <span className={state === "failed" ? "mm-installed-error" : "muted"}>
                {t(`modules.installed.${state}`)}
                {error && ` ${error}`}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
};
