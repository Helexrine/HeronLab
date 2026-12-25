import React, { useEffect, useRef, useState } from "react";
import { api, type JobRecord, type LLMProfile, type OCRProfile } from "../../../api";
import { hostBridge } from "../../../api/hostBridge";
import { CustomSelect } from "../../../components/CustomSelect";
import { FilePickerInput } from "../../../components/FilePickerInput";
import { hasJobBanner } from "../../../components/framework/JobBanner";
import { InlineJobProgress, isActiveJob } from "../../../components/TaskProgressCenter";
import { ImportStep } from "../../../components/framework/import/ImportDialog";
import { useI18n } from "../../../i18n";
import { errorText, parseTags, type ImportResultHandlers } from "./shared";

interface WordbookImportPanelProps extends ImportResultHandlers {
  /** Import jobs, newest first. */
  jobs: JobRecord[];
  onReloadJobs: () => Promise<void>;
}

const OFFLINE_LLM_VALUE = "offline";

function getFileExtension(filePath: string): string {
  const clean = filePath.trim().toLowerCase();
  const dot = clean.lastIndexOf(".");
  return dot >= 0 ? clean.slice(dot + 1) : "";
}

export const WordbookImportPanel: React.FC<WordbookImportPanelProps> = ({
  jobs,
  onReloadJobs,
  onDraft,
}) => {
  const { t } = useI18n();
  const isDesktop = hostBridge.isDesktop();

  const [localFile, setLocalFile] = useState<File | null>(null);
  const [filePath, setFilePath] = useState("");
  const [title, setTitle] = useState("");
  const [tagsRaw, setTagsRaw] = useState("");
  const [maxPagesRaw, setMaxPagesRaw] = useState("");

  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(true);
  const [profilesError, setProfilesError] = useState("");
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [llmProfileId, setLlmProfileId] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const followedJobId = useRef("");
  const onDraftRef = useRef(onDraft);
  onDraftRef.current = onDraft;

  const activeJob = jobs.find(isActiveJob);

  // Opens the draft of the job started here, or of one that was still running on open.
  useEffect(() => {
    if (activeJob) followedJobId.current = activeJob.id;
    const followed = jobs.find((job) => job.id === followedJobId.current);
    if (!followed || isActiveJob(followed)) return;
    followedJobId.current = "";
    const draftId = followed.result?.draft_id;
    if (followed.status === "done" && typeof draftId === "string") {
      // What a model or OCR read is always shown before it goes in.
      onDraftRef.current(draftId, false);
    }
  }, [jobs, activeJob]);

  useEffect(() => {
    let cancelled = false;
    setProfilesLoading(true);
    setProfilesError("");

    Promise.all([api.listOCRProfiles(), api.listLLMProfiles()])
      .then(([ocrList, llmList]) => {
        if (cancelled) return;
        setOcrProfiles(Array.isArray(ocrList) ? ocrList : []);
        setLlmProfiles(Array.isArray(llmList) ? llmList : []);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setProfilesError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setProfilesLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  const isTextLike = ["md", "txt"].includes(getFileExtension(filePath));

  const handleExtract = async () => {
    const trimmedPath = filePath.trim();
    if (!trimmedPath) {
      setErrorMsg(t("quiz.wordbook.selectFileError"));
      return;
    }

    let maxPages: number | null = null;
    const maxPagesTrimmed = maxPagesRaw.trim();
    if (maxPagesTrimmed) {
      const parsed = Number(maxPagesTrimmed);
      if (!Number.isInteger(parsed) || parsed < 1) {
        setErrorMsg(t("quiz.wordbook.maxPagesError"));
        return;
      }
      maxPages = parsed;
    }

    setSubmitting(true);
    setErrorMsg("");
    try {
      const job = await api.importWordbookLocal({
        file_path: trimmedPath,
        title: title.trim() || null,
        tags: parseTags(tagsRaw),
        ocr_profile_id: ocrProfileId,
        llm_profile_id: llmProfileId,
        max_pages: maxPages,
      });
      followedJobId.current = job.id;
      await onReloadJobs();
    } catch (err: unknown) {
      setErrorMsg(errorText(err));
    } finally {
      setSubmitting(false);
    }
  };

  const changePath = (nextPath: string) => {
    setFilePath(nextPath);
    setErrorMsg("");
  };

  if (activeJob) {
    return (
      <ImportStep step={2}>
        <InlineJobProgress
          jobs={jobs}
          kinds={["quiz_wordbook_import"]}
          onReload={() => void onReloadJobs()}
        />
        <p className="muted">{t("quiz.wordbook.running")}</p>
      </ImportStep>
    );
  }

  return (
    <ImportStep
      step={1}
      footer={
        <button
          type="button"
          className="primary"
          disabled={submitting || !filePath.trim()}
          onClick={() => void handleExtract()}
        >
          {t("quiz.wordbook.extractBtn")}
        </button>
      }
    >
      <div className="quiz-dialog-body">
        {errorMsg && (
          <div className="status-inline status-inline--error" role="alert">
            {errorMsg}
          </div>
        )}
        {profilesError && (
          <div className="quiz-warning-inline">
            {t("quiz.wordbook.profilesError")} ({profilesError})
          </div>
        )}

        <div className="field">
          <span className="field-label">{t("quiz.wordbook.fileLabel")}</span>
          {isDesktop ? (
            <FilePickerInput
              file={localFile}
              accept=".pdf,.md,.txt"
              disabled={submitting}
              path={filePath}
              onChange={setLocalFile}
              onPathChange={(nextPath) => changePath(nextPath || "")}
            />
          ) : (
            <input
              type="text"
              value={filePath}
              disabled={submitting}
              aria-label={t("quiz.wordbook.fileLabel")}
              placeholder={t("quiz.wordbook.pathPlaceholder")}
              onChange={(e) => changePath(e.target.value)}
            />
          )}
        </div>

        <div className="quiz-settings-grid">
          <label className="field">
            <span className="field-label">{t("quiz.wordbook.deckTitle")}</span>
            <input
              type="text"
              value={title}
              disabled={submitting}
              placeholder={t("quiz.wordbook.deckTitlePlaceholder")}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label className="field">
            <span className="field-label">{t("quiz.wordbook.tags")}</span>
            <input
              type="text"
              value={tagsRaw}
              disabled={submitting}
              placeholder={t("quiz.wordbook.tagsPlaceholder")}
              onChange={(e) => setTagsRaw(e.target.value)}
            />
          </label>
          <div className="field">
            <span className="field-label">{t("quiz.wordbook.llmProfile")}</span>
            <CustomSelect
              value={llmProfileId}
              disabled={submitting || profilesLoading}
              onChange={setLlmProfileId}
              ariaLabel={t("quiz.wordbook.llmProfile")}
              options={[
                { value: "", label: t("quiz.wordbook.autoDefault") },
                { value: OFFLINE_LLM_VALUE, label: t("quiz.wordbook.offlineParser") },
                ...llmProfiles.map((profile) => ({
                  value: profile.id,
                  label: `${profile.name} (${profile.model})`,
                })),
              ]}
            />
          </div>
          {!isTextLike && (
            <>
              <div className="field">
                <span className="field-label">
                  {t("quiz.wordbook.ocrProfile")} · {t("quiz.wordbook.ocrPdfOnly")}
                </span>
                <CustomSelect
                  value={ocrProfileId}
                  disabled={submitting || profilesLoading}
                  onChange={setOcrProfileId}
                  ariaLabel={t("quiz.wordbook.ocrProfile")}
                  options={[
                    { value: "", label: t("quiz.wordbook.autoDefault") },
                    ...ocrProfiles.map((profile) => ({
                      value: profile.id,
                      label: `${profile.name} (${profile.provider_type})`,
                    })),
                  ]}
                />
              </div>
              <label className="field">
                <span className="field-label">
                  {t("quiz.wordbook.maxPages")} · {t("quiz.wordbook.maxPagesHint")}
                </span>
                <input
                  type="number"
                  min={1}
                  step={1}
                  inputMode="numeric"
                  value={maxPagesRaw}
                  disabled={submitting}
                  placeholder={t("quiz.wordbook.allPagesPlaceholder")}
                  onChange={(e) => setMaxPagesRaw(e.target.value)}
                />
              </label>
            </>
          )}
        </div>

        {hasJobBanner(jobs) && (
          <InlineJobProgress
            jobs={jobs}
            kinds={["quiz_wordbook_import"]}
            onReload={() => void onReloadJobs()}
          />
        )}

        <span className="muted">
          {profilesLoading
            ? t("quiz.wordbook.profilesLoading")
            : t("quiz.wordbook.profilesConfigured", {
                ocr: ocrProfiles.length,
                llm: llmProfiles.length,
              })}
        </span>
      </div>
    </ImportStep>
  );
};
