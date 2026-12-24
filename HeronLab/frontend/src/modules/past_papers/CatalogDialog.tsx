import React, { useEffect, useState } from "react";
import { api, type JobRecord, type PaperCatalog, type QuestionCollection } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { ModalDialog } from "../../components/ModalDialog";
import { isActiveJob } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { seriesName } from "./names";

type Offer = PaperCatalog["papers"][number];
const keyOf = (paper: Offer) => `${paper.series}/${paper.paper_code}`;

/** The papers a website offers; the ticked ones are downloaded in one job. */
export const CatalogDialog: React.FC<{
  open: boolean;
  /** Shown first if it can be downloaded. */
  collection: string;
  jobs: JobRecord[];
  revision: number;
  onClose: () => void;
  onStarted: (collection: string) => void;
}> = ({ open, collection: preferred, jobs, revision, onClose, onStarted }) => {
  const { t } = useI18n();
  const [sources, setSources] = useState<QuestionCollection[]>([]);
  const [chosen, setChosen] = useState("");
  const [catalog, setCatalog] = useState<PaperCatalog | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    if (!open) return;
    setChosen("");
    setTicked([]);
    api.listPaperSources().then((data) => setSources(data.sources)).catch(fail);
  }, [open]);

  const wanted = chosen || preferred;
  const collection = sources.some((s) => s.id === wanted) ? wanted : (sources[0]?.id ?? "");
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

  const available = catalog?.papers.filter((p) => !p.paper_id) ?? [];
  const selected = available.filter((p) => ticked.includes(keyOf(p)));
  const allTicked = selected.length > 0 && selected.length === available.length;

  const download = async () => {
    setStarting(true);
    setError("");
    try {
      await api.importPapers(
        collection,
        selected.map(({ series, paper_code }) => ({ series, paper_code }))
      );
      onStarted(collection);
    } catch (err) {
      fail(err);
    } finally {
      setStarting(false);
    }
  };

  const busy = jobs.some(isActiveJob);
  return (
    <ModalDialog
      open={open}
      title={t("papers.catalog")}
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            className="pp-refresh"
            onClick={() => void refresh()}
            disabled={refreshing || !collection}
          >
            {t(refreshing ? "papers.refreshing" : "papers.refreshList")}
          </button>
          {selected.length > 0 && (
            <span className="muted">{t("papers.selected", { count: selected.length })}</span>
          )}
          <button
            type="button"
            className="primary"
            disabled={selected.length === 0 || busy || refreshing || starting}
            onClick={() => void download()}
          >
            {t("papers.downloadSelected")}
          </button>
        </>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {sources.length > 1 && (
        <CustomSelect
          ariaLabel={t("papers.source")}
          value={collection}
          onChange={(id) => {
            if (id === collection) return; // nothing would load the list again
            setCatalog(null);
            setTicked([]);
            setChosen(id);
          }}
          options={sources.map((s) => ({
            value: s.id,
            label: s.subject ? `${s.title} · ${s.subject}` : s.title,
          }))}
          disabled={refreshing}
        />
      )}
      {catalog && catalog.papers.length === 0 && <p className="muted">{t("papers.listEmpty")}</p>}
      {available.length > 0 && (
        <>
          <p className="muted">{t(busy ? "papers.downloadBusy" : "papers.downloadHint")}</p>
          <label className="pp-check pp-all">
            <input
              type="checkbox"
              checked={allTicked}
              ref={(box) => {
                if (box) box.indeterminate = selected.length > 0 && !allTicked;
              }}
              onChange={() => setTicked(allTicked ? [] : available.map(keyOf))}
            />
            {t("papers.selectAll")}
          </label>
        </>
      )}
      <ul className="pp-catalog">
        {catalog?.papers.map((p) => (
          <li key={keyOf(p)}>
            <label className="pp-check">
              <input
                type="checkbox"
                disabled={p.paper_id !== ""}
                checked={p.paper_id === "" && ticked.includes(keyOf(p))}
                onChange={(e) =>
                  setTicked(
                    e.target.checked ? [...ticked, keyOf(p)] : ticked.filter((k) => k !== keyOf(p))
                  )
                }
              />
              {`${seriesName(p.series, t)} · ${p.paper_name}`}
            </label>
            {p.paper_id ? (
              <span className="muted">{t("papers.downloaded")}</span>
            ) : (
              !p.has_mark_scheme && <span className="muted">{t("papers.noSchemeYet")}</span>
            )}
          </li>
        ))}
      </ul>
    </ModalDialog>
  );
};
