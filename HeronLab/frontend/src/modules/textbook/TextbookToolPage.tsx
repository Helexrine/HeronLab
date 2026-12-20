import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, ExtractionPreset, FolderItem, OCRProfile, SyllabusSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { RenameModal } from "../../components/RenameModal";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import type { SnapBlockDef, SnapRow } from "../../components/framework/types";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { TextbookSettingsModal } from "./TextbookSettingsPanel";

const TEXTBOOK_DEFAULT_ROWS: SnapRow[] = [
  { type: "split", left: "stepA", right: "stepB" },
  { type: "full", id: "stepB2" },
  { type: "full", id: "stepC" },
  { type: "full", id: "stepD" },
];

export const TextbookToolPage: React.FC<HeronModuleProps> = ({
  settings,
  onUpdateSettings,
  onNavigateTab,
  registerDirectory,
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t, lang } = useI18n();
  const [showSettings, setShowSettings] = useState(false);
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detail, setDetail] = useState<any | null>(null);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [msg, setMsg] = useState("");
  const [resetSignal, setResetSignal] = useState(0);

  // Syllabus binding & OCR selection
  const [syllabi, setSyllabi] = useState<SyllabusSummary[]>([]);
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [bindChoice, setBindChoice] = useState("");
  const [bookFile, setBookFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);

  // Directory create form state
  const [createOpen, setCreateOpen] = useState(false);

  // Create workspace form
  const [newTitle, setNewTitle] = useState("");
  const [newSubject, setNewSubject] = useState("AL-Mathematics");

  // Ingestion inputs
  const [bookLocalPath, setBookLocalPath] = useState("");
  const [pageOffset, setPageOffset] = useState(0);

  // Editable TOC draft & confirm remove
  const [tocDraft, setTocDraft] = useState<any[]>([]);
  const [pendingRemoveTocIdx, setPendingRemoveTocIdx] = useState<number | null>(null);
  const [confirmUnbindOpen, setConfirmUnbindOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [tocListCollapsed, setTocListCollapsed] = useState(false);

  // Isolate status banner per workspace and auto-dismiss non-error messages
  useEffect(() => {
    setMsg("");
  }, [activeId]);

  useEffect(() => {
    if (!msg || msg.startsWith("Error:")) return;
    const timer = window.setTimeout(() => setMsg(""), 5000);
    return () => window.clearTimeout(timer);
  }, [msg]);
  const [refineListCollapsed, setRefineListCollapsed] = useState(false);

  // Chapter Workbench state
  const [selectedChapters, setSelectedChapters] = useState<Record<string, boolean>>({});
  const [selectedPreset, setSelectedPreset] = useState("pure_math_derivation");
  const [customFeedback, setCustomFeedback] = useState("");
  const [previewTitle, setPreviewTitle] = useState("");
  const [previewMd, setPreviewMd] = useState("");
  const [previewObsUri, setPreviewObsUri] = useState("");
  const [previewFilePath, setPreviewFilePath] = useState("");
  const [versionModalChapter, setVersionModalChapter] = useState<{
    chapterNo: string;
    title: string;
    versions: Array<{
      version: number;
      preset_id?: string;
      kp_count?: number;
      updated_at?: string;
      isCurrent?: boolean;
    }>;
  } | null>(null);
  const [activatingVersion, setActivatingVersion] = useState<number | null>(null);

  const loadList = useCallback(async (resetOcrDefault = false) => {
    const [wsList, folderList, prs, syls, ocrs, cfg] = await Promise.all([
      api.listWorkspaces(),
      api.listFolders("textbook"),
      api.listPresets(),
      api.listSyllabi(),
      api.listOCRProfiles(),
      api.getTextbookSettings(),
    ]);
    setWorkspaces(wsList);
    setFolders(folderList);
    setPresets(prs);
    setSyllabi(syls);
    setOcrProfiles(ocrs);
    const preferred =
      ocrs.find((o) => o.id === cfg.default_ocr_profile_id)?.id ||
      ocrs.find((o) => o.is_default)?.id ||
      ocrs[0]?.id ||
      "";
    setOcrProfileId((prev) => (!resetOcrDefault && ocrs.some((o) => o.id === prev) ? prev : preferred));
    setActiveId((prev) => {
      if (prev && wsList.some((w: any) => w.id === prev)) return prev;
      return wsList[0]?.id || "";
    });
  }, []);

  const loadDetail = async (id: string) => {
    if (!id) return;
    const d = await api.getWorkspace(id);
    setDetail(d);
    setTocDraft(d.toc || []);
    setPageOffset(d.state?.page_offset || 0);
    setBindChoice(d.state?.syllabus?.syllabus_id || "");
  };

  const { jobs, reload: reloadJobs } = useJobs(activeId || undefined, {
    onFinished: () => {
      if (activeId) loadDetail(activeId);
      api.listSyllabi().then(setSyllabi).catch(() => undefined);
    },
  });

  useEffect(() => {
    void loadList();
  }, [loadList, reloadToken]);

  useEffect(() => {
    if (!initialWorkspaceId) return;
    if (workspaces.some((w: any) => w.id === initialWorkspaceId)) {
      setActiveId(initialWorkspaceId);
      onConsumeInitialWorkspace?.();
    }
  }, [initialWorkspaceId, workspaces, onConsumeInitialWorkspace]);

  useEffect(() => {
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    try {
      const ws = await api.createWorkspace({ title: newTitle, subject: newSubject.trim() || "General" });
      setNewTitle("");
      setCreateOpen(false);
      await loadList();
      setActiveId(ws.id);
      setMsg(`Created: ${ws.title}`);
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleBindSyllabus = async (syllabusId: string) => {
    if (!activeId) return;
    try {
      await api.bindSyllabus(activeId, syllabusId);
      setMsg(syllabusId ? "Syllabus bound." : "Syllabus unbound.");
      await loadDetail(activeId);
      setSyllabi(await api.listSyllabi());
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleStartBook = async () => {
    if (!activeId) return;
    if (!bookFile && !bookLocalPath.trim()) return;
    try {
      if (bookFile) {
        await api.uploadBook(activeId, bookFile, pageOffset, ocrProfileId);
      } else {
        await api.importLocalBook(activeId, bookLocalPath.trim(), pageOffset, ocrProfileId);
      }
      setMsg("Textbook digitization started.");
      setBookFile(null);
      setBookLocalPath("");
      setFileKey((k) => k + 1);
      await reloadJobs();
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleSliceToc = async () => {
    if (!activeId) return;
    try {
      await api.sliceToc(activeId, tocDraft, true);
      setMsg("Chapters sliced & Stage-1 mapping triggered.");
      await loadDetail(activeId);
      await reloadJobs();
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRefineSelected = async () => {
    const chosen = Object.keys(selectedChapters).filter((k) => selectedChapters[k]);
    if (!activeId || chosen.length === 0) {
      setMsg("Select at least one chapter first.");
      return;
    }
    try {
      await api.refineChapters(activeId, {
        chapter_nos: chosen,
        preset_id: selectedPreset,
        custom_feedback: customFeedback,
        auto_update_mapping: true,
      });
      setMsg(`Refining chapter(s): ${chosen.join(", ")}`);
      await loadDetail(activeId);
      await reloadJobs();
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handlePreviewChapter = async (chNo: string, version?: number, chTitle?: string) => {
    if (!activeId) return;
    const res = await api.getChapterMarkdown(activeId, chNo, version);
    const verLabel = version !== undefined ? ` (v${version})` : "";
    setPreviewTitle(`Chapter ${chNo}${chTitle ? `: ${chTitle}` : ""}${verLabel}`);
    setPreviewMd(res.exists ? res.markdown : t("textbook.stepC.notRefined"));
    setPreviewObsUri(res.obsidian_uri || "");
    setPreviewFilePath(res.file_path || "");
  };

  const handleChapterTitleClick = (ch: any) => {
    const cno = String(ch.chapter_no);
    const st = detail?.state?.chapters?.[cno] || { status: "pending" };
    if (st.status !== "done" && !st.version) return;
    const history: any[] = Array.isArray(st.versions) ? st.versions : [];
    const currentVer = Number(st.version || 0);
    if (history.length > 0) {
      const allVersions = [
        {
          version: currentVer,
          preset_id: st.preset_id || "",
          kp_count: Number(st.kp_count || 0),
          updated_at: st.updated_at || "",
          isCurrent: true,
        },
        ...[...history]
          .sort((a, b) => Number(b.version || 0) - Number(a.version || 0))
          .map((v) => ({
            version: Number(v.version || 0),
            preset_id: v.preset_id || "",
            kp_count: Number(v.kp_count || 0),
            updated_at: v.updated_at || "",
            isCurrent: false,
          })),
      ];
      setVersionModalChapter({
        chapterNo: cno,
        title: String(ch.title || `Chapter ${cno}`),
        versions: allVersions,
      });
    } else {
      void handlePreviewChapter(cno, undefined, String(ch.title || ""));
    }
  };

  const handleActivateVersion = async (chNo: string, chTitle: string, version: number) => {
    if (!activeId || activatingVersion !== null) return;
    setActivatingVersion(version);
    try {
      const res = await api.activateChapterVersion(activeId, chNo, version);
      await loadDetail(activeId);
      setVersionModalChapter(null);
      if (previewMd && previewTitle.startsWith(`Chapter ${chNo}:`)) {
        void handlePreviewChapter(chNo, undefined, chTitle);
      }
      const baseMsg = t("textbook.version.activated")
        .replace("{ch}", chNo)
        .replace("{ver}", String(res.active_version));
      const staleMsg =
        res.stale_mappings_count > 0
          ? ` ${t("textbook.version.staleNotice").replace("{count}", String(res.stale_mappings_count))}`
          : "";
      setMsg(`${baseMsg}${staleMsg}`);
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setActivatingVersion(null);
    }
  };

  const handlePublish = async () => {
    if (!activeId) return;
    const res = await api.publishToObsidian(activeId);
    setMsg(
      res.publish?.published
        ? `Published ${res.publish.synced_count} file(s) to Obsidian.`
        : `Publish skipped: ${res.publish?.reason || "unknown"}`
    );
    await loadDetail(activeId);
  };

  const handleDeleteWorkspace = async () => {
    if (!activeId) return;
    setConfirmDelete(false);
    try {
      await api.deleteWorkspace(activeId);
      await loadList();
      setDetail(null);
      setMsg("Workspace archived.");
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const activeWorkspace = workspaces.find((w) => w.id === activeId);

  useEffect(() => {
    onActiveWorkspaceChange?.(
      activeWorkspace
        ? {
            moduleType: "textbook",
            workspaceId: activeWorkspace.id,
            workspaceTitle: activeWorkspace.title,
            folderId: activeWorkspace.folder_id || "",
          }
        : null
    );
  }, [activeWorkspace, onActiveWorkspaceChange]);

  useEffect(() => {
    return () => {
      onActiveWorkspaceChange?.(null);
    };
  }, [onActiveWorkspaceChange]);

  useEffect(() => {
    if (!registerDirectory) return;
    registerDirectory({
      moduleType: "textbook",
      title: t("textbook.workspaces"),
      disableHoverExpand: true,
      items: workspaces.map((w) => {
        const boundTitle = w.state?.syllabus?.syllabus_title || "";
        const boundId = w.state?.syllabus?.syllabus_id || "";
        const isBound = Boolean(boundId);
        return {
          id: w.id,
          title: w.title,
          badgeText: isBound
            ? boundTitle || boundId
            : lang === "zh"
              ? "未绑定"
              : "Unbound",
          badgeClass: isBound ? "badge tb-badge-bound" : "badge tb-badge-unbound",
          folderId: w.folder_id || "",
          sortOrder: w.sort_order ?? 0,
          tooltip: w.workspace_path || w.slug,
          updatedAt: w.updated_at,
        };
      }),
      folders,
      activeId,
      emptyText: t("textbook.emptyWorkspaces"),
      sortMode: settings.workspaceSortMode,
      onSortModeChange: (mode) => onUpdateSettings({ workspaceSortMode: mode }),
      onSelect: setActiveId,
      onCreateItemClick: () => setCreateOpen((o) => !o),
      createItemTitle: t("textbook.newWorkspace"),
      createFormNode: createOpen ? (
        <form className="ws-create-box" onSubmit={handleCreateWorkspace}>
          <input
            type="text"
            placeholder={t("textbook.titlePlaceholder")}
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            autoFocus
            required
          />
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button type="button" onClick={() => setCreateOpen(false)}>
              {t("common.cancel")}
            </button>
            <button type="submit" className="primary">
              {t("textbook.createBtn")}
            </button>
          </div>
        </form>
      ) : null,
      onFoldersChanged: () => loadList(),
    });
  }, [
    registerDirectory,
    workspaces,
    folders,
    activeId,
    settings.workspaceSortMode,
    createOpen,
    newSubject,
    newTitle,
    t,
    onUpdateSettings,
    loadList,
  ]);

  useEffect(() => {
    return () => {
      registerDirectory?.(null);
    };
  }, [registerDirectory]);

  const snapBlocks: SnapBlockDef[] = useMemo(() => {
    if (!detail) return [];
    return [
      {
        id: "stepA",
        render: () => (
          <div className="panel">
            <div className="panel-header-bar">
              <h3>{t("textbook.stepA.title")}</h3>
              <button type="button" onClick={() => onNavigateTab?.("syllabus")}>
                {t("textbook.stepA.goSyllabus")}
              </button>
            </div>
            <div className="muted" style={{ marginBottom: 10 }}>
              {t("textbook.stepA.bound")}:{" "}
              {detail.state?.syllabus?.syllabus_id ? (
                <strong>{detail.state.syllabus.syllabus_title || detail.state.syllabus.syllabus_id}</strong>
              ) : (
                <span className={`badge ${detail.state?.syllabus?.status}`}>{t("textbook.stepA.none")}</span>
              )}{" "}
              · {t("textbook.stepA.points")}: <strong>{detail.syllabus?.points?.length || 0}</strong>
              {detail.state?.syllabus?.syllabus_id && (
                <>
                  {" "}
                  · {t("textbook.stepA.sharedBy")}:{" "}
                  <strong>
                    {syllabi.find((s) => s.id === detail.state.syllabus.syllabus_id)?.books.length || 1}
                  </strong>
                </>
              )}
            </div>

            <div className="row tb-bind-row">
              <div style={{ flex: 1, minWidth: 0 }}>
                <CustomSelect
                  value={bindChoice}
                  placeholder={t("textbook.stepA.selectPlaceholder")}
                  options={[
                    { value: "", label: t("textbook.stepA.selectPlaceholder") },
                    ...syllabi
                      .filter((s) => s.status === "done")
                      .map((s) => ({
                        value: s.id,
                        label: `${s.title} (${s.point_count})`,
                      })),
                  ]}
                  onChange={(val) => setBindChoice(val)}
                />
              </div>
              <button
                type="button"
                className="primary tb-bind-btn"
                disabled={!bindChoice || bindChoice === detail.state?.syllabus?.syllabus_id}
                onClick={() => handleBindSyllabus(bindChoice)}
              >
                {t("textbook.stepA.bindBtn")}
              </button>
              {detail.state?.syllabus?.syllabus_id && (
                <button
                  type="button"
                  className="danger tb-bind-btn"
                  onClick={() => setConfirmUnbindOpen(true)}
                >
                  {t("textbook.stepA.unbindBtn")}
                </button>
              )}
            </div>
          </div>
        ),
      },
      {
        id: "stepB",
        render: () => (
          <div className="panel">
            <h3>{t("textbook.stepB.title")}</h3>
            <div className="muted" style={{ marginBottom: 10 }}>
              {t("common.status")}:{" "}
              <span className={`badge ${detail.state?.book?.status}`}>{detail.state?.book?.status}</span> ·{" "}
              {t("textbook.stepB.pages")}: <strong>{detail.state?.book?.page_count || 0}</strong> ·{" "}
              {t("textbook.stepB.chapters")}: <strong>{tocDraft.length}</strong>
            </div>
            <div className="row form-row-aligned" style={{ marginBottom: 8 }}>
              <label className="field" style={{ width: 175, marginBottom: 0, flexShrink: 0 }}>
                <span className="field-label" title={t("textbook.stepB.pageOffset")}>
                  {t("textbook.stepB.pageOffset")}
                </span>
                <input type="number" value={pageOffset} onChange={(e) => setPageOffset(Number(e.target.value))} />
              </label>
              <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                <span className="field-label" title={t("textbook.stepB.ocrModel")}>
                  {t("textbook.stepB.ocrModel")}
                </span>
                <CustomSelect
                  value={ocrProfileId}
                  options={ocrProfiles.map((o) => ({ value: o.id, label: o.name }))}
                  onChange={(val) => setOcrProfileId(val)}
                />
              </label>
            </div>
            <label className="field">
              <span className="field-label">{t("textbook.stepB.upload")}</span>
              <FilePickerInput
                key={`book-${fileKey}`}
                file={bookFile}
                path={bookLocalPath}
                accept=".pdf,.md,.json"
                onChange={(f) => setBookFile(f)}
                onPathChange={(p) => setBookLocalPath(p ?? "")}
              />
            </label>
            <div className="row form-row-aligned">
              <input
                type="text"
                placeholder={t("textbook.stepB.localPlaceholder")}
                value={bookLocalPath}
                onChange={(e) => setBookLocalPath(e.target.value)}
                style={{ flex: 1, minWidth: 0 }}
              />
              <button
                type="button"
                className="primary form-row-btn"
                disabled={(!bookFile && !bookLocalPath.trim()) || !ocrProfileId}
                onClick={handleStartBook}
              >
                {t("textbook.stepB.startBtn")}
              </button>
            </div>
            {ocrProfiles.length === 0 && <div className="muted">{t("textbook.stepB.noOcr")}</div>}
            <InlineJobProgress jobs={jobs} kinds={["book_ingest"]} />
          </div>
        ),
      },
      {
        id: "stepB2",
        render: () => (
          <div className="panel">
            <div className="panel-header-bar">
              <button
                type="button"
                className="panel-collapse-heading"
                aria-expanded={!tocListCollapsed}
                onClick={() => setTocListCollapsed((v) => !v)}
              >
                <svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">
                  {tocListCollapsed ? (
                    <polygon points="7,4 18,12 7,20" />
                  ) : (
                    <polygon points="4,7 20,7 12,18" />
                  )}
                </svg>
                <h3>{t("textbook.stepB2.title")}</h3>
              </button>
              <div className="action-bar-nowrap">
                <button
                  type="button"
                  onClick={() =>
                    setTocDraft([
                      ...tocDraft,
                      {
                        chapter_no: String(tocDraft.length + 1),
                        title: `Chapter ${tocDraft.length + 1}`,
                        start_page: 1,
                        end_page: 20,
                        sections: [],
                      },
                    ])
                  }
                >
                  {t("textbook.stepB2.addRow")}
                </button>
                <button type="button" className="primary" onClick={handleSliceToc}>
                  {t("textbook.stepB2.confirmSlice")}
                </button>
              </div>
            </div>

            {!tocListCollapsed && (
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 70 }}>{t("textbook.stepB2.col.ch")}</th>
                    <th>{t("textbook.stepB2.col.title")}</th>
                    <th style={{ width: 95 }}>{t("textbook.stepB2.col.start")}</th>
                    <th style={{ width: 95 }}>{t("textbook.stepB2.col.end")}</th>
                    <th style={{ width: 90 }}>{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {tocDraft.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="muted">
                        {t("textbook.stepB2.empty")}
                      </td>
                    </tr>
                  ) : (
                    tocDraft.map((ch, idx) => (
                      <tr key={idx}>
                        <td>
                          <input
                            type="text"
                            value={ch.chapter_no}
                            onChange={(e) => {
                              const copy = [...tocDraft];
                              copy[idx] = { ...ch, chapter_no: e.target.value };
                              setTocDraft(copy);
                            }}
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            value={ch.title}
                            onChange={(e) => {
                              const copy = [...tocDraft];
                              copy[idx] = { ...ch, title: e.target.value };
                              setTocDraft(copy);
                            }}
                          />
                        </td>
                        <td>
                          <input
                            type="number"
                            value={ch.start_page}
                            onChange={(e) => {
                              const copy = [...tocDraft];
                              copy[idx] = { ...ch, start_page: Number(e.target.value) };
                              setTocDraft(copy);
                            }}
                          />
                        </td>
                        <td>
                          <input
                            type="number"
                            value={ch.end_page}
                            onChange={(e) => {
                              const copy = [...tocDraft];
                              copy[idx] = { ...ch, end_page: Number(e.target.value) };
                              setTocDraft(copy);
                            }}
                          />
                        </td>
                        <td>
                          <button
                            type="button"
                            className="danger"
                            onClick={() => setPendingRemoveTocIdx(idx)}
                          >
                            {t("common.remove")}
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            )}
            <InlineJobProgress jobs={jobs} kinds={["coarse_mapping"]} />
          </div>
        ),
      },
      {
        id: "stepC",
        render: () => (
          <div className="panel">
            <div className="panel-header-bar" style={{ marginBottom: refineListCollapsed ? 0 : 12 }}>
              <button
                type="button"
                className="panel-collapse-heading"
                aria-expanded={!refineListCollapsed}
                onClick={() => setRefineListCollapsed((v) => !v)}
              >
                <svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">
                  {refineListCollapsed ? (
                    <polygon points="7,4 18,12 7,20" />
                  ) : (
                    <polygon points="4,7 20,7 12,18" />
                  )}
                </svg>
                <h3>{t("textbook.stepC.title")}</h3>
              </button>
            </div>
            {!refineListCollapsed && (
              <>
                <div className="row form-row-aligned" style={{ marginBottom: 12 }}>
                  <label className="field" style={{ width: 260, marginBottom: 0, flexShrink: 0 }}>
                    <span className="field-label" title={t("textbook.stepC.preset")}>
                      {t("textbook.stepC.preset")}
                    </span>
                    <CustomSelect
                      value={selectedPreset}
                      options={presets.map((pr) => ({ value: pr.id, label: pr.name }))}
                      onChange={(val) => setSelectedPreset(val)}
                    />
                  </label>
                  <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                    <span className="field-label" title={t("textbook.stepC.feedback")}>
                      {t("textbook.stepC.feedback")}
                    </span>
                    <input
                      type="text"
                      placeholder={t("textbook.stepC.feedbackPlaceholder")}
                      value={customFeedback}
                      onChange={(e) => setCustomFeedback(e.target.value)}
                    />
                  </label>
                  <button
                    type="button"
                    className="primary form-row-btn"
                    onClick={handleRefineSelected}
                  >
                    {t("textbook.stepC.refineBtn")}
                  </button>
                </div>

                <InlineJobProgress jobs={jobs} kinds={["chapter_refine"]} />

                <table>
                  <thead>
                    <tr>
                      <th style={{ width: 46 }}>{t("textbook.stepC.col.pick")}</th>
                      <th style={{ width: 55 }}>{t("textbook.stepC.col.ch")}</th>
                      <th>{t("textbook.stepC.col.title")}</th>
                      <th style={{ width: 95 }}>{t("textbook.stepC.col.pages")}</th>
                      <th style={{ width: 90 }}>{t("textbook.stepC.col.status")}</th>
                      <th style={{ width: 85 }}>{lang === "zh" ? "版本数" : "Versions"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(detail.toc || []).map((ch: any) => {
                      const cno = String(ch.chapter_no);
                      const st = detail.state?.chapters?.[cno] || { status: "pending" };
                      const isDone = st.status === "done" || Number(st.version || 0) > 0;
                      const versionCount = isDone
                        ? 1 + (Array.isArray(st.versions) ? st.versions.length : 0)
                        : 0;
                      return (
                        <tr key={cno}>
                          <td>
                            <input
                              type="checkbox"
                              checked={!!selectedChapters[cno]}
                              onChange={(e) =>
                                setSelectedChapters({ ...selectedChapters, [cno]: e.target.checked })
                              }
                            />
                          </td>
                          <td>{cno}</td>
                          <td>
                            {isDone ? (
                              <button
                                type="button"
                                className="tb-chapter-link"
                                onClick={() => handleChapterTitleClick(ch)}
                                title={
                                  versionCount > 1
                                    ? lang === "zh"
                                      ? "点击选择版本预览"
                                      : "Click to choose version"
                                    : lang === "zh"
                                      ? "点击预览精炼文档"
                                      : "Click to preview markdown"
                                }
                              >
                                {ch.title}
                              </button>
                            ) : (
                              <span>{ch.title}</span>
                            )}
                          </td>
                          <td>
                            {ch.start_page}–{ch.end_page}
                          </td>
                          <td>
                            <span className={`badge ${st.status}`}>{st.status}</span>
                          </td>
                          <td>{versionCount}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </>
            )}

            {previewMd && (
              <div style={{ marginTop: 12 }}>
                <MarkdownReader
                  markdown={previewMd}
                  title={previewTitle}
                  obsidianUri={previewObsUri || undefined}
                  obsidianLabel={t("textbook.stepC.openObsidian")}
                  filePath={previewFilePath || undefined}
                />
              </div>
            )}
          </div>
        ),
      },
      {
        id: "stepD",
        render: () => (
          <div className="panel">
            <div className="panel-header-bar">
              <h3>{t("textbook.stepD.title")}</h3>
              <div className="action-bar-nowrap">
                <button
                  type="button"
                  onClick={async () => {
                    await api.rebuildMapping(activeId);
                    setMsg("Triggered mapping rebuild.");
                    await loadDetail(activeId);
                    await reloadJobs();
                  }}
                >
                  {t("textbook.stepD.rebuild")}
                </button>
                {detail.obsidian_map_uri && (
                  <a href={detail.obsidian_map_uri} target="_blank" rel="noreferrer">
                    {t("textbook.openMapObsidian")}
                  </a>
                )}
              </div>
            </div>
            <div className="muted" style={{ marginBottom: 8 }}>
              {t("textbook.stepD.covered")}:{" "}
              <strong>{detail.state?.mapping?.covered_points || 0}</strong> ·{" "}
              {t("textbook.stepD.uncovered")}:{" "}
              <strong>{detail.state?.mapping?.uncovered_points || 0}</strong> ·{" "}
              {t("textbook.stepD.beyond")}:{" "}
              <strong>{detail.state?.mapping?.beyond_syllabus_kps || 0}</strong>
            </div>
            <MarkdownReader
              markdown={detail.outline_md || ""}
              emptyText={t("textbook.stepD.empty")}
              obsidianUri={detail.obsidian_map_uri || undefined}
              obsidianLabel={t("textbook.openMapObsidian")}
            />
            <InlineJobProgress jobs={jobs} kinds={["mapping_rebuild"]} />
          </div>
        ),
      },
    ];
  }, [
    detail,
    syllabi,
    bindChoice,
    tocDraft,
    pageOffset,
    ocrProfileId,
    ocrProfiles,
    fileKey,
    bookFile,
    bookLocalPath,
    jobs,
    selectedPreset,
    presets,
    customFeedback,
    selectedChapters,
    previewMd,
    previewTitle,
    previewObsUri,
    previewFilePath,
    tocListCollapsed,
    refineListCollapsed,
    activeId,
    t,
    lang,
    onNavigateTab,
  ]);

  return (
    <div className="workbench-main">
      <div className="panel">
        <div
          className="panel-header-bar"
          style={{
            marginBottom: msg ? 8 : 0,
            paddingBottom: msg ? 10 : 0,
            borderBottom: msg ? undefined : "none",
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div className="ws-title-row">
              <h2 style={{ border: "none", padding: 0, margin: 0 }}>
                {activeWorkspace ? activeWorkspace.title : t("tab.textbook")}
              </h2>
              {activeWorkspace && (
                <button
                  type="button"
                  className="ws-rename-btn"
                  onClick={() => setRenameOpen(true)}
                  title={t("common.rename")}
                >
                  {t("common.rename")}
                </button>
              )}
            </div>
            {activeWorkspace && (
              <div className="path-ellipsis" title={activeWorkspace.workspace_path || activeWorkspace.slug}>
                [{activeWorkspace.subject}] {activeWorkspace.workspace_path || activeWorkspace.slug}
              </div>
            )}
          </div>
          <div className="action-bar-nowrap">
            <button type="button" onClick={() => setShowSettings(true)}>
              {t("textbook.toolSettings")}
            </button>
            {detail && (
              <button
                type="button"
                onClick={() => {
                  resetSnapBoardLayout("textbook");
                  setResetSignal((n) => n + 1);
                }}
              >
                {t("layout.reset")}
              </button>
            )}
            {activeId && (
              <>
                <button type="button" onClick={() => loadDetail(activeId)}>
                  {t("common.refresh")}
                </button>
                <button type="button" className="primary" onClick={handlePublish}>
                  {t("textbook.syncObsidian")}
                </button>
                <button type="button" className="danger" onClick={() => setConfirmDelete(true)}>
                  {t("common.delete")}
                </button>
              </>
            )}
          </div>
        </div>
        {msg && (
          <div className={`status-inline ${msg.startsWith("Error:") ? "status-inline--error" : ""}`}>
            {msg}
          </div>
        )}
      </div>

      {!detail ? (
        <div className="panel muted">{t("textbook.selectPrompt")}</div>
      ) : (
        <SnapBoard
          boardId="textbook"
          blocks={snapBlocks}
          defaultRows={TEXTBOOK_DEFAULT_ROWS}
          resetSignal={resetSignal}
        />
      )}

      {activeWorkspace && (
        <RenameModal
          open={renameOpen}
          title={t("textbook.rename.title")}
          currentName={activeWorkspace.title}
          onCancel={() => setRenameOpen(false)}
          onConfirm={async (nextName) => {
            await api.renameWorkspace(activeWorkspace.id, { title: nextName });
            setRenameOpen(false);
            await loadList();
            await loadDetail(activeWorkspace.id);
            setMsg(t("textbook.rename.done"));
          }}
        />
      )}

      <TextbookSettingsModal
        open={showSettings}
        onClose={() => setShowSettings(false)}
        onUpdated={() => loadList(true)}
      />

      <ConfirmModal
        open={confirmUnbindOpen}
        title={lang === "zh" ? "解除考纲绑定" : "Unbind Syllabus"}
        message={
          lang === "zh"
            ? "确定要解除当前教材与考纲的绑定吗？"
            : "Are you sure you want to unbind the syllabus from this textbook?"
        }
        detail={detail?.state?.syllabus?.syllabus_title || detail?.state?.syllabus?.syllabus_id}
        confirmLabel={t("textbook.stepA.unbindBtn")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={() => {
          setConfirmUnbindOpen(false);
          void handleBindSyllabus("");
        }}
        onCancel={() => setConfirmUnbindOpen(false)}
      />

      {versionModalChapter && (
        <div
          className="modal-backdrop"
          onClick={() => {
            if (activatingVersion === null) setVersionModalChapter(null);
          }}
        >
          <div className="modal-card" style={{ maxWidth: 560 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 style={{ margin: 0 }}>
                Ch {versionModalChapter.chapterNo}: {versionModalChapter.title}
              </h3>
              <button
                type="button"
                disabled={activatingVersion !== null}
                onClick={() => setVersionModalChapter(null)}
              >
                {t("common.close")}
              </button>
            </div>
            <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
              {t("textbook.version.previewHint")}
            </div>
            <div className="tb-version-list">
              {versionModalChapter.versions.map((ver) => (
                <div
                  key={`${ver.version}-${ver.isCurrent ? "cur" : "arc"}`}
                  className={`tb-version-row${ver.isCurrent ? " tb-version-row--active" : ""}`}
                >
                  <button
                    type="button"
                    className="tb-version-item"
                    onClick={() => {
                      const chNo = versionModalChapter.chapterNo;
                      const chTitle = versionModalChapter.title;
                      setVersionModalChapter(null);
                      void handlePreviewChapter(
                        chNo,
                        ver.isCurrent ? undefined : ver.version,
                        chTitle
                      );
                    }}
                  >
                    <div className="tb-version-item-top">
                      <span className="tb-version-title-wrap">
                        <strong>v{ver.version}</strong>
                        {ver.isCurrent && (
                          <span className="badge done">{t("textbook.version.currentBadge")}</span>
                        )}
                      </span>
                      <span className="muted">{ver.kp_count ?? 0} KP</span>
                    </div>
                    <div className="tb-version-item-meta muted">
                      <span>{ver.preset_id || "-"}</span>
                      <span>{ver.updated_at ? ver.updated_at.replace("T", " ").slice(0, 19) : ""}</span>
                    </div>
                  </button>
                  {!ver.isCurrent && (
                    <button
                      type="button"
                      className="primary tb-version-activate-btn"
                      disabled={activatingVersion !== null}
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleActivateVersion(
                          versionModalChapter.chapterNo,
                          versionModalChapter.title,
                          ver.version
                        );
                      }}
                    >
                      {activatingVersion === ver.version
                        ? t("textbook.version.activating")
                        : t("textbook.version.activateBtn")}
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        open={pendingRemoveTocIdx !== null}
        title={t("textbook.stepB2.removeConfirmTitle")}
        message={t("textbook.stepB2.removeConfirmMsg")}
        detail={
          pendingRemoveTocIdx !== null && tocDraft[pendingRemoveTocIdx]
            ? `Ch ${tocDraft[pendingRemoveTocIdx].chapter_no}: ${tocDraft[pendingRemoveTocIdx].title}`
            : undefined
        }
        confirmLabel={t("common.remove")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={() => {
          if (pendingRemoveTocIdx !== null) {
            setTocDraft(tocDraft.filter((_, i) => i !== pendingRemoveTocIdx));
          }
          setPendingRemoveTocIdx(null);
        }}
        onCancel={() => setPendingRemoveTocIdx(null)}
      />

      <ConfirmModal
        open={confirmDelete}
        title={t("textbook.deleteConfirmTitle")}
        message={t("textbook.deleteConfirmMsg")}
        detail={activeWorkspace?.title ?? detail?.title}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleDeleteWorkspace}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
};
