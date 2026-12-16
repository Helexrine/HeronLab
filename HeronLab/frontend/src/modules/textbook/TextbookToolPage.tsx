import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, ExtractionPreset, OCRProfile, SyllabusSummary } from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { clampSidebarWidth, WorkspaceSortMode } from "../../settings/appSettings";
import { SyllabusLibraryModal } from "./SyllabusLibraryModal";
import { TextbookSettingsPanel } from "./TextbookSettingsPanel";

export const TextbookToolPage: React.FC<HeronModuleProps> = ({ settings, onUpdateSettings }) => {
  const { t } = useI18n();
  const [showSettings, setShowSettings] = useState(false);
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detail, setDetail] = useState<any | null>(null);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [msg, setMsg] = useState("");
  const [libraryOpen, setLibraryOpen] = useState(false);

  // Syllabus binding & OCR selection
  const [syllabi, setSyllabi] = useState<SyllabusSummary[]>([]);
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [bindChoice, setBindChoice] = useState("");
  const [newSylOpen, setNewSylOpen] = useState(false);
  const [newSylTitle, setNewSylTitle] = useState("");
  const [sylFile, setSylFile] = useState<File | null>(null);
  const [bookFile, setBookFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);

  // Sidebar UI state
  const [sidebarWidth, setSidebarWidth] = useState<number>(settings.sidebarWidth);
  const [draggingSplit, setDraggingSplit] = useState(false);
  const [sortMenuOpen, setSortMenuOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const sortRef = useRef<HTMLDivElement>(null);

  // Create workspace form
  const [newTitle, setNewTitle] = useState("");
  const [newSubject, setNewSubject] = useState("AL-Mathematics");

  // Ingestion inputs
  const [sylLocalPath, setSylLocalPath] = useState("");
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

  useEffect(() => {
    setSidebarWidth(settings.sidebarWidth);
  }, [settings.sidebarWidth]);

  useEffect(() => {
    if (!sortMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (sortRef.current && !sortRef.current.contains(e.target as Node)) {
        setSortMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSortMenuOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [sortMenuOpen]);

  const loadList = async (resetOcrDefault = false) => {
    const [wsList, prs, syls, ocrs, cfg] = await Promise.all([
      api.listWorkspaces(),
      api.listPresets(),
      api.listSyllabi(),
      api.listOCRProfiles(),
      api.getTextbookSettings(),
    ]);
    setWorkspaces(wsList);
    setPresets(prs);
    setSyllabi(syls);
    setOcrProfiles(ocrs);
    const preferred =
      ocrs.find((o) => o.id === cfg.default_ocr_profile_id)?.id ||
      ocrs.find((o) => o.is_default)?.id ||
      ocrs[0]?.id ||
      "";
    setOcrProfileId((prev) => (!resetOcrDefault && ocrs.some((o) => o.id === prev) ? prev : preferred));
    if (!activeId && wsList.length > 0) {
      setActiveId(wsList[0].id);
    }
  };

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
    loadList();
  }, []);

  useEffect(() => {
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  const sortedWorkspaces = useMemo(() => {
    const list = [...workspaces];
    if (settings.workspaceSortMode === "name") {
      list.sort((a, b) => String(a.title || "").localeCompare(String(b.title || "")));
    } else if (settings.workspaceSortMode === "time") {
      list.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    }
    return list;
  }, [workspaces, settings.workspaceSortMode]);

  const startResize = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = sidebarWidth;
    setDraggingSplit(true);

    const onMove = (ev: MouseEvent) => {
      const nextW = clampSidebarWidth(startW + (ev.clientX - startX));
      setSidebarWidth(nextW);
    };
    const onUp = (ev: MouseEvent) => {
      const finalW = clampSidebarWidth(startW + (ev.clientX - startX));
      setSidebarWidth(finalW);
      setDraggingSplit(false);
      onUpdateSettings({ sidebarWidth: finalW });
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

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

  const handleStartSyllabus = async () => {
    if (!activeId || !activeWorkspace) return;
    if (!sylFile && !sylLocalPath.trim()) return;
    try {
      const title = newSylTitle.trim();
      if (sylFile) {
        await api.createSyllabusFromFile(sylFile, {
          title,
          subject: activeWorkspace.subject,
          ocrProfileId,
          bindWorkspaceId: activeId,
        });
      } else {
        await api.createSyllabusFromPath({
          filePath: sylLocalPath.trim(),
          title,
          subject: activeWorkspace.subject,
          ocrProfileId,
          bindWorkspaceId: activeId,
        });
      }
      setMsg("Syllabus digitization started.");
      setSylFile(null);
      setSylLocalPath("");
      setNewSylTitle("");
      setFileKey((k) => k + 1);
      await reloadJobs();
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

  const sortLabel = (mode: WorkspaceSortMode) => t(`textbook.sort.${mode}`);

  const activeWorkspace = workspaces.find((w) => w.id === activeId);

  return (
    <div className="workbench-split">
      {/* Left Sidebar: Workspace List Panel */}
      <aside className="workbench-sidebar" style={{ width: sidebarWidth }}>
        <div className="panel">
          <div className="panel-header-bar">
            <h3>{t("textbook.workspaces")}</h3>
            <div className="action-bar-nowrap">
              <div className="sort-split" ref={sortRef}>
                <span className="sort-chip">{sortLabel(settings.workspaceSortMode)}</span>
                <button
                  type="button"
                  className="sort-trigger-btn"
                  aria-label="Sort"
                  aria-expanded={sortMenuOpen}
                  onClick={() => setSortMenuOpen((o) => !o)}
                >
                  ⇅
                </button>
                {sortMenuOpen && (
                  <div className="sort-menu" role="menu">
                    {(["default", "time", "name"] as WorkspaceSortMode[]).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        role="menuitem"
                        className={`sort-menu-item ${
                          settings.workspaceSortMode === mode ? "active" : ""
                        }`}
                        onClick={() => {
                          onUpdateSettings({ workspaceSortMode: mode });
                          setSortMenuOpen(false);
                        }}
                      >
                        {sortLabel(mode)}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="icon-btn-utility"
                title={t("textbook.newWorkspace")}
                onClick={() => setCreateOpen((o) => !o)}
              >
                +
              </button>
            </div>
          </div>

          {createOpen && (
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
          )}

          {sortedWorkspaces.length === 0 ? (
            <div className="muted">{t("textbook.emptyWorkspaces")}</div>
          ) : (
            <div className="ws-list">
              {sortedWorkspaces.map((w) => (
                <button
                  key={w.id}
                  type="button"
                  className={`ws-card ${w.id === activeId ? "active" : ""}`}
                  onClick={() => setActiveId(w.id)}
                >
                  <div className="ws-card-top">
                    <span className="ws-card-title" title={w.title}>
                      {w.title}
                    </span>
                    <span className="badge">{w.subject}</span>
                  </div>
                  <div className="ws-card-path" title={w.workspace_path || w.slug}>
                    {w.slug}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>

      {/* Vertical Split Resizer */}
      <div
        role="separator"
        aria-orientation="vertical"
        className={`split-resizer ${draggingSplit ? "is-dragging" : ""}`}
        onMouseDown={startResize}
      />

      {/* Right Main Workbench */}
      <section className="workbench-main">
        <div className="panel">
          <div className="panel-header-bar" style={{ marginBottom: msg ? 8 : 0, paddingBottom: msg ? 10 : 0, borderBottom: msg ? undefined : "none" }}>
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
          <>
            {/* Stage 1: Bind Syllabus + Digitize Textbook */}
            <div className="grid-2">
              <div className="panel">
                <div className="panel-header-bar">
                  <h3>{t("textbook.stepA.title")}</h3>
                  <button type="button" onClick={() => setLibraryOpen(true)}>
                    {t("textbook.stepA.library")}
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

                <div className="row" style={{ flexWrap: "nowrap", alignItems: "flex-end" }}>
                  <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                    {t("textbook.stepA.select")}
                    <select value={bindChoice} onChange={(e) => setBindChoice(e.target.value)}>
                      <option value="">{t("textbook.stepA.selectPlaceholder")}</option>
                      {syllabi
                        .filter((s) => s.status === "done")
                        .map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.title} ({s.point_count})
                          </option>
                        ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    className="primary"
                    disabled={!bindChoice || bindChoice === detail.state?.syllabus?.syllabus_id}
                    onClick={() => handleBindSyllabus(bindChoice)}
                  >
                    {t("textbook.stepA.bindBtn")}
                  </button>
                  {detail.state?.syllabus?.syllabus_id && (
                    <button type="button" onClick={() => handleBindSyllabus("")}>
                      {t("textbook.stepA.unbindBtn")}
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  className="collapse-toggle"
                  aria-expanded={newSylOpen}
                  onClick={() => setNewSylOpen((v) => !v)}
                >
                  {newSylOpen ? "\u25BE" : "\u25B8"} {t("textbook.stepA.newToggle")}
                </button>
                {newSylOpen && (
                  <div className="collapse-body">
                    <div className="row" style={{ flexWrap: "nowrap" }}>
                      <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                        {t("textbook.stepA.newTitle")}
                        <input type="text" value={newSylTitle} onChange={(e) => setNewSylTitle(e.target.value)} />
                      </label>
                      <label className="field" style={{ width: 190, marginBottom: 0, flexShrink: 0 }}>
                        {t("textbook.stepB.ocrModel")}
                        <select value={ocrProfileId} onChange={(e) => setOcrProfileId(e.target.value)}>
                          {ocrProfiles.map((o) => (
                            <option key={o.id} value={o.id}>
                              {o.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label className="field" style={{ marginTop: 8 }}>
                      {t("textbook.stepA.upload")}
                      <input
                        key={`syl-${fileKey}`}
                        type="file"
                        accept=".pdf,.md,.txt,.json"
                        onChange={(e) => setSylFile(e.target.files?.[0] || null)}
                      />
                    </label>
                    <div className="row" style={{ flexWrap: "nowrap" }}>
                      <input
                        type="text"
                        placeholder={t("textbook.stepA.localPlaceholder")}
                        value={sylLocalPath}
                        onChange={(e) => setSylLocalPath(e.target.value)}
                        style={{ flex: 1, minWidth: 0 }}
                      />
                      <button
                        type="button"
                        className="primary"
                        disabled={(!sylFile && !sylLocalPath.trim()) || !ocrProfileId}
                        onClick={handleStartSyllabus}
                      >
                        {t("textbook.stepA.startBtn")}
                      </button>
                    </div>
                    {ocrProfiles.length === 0 && <div className="muted">{t("textbook.stepB.noOcr")}</div>}
                  </div>
                )}

                <InlineJobProgress jobs={jobs} kinds={["syllabus_ingest"]} />

                {detail.syllabus?.points?.length > 0 && (
                  <div className="mono-box" style={{ marginTop: 10, maxHeight: 160 }}>
                    {detail.syllabus.points.map((p: any) => `[${p.code}] ${p.title}`).join("\n")}
                  </div>
                )}
              </div>

              <div className="panel">
                <h3>{t("textbook.stepB.title")}</h3>
                <div className="muted" style={{ marginBottom: 10 }}>
                  {t("common.status")}:{" "}
                  <span className={`badge ${detail.state?.book?.status}`}>{detail.state?.book?.status}</span> ·{" "}
                  {t("textbook.stepB.pages")}: <strong>{detail.state?.book?.page_count || 0}</strong> ·{" "}
                  {t("textbook.stepB.chapters")}: <strong>{tocDraft.length}</strong>
                </div>
                <div className="row" style={{ marginBottom: 8, flexWrap: "nowrap" }}>
                  <label className="field" style={{ width: 145, marginBottom: 0, flexShrink: 0 }}>
                    {t("textbook.stepB.pageOffset")}
                    <input type="number" value={pageOffset} onChange={(e) => setPageOffset(Number(e.target.value))} />
                  </label>
                  <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                    {t("textbook.stepB.ocrModel")}
                    <select value={ocrProfileId} onChange={(e) => setOcrProfileId(e.target.value)}>
                      {ocrProfiles.map((o) => (
                        <option key={o.id} value={o.id}>
                          {o.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <label className="field">
                  {t("textbook.stepB.upload")}
                  <input
                    key={`book-${fileKey}`}
                    type="file"
                    accept=".pdf,.md,.json"
                    onChange={(e) => setBookFile(e.target.files?.[0] || null)}
                  />
                </label>
                <div className="row" style={{ flexWrap: "nowrap" }}>
                  <input
                    type="text"
                    placeholder={t("textbook.stepB.localPlaceholder")}
                    value={bookLocalPath}
                    onChange={(e) => setBookLocalPath(e.target.value)}
                    style={{ flex: 1, minWidth: 0 }}
                  />
                  <button
                    type="button"
                    className="primary"
                    disabled={(!bookFile && !bookLocalPath.trim()) || !ocrProfileId}
                    onClick={handleStartBook}
                  >
                    {t("textbook.stepB.startBtn")}
                  </button>
                </div>
                {ocrProfiles.length === 0 && <div className="muted">{t("textbook.stepB.noOcr")}</div>}
                <InlineJobProgress jobs={jobs} kinds={["book_ingest"]} />
              </div>
            </div>

            {/* Step B2: TOC Slicing */}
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

            {/* Step C: Chapter Refinement */}
            <div className="panel">
              <h3>{t("textbook.stepC.title")}</h3>
              <div className="row" style={{ marginBottom: 12, flexWrap: "nowrap" }}>
                <label className="field" style={{ width: 260, marginBottom: 0, flexShrink: 0 }}>
                  {t("textbook.stepC.preset")}
                  <select value={selectedPreset} onChange={(e) => setSelectedPreset(e.target.value)}>
                    {presets.map((pr) => (
                      <option key={pr.id} value={pr.id}>
                        {pr.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                  {t("textbook.stepC.feedback")}
                  <input
                    type="text"
                    placeholder={t("textbook.stepC.feedbackPlaceholder")}
                    value={customFeedback}
                    onChange={(e) => setCustomFeedback(e.target.value)}
                  />
                </label>
                <button
                  type="button"
                  className="primary"
                  style={{ marginTop: 18 }}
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
                  <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                    <strong>{previewTitle}</strong>
                    {previewObsUri && (
                      <a href={previewObsUri} target="_blank" rel="noreferrer">
                        {t("textbook.stepC.openObsidian")}
                      </a>
                    )}
                  </div>
                  <div className="mono-box">{previewMd}</div>
                </div>
              )}
            </div>

            {/* Step D: Progressive Mapping */}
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
              <div className="mono-box">
                {detail.outline_md || t("textbook.stepD.empty")}
              </div>
              <InlineJobProgress jobs={jobs} kinds={["mapping_rebuild"]} />
            </div>
          </>
        )}
      </section>

      <TextbookSettingsPanel
        open={showSettings}
        onClose={() => setShowSettings(false)}
        onUpdated={() => loadList(true)}
      />

      <SyllabusLibraryModal
        open={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        onChanged={() => {
          loadList();
          if (activeId) loadDetail(activeId);
        }}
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
