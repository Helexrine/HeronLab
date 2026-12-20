import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  FolderItem,
  LLMProfile,
  OCRProfile,
  SyllabusCoverage,
  SyllabusDetail,
  SyllabusPoint,
  SyllabusSection,
  SyllabusSummary,
} from "../../api";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CoverageProgress } from "../../components/CoverageProgress";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import type { SnapBlockDef, SnapRow } from "../../components/framework/types";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";

type ResultTab = "reader" | "points" | "coverage";
type MdKind = "points" | "toc" | "raw";

const SYLLABUS_DEFAULT_ROWS: SnapRow[] = [
  { type: "split", left: "step1", right: "step3" },
  { type: "full", id: "step2" },
  { type: "full", id: "results" },
];

const CollapseHeading: React.FC<{
  collapsed: boolean;
  title: string;
  onToggle: () => void;
}> = ({ collapsed, title, onToggle }) => (
  <button type="button" className="panel-collapse-heading" aria-expanded={!collapsed} onClick={onToggle}>
    <svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">
      {collapsed ? <polygon points="7,4 18,12 7,20" /> : <polygon points="4,7 20,7 12,18" />}
    </svg>
    <h3>{title}</h3>
  </button>
);

export const SyllabusToolPage: React.FC<HeronModuleProps> = ({
  registerDirectory,
  onActiveWorkspaceChange,
  reloadToken,
}) => {
  const { t } = useI18n();
  const [list, setList] = useState<SyllabusSummary[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [activeId, setActiveId] = useState("");
  const [detail, setDetail] = useState<SyllabusDetail | null>(null);
  const [coverage, setCoverage] = useState<SyllabusCoverage | null>(null);
  const [msg, setMsg] = useState("");
  const [resetSignal, setResetSignal] = useState(0);

  // Create form
  const [createOpen, setCreateOpen] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newSubject, setNewSubject] = useState("AL-Mathematics");
  const [confirmDelete, setConfirmDelete] = useState(false);

  // Models
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [llmProfileId, setLlmProfileId] = useState("");

  // Step 1: Digitize inputs
  const [pageOffset, setPageOffset] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [localPath, setLocalPath] = useState("");
  const [fileKey, setFileKey] = useState(0);

  // Step 2: TOC sections draft
  const [tocDraft, setTocDraft] = useState<SyllabusSection[]>([]);

  // Collapsible tables (expanded by default)
  const [tocTableCollapsed, setTocTableCollapsed] = useState(false);
  const [pointsTableCollapsed, setPointsTableCollapsed] = useState(false);
  const [coverageTableCollapsed, setCoverageTableCollapsed] = useState(false);

  // Result tabs & Markdown reader
  const [resultTab, setResultTab] = useState<ResultTab>("coverage");
  const [mdKind, setMdKind] = useState<MdKind>("points");
  const [mdContent, setMdContent] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editSubject, setEditSubject] = useState("");
  const [editPoints, setEditPoints] = useState<SyllabusPoint[]>([]);

  const loadList = useCallback(async (keepId?: string) => {
    const [items, folderList, ocrs, llms, cfg] = await Promise.all([
      api.listSyllabi(),
      api.listFolders("syllabus"),
      api.listOCRProfiles(),
      api.listLLMProfiles(),
      api.getSyllabusSettings(),
    ]);
    setList(items);
    setFolders(folderList);
    setOcrProfiles(ocrs);
    setLlmProfiles(llms);

    const prefOcr =
      ocrs.find((o) => o.id === cfg.default_ocr_profile_id)?.id ||
      ocrs.find((o) => o.is_default)?.id ||
      ocrs[0]?.id ||
      "";
    setOcrProfileId((prev) => (ocrs.some((o) => o.id === prev) ? prev : prefOcr));

    const prefLlm =
      llms.find((l) => l.id === cfg.extract_profile_id)?.id || llms[0]?.id || "";
    setLlmProfileId((prev) => (llms.some((l) => l.id === prev) ? prev : prefLlm));

    setActiveId((prev) => {
      const target =
        keepId && items.some((s) => s.id === keepId)
          ? keepId
          : prev && items.some((s) => s.id === prev)
            ? prev
            : items[0]?.id || "";
      if (!target) {
        setDetail(null);
        setCoverage(null);
      }
      return target;
    });
  }, []);

  const loadMarkdown = async (id: string, kind: MdKind) => {
    if (!id) return;
    try {
      const res = await api.getSyllabusMarkdown(id, kind);
      setMdContent(res.markdown || "");
    } catch {
      setMdContent("");
    }
  };

  const loadDetail = async (id: string) => {
    if (!id) return;
    const [d, cov] = await Promise.all([api.getSyllabus(id), api.syllabusCoverage(id)]);
    setDetail(d);
    setCoverage(cov);
    setTocDraft(d.toc || []);
    setEditTitle(d.title);
    setEditSubject(d.subject);
    setEditPoints(d.points || []);
    const preferredKind: MdKind = d.has_points_md ? "points" : d.has_toc_md ? "toc" : "raw";
    setMdKind((cur) => {
      const next = (cur === "points" && !d.has_points_md) ? preferredKind : cur;
      loadMarkdown(id, next);
      return next;
    });
  };

  const { jobs, reload: reloadJobs } = useJobs(activeId || undefined, {
    onFinished: () => {
      if (activeId) {
        loadDetail(activeId);
        loadList(activeId);
      }
    },
  });

  useEffect(() => {
    void loadList();
  }, [loadList, reloadToken]);

  useEffect(() => {
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    try {
      const created = await api.createSyllabus({ title: newTitle.trim(), subject: newSubject.trim() || "General" });
      setNewTitle("");
      setCreateOpen(false);
      await loadList(created.id);
      setActiveId(created.id);
      setMsg(`Created: ${created.title}`);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDigitize = async () => {
    if (!activeId || (!file && !localPath.trim())) return;
    try {
      if (file) {
        await api.digitizeSyllabusUpload(activeId, file, pageOffset, ocrProfileId);
      } else {
        await api.digitizeSyllabusLocal(activeId, localPath.trim(), pageOffset, ocrProfileId);
      }
      setFile(null);
      setLocalPath("");
      setFileKey((k) => k + 1);
      setMsg(t("syllabus.step1.started"));
      await reloadJobs();
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleSlice = async () => {
    if (!activeId) return;
    try {
      const res = await api.sliceSyllabus(activeId, tocDraft);
      setMsg(`${t("syllabus.step2.sliced")} (${res.exam_section_count})`);
      await loadDetail(activeId);
      await loadList(activeId);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleExtract = async () => {
    if (!activeId) return;
    try {
      await api.extractSyllabus(activeId, llmProfileId);
      setMsg(t("syllabus.step3.started"));
      await reloadJobs();
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleSavePoints = async () => {
    if (!activeId) return;
    try {
      await api.updateSyllabus(activeId, { title: editTitle, subject: editSubject, points: editPoints });
      setMsg(t("textbook.library.saved"));
      await loadList(activeId);
      await loadDetail(activeId);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDelete = async () => {
    if (!activeId) return;
    setConfirmDelete(false);
    try {
      const res = await api.deleteSyllabus(activeId);
      await loadList();
      setDetail(null);
      setCoverage(null);
      setMsg(res.archived_to ? "Syllabus archived." : "Syllabus deleted.");
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const switchMdKind = (kind: MdKind) => {
    setMdKind(kind);
    if (activeId) loadMarkdown(activeId, kind);
  };

  const updateToc = (idx: number, patch: Partial<SyllabusSection>) =>
    setTocDraft((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));

  const updatePoint = (idx: number, patch: Partial<SyllabusPoint>) =>
    setEditPoints((prev) => prev.map((p, i) => (i === idx ? { ...p, ...patch } : p)));

  const statusLabel = (s: "refined" | "coarse" | "uncovered") =>
    s === "refined"
      ? t("textbook.library.refined")
      : s === "coarse"
        ? t("textbook.library.coarse")
        : t("textbook.library.uncovered");

  const activeSyllabus = list.find((s) => s.id === activeId);

  useEffect(() => {
    onActiveWorkspaceChange?.(
      activeSyllabus
        ? {
            moduleType: "syllabus",
            workspaceId: activeSyllabus.id,
            workspaceTitle: activeSyllabus.title,
            folderId: activeSyllabus.folder_id || "",
          }
        : null
    );
  }, [activeSyllabus, onActiveWorkspaceChange]);

  useEffect(() => {
    return () => {
      onActiveWorkspaceChange?.(null);
    };
  }, [onActiveWorkspaceChange]);

  useEffect(() => {
    if (!registerDirectory) return;
    registerDirectory({
      moduleType: "syllabus",
      title: t("textbook.library.title"),
      items: list.map((s) => ({
        id: s.id,
        title: s.title,
        badgeText: String(s.point_count),
        badgeClass: `badge ${s.status}`,
        folderId: s.folder_id || "",
        sortOrder: s.sort_order ?? 0,
        updatedAt: s.updated_at,
      })),
      folders,
      activeId,
      emptyText: t("syllabus.emptyList"),
      onSelect: setActiveId,
      onCreateItemClick: () => setCreateOpen((o) => !o),
      createItemTitle: t("syllabus.newBtn"),
      createFormNode: createOpen ? (
        <form className="ws-create-box" onSubmit={handleCreate}>
          <input
            type="text"
            placeholder={t("syllabus.titlePlaceholder")}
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
    list,
    folders,
    activeId,
    createOpen,
    newSubject,
    newTitle,
    t,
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
        id: "step1",
        render: () => (
          <div className="panel">
            <h3>{t("syllabus.step1.title")}</h3>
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
              <span className="field-label">{t("textbook.stepA.upload")}</span>
              <FilePickerInput
                key={`s1-${fileKey}`}
                file={file}
                path={localPath}
                accept=".pdf,.md,.txt,.json"
                onChange={(f) => setFile(f)}
                onPathChange={(p) => setLocalPath(p ?? "")}
              />
            </label>
            <div className="row form-row-aligned">
              <input
                type="text"
                placeholder={t("textbook.stepA.localPlaceholder")}
                value={localPath}
                onChange={(e) => setLocalPath(e.target.value)}
                style={{ flex: 1, minWidth: 0 }}
              />
              <button
                type="button"
                className="primary form-row-btn"
                disabled={(!file && !localPath.trim()) || !ocrProfileId}
                onClick={handleDigitize}
              >
                {t("textbook.stepB.startBtn")}
              </button>
            </div>
            <InlineJobProgress jobs={jobs} kinds={["syllabus_digitize", "syllabus_ingest"]} />
          </div>
        ),
      },
      {
        id: "step3",
        render: () => (
          <div className="panel">
            <h3>{t("syllabus.step3.title")}</h3>
            <div className="muted" style={{ marginBottom: 10 }}>
              {t("common.status")}: <span className={`badge ${detail.status}`}>{detail.status}</span> ·{" "}
              {t("textbook.stepA.points")}: <strong>{detail.point_count}</strong>
            </div>
            <div className="row form-row-aligned">
              <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                <span className="field-label" title={t("syllabus.step3.llmModel")}>
                  {t("syllabus.step3.llmModel")}
                </span>
                <CustomSelect
                  value={llmProfileId}
                  placeholder={t("textbook.settings.selectProfile")}
                  options={[
                    { value: "", label: t("textbook.settings.selectProfile") },
                    ...llmProfiles.map((p) => ({
                      value: p.id,
                      label: `${p.name} (${p.model})`,
                    })),
                  ]}
                  onChange={(val) => setLlmProfileId(val)}
                />
              </label>
              <button
                type="button"
                className="primary form-row-btn"
                disabled={!detail.has_raw_md || !llmProfileId}
                onClick={handleExtract}
              >
                {t("syllabus.step3.extractBtn")}
              </button>
            </div>
            <InlineJobProgress jobs={jobs} kinds={["syllabus_extract"]} />
          </div>
        ),
      },
      {
        id: "step2",
        render: () => (
          <div className="panel">
            <div className="panel-header-bar" style={{ marginBottom: tocTableCollapsed ? 0 : 12 }}>
              <CollapseHeading
                collapsed={tocTableCollapsed}
                title={t("syllabus.step2.title")}
                onToggle={() => setTocTableCollapsed((v) => !v)}
              />
              <div className="action-bar-nowrap">
                <button
                  type="button"
                  onClick={() =>
                    setTocDraft([
                      ...tocDraft,
                      {
                        section_no: String(tocDraft.length + 1),
                        title: `Section ${tocDraft.length + 1}`,
                        start_page: 1,
                        end_page: 20,
                        is_exam_content: true,
                        reason: "",
                      },
                    ])
                  }
                >
                  {t("syllabus.step2.addRow")}
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={!detail.has_raw_md || tocDraft.length === 0}
                  onClick={handleSlice}
                >
                  {t("syllabus.step2.sliceBtn")}
                </button>
              </div>
            </div>
            {!tocTableCollapsed && (
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 62 }}>{t("syllabus.step2.col.include")}</th>
                    <th style={{ width: 62 }}>{t("syllabus.step2.col.no")}</th>
                    <th>{t("syllabus.step2.col.title")}</th>
                    <th style={{ width: 88 }}>{t("textbook.stepB2.col.start")}</th>
                    <th style={{ width: 88 }}>{t("textbook.stepB2.col.end")}</th>
                    <th style={{ width: 76 }}>{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {tocDraft.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="muted">
                        {t("syllabus.step2.empty")}
                      </td>
                    </tr>
                  ) : (
                    tocDraft.map((sec, idx) => (
                      <tr key={idx}>
                        <td style={{ textAlign: "center" }}>
                          <input
                            type="checkbox"
                            checked={!!sec.is_exam_content}
                            onChange={(e) => updateToc(idx, { is_exam_content: e.target.checked })}
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            value={sec.section_no}
                            onChange={(e) => updateToc(idx, { section_no: e.target.value })}
                          />
                        </td>
                        <td>
                          <input
                            type="text"
                            value={sec.title}
                            onChange={(e) => updateToc(idx, { title: e.target.value })}
                          />
                        </td>
                        <td>
                          <input
                            type="number"
                            value={sec.start_page}
                            onChange={(e) => updateToc(idx, { start_page: Number(e.target.value) })}
                          />
                        </td>
                        <td>
                          <input
                            type="number"
                            value={sec.end_page}
                            onChange={(e) => updateToc(idx, { end_page: Number(e.target.value) })}
                          />
                        </td>
                        <td>
                          <button
                            type="button"
                            className="danger"
                            onClick={() => setTocDraft(tocDraft.filter((_, i) => i !== idx))}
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
          </div>
        ),
      },
      {
        id: "results",
        render: () => (
          <div className="panel">
            <div className="modal-tabs" role="tablist" style={{ marginBottom: 12 }}>
              {(["coverage", "reader", "points"] as ResultTab[]).map((tabId) => (
                <button
                  key={tabId}
                  type="button"
                  role="tab"
                  aria-selected={resultTab === tabId}
                  className={`modal-tab-btn ${resultTab === tabId ? "active" : ""}`}
                  onClick={() => setResultTab(tabId)}
                >
                  {t(`syllabus.resultTab.${tabId}`)}
                </button>
              ))}
            </div>

            {resultTab === "reader" && (
              <>
                <div className="row" style={{ marginBottom: 10 }}>
                  {(["points", "toc", "raw"] as MdKind[]).map((k) => (
                    <button
                      key={k}
                      type="button"
                      className={mdKind === k ? "primary" : ""}
                      onClick={() => switchMdKind(k)}
                    >
                      {t(`syllabus.mdKind.${k}`)}
                    </button>
                  ))}
                </div>
                <MarkdownReader
                  markdown={mdContent}
                  title={t(`syllabus.mdKind.${mdKind}`)}
                  emptyText={t("syllabus.mdEmpty")}
                  maxHeight={520}
                />
              </>
            )}

            {resultTab === "points" && (
              <>
                <div className="grid-2">
                  <label className="field">
                    {t("textbook.library.nameLabel")}
                    <input type="text" value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
                  </label>
                  <label className="field">
                    {t("textbook.library.subjectLabel")}
                    <input type="text" value={editSubject} onChange={(e) => setEditSubject(e.target.value)} />
                  </label>
                </div>
                <div className="row" style={{ marginBottom: 8 }}>
                  <button
                    type="button"
                    onClick={() =>
                      setEditPoints([...editPoints, { code: "", title: "", description: "", parent_code: "" }])
                    }
                  >
                    {t("textbook.library.addPoint")}
                  </button>
                  <button type="button" className="primary" onClick={handleSavePoints}>
                    {t("textbook.library.saveBtn")}
                  </button>
                </div>
                <div className="panel-header-bar" style={{ marginBottom: pointsTableCollapsed ? 0 : 12 }}>
                  <CollapseHeading
                    collapsed={pointsTableCollapsed}
                    title={t("textbook.library.tab.points")}
                    onToggle={() => setPointsTableCollapsed((v) => !v)}
                  />
                </div>
                {!pointsTableCollapsed && (
                  <table>
                    <thead>
                      <tr>
                        <th style={{ width: 90 }}>{t("textbook.library.col.code")}</th>
                        <th>{t("textbook.library.col.title")}</th>
                        <th>{t("textbook.library.col.desc")}</th>
                        <th style={{ width: 80 }}>{t("common.actions")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {editPoints.map((p, idx) => (
                        <tr key={idx}>
                          <td>
                            <input
                              type="text"
                              value={p.code}
                              onChange={(e) => updatePoint(idx, { code: e.target.value })}
                            />
                          </td>
                          <td>
                            <input
                              type="text"
                              value={p.title}
                              onChange={(e) => updatePoint(idx, { title: e.target.value })}
                            />
                          </td>
                          <td>
                            <input
                              type="text"
                              value={p.description || ""}
                              onChange={(e) => updatePoint(idx, { description: e.target.value })}
                            />
                          </td>
                          <td>
                            <button
                              type="button"
                              className="danger"
                              onClick={() => setEditPoints(editPoints.filter((_, i) => i !== idx))}
                            >
                              {t("common.remove")}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </>
            )}

            {resultTab === "coverage" && coverage && (
              <>
                <CoverageProgress
                  total={coverage.total}
                  covered={coverage.covered}
                  refined={coverage.refined}
                />
                <div className="row" style={{ margin: "10px 0" }}>
                  <span className="muted">{t("textbook.library.books")}:</span>
                  {coverage.books.length === 0 ? (
                    <span className="muted">{t("textbook.library.noBooks")}</span>
                  ) : (
                    coverage.books.map((b) => (
                      <span key={b.id} className="badge">
                        {b.title}
                      </span>
                    ))
                  )}
                </div>
                <div className="panel-header-bar" style={{ marginBottom: coverageTableCollapsed ? 0 : 12 }}>
                  <CollapseHeading
                    collapsed={coverageTableCollapsed}
                    title={t("textbook.library.tab.coverage")}
                    onToggle={() => setCoverageTableCollapsed((v) => !v)}
                  />
                </div>
                {!coverageTableCollapsed && (
                  <table>
                    <thead>
                      <tr>
                        <th style={{ width: 70 }}>{t("textbook.library.col.code")}</th>
                        <th>{t("textbook.library.col.title")}</th>
                        <th style={{ width: 90 }}>{t("textbook.library.col.status")}</th>
                        <th>{t("textbook.library.col.books")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {coverage.points.map((p) => (
                        <tr key={p.code}>
                          <td>{p.code}</td>
                          <td>{p.title}</td>
                          <td>
                            <span
                              className={`badge ${
                                p.status === "refined" ? "done" : p.status === "coarse" ? "running" : ""
                              }`}
                            >
                              {statusLabel(p.status)}
                            </span>
                          </td>
                          <td className="muted">
                            {p.covered_by
                              .map(
                                (h) =>
                                  `${h.book_title} (Ch ${h.chapters.join(", ")}${h.kp_count ? ` · ${h.kp_count} KP` : ""})`
                              )
                              .join(" ; ") || "-"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </>
            )}
          </div>
        ),
      },
    ];
  }, [
    detail,
    pageOffset,
    ocrProfileId,
    ocrProfiles,
    fileKey,
    file,
    localPath,
    jobs,
    llmProfileId,
    llmProfiles,
    tocDraft,
    resultTab,
    mdKind,
    mdContent,
    editTitle,
    editSubject,
    editPoints,
    coverage,
    tocTableCollapsed,
    pointsTableCollapsed,
    coverageTableCollapsed,
    t,
  ]);

  return (
    <div className="workbench-main">
      <div className="panel">
        <div
          className="panel-header-bar"
          style={{ marginBottom: msg ? 8 : 0, paddingBottom: msg ? 10 : 0, borderBottom: msg ? undefined : "none" }}
        >
          <div style={{ minWidth: 0 }}>
            <h2 style={{ border: "none", padding: 0, margin: 0 }}>
              {detail ? detail.title : t("tab.syllabus")}
            </h2>
            {detail && (
              <div className="path-ellipsis">
                {detail.status} · {detail.point_count} {t("textbook.stepA.points")}
              </div>
            )}
          </div>
          {detail && (
            <div className="action-bar-nowrap">
              <button
                type="button"
                onClick={() => {
                  resetSnapBoardLayout("syllabus");
                  setResetSignal((n) => n + 1);
                }}
              >
                {t("layout.reset")}
              </button>
              <button type="button" onClick={() => loadDetail(activeId)}>
                {t("common.refresh")}
              </button>
              <button type="button" className="danger" onClick={() => setConfirmDelete(true)}>
                {t("common.delete")}
              </button>
            </div>
          )}
        </div>
        {msg && <div className="status-inline">{msg}</div>}
      </div>

      {!detail ? (
        <div className="panel muted">{t("syllabus.selectPrompt")}</div>
      ) : (
        <SnapBoard
          boardId="syllabus"
          blocks={snapBlocks}
          defaultRows={SYLLABUS_DEFAULT_ROWS}
          resetSignal={resetSignal}
        />
      )}

      <ConfirmModal
        open={confirmDelete}
        title={t("textbook.library.deleteConfirmTitle")}
        message={t("textbook.library.deleteConfirmMsg")}
        detail={detail?.title}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
};
