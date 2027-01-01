import React, { useEffect, useState } from "react";
import type { JobRecord } from "../../api";
import { pastPapersApi, type PdfSubject, type QuestionPaper } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { ImportStep } from "../../components/framework/import/ImportDialog";
import { LocalPathField } from "../../components/LocalPathField";
import { useI18n } from "../../i18n";
import { ImportJob } from "./ImportResult";

/** The user's own PDFs of a paper and its mark scheme, cut like downloaded ones. */
export const PdfImport: React.FC<{
  jobs: JobRecord[];
  papers: QuestionPaper[];
  onStarted: (collection: string) => Promise<void>;
  onOpen: (paper: QuestionPaper) => void;
  onClose: () => void;
}> = ({ jobs, papers, onStarted, onOpen, onClose }) => {
  const { t } = useI18n();
  const [subjects, setSubjects] = useState<PdfSubject[]>([]);
  const [paperPath, setPaperPath] = useState("");
  const [schemePath, setSchemePath] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const [code, setCode] = useState("");
  const [year, setYear] = useState("");
  const [month, setMonth] = useState("");
  /** Whether the cover named the paper; null until a file was read. */
  const [recognised, setRecognised] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [followed, setFollowed] = useState<JobRecord | null>(null);
  const job = followed && (jobs.find((j) => j.id === followed.id) ?? followed);

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));

  useEffect(() => {
    pastPapersApi.listPdfSubjects().then((data) => setSubjects(data.subjects)).catch(fail);
  }, []);

  // The cover says which paper it is; a path being typed is read once it stops changing.
  useEffect(() => {
    setRecognised(null);
    setError("");
    if (!/\.pdf"?$/i.test(paperPath.trim())) return;
    let current = true;
    const timer = window.setTimeout(() => {
      pastPapersApi
        .readPaperCover(paperPath)
        .then(({ cover }) => {
          if (!current) return;
          setRecognised(cover !== null);
          if (!cover) return;
          setSubjectId(cover.collection);
          setCode(cover.paper_code);
          setYear(cover.series.slice(0, 4));
          setMonth(cover.series.slice(5));
        })
        .catch((err) => current && fail(err));
    }, 300);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [paperPath]);

  const subject = subjects.find((s) => s.id === subjectId);
  const complete =
    paperPath.trim() && subject && code && /^20\d\d$/.test(year) && subject.months.includes(month);

  const start = async () => {
    setBusy(true);
    setError("");
    try {
      const started = await pastPapersApi.importPaperPdf({
        paper_path: paperPath,
        scheme_path: schemePath,
        collection: subjectId,
        series: `${year}-${month}`,
        paper_code: code,
      });
      setFollowed(started.job);
      setPaperPath("");
      setSchemePath("");
      await onStarted(subjectId);
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };

  if (job) {
    return (
      <ImportJob
        job={job}
        papers={papers}
        onOpen={onOpen}
        onAgain={() => setFollowed(null)}
        onClose={onClose}
      />
    );
  }

  return (
    <ImportStep
      step={1}
      footer={
        <button
          type="button"
          className="primary"
          disabled={!complete || busy}
          onClick={() => void start()}
        >
          {t("papers.importFile")}
        </button>
      }
    >
      {error && <div className="status-inline status-inline--error">{error}</div>}
      <p className="muted">{t("papers.pdfHint")}</p>
      <LocalPathField
        label={t("papers.pdfPaper")}
        accept=".pdf"
        path={paperPath}
        disabled={busy}
        onChange={setPaperPath}
      />
      <LocalPathField
        label={t("papers.pdfScheme")}
        accept=".pdf"
        path={schemePath}
        disabled={busy}
        onChange={setSchemePath}
      />
      {recognised !== null && (
        <p className={recognised ? "muted" : "pp-problem"}>
          {t(recognised ? "papers.pdfRecognised" : "papers.pdfUnknown")}
        </p>
      )}
      <div className="pp-fields">
        <div className="field">
          <span className="field-label">{t("papers.pdfSubject")}</span>
          <CustomSelect
            ariaLabel={t("papers.pdfSubject")}
            value={subjectId}
            options={subjects.map((s) => ({ value: s.id, label: s.title }))}
            onChange={(id) => {
              setSubjectId(id);
              setCode("");
              setMonth("");
            }}
          />
        </div>
        <div className="field">
          <span className="field-label">{t("papers.pdfCode")}</span>
          <CustomSelect
            ariaLabel={t("papers.pdfCode")}
            value={code}
            options={(subject?.papers ?? []).map((p) => ({ value: p.code, label: p.name }))}
            onChange={setCode}
          />
        </div>
        <label className="field">
          <span className="field-label">{t("papers.pdfYear")}</span>
          <input type="text" inputMode="numeric" value={year} onChange={(e) => setYear(e.target.value.trim())} />
        </label>
        <div className="field">
          <span className="field-label">{t("papers.pdfSitting")}</span>
          <CustomSelect
            ariaLabel={t("papers.pdfSitting")}
            value={month}
            options={(subject?.months ?? []).map((m) => ({
              value: m,
              label: t(m === "06" ? "papers.sittingSummer" : "papers.sittingAutumn"),
            }))}
            onChange={setMonth}
          />
        </div>
      </div>
    </ImportStep>
  );
};
