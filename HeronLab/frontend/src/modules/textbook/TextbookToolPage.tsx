import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, ExtractionPreset, FolderItem, OCRProfile, SyllabusSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import type { SnapBlockDef, SnapRow } from "../../components/framework/types";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { TextbookSettingsPanel } from "./TextbookSettingsPanel";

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
}) => {
  const { t } = useI18n();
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

  // Chapter Workbench state
  const [selectedChapters, setSelectedChapters] = useState<Record<string, boolean>>({});
  const [selectedPreset, setSelectedPreset] = useState("pure_math_derivation");
  const [customFeedback, setCustomFeedback] = useState("");
  const [previewTitle, setPreviewTitle] = useState("");
  const [previewMd, setPreviewMd] = useState("");
  const [previewObsUri, setPreviewObsUri] = useState("");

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
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  const handleCreateWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || !newSubject.trim()) return;
    try {
      const ws = await api.createWorkspace({ title: newTitle, subject: newSubject });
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

  const handlePreviewChapter = async (chNo: string) => {
    if (!activeId) return;
    const res = await api.getChapterMarkdown(activeId, chNo);
    setPreviewTitle(`Chapter ${chNo}`);
    setPreviewMd(res.exists ? res.markdown : t("textbook.stepC.notRefined"));
    setPreviewObsUri(res.obsidian_uri || "");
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
      items: workspaces.map((w) => ({
        id: w.id,
        title: w.title,
        subtitle: w.slug,
        badgeText: w.subject,
        folderId: w.folder_id || "",
        sortOrder: w.sort_order ?? 0,
        tooltip: w.workspace_path || w.slug,
        updatedAt: w.updated_at,
      })),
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
            placeholder={t("textbook.subjectPlaceholder")}
            value={newSubject}
            onChange={(e) => setNewSubject(e.target.value)}
            required
          />
          <input
            type="text"
            placeholder={t("textbook.titlePlaceholder")}
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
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

            <div className="row form-row-aligned">
              <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                <span className="field-label" title={t("textbook.stepA.select")}>
                  {t("textbook.stepA.select")}
                </span>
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
              </label>
              <button
                type="button"
                className="primary form-row-btn"
                disabled={!bindChoice || bindChoice === detail.state?.syllabus?.syllabus_id}
                onClick={() => handleBindSyllabus(bindChoice)}
              >
                {t("textbook.stepA.bindBtn")}
              </button>
              {detail.state?.syllabus?.syllabus_id && (
                <button type="button" className="form-row-btn" onClick={() => handleBindSyllabus("")}>
                  {t("textbook.stepA.unbindBtn")}
                </button>
              )}
            </div>

            {detail.syllabus?.points?.length > 0 && (
              <div className="mono-box" style={{ marginTop: 10, maxHeight: 200 }}>
                {detail.syllabus.points.map((p: any) => `[${p.code}] ${p.title}`).join("\n")}
              </div>
            )}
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
                accept=".pdf,.md,.json"
                onChange={(f) => setBookFile(f)}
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
              <h3>{t("textbook.stepB2.title")}</h3>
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
            <InlineJobProgress jobs={jobs} kinds={["coarse_mapping"]} />
          </div>
        ),
      },
      {
        id: "stepC",
        render: () => (
          <div className="panel">
            <h3>{t("textbook.stepC.title")}</h3>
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
                  <th style={{ width: 85 }}>{t("textbook.stepC.col.ver")}</th>
                  <th style={{ width: 150 }}>{t("textbook.stepC.col.preset")}</th>
                  <th style={{ width: 100 }}>{t("textbook.stepC.col.preview")}</th>
                </tr>
              </thead>
              <tbody>
                {(detail.toc || []).map((ch: any) => {
                  const cno = String(ch.chapter_no);
                  const st = detail.state?.chapters?.[cno] || { status: "pending" };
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
                      <td>{ch.title}</td>
                      <td>
                        {ch.start_page}–{ch.end_page}
                      </td>
                      <td>
                        <span className={`badge ${st.status}`}>{st.status}</span>
                      </td>
                      <td>
                        v{st.version || 0} / {st.kp_count || 0}
                      </td>
                      <td className="muted">{st.preset_id || "-"}</td>
                      <td>
                        <button type="button" onClick={() => handlePreviewChapter(cno)}>
                          {t("textbook.stepC.viewMd")}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {previewMd && (
              <div style={{ marginTop: 12 }}>
                <MarkdownReader
                  markdown={previewMd}
                  title={previewTitle}
                  obsidianUri={previewObsUri || undefined}
                  obsidianLabel={t("textbook.stepC.openObsidian")}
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
    activeId,
    t,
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
            <h2 style={{ border: "none", padding: 0, margin: 0 }}>
              {activeWorkspace ? activeWorkspace.title : t("tab.textbook")}
            </h2>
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
              </>
            )}
          </div>
        </div>
        {msg && <div className="status-inline">{msg}</div>}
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

      <TextbookSettingsPanel
        open={showSettings}
        onClose={() => setShowSettings(false)}
        onUpdated={() => loadList(true)}
      />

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
    </div>
  );
};
