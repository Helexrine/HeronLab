import React, { useEffect, useState } from "react";
import { api, type JobRecord, type PaperCatalog, type QuestionCollection } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { isActiveJob } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { seriesName } from "./names";

/** The papers the website offers, one download at a time. */
export const CatalogDialog: React.FC<{
  open: boolean;
  jobs: JobRecord[];
  revision: number;
  onClose: () => void;
  onStarted: () => void;
}> = ({ open, jobs, revision, onClose, onStarted }) => {
  const { t } = useI18n();
  const [sources, setSources] = useState<QuestionCollection[]>([]);
  const [chosen, setChosen] = useState("");
  const [catalog, setCatalog] = useState<PaperCatalog | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    if (open) api.listPaperSources().then((data) => setSources(data.sources)).catch(fail);
  }, [open]);

  const collection = chosen || (sources[0]?.id ?? "");
  useEffect(() => {
    if (!open || !collection) return;
    let current = true;
    setError("");
    api
      .getPaperCatalog(collection)
      .then((data) => current && setCatalog(data))
      .catch((err) => current && fail(err));
    return () => {
      current = false;
    };
  }, [open, collection, revision]);

  const refresh = async () => {
    setRefreshing(true);
    setError("");
    try {
      setCatalog(await api.refreshPaperCatalog(collection));
    } catch (err) {
      fail(err);
    } finally {
      setRefreshing(false);
    }
  };

  const download = async (series: string, code: string) => {
    setError("");
    try {
      await api.importPaper(collection, series, code);
      onStarted();
    } catch (err) {
      fail(err);
    }
  };

  const busy = jobs.some(isActiveJob);
  return (
    <ModalDialog
      open={open}
      title={t("papers.catalog")}
      onClose={onClose}
      footer={
        <button type="button" onClick={() => void refresh()} disabled={refreshing || !collection}>
          {t(refreshing ? "papers.refreshing" : "papers.refreshList")}
        </button>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {sources.length > 1 && (
        <CustomSelect
          ariaLabel={t("papers.source")}
          value={collection}
          onChange={(id) => {
            setCatalog(null);
            setChosen(id);
          }}
          options={sources.map((s) => ({ value: s.id, label: s.title }))}
          disabled={refreshing}
        />
      )}
      {catalog && catalog.papers.length === 0 && <p className="muted">{t("papers.listEmpty")}</p>}
      <ul className="pp-catalog">
        {catalog?.papers.map((p) => (
          <li key={`${p.series}-${p.paper_code}`}>
            <span className="pp-catalog-name">
              {`${seriesName(p.series, t)} · ${p.paper_name}`}
              {!p.has_mark_scheme && <span className="muted">{` · ${t("papers.noSchemeYet")}`}</span>}
            </span>
            {p.paper_id ? (
              <span className="muted">{t("papers.downloaded")}</span>
            ) : (
              <button type="button" disabled={busy} onClick={() => void download(p.series, p.paper_code)}>
                {t("papers.download")}
              </button>
            )}
          </li>
        ))}
      </ul>
    </ModalDialog>
  );
};
