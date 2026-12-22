import React, { useEffect, useState } from "react";
import {
  api,
  type LLMProfile,
  type VideoNotesSettings,
  type VideoWorkspace,
  type VideoWorkspaceDetail,
} from "../../api";
import { hostBridge } from "../../api/hostBridge";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { ModalDialog } from "../../components/ModalDialog";
import { useI18n } from "../../i18n";
import { errorText } from "./messages";

const TRANSCRIPT_ONLY = "";
const LANGUAGES = ["", "zh", "en", "ja", "ko", "fr", "de", "es", "ru"];
const MEDIA = ".mp4,.mkv,.mov,.webm,.flv,.avi,.mp3,.m4a,.wav,.flac,.aac,.ogg";

export interface RunDialogProps {
  open: boolean;
  /** The video to work on; null adds a new one. */
  video: VideoWorkspaceDetail | null;
  config: VideoNotesSettings | null;
  profiles: LLMProfile[];
  onClose: () => void;
  onStarted: (workspace: VideoWorkspace) => void;
}

/** Everything about one run: which video, which notes, which model. */
export const RunDialog: React.FC<RunDialogProps> = ({
  open,
  video,
  config,
  profiles,
  onClose,
  onStarted,
}) => {
  const { t } = useI18n();
  const [source, setSource] = useState("");
  const [template, setTemplate] = useState("lecture");
  const [pickedProfile, setPickedProfile] = useState<string | null>(null);
  const [language, setLanguage] = useState("");
  const [useSubtitles, setUseSubtitles] = useState(true);
  const [again, setAgain] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setSource("");
    setPickedProfile(null);
    setLanguage("");
    setUseSubtitles(true);
    setAgain(false);
    setFeedback("");
    setError("");
  }, [open, video?.id]);

  const isLocal = video
    ? video.meta.video.platform === "local"
    : source.trim() !== "" && !/^[a-z][a-z0-9+.-]*:\/\//i.test(source.trim());
  const profileId =
    pickedProfile ?? config?.default_profiles[isLocal ? "local" : "online"] ?? "";
  const writesNotes = template !== TRANSCRIPT_ONLY;
  const leavesComputer =
    writesNotes && isLocal && profileId !== "" && !config?.local_profile_ids.includes(profileId);
  const willTranscribe = !video?.transcript || again;

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      const workspace = video ?? (await api.openVideo(source.trim()));
      await api.runVideo(workspace.id, {
        template,
        profile_id: writesNotes ? profileId : "",
        feedback: writesNotes ? feedback : "",
        language: willTranscribe ? language : "",
        use_subtitles: useSubtitles,
        force_transcribe: again || (!writesNotes && Boolean(video?.transcript)),
      });
      onStarted(workspace);
    } catch (err) {
      setError(errorText(err, t));
    } finally {
      setBusy(false);
    }
  };

  const templates = (config?.templates ?? []).map((item) => ({
    value: item.id,
    label: t(item.id === "lecture" ? "video.template.lecture" : "video.template.musing"),
  }));

  return (
    <ModalDialog
      open={open}
      title={video ? t("video.run.title") : t("video.add")}
      className="vn-run-dialog"
      busy={busy}
      onClose={onClose}
      onSubmit={() => void submit()}
      footer={
        <>
          <button type="button" disabled={busy} onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button
            type="submit"
            className="primary"
            disabled={busy || (!video && !source.trim()) || (writesNotes && !profileId)}
          >
            {busy ? t(video ? "video.run.starting" : "video.run.reading") : t("video.run.start")}
          </button>
        </>
      }
    >
      {!video && (
        <>
          <label className="field">
            <span className="field-label">{t("video.run.source")}</span>
            <input
              type="text"
              value={source}
              placeholder={t("video.run.sourceHint")}
              autoFocus
              disabled={busy}
              onChange={(e) => setSource(e.target.value)}
            />
          </label>
          {hostBridge.isDesktop() && (
            <div className="field">
              <span className="field-label">{t("video.run.file")}</span>
              <FilePickerInput
                file={null}
                path={isLocal ? source : ""}
                accept={MEDIA}
                disabled={busy}
                onChange={() => undefined}
                onPathChange={(path) => setSource(path ?? "")}
              />
            </div>
          )}
        </>
      )}

      <div className="grid-2">
        <div className="field">
          <span className="field-label">{t("video.run.template")}</span>
          <CustomSelect
            ariaLabel={t("video.run.template")}
            value={template}
            options={[...templates, { value: TRANSCRIPT_ONLY, label: t("video.template.none") }]}
            onChange={setTemplate}
          />
        </div>
        {writesNotes && (
          <div className="field">
            <span className="field-label">{t("video.run.model")}</span>
            <CustomSelect
              ariaLabel={t("video.run.model")}
              value={profileId}
              placeholder={t("video.run.pickModel")}
              options={profiles.map((p) => ({ value: p.id, label: `${p.name} (${p.model})` }))}
              onChange={setPickedProfile}
            />
          </div>
        )}
      </div>
      <p className="vn-hint">
        {t(
          template === "lecture"
            ? "video.template.lectureHint"
            : template === "musing"
              ? "video.template.musingHint"
              : "video.template.noneHint"
        )}
      </p>
      {writesNotes && profiles.length === 0 && (
        <div className="status-inline status-inline--error">{t("video.run.noModel")}</div>
      )}
      {writesNotes && isLocal && !profileId && profiles.length > 0 && (
        <div className="status-inline">{t("video.run.noLocalModel")}</div>
      )}
      {leavesComputer && <div className="status-inline">{t("video.run.leaves")}</div>}

      {writesNotes && (
        <label className="field">
          <span className="field-label">{t("video.run.feedback")}</span>
          <textarea
            rows={2}
            value={feedback}
            placeholder={t("video.run.feedbackHint")}
            onChange={(e) => setFeedback(e.target.value)}
          />
        </label>
      )}

      {video?.transcript && writesNotes && (
        <label className="vn-check">
          <input type="checkbox" checked={again} onChange={(e) => setAgain(e.target.checked)} />
          {t("video.run.again")}
        </label>
      )}
      {(willTranscribe || !writesNotes) && (
        <div className="vn-transcribe-options">
          <div className="field">
            <span className="field-label">{t("video.run.language")}</span>
            <CustomSelect
              ariaLabel={t("video.run.language")}
              value={language}
              options={LANGUAGES.map((code) => ({
                value: code,
                label: t(`video.language.${code || "auto"}` as "video.language.auto"),
              }))}
              onChange={setLanguage}
            />
          </div>
          {!isLocal && (
            <label className="vn-check">
              <input
                type="checkbox"
                checked={useSubtitles}
                onChange={(e) => setUseSubtitles(e.target.checked)}
              />
              {t("video.run.subtitles")}
            </label>
          )}
        </div>
      )}
      {error && <div className="status-inline status-inline--error">{error}</div>}
    </ModalDialog>
  );
};
