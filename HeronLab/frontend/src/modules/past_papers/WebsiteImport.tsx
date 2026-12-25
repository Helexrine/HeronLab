import React, { useEffect, useState } from "react";
import { api, type JobRecord, type PaperCatalog, type QuestionPaper } from "../../api";
import { ImportStep } from "../../components/framework/import/ImportDialog";
import { picked, useDragPick } from "../../components/framework/useDragPick";
import { InlineJobProgress, isActiveJob } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import { SetRow } from "./SetRow";
import { seriesName } from "./names";

type Offer = PaperCatalog["papers"][number];
const keyOf = (paper: Offer) => `${paper.series}/${paper.paper_code}`;

/** Papers of one subject on a website: tick them, watch them come in, see what the checks found. */
export const WebsiteImport: React.FC<{
  collection: string;
  /** Jobs of the question bank, newest first. */
  jobs: JobRecord[];
  papers: QuestionPaper[];
  revision: number;
  onStarted: (collection: string) => Promise<void>;
  onOpen: (paper: QuestionPaper) => void;
  onClose: () => void;
}> = ({ collection, jobs, papers, revision, onStarted, onOpen, onClose }) => {
  const { t } = useI18n();
  const [catalog, setCatalog] = useState<PaperCatalog | null>(null);
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [refreshing, setRefreshing] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  // The download followed here: one started here, or one that was running when the window opened.
  const [followed, setFollowed] = useState<JobRecord | null>(null);
  const running = jobs.find((job) => job.workspace_id === collection && isActiveJob(job));
  useEffect(() => {
    if (running) setFollowed(running);
  }, [running]);
  const job = followed && (jobs.find((j) => j.id === followed.id) ?? followed);

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    let current = true;
    api
      .getPaperCatalog(collection)
      .then((data) => current && setCatalog(data))
      .catch((err) => current && fail(err));
    return () => {
      current = false;
    };
  }, [collection, revision]);

  const available = catalog?.papers.filter((p) => !p.paper_id) ?? [];
  const selected = available.filter((p) => ticked.has(keyOf(p)));
  const allTicked = selected.length > 0 && selected.length === available.length;
  const list = useDragPick((ids, checked) => setTicked((before) => picked(before, ids, checked)));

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

  const download = async () => {
    setStarting(true);
    setError("");
    try {
      const started = await api.importPapers(
        collection,
        selected.map(({ series, paper_code }) => ({ series, paper_code }))
      );
      setFollowed(started.job);
      setTicked(new Set());
      await onStarted(collection);
    } catch (err) {
      fail(err);
    } finally {
      setStarting(false);
    }
  };

  const closeButton = (
    <button type="button" className="primary" onClick={onClose}>
      {t("common.close")}
    </button>
  );

  if (job && isActiveJob(job)) {
    return (
      <ImportStep step={2} footer={closeButton}>
        <InlineJobProgress jobs={[job]} kinds={[job.kind]} />
        <p className="muted">{t("papers.importRunning")}</p>
      </ImportStep>
    );
  }

  if (job) {
    const ids = Array.isArray(job.result?.paper_ids) ? job.result.paper_ids : [];
    const note = typeof job.result?.note === "string" ? job.result.note : "";
    const added = papers.filter((paper) => ids.includes(paper.id));
    return (
      <ImportStep
        step={3}
        footer={
          <>
            <button type="button" onClick={() => setFollowed(null)}>
              {t("papers.importMore")}
            </button>
            {closeButton}
          </>
        }
      >
        {job.status !== "done" && <InlineJobProgress jobs={[job]} kinds={[job.kind]} />}
        {note && <div className="status-inline status-inline--error">{note}</div>}
        {added.length > 0 && (
          <>
            <p>{t("papers.importAdded", { count: added.length })}</p>
            <ul className="pp-sets">
              {added.map((paper) => (
                <SetRow key={paper.id} paper={paper} onOpen={onOpen} />
              ))}
            </ul>
          </>
        )}
      </ImportStep>
    );
  }

  const busy = jobs.some(isActiveJob);
  return (
    <ImportStep
      step={1}
      footer={
        <>
          <button type="button" onClick={() => void refresh()} disabled={refreshing}>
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
      {catalog && catalog.papers.length === 0 && <p className="muted">{t("papers.listEmpty")}</p>}
      {available.length > 0 && (
        <>
          <p className="muted">{t(busy ? "papers.downloadBusy" : "papers.downloadHint")}</p>
          <label className="pp-check pp-all">
            <input
              type="checkbox"
              data-tick="single"
              checked={allTicked}
              ref={(box) => {
                if (box) box.indeterminate = selected.length > 0 && !allTicked;
              }}
              onChange={() => setTicked(new Set(allTicked ? [] : available.map(keyOf)))}
            />
            {t("papers.selectAll")}
          </label>
        </>
      )}
      <ul className="pp-catalog" ref={list}>
        {catalog?.papers.map((p) => (
          <li key={keyOf(p)} data-pick-id={keyOf(p)}>
            <label className="pp-check">
              <input
                type="checkbox"
                data-tick="row"
                disabled={p.paper_id !== ""}
                checked={p.paper_id === "" && ticked.has(keyOf(p))}
                onChange={(e) => setTicked(picked(ticked, [keyOf(p)], e.target.checked))}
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
    </ImportStep>
  );
};
