import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type FolderItem, type LLMProfile } from "../../api";
import {
  videoNotesApi,
  type VideoNotes,
  type VideoNotesSettings,
  type VideoWorkspace,
  type VideoWorkspaceDetail,
} from "./api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { hasJobBanner, JobBanner } from "../../components/framework/JobBanner";
import { PageHeader } from "../../components/framework/PageHeader";
import { RenameModal } from "../../components/RenameModal";
import { isActiveJob, useJobs } from "../../components/TaskProgressCenter";
import { resume, useRememberedScroll } from "../../components/framework/place";
import { useI18n, type TranslationKey } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { errorText, formatTime, localize, localizeJobs } from "./messages";
import { NotesView, TimeLink } from "./NotesView";
import { RunDialog } from "./RunDialog";
import { VideoNotesSettingsModal } from "./VideoNotesSettings";
import "./videoNotes.css";

const TRANSCRIPT = "transcript";
const TEMPLATE_LABELS: Record<string, TranslationKey> = {
  lecture: "video.template.lecture",
  musing: "video.template.musing",
};
const STATUS_LABELS: Record<VideoWorkspace["status"], TranslationKey> = {
  created: "video.status.created",
  transcribed: "video.status.transcribed",
  done: "video.status.done",
};

export const VideoNotesPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
  onOpenModelSettings,
  place,
  registerDirectory,
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t } = useI18n();
  const [videos, setVideos] = useState<VideoWorkspace[] | null>(null);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [config, setConfig] = useState<VideoNotesSettings | null>(null);
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const [activeId, setActiveId] = useState("");
  const [detail, setDetail] = useState<VideoWorkspaceDetail | null>(null);
  const [tab, setTab] = useState(TRANSCRIPT);
  const [version, setVersion] = useState(0);
  const [notes, setNotes] = useState<VideoNotes | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [dialog, setDialog] = useState<"add" | "run" | "rename" | "archive" | "settings" | null>(
    null
  );
  /** A video another page asked to see; it comes before the one left open. */
  const wantedRef = useRef(initialWorkspaceId);
  const chooseVideo = useCallback((id: string) => {
    setActiveId(id);
    place.write("item", id);
  }, [place]);
  const activeIdRef = useRef(activeId);
  activeIdRef.current = activeId;

  const fail = useCallback((err: unknown) => setMsg(`Error: ${errorText(err, t)}`), [t]);

  const loadList = useCallback(async () => {
    try {
      const [list, folderList] = await Promise.all([
        videoNotesApi.listVideos(),
        api.listFolders("video_notes"),
      ]);
      setVideos(list);
      setFolders(folderList);
      setActiveId((id) => resume(list, id, wantedRef.current, place.read("item", "")));
    } catch (err) {
      fail(err);
    }
  }, [fail, place]);

  const loadConfig = useCallback(async () => {
    try {
      const [cfg, list] = await Promise.all([videoNotesApi.getVideoNotesSettings(), api.listLLMProfiles()]);
      setConfig(cfg);
      setProfiles(list);
    } catch (err) {
      fail(err);
    }
  }, [fail]);

  /** Opens `preferred` if there are such notes, else the notes that exist, else the transcript. */
  const loadDetail = useCallback(
    async (id: string, preferred?: string) => {
      try {
        const next = await videoNotesApi.getVideo(id);
        if (activeIdRef.current !== id) return;
        setDetail(next);
        const available = Object.keys(next.notes);
        setTab((current) => {
          const wanted = preferred ?? current;
          return wanted === TRANSCRIPT || available.includes(wanted)
            ? wanted
            : (available[0] ?? TRANSCRIPT);
        });
        setVersion(0);
      } catch (err) {
        if (activeIdRef.current === id) fail(err);
      }
    },
    [fail]
  );

  useEffect(() => {
    void loadList();
    void loadConfig();
  }, [loadList, loadConfig, reloadToken]);

  // The models may have been changed in the global settings since the last time.
  useEffect(() => {
    if (dialog === "add" || dialog === "run") void loadConfig();
  }, [dialog, loadConfig]);

  const openSpeechSettings = () => {
    setDialog(null);
    onOpenModelSettings?.("speech");
  };

  useEffect(() => {
    setDetail(null);
    setNotes(null);
    setMsg("");
    if (activeId) void loadDetail(activeId, place.read("tab", "", activeId));
  }, [activeId, loadDetail, place]);

  useEffect(() => {
    if (!msg || msg.startsWith("Error:")) return;
    const timer = window.setTimeout(() => setMsg(""), 5000);
    return () => window.clearTimeout(timer);
  }, [msg]);

  useEffect(() => {
    if (!initialWorkspaceId || !videos?.some((v) => v.id === initialWorkspaceId)) return;
    chooseVideo(initialWorkspaceId);
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, videos, onConsumeInitialWorkspace]);

  const { jobs, reload: reloadJobs } = useJobs(activeId || undefined, {
    enabled: Boolean(activeId),
    onFinished: (job) => {
      void loadList();
      if (job.workspace_id !== activeIdRef.current) return;
      const made = job.result?.template;
      void loadDetail(job.workspace_id, typeof made === "string" ? made : undefined);
    },
  });
  const ownJobs = useMemo(
    () => localizeJobs(jobs.filter((job) => job.workspace_id === activeId), t),
    [jobs, activeId, t]
  );
  const running = ownJobs.some(isActiveJob);

  const entry = tab === TRANSCRIPT ? undefined : detail?.notes[tab];
  const shownVersion = version || entry?.active || 0;
  useEffect(() => {
    if (!activeId || !entry || !shownVersion) {
      setNotes(null);
      return;
    }
    let cancelled = false;
    videoNotesApi
      .getVideoNotes(activeId, tab, shownVersion)
      .then((next) => !cancelled && setNotes(next))
      .catch((err) => {
        if (cancelled) return;
        setNotes(null);
        fail(err);
      });
    return () => {
      cancelled = true;
    };
  }, [activeId, entry, tab, shownVersion, fail]);

  useRememberedScroll(
    place,
    activeId && `${activeId}.${tab}`,
    detail?.id === activeId && (tab === TRANSCRIPT || Boolean(notes))
  );

  const saveNotes = async (request: Promise<VideoNotes>) => {
    setSaving(true);
    const id = activeId;
    try {
      const next = await request;
      if (activeIdRef.current === id) setNotes(next);
      return true;
    } catch (err) {
      if (activeIdRef.current === id) fail(err);
      return false;
    } finally {
      setSaving(false);
    }
  };

  const active = videos?.find((v) => v.id === activeId) ?? null;
  const video = (detail ?? active)?.meta.video;
  const url = video?.url ?? "";

  useEffect(() => {
    onActiveWorkspaceChange?.(
      active
        ? {
            moduleType: "video_notes",
            workspaceId: active.id,
            workspaceTitle: active.title,
            folderId: active.folder_id,
          }
        : null
    );
  }, [active, onActiveWorkspaceChange]);
  useEffect(() => () => onActiveWorkspaceChange?.(null), [onActiveWorkspaceChange]);

  useEffect(() => {
    registerDirectory?.({
      moduleType: "video_notes",
      title: t("video.list"),
      items: (videos ?? []).map((v) => ({
        id: v.id,
        title: v.title,
        badgeText: t(STATUS_LABELS[v.status] ?? "video.status.created"),
        badgeClass: v.status === "done" ? "badge done" : "badge",
        folderId: v.folder_id,
        sortOrder: v.sort_order,
        tooltip: v.title,
        updatedAt: v.updated_at,
      })),
      folders,
      activeId,
      emptyText: t("video.empty"),
      sortMode: settings.workspaceSortMode,
      onSortModeChange: (mode) => onUpdateSettings({ workspaceSortMode: mode }),
      onSelect: chooseVideo,
      onCreateItemClick: () => setDialog("add"),
      createItemTitle: t("video.add"),
      onFoldersChanged: loadList,
    });
  }, [
    registerDirectory,
    videos,
    folders,
    activeId,
    settings.workspaceSortMode,
    onUpdateSettings,
    loadList,
    t,
  ]);
  useEffect(() => () => registerDirectory?.(null), [registerDirectory]);

  const transcript = detail?.transcript ?? null;
  const tabs = detail
    ? [
        ...Object.keys(detail.notes).map((id) => ({ id, label: t(TEMPLATE_LABELS[id]) })),
        ...(transcript ? [{ id: TRANSCRIPT, label: t("video.transcript") }] : []),
      ]
    : [];
  const shownInfo = entry?.versions.find((v) => v.version === shownVersion);

  const copyMarkdown = async () => {
    if (!notes) return;
    try {
      await navigator.clipboard.writeText(notes.markdown);
      setMsg(t("video.notes.copied"));
    } catch (err) {
      fail(err);
    }
  };

  return (
    <div className="workbench-main">
      <PageHeader
        title={active?.title ?? t("tab.video_notes")}
        meta={
          video
            ? [
                t(`video.platform.${video.platform}` as TranslationKey),
                video.author,
                video.duration ? formatTime(video.duration) : "",
              ].filter(Boolean)
            : []
        }
        onRename={active ? () => setDialog("rename") : undefined}
        actions={
          active ? (
            <button
              type="button"
              className="primary"
              disabled={!detail || running}
              onClick={() => setDialog("run")}
            >
              {t(transcript ? "video.run.notes" : "video.run.transcribe")}
            </button>
          ) : (
            <button type="button" className="primary" onClick={() => setDialog("add")}>
              {t("video.add")}
            </button>
          )
        }
        menuItems={[
          { id: "settings", label: t("video.settings.title"), onSelect: () => setDialog("settings") },
          ...(active
            ? [
                {
                  id: "archive",
                  label: t("video.archive"),
                  danger: true,
                  disabled: running,
                  onSelect: () => setDialog("archive"),
                },
              ]
            : []),
        ]}
        banner={
          hasJobBanner(ownJobs) && (
            <JobBanner jobs={ownJobs} onCancelled={() => void reloadJobs()} />
          )
        }
        msg={msg}
      />

      <div className="panel">
        {!active ? (
          <p className="muted">{t(videos ? "video.intro" : "common.loading")}</p>
        ) : !detail ? (
          <p className="muted">{t("common.loading")}</p>
        ) : tabs.length === 0 ? (
          <p className="muted">{t(running ? "video.working" : "video.nothingYet")}</p>
        ) : (
          <>
            <div className="vn-toolbar">
              <div className="md-mode-group" role="tablist">
                {tabs.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    aria-selected={tab === item.id}
                    className={`md-mode-btn${tab === item.id ? " active" : ""}`}
                    onClick={() => {
                      setTab(item.id);
                      place.write("tab", item.id, activeId);
                      setVersion(0);
                    }}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              {entry && (
                <div className="vn-toolbar-actions">
                  {entry.versions.length > 1 && (
                    <CustomSelect
                      compact
                      className="vn-version-select"
                      ariaLabel={t("video.notes.version")}
                      value={String(shownVersion)}
                      options={[...entry.versions].reverse().map((v) => ({
                        value: String(v.version),
                        label:
                          v.version === entry.active
                            ? t("video.notes.currentVersion", { version: v.version })
                            : `v${v.version}`,
                      }))}
                      onChange={(value) => setVersion(Number(value))}
                    />
                  )}
                  {shownVersion !== entry.active && (
                    <button
                      type="button"
                      className="vn-small-btn"
                      disabled={saving}
                      onClick={async () => {
                        const request = videoNotesApi.activateVideoNotes(activeId, tab, shownVersion);
                        if (await saveNotes(request)) void loadDetail(activeId, tab);
                      }}
                    >
                      {t("video.notes.activate")}
                    </button>
                  )}
                  <button
                    type="button"
                    className="vn-small-btn"
                    disabled={!notes}
                    onClick={() => void copyMarkdown()}
                  >
                    {t("video.notes.copy")}
                  </button>
                </div>
              )}
            </div>
            {detail.notes_error && (
              <div className="status-inline status-inline--error">
                {localize(detail.notes_error, t)}
              </div>
            )}

            {tab === TRANSCRIPT && transcript ? (
              <>
                <p className="vn-hint">
                  {[
                    t(`video.source.${transcript.source}` as TranslationKey),
                    transcript.language,
                    transcript.model,
                    transcript.device,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {(transcript.warnings ?? []).map((text, i) => (
                  <div key={i} className="status-inline">
                    {localize(text, t)}
                  </div>
                ))}
                <article className="vn-article vn-article--alone">
                  {transcript.paragraphs.map((p) => (
                    <p key={p.id}>
                      <TimeLink url={url} seconds={p.start} />
                      {p.text}
                    </p>
                  ))}
                </article>
              </>
            ) : notes ? (
              <>
                <p className="vn-hint">
                  {[notes.model, new Date(notes.created_at).toLocaleString(), shownInfo?.feedback]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {shownInfo?.outdated && (
                  <div className="status-inline">{t("video.notes.outdated")}</div>
                )}
                <NotesView
                  key={`${notes.template}-${notes.version}`}
                  notes={notes}
                  url={url}
                  busy={saving}
                  onDecide={(doubt, decision, custom) =>
                    void saveNotes(
                      videoNotesApi.decideVideoDoubt(
                        activeId, notes.template, notes.version, doubt.id, decision, custom
                      )
                    )
                  }
                  onDecideMany={(doubts, decision) =>
                    void saveNotes(
                      videoNotesApi.decideVideoDoubts(
                        activeId, notes.template, notes.version, doubts.map((d) => d.id), decision
                      )
                    )
                  }
                  onAcceptConfident={() =>
                    void saveNotes(
                      videoNotesApi.acceptConfidentVideoDoubts(activeId, notes.template, notes.version)
                    )
                  }
                />
              </>
            ) : (
              <p className="muted">{t("common.loading")}</p>
            )}
          </>
        )}
      </div>

      <RunDialog
        open={dialog === "add" || dialog === "run"}
        video={dialog === "run" ? detail : null}
        config={config}
        profiles={profiles}
        onClose={() => setDialog(null)}
        onOpenSpeech={openSpeechSettings}
        onStarted={(workspace) => {
          setDialog(null);
          void loadList().then(() => {
            chooseVideo(workspace.id);
            void reloadJobs();
          });
        }}
      />
      <VideoNotesSettingsModal
        open={dialog === "settings"}
        onClose={() => setDialog(null)}
        onOpenSpeech={openSpeechSettings}
        onSaved={() => void loadConfig()}
      />
      {active && (
        <>
          <RenameModal
            open={dialog === "rename"}
            title={t("video.rename")}
            currentName={active.title}
            onCancel={() => setDialog(null)}
            onConfirm={async (name) => {
              await videoNotesApi.renameVideo(active.id, name);
              setDialog(null);
              await loadList();
            }}
          />
          <ConfirmModal
            open={dialog === "archive"}
            title={t("video.archive")}
            message={t("video.archiveConfirm")}
            detail={active.title}
            confirmLabel={t("video.archive")}
            cancelLabel={t("common.cancel")}
            danger
            onConfirm={async () => {
              setDialog(null);
              try {
                await videoNotesApi.archiveVideo(active.id);
                await loadList();
              } catch (err) {
                fail(err);
              }
            }}
            onCancel={() => setDialog(null)}
          />
        </>
      )}
    </div>
  );
};
