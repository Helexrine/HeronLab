import React from "react";
import type { ImportSourceState } from "../../../api";
import { useI18n } from "../../../i18n";
import { Switch } from "../../Switch";
import type { ImportSource } from "./ImportDialog";
import "./import.css";

/** Every source of a module with what it brought in and its switch: in the import window and the module's settings. */
export const ImportSourcesTable: React.FC<{
  sources: Pick<ImportSource, "id" | "title" | "note">[];
  states: ImportSourceState[];
  /** How an amount is counted, e.g. "3 sets". */
  countText: (count: number) => string;
  onSwitch: (id: string, enabled: boolean) => void;
}> = ({ sources, states, countText, onSwitch }) => {
  const { t, lang } = useI18n();
  return (
    <>
      <p className="muted">{t("import.manageHint")}</p>
      <table className="import-sources">
        <thead>
          <tr>
            <th>{t("import.source")}</th>
            <th>{t("import.imported")}</th>
            <th>{t("import.lastUsed")}</th>
            <th>{t("import.enabled")}</th>
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => {
            const state = states.find((s) => s.id === source.id);
            if (!state) return null;
            const name = [source.title, source.note].filter(Boolean).join(" · ");
            return (
              <tr key={source.id} className={state.enabled ? "" : "is-off"}>
                <td>{name}</td>
                <td>{state.count ? countText(state.count) : "—"}</td>
                <td>
                  {state.last_used
                    ? new Date(state.last_used).toLocaleDateString(lang === "zh" ? "zh-CN" : "en-GB")
                    : "—"}
                </td>
                <td>
                  <Switch
                    checked={state.enabled}
                    label={name}
                    onChange={(enabled) => onSwitch(source.id, enabled)}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
};
