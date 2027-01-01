import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRememberedScroll } from "../../components/framework/place";
import { api, type FolderItem, type JobRecord } from "../../api";
import { pastPapersApi, type QuestionPaper, type QuestionSummary, type StoredCollection } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { PageHeader } from "../../components/framework/PageHeader";
import { isActiveJob, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { BankImportDialog } from "./BankImportDialog";
import { CheckDialog, type CheckTarget } from "./CheckDialog";
import { QuestionList } from "./QuestionList";
import { QuestionView } from "./QuestionView";
import { RemoveDialog, type RemoveTarget } from "./RemoveDialog";
import { paperShortName, seriesName, setName } from "./names";
import { takeFormerSettings } from "./formerSettings";
import { offerRestore, onBankChanged } from "./restore";
import { usePref } from "./usePref";
import "./pastPapers.css";

export const PastPapersPage: React.FC<HeronModuleProps> = ({
  place,
  reloadToken,
  registerDirectory,
  settings,
  onUpdateSettings,
}) => {
  const { t } = useI18n();
  const [collections, setCollections] = useState<StoredCollection[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  // Kept even while it has no papers yet, so it opens by itself once its first one is in.
  const [chosen, setChosen] = usePref("collection", "");
  const [allPapers, setPapers] = useState<QuestionPaper[] | null>(null);
  const [engines, setEngines] = useState<{ id: string; name: string }[]>([]);
  const [engine, setEngine] = useState("");
  const [images, setImages] = usePref("images", false);
  const [questions, setQuestions] = useState<QuestionSummary[]>([]);
  const [query, setQuery] = useState("");
  const [series, setSeries] = useState("");
  const [paperCode, setPaperCode] = useState("");
  const [flagged, setFlagged] = useState(false);
  const [doubtful, setDoubtful] = useState(false);
  const [checkTarget, setCheckTarget] = useState<CheckTarget | null>(null);
  const [removeTarget, setRemoveTarget] = useState<RemoveTarget | null>(null);
  const [openId, setOpenId] = useState("");
  const open = (id: string) => {
    setOpenId(id);
    place.write("item", id);
  };
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState("");
  const [revision, setRevision] = useState(0);
  const listRequest = useRef(0);

  const fail = useCallback(
    (err: unknown) => setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`),
    []
  );

  const loadPapers = useCallback(async () => {
    try {
      await takeFormerSettings();
      const [data, stored, folderList] = await Promise.all([
        pastPapersApi.listQuestionPapers(),
        pastPapersApi.listQuestionCollections(),
        api.listFolders("past_papers"),
      ]);
      setCollections(stored.collections);
      setFolders(folderList);
      setPapers(data.papers);
      setEngines(data.engines);
      setEngine(data.default_engine);
    } catch (err) {
      fail(err);
    }
  }, [fail]);

  useEffect(() => {
    void loadPapers();
  }, [loadPapers, reloadToken, revision]);

  // Also when something is restored from elsewhere.
  useEffect(() => onBankChanged(() => setRevision((n) => n + 1)), []);

  const collection = collections.find((c) => c.id === chosen) ?? collections[0];
  const collectionId = collection?.id ?? "";
  const papers = useMemo(
    () => allPapers && allPapers.filter((p) => p.spec === collectionId),
    [allPapers, collectionId]
  );

  const setChosenRef = useRef(setChosen);
  setChosenRef.current = setChosen;
  const select = useCallback((id: string) => {
    setChosenRef.current(id);
    setOpenId("");
    setSeries("");
    setPaperCode("");
    setFlagged(false);
    setDoubtful(false);
  }, []);

  useEffect(() => {
    registerDirectory?.({
      moduleType: "past_papers",
      title: t("papers.title"),
      items: collections.map((c) => ({
        id: c.id,
        title: c.title,
        subtitle: [c.subject, t("papers.sets", { count: c.set_count })].filter(Boolean).join(" · "),
        tooltip: c.title,
        folderId: c.folder_id,
        sortOrder: c.sort_order,
        updatedAt: c.updated_at,
      })),
      folders,
      activeId: collectionId,
      emptyText: t("papers.empty"),
      sortMode: settings.workspaceSortMode,
      onSortModeChange: (mode) => onUpdateSettings({ workspaceSortMode: mode }),
      onSelect: select,
      onCreateItemClick: () => setAdding(true),
      createItemTitle: t("papers.add"),
      onFoldersChanged: loadPapers,
    });
  }, [
    registerDirectory,
    collections,
    folders,
    collectionId,
    settings.workspaceSortMode,
    onUpdateSettings,
    select,
    loadPapers,
    t,
  ]);
  useEffect(() => () => registerDirectory?.(null), [registerDirectory]);

  useEffect(() => {
    if (!collectionId) {
      setQuestions([]);
      return;
    }
    const request = ++listRequest.current;
    const timer = window.setTimeout(() => {
      pastPapersApi
        .listQuestions({ q: query, collection: collectionId, series, paper_code: paperCode, flagged, doubtful })
        .then((data) => request === listRequest.current && setQuestions(data.questions))
        .catch((err) => request === listRequest.current && fail(err));
    }, query ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [query, collectionId, series, paperCode, flagged, doubtful, reloadToken, revision, fail]);

  // The question left open comes back once the list shows that it is still there.
  const resumed = useRef(false);
  useEffect(() => {
    if (resumed.current || !questions.length) return;
    resumed.current = true;
    const left = place.read("item", "");
    if (questions.some((q) => q.id === left)) setOpenId(left);
  }, [questions, place]);
  useRememberedScroll(place, openId || "list", Boolean(openId) || questions.length > 0);

  useEffect(() => {
    if (!msg || msg.startsWith("Error:")) return;
    const timer = window.setTimeout(() => setMsg(""), 5000);
    return () => window.clearTimeout(timer);
  }, [msg]);

  const { jobs, reload: reloadJobs } = useJobs(undefined, {
    onFinished: (job: JobRecord) => {
      if (job.kind !== "past_papers") return;
      const note = job.result?.note;
      if (typeof note === "string" && note) setMsg(`Error: ${note}`);
      if (typeof job.result?.replaced === "string") {
        offerRestore(job.result.replaced, t("papers.cutAgainDone"), true);
      }
      setRevision((n) => n + 1);
    },
  });
  const ownJobs = useMemo(() => jobs.filter((job) => job.kind === "past_papers"), [jobs]);
  const banner = hasJobBanner(ownJobs) ? (
    <JobBanner jobs={ownJobs} onCancelled={() => void reloadJobs()} />
  ) : undefined;

  // Questions are stored one by one while a job runs; show each as it arrives.
  const jobStep = ownJobs.find(isActiveJob)?.progress_current;
  useEffect(() => {
    if (jobStep) setRevision((n) => n + 1);
  }, [jobStep]);

  const flaggedCount = papers?.reduce((sum, p) => sum + p.flagged_count, 0) ?? 0;
  const questionCount = papers?.reduce((sum, p) => sum + p.question_count, 0) ?? 0;
  const doubtfulCount = papers?.reduce((sum, p) => sum + p.doubtful_count, 0) ?? 0;
  const seriesList = [...new Set(papers?.map((p) => p.series).filter(Boolean) ?? [])];
  const codeList = [...new Set(papers?.filter((p) => p.series).map((p) => p.paper_code) ?? [])].sort();
  const busy = ownJobs.some(isActiveJob);
  const transcribe = async (paperId: string, questionId = "", discard = false) => {
    try {
      await pastPapersApi.recognisePaper(paperId, engine, questionId, discard);
      await reloadJobs();
    } catch (err) {
      fail(err);
    }
  };
  // The same choice as in the module settings.
  const chooseEngine = (id: string) => {
    setEngine(id);
    pastPapersApi.saveQuestionBankSettings({ ocr_profile: id }).catch(fail);
  };
  const engineSelect = engines.length > 0 && (
    <div className="pp-select" title={t("papers.engine")}>
      <CustomSelect
        value={engine}
        onChange={chooseEngine}
        options={engines.map((e) => ({ value: e.id, label: e.name }))}
      />
    </div>
  );
  const started = async (id: string) => {
    if (id !== collectionId) select(id);
    await reloadJobs();
  };
  /** Shows one set from the import window; if some of its questions need a look, only those. */
  const openSet = (paper: QuestionPaper) => {
    setAdding(false);
    select(paper.spec);
    if (paper.series) {
      setSeries(paper.series);
      setPaperCode(paper.paper_code);
    }
    setFlagged(paper.flagged_count > 0);
  };
  const startCheck = async (target: CheckTarget, profileId: string) => {
    setCheckTarget(null);
    try {
      await pastPapersApi.checkPaper(target.paperId, profileId, target.questionId, target.again);
      setMsg(t("papers.aiCheckStarted"));
      await reloadJobs();
    } catch (err) {
      fail(err);
    }
  };
  const dialogs = (
    <>
      <CheckDialog target={checkTarget} onClose={() => setCheckTarget(null)} onStart={startCheck} />
      {removeTarget && (
        <RemoveDialog
          target={removeTarget}
          onClose={() => setRemoveTarget(null)}
          onDeleted={() => open("")}
          onStarted={() => void reloadJobs()}
        />
      )}
      {adding && (
        <BankImportDialog
          collection={collectionId}
          jobs={ownJobs}
          papers={allPapers ?? []}
          revision={revision}
          onStarted={started}
          onOpen={openSet}
          onChanged={() => setRevision((n) => n + 1)}
          onClose={() => setAdding(false)}
        />
      )}
    </>
  );

  if (openId) {
    const index = questions.findIndex((q) => q.id === openId);
    return (
      <>
      <QuestionView
        key={openId}
        questionId={openId}
        previousId={index > 0 ? questions[index - 1].id : ""}
        nextId={index >= 0 && index < questions.length - 1 ? questions[index + 1].id : ""}
        engineSelect={engineSelect}
        cannotTranscribe={busy || !engine}
        busy={busy}
        onCheck={setCheckTarget}
        onRemove={setRemoveTarget}
        banner={banner}
        pageMessage={msg}
        revision={revision}
        onOpen={open}
        onChanged={() => setRevision((n) => n + 1)}
        onTranscribe={transcribe}
      />
      {dialogs}
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={collection?.title ?? t("papers.title")}
        meta={[...(collection?.subject ? [collection.subject] : []), t("papers.meta", { papers: papers?.length ?? 0, questions: questionCount })]}
        actions={
          <>
            {engineSelect}
            <button type="button" onClick={() => setAdding(true)}>
              {t("papers.add")}
            </button>
          </>
        }
        banner={banner}
        msg={msg}
      />

      <div className="panel">
        {papers && papers.length === 0 ? (
          <p className="muted">{t("papers.empty")}</p>
        ) : (
          <>
            <div className="pp-filters">
              <input
                type="text"
                value={query}
                placeholder={t("papers.search")}
                aria-label={t("papers.search")}
                onChange={(e) => setQuery(e.target.value)}
              />
              {seriesList.length > 0 && (
                <>
                  <div className="pp-select">
                    <CustomSelect
                      value={series}
                      onChange={setSeries}
                      options={[
                        { value: "", label: t("papers.allSeries") },
                        ...seriesList.map((s) => ({ value: s, label: seriesName(s, t) })),
                      ]}
                    />
                  </div>
                  <div className="pp-select">
                    <CustomSelect
                      value={paperCode}
                      onChange={setPaperCode}
                      options={[
                        { value: "", label: t("papers.allPapers") },
                        ...codeList.map((c) => ({ value: c, label: paperShortName(c) })),
                      ]}
                    />
                  </div>
                </>
              )}
              <div className="pp-switch">
                <button type="button" aria-pressed={!images} onClick={() => setImages(false)}>
                  {t("papers.viewList")}
                </button>
                <button type="button" aria-pressed={images} onClick={() => setImages(true)}>
                  {t("papers.viewImages")}
                </button>
              </div>
              {(flaggedCount > 0 || flagged) && (
                <label className="pp-check">
                  <input
                    type="checkbox"
                    data-tick="single"
                    checked={flagged}
                    onChange={(e) => setFlagged(e.target.checked)}
                  />
                  {t("papers.flaggedOnly", { count: flaggedCount })}
                </label>
              )}
              {(doubtfulCount > 0 || doubtful) && (
                <label className="pp-check">
                  <input
                    type="checkbox"
                    data-tick="single"
                    checked={doubtful}
                    onChange={(e) => setDoubtful(e.target.checked)}
                  />
                  {t("papers.doubtfulOnly", { count: doubtfulCount })}
                </label>
              )}
            </div>

            {papers
              ?.filter((p) => p.warnings.length > 0)
              .map((p) => (
                <div key={p.id} className="status-inline status-inline--error">
                  {`${setName(p, t)}：${p.warnings.join("；")}`}
                </div>
              ))}

            {questions.length === 0 && <p className="muted">{t("papers.noMatch")}</p>}
            <QuestionList
              papers={papers ?? []}
              questions={questions}
              images={images}
              cannotTranscribe={busy || !engine}
              onOpen={open}
              onTranscribe={(paperId) => void transcribe(paperId)}
              busy={busy}
              onCheck={setCheckTarget}
              onRemove={setRemoveTarget}
            />
          </>
        )}
      </div>

      {dialogs}
    </>
  );
};
