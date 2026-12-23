import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type JobRecord, type QuestionPaper, type QuestionSummary } from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { PageHeader } from "../../components/framework/PageHeader";
import { isActiveJob, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { CatalogDialog } from "./CatalogDialog";
import { PaperImage } from "./PaperImage";
import { QuestionView } from "./QuestionView";
import { paperShortName, seriesName } from "./names";
import "./pastPapers.css";

export const PastPapersPage: React.FC<HeronModuleProps> = ({ reloadToken }) => {
  const { t } = useI18n();
  const [papers, setPapers] = useState<QuestionPaper[] | null>(null);
  const [ocrName, setOcrName] = useState("");
  const [questions, setQuestions] = useState<QuestionSummary[]>([]);
  const [query, setQuery] = useState("");
  const [series, setSeries] = useState("");
  const [paperCode, setPaperCode] = useState("");
  const [flagged, setFlagged] = useState(false);
  const [openId, setOpenId] = useState("");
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
      const data = await api.listQuestionPapers();
      setPapers(data.papers);
      setOcrName(data.ocr_name);
    } catch (err) {
      fail(err);
    }
  }, [fail]);

  useEffect(() => {
    void loadPapers();
  }, [loadPapers, reloadToken, revision]);

  useEffect(() => {
    const request = ++listRequest.current;
    const timer = window.setTimeout(() => {
      api
        .listQuestions({ q: query, series, paper_code: paperCode, flagged })
        .then((data) => request === listRequest.current && setQuestions(data.questions))
        .catch((err) => request === listRequest.current && fail(err));
    }, query ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [query, series, paperCode, flagged, reloadToken, revision, fail]);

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
      setRevision((n) => n + 1);
    },
  });
  const ownJobs = useMemo(() => jobs.filter((job) => job.kind === "past_papers"), [jobs]);
  const banner = hasJobBanner(ownJobs) ? (
    <JobBanner jobs={ownJobs} onCancelled={() => void reloadJobs()} />
  ) : undefined;

  const flaggedCount = papers?.reduce((sum, p) => sum + p.flagged_count, 0) ?? 0;
  const questionCount = papers?.reduce((sum, p) => sum + p.question_count, 0) ?? 0;
  const seriesList = [...new Set(papers?.map((p) => p.series) ?? [])];
  const codeList = [...new Set(papers?.map((p) => p.paper_code) ?? [])].sort();
  const started = () => {
    setMsg(t("papers.started"));
    void reloadJobs();
  };

  if (openId) {
    const index = questions.findIndex((q) => q.id === openId);
    return (
      <QuestionView
        key={openId}
        questionId={openId}
        previousId={index > 0 ? questions[index - 1].id : ""}
        nextId={index >= 0 && index < questions.length - 1 ? questions[index + 1].id : ""}
        ocrName={ocrName}
        busy={ownJobs.some(isActiveJob)}
        banner={banner}
        revision={revision}
        onOpen={setOpenId}
        onChanged={() => setRevision((n) => n + 1)}
        onStarted={() => void reloadJobs()}
      />
    );
  }

  return (
    <>
      <PageHeader
        title={t("papers.title")}
        meta={[t("papers.meta", { papers: papers?.length ?? 0, questions: questionCount })]}
        actions={
          <button type="button" onClick={() => setAdding(true)}>
            {t("papers.add")}
          </button>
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
              {(flaggedCount > 0 || flagged) && (
                <label className="pp-check">
                  <input
                    type="checkbox"
                    checked={flagged}
                    onChange={(e) => setFlagged(e.target.checked)}
                  />
                  {t("papers.flaggedOnly", { count: flaggedCount })}
                </label>
              )}
            </div>

            {papers
              ?.filter((p) => p.warnings.length > 0)
              .map((p) => (
                <div key={p.id} className="status-inline status-inline--error">
                  {`${seriesName(p.series, t)} ${paperShortName(p.paper_code)}：${p.warnings.join("；")}`}
                </div>
              ))}

            {questions.length === 0 && <p className="muted">{t("papers.noMatch")}</p>}
            <ul className="pp-list">
              {questions.map((q) => (
                <li key={q.id}>
                  <button type="button" className="pp-row" onClick={() => setOpenId(q.id)}>
                    <span className="pp-row-head">
                      <strong>{t("papers.question", { number: q.number })}</strong>
                      <span>{`${seriesName(q.series, t)} · ${paperShortName(q.paper_code)}`}</span>
                      <span>{t("papers.marks", { marks: q.marks })}</span>
                      {q.matched_parts.length > 0 && (
                        <span>{t("papers.matched", { parts: q.matched_parts.join(" ") })}</span>
                      )}
                      {q.warnings.length > 0 && !q.reviewed && (
                        <span className="badge failed">{t("papers.suspicious")}</span>
                      )}
                    </span>
                    <PaperImage
                      paperId={q.paper_id}
                      name={`q${String(q.number).padStart(2, "0")}.png`}
                      alt={q.preview}
                      className="pp-thumb"
                    />
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      <CatalogDialog
        open={adding}
        jobs={ownJobs}
        revision={revision}
        onClose={() => setAdding(false)}
        onStarted={started}
      />
    </>
  );
};
