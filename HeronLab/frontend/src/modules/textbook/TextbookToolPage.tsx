import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useDragPick } from "../../components/framework/useDragPick";
import {
  api,
  ExtractionPreset,
  FolderItem,
  OCRProfile,
  WorkspaceReferencesSummary,
} from "../../api";
import { ChapterPages, pdfRange, unmatched, type Unlocated } from "./ChapterPages";
import { ChapterPreview, type Picked } from "./ChapterPreview";
import { ContentsReader } from "./ContentsReader";
import { mergeToc, PageRange, PdfPages } from "./TocPages";
import { TitleCreateForm } from "../../components/TitleCreateForm";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { RenameModal } from "../../components/RenameModal";
import { MapToButtons } from "../../components/framework/materials/MapButtons";
import { resume, useRememberedScroll } from "../../components/framework/place";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import { useMappingText } from "../../components/mappingText";
import type { SnapBlockDef, SnapRow } from "../../components/framework/types";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { ItemReview } from "./ItemReview";
import { SectionItemsPanel } from "./SectionItemsPanel";
import { TextbookBrowseView } from "./TextbookBrowseView";
import "./textbook.css";
import { TextbookHeaderBar } from "./TextbookHeaderBar";
import { TextbookSettingsModal } from "./TextbookSettingsPanel";

type ViewMode = "browse" | "maintain";


function hasBrowseContent(d: any): boolean {
  if (!d) return false;
  // A book read chapter by chapter is worked on in maintenance until something is refined.
  if (!d.state?.book?.on_demand && Array.isArray(d.toc) && d.toc.length > 0) return true;
  const chapters = d.state?.chapters || {};
  return Object.values(chapters).some(
    (c: any) => c?.status === "done" || Number(c?.version || 0) > 0
  );
}

const TEXTBOOK_DEFAULT_ROWS: SnapRow[] = [
  { type: "full", id: "stepB" },
  { type: "full", id: "stepB2" },
  { type: "full", id: "stepC" },
  { type: "full", id: "stepD" },
];

export const TextbookToolPage: React.FC<HeronModuleProps> = ({
  place,
  settings,
  onUpdateSettings,
  onNavigateTab,
  onStartMapping,
  isTabVisible,
  registerDirectory,
  onActiveWorkspaceChange,
  reloadToken,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t, lang } = useI18n();
  const mt = useMappingText();
  /** A book another page asked to see; it comes before the one left open. */
  const wantedRef = useRef(initialWorkspaceId);
  /** The chapter table as it is on disk, to tell unsaved edits from it. */
  const diskTocRef = useRef<{ id: string; toc: any[] } | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const [reviewKey, setReviewKey] = useState("");
  const showError = useCallback((message: string) => setMsg(`Error: ${message}`), []);
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detail, setDetail] = useState<any | null>(null);
  const [presets, setPresets] = useState<ExtractionPreset[]>([]);
  const [msg, setMsg] = useState("");
  const [resetSignal, setResetSignal] = useState(0);
  const [mode, setMode] = useState<ViewMode>("maintain");
  const lastAutoModeIdRef = useRef<string>("");

  // Read-only cross-module references & OCR selection
  const [references, setReferences] = useState<WorkspaceReferencesSummary | null>(null);
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [bookFile, setBookFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);

  // Directory create form state
  const [createOpen, setCreateOpen] = useState(false);

  // Create workspace form
  const [newSubject, setNewSubject] = useState("AL-Mathematics");

  // Ingestion inputs
  const [bookLocalPath, setBookLocalPath] = useState("");
  const [pageOffset, setPageOffset] = useState(0);

  // Editable TOC draft & confirm remove
  const [tocDraft, setTocDraft] = useState<any[]>([]);
  const [pendingRemoveTocIdx, setPendingRemoveTocIdx] = useState<number | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [tocListCollapsed, setTocListCollapsed] = useState(false);
  const [hasTocModel, setHasTocModel] = useState(false);
  // Chapters ticked for recognition in a book read chapter by chapter
  const [toRecognize, setToRecognize] = useState<Record<string, boolean>>({});
  const [picked, setPicked] = useState<Picked | null>(null);
  const chapterTableScrollRef = useRef<HTMLDivElement | null>(null);
  /** The row the user chose or turned away from; scrolling takes over again once it is out of sight. */
  const pickLockedRef = useRef<number | null>(null);

  const getScrollPositions = useCallback(() => {
    const box = chapterTableScrollRef.current;
    let outer: HTMLElement | null = box?.parentElement ?? null;
    while (outer && !/(auto|scroll)/.test(getComputedStyle(outer).overflowY)) {
      outer = outer.parentElement;
    }
    return {
      outer,
      winY: outer ? outer.scrollTop : window.scrollY,
      boxY: box ? box.scrollTop : 0,
    };
  }, []);

  const lockPick = useCallback((index: number) => {
    pickLockedRef.current = index;
  }, []);

  // Isolate status banner per workspace and auto-dismiss non-error messages
  useEffect(() => {
    setMsg("");
    setReviewKey("");
    setToRecognize({});
    setPicked(null);
    pickLockedRef.current = null;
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
    const [wsList, folderList, prs, ocrs, cfg] = await Promise.all([
      api.listWorkspaces(),
      api.listFolders("textbook"),
      api.listPresets(),
      api.listOCRProfiles(),
      api.getTextbookSettings(),
    ]);
    setWorkspaces(wsList);
    setFolders(folderList);
    setPresets(prs);
    setOcrProfiles(ocrs);
    setHasTocModel(Boolean(cfg.toc_profile_id));
    const preferred =
      ocrs.find((o) => o.id === cfg.default_ocr_profile_id)?.id ||
      ocrs.find((o) => o.is_default)?.id ||
      ocrs[0]?.id ||
      "";
    setOcrProfileId((prev) => (!resetOcrDefault && ocrs.some((o) => o.id === prev) ? prev : preferred));
    setActiveId((prev) => resume(wsList, prev, wantedRef.current, place.read("item", "")));
  }, []);

  const loadDetail = async (id: string) => {
    if (!id) return;
    const [d, refs] = await Promise.all([
      api.getWorkspace(id),
      api.getWorkspaceReferences(id).catch(() => null),
    ]);
    setDetail(d);
    setReferences(refs);
    const before = diskTocRef.current;
    const toc: any[] = d.toc || [];
    diskTocRef.current = { id, toc };
    setTocDraft((draft) => (before?.id === id ? mergeToc(draft, before.toc, toc) : toc));
    setPageOffset(d.state?.page_offset || 0);
    if (lastAutoModeIdRef.current !== id) {
      lastAutoModeIdRef.current = id;
      setMode(place.read<ViewMode>("mode", hasBrowseContent(d) ? "browse" : "maintain", id));
    }
  };

  const { jobs, reload: reloadJobs } = useJobs(activeId || undefined, {
    onFinished: () => {
      if (activeId) void loadDetail(activeId);
    },
  });

  useEffect(() => {
    void loadList();
  }, [loadList, reloadToken]);

  useEffect(() => {
    if (!initialWorkspaceId) return;
    if (workspaces.some((w: any) => w.id === initialWorkspaceId)) {
      lastAutoModeIdRef.current = "";
      setActiveId(initialWorkspaceId);
      place.write("item", initialWorkspaceId);
      onConsumeInitialWorkspace?.();
    }
  }, [initialWorkspaceId, workspaces, onConsumeInitialWorkspace]);

  useEffect(() => {
    if (activeId) loadDetail(activeId);
  }, [activeId]);

  const chooseMode = (next: ViewMode, id = activeId) => {
    setMode(next);
    if (id) place.write("mode", next, id);
  };

  const handleCreateWorkspace = async (title: string) => {
    try {
      const ws = await api.createWorkspace({ title, subject: newSubject.trim() || "General" });
      setCreateOpen(false);
      lastAutoModeIdRef.current = "";
      await loadList();
      setActiveId(ws.id);
      place.write("item", ws.id);
      chooseMode("maintain", ws.id);
      setMsg(`Created: ${ws.title}`);
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleStartBook = async (onDemand = false) => {
    if (!activeId) return;
    if (!bookFile && !bookLocalPath.trim()) return;
    try {
      if (bookFile) {
        await api.uploadBook(activeId, bookFile, pageOffset, ocrProfileId, onDemand);
      } else {
        await api.importLocalBook(activeId, bookLocalPath.trim(), pageOffset, ocrProfileId, onDemand);
      }
      setMsg(onDemand ? "Reading contents." : "Textbook digitization started.");
      setBookFile(null);
      setBookLocalPath("");
      setFileKey((k) => k + 1);
      await reloadJobs();
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleRecognize = async () => {
    const chosen = Object.keys(toRecognize).filter((k) => toRecognize[k]);
    if (!activeId || chosen.length === 0) return;
    try {
      // Chapters shown with PDF pages to check are sent with those pages.
      const unlocated = detail?.state?.book?.unlocated || {};
      const rows = tocDraft.map((ch) => {
        const no = String(ch.chapter_no);
        const lost = chosen.includes(no) ? unmatched(ch, unlocated) : undefined;
        return lost ? { ...ch, ...pdfRange(ch, lost) } : ch;
      });
      await api.recognizeChapters(activeId, rows, chosen, ocrProfileId, pageOffset);
      // The rows sent are saved now.
      diskTocRef.current = { id: activeId, toc: rows };
      setTocDraft(rows);
      setToRecognize({});
      await reloadJobs();
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleSliceToc = async () => {
    if (!activeId) return;
    try {
      await api.sliceToc(activeId, tocDraft, false, detail?.state?.book?.on_demand ? pageOffset : undefined);
      setMsg(detail?.state?.book?.on_demand ? "Contents saved." : "Chapters sliced.");
      diskTocRef.current = null;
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
        auto_update_mapping: false,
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
      lastAutoModeIdRef.current = "";
      await loadList();
      setDetail(null);
      setReferences(null);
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
        const chaptersObj = (w.state?.chapters || {}) as Record<string, any>;
        const chapterList = Object.values(chaptersObj);
        const totalCh = Number(w.state?.book?.chapter_count || chapterList.length || 0);
        const doneCh = chapterList.filter((c) => c?.status === "done" || Number(c?.version || 0) > 0).length;
        const badgeText = totalCh > 0 ? `${doneCh}/${totalCh}` : w.state?.book?.status || "pending";
        return {
          id: w.id,
          title: w.title,
          badgeText,
          badgeClass: doneCh > 0 ? "badge done" : "badge",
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
      onSelect: (id) => {
        if (id !== activeId) {
          lastAutoModeIdRef.current = "";
          setPreviewMd("");
          setPreviewTitle("");
          setPreviewObsUri("");
          setPreviewFilePath("");
        }
        setActiveId(id);
        place.write("item", id);
      },
      onCreateItemClick: () => setCreateOpen((o) => !o),
      createItemTitle: t("textbook.newWorkspace"),
      createFormNode: createOpen ? (
        <TitleCreateForm
          placeholder={t("textbook.titlePlaceholder")}
          onCreate={handleCreateWorkspace}
          onCancel={() => setCreateOpen(false)}
        />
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
    t,
    onUpdateSettings,
    loadList,
  ]);

  useEffect(() => {
    return () => {
      registerDirectory?.(null);
    };
  }, [registerDirectory]);

  const tickRows = (ids: string[], on: boolean) => (old: Record<string, boolean>) => ({
    ...old,
    ...Object.fromEntries(ids.map((id) => [id, on])),
  });
  const tocPick = useDragPick((ids, on) => setToRecognize(tickRows(ids, on)));
  const refinePick = useDragPick((ids, on) => setSelectedChapters(tickRows(ids, on)));

  const onDemandBook = Boolean(detail?.state?.book?.on_demand);
  useEffect(() => {
    if (!onDemandBook || tocListCollapsed || tocDraft.length === 0) return;
    const box = chapterTableScrollRef.current;
    if (!box) return;
    const { outer } = getScrollPositions();
    let timer: number | undefined;
    const updateFromScroll = () => {
      const currentBox = chapterTableScrollRef.current;
      if (!currentBox) return;
      const pos = getScrollPositions();
      const outerRect = pos.outer ? pos.outer.getBoundingClientRect() : null;
      const boxRect = currentBox.getBoundingClientRect();
      const innerScrolls = currentBox.scrollHeight > currentBox.clientHeight + 2;
      const visibleTop = innerScrolls
        ? Math.max(boxRect.top, 0)
        : Math.max(outerRect ? outerRect.top : 0, 0);
      const visibleBottom = innerScrolls
        ? Math.min(boxRect.bottom, window.innerHeight)
        : Math.min(outerRect ? outerRect.bottom : window.innerHeight, window.innerHeight);
      if (boxRect.bottom <= visibleTop + 8 || boxRect.top >= visibleBottom - 8) return;
      // Whoever is at the preview itself, by pointer or keyboard, does not want it swapped.
      if (document.querySelector(".chapter-preview:hover")) return;
      if (document.querySelector(".chapter-preview:focus-within") && !currentBox.matches(":hover")) return;
      const rows = [...currentBox.querySelectorAll<HTMLTableRowElement>("tbody tr[data-toc-index]")];
      const locked = pickLockedRef.current;
      if (locked !== null) {
        const rect = rows.find((row) => Number(row.dataset.tocIndex) === locked)?.getBoundingClientRect();
        if (rect && rect.bottom > visibleTop + 8 && rect.top < visibleBottom - 8) return;
        pickLockedRef.current = null;
      }
      // The row in the middle of the screen. Near either end of the scrolling the line moves
      // towards that end, so that the first and the last chapters are reached too.
      const scroller = innerScrolls ? currentBox : pos.outer ?? document.documentElement;
      const above = scroller.scrollTop;
      const below = Math.max(0, scroller.scrollHeight - scroller.clientHeight - above);
      const height = visibleBottom - visibleTop;
      const half = height / 2;
      const offset =
        above + below <= 0 ? half
        : above + below < height ? (height * above) / (above + below)
        : above < half ? above
        : below < half ? height - below
        : half;
      const line = visibleTop + Math.min(Math.max(offset, 1), height - 1);
      const row = rows.filter((r) => r.getBoundingClientRect().top <= line).pop() ?? rows[0];
      const idx = Number(row?.dataset.tocIndex);
      if (Number.isInteger(idx)) {
        setPicked((now) => (now?.index === idx ? now : { index: idx, turn: (now?.turn || 0) + 1 }));
      }
    };
    const onScroll = () => {
      if (timer !== undefined) window.clearTimeout(timer);
      timer = window.setTimeout(updateFromScroll, 120);
    };
    box.addEventListener("scroll", onScroll, { passive: true });
    const target: EventTarget = outer ?? window;
    target.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      if (timer !== undefined) window.clearTimeout(timer);
      box.removeEventListener("scroll", onScroll);
      target.removeEventListener("scroll", onScroll);
    };
  }, [onDemandBook, tocListCollapsed, tocDraft.length, activeId, getScrollPositions]);

  const snapBlocks: SnapBlockDef[] = useMemo(() => {
    if (!detail) return [];
    const onDemand = Boolean(detail.state?.book?.on_demand);
    // Pages of the ticked chapters that still have to be read.
    const pagesToRead = tocDraft.reduce(
      (sum, ch) =>
        toRecognize[String(ch.chapter_no)] && !ch.recognized
          ? sum + Math.max(0, Number(ch.end_page) - Number(ch.start_page) + 1)
          : sum,
      0
    );
    const reading = jobs.some((j) => j.kind === "book_ingest" && !j.finished_at);
    const contentsPages: number[] = (onDemand && detail.state?.book?.contents_pages) || [];
    const pageCount = Number(detail.state?.book?.page_count) || 0;
    // Only a book read page by page has its PDF to look at.
    const pickedRow = onDemand && picked ? tocDraft[picked.index] : undefined;
    const pickRow = (index: number) => {
      lockPick(index);
      setPicked((now) => ({ index, turn: (now?.turn || 0) + 1 }));
    };
    const unlocated: Record<string, Unlocated> = (onDemand && detail.state?.book?.unlocated) || {};
    const isPdf = (bookFile?.name || bookLocalPath).trim().replace(/"$/, "").toLowerCase().endsWith(".pdf");
    return [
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
                className="form-row-btn"
                disabled={!isPdf}
                onClick={() => void handleStartBook(true)}
              >
                {t("textbook.stepB.indexBtn")}
              </button>
              <button
                type="button"
                className="primary form-row-btn"
                disabled={(!bookFile && !bookLocalPath.trim()) || !ocrProfileId}
                onClick={() => void handleStartBook()}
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
                <button type="button" className={onDemand ? "" : "primary"} onClick={handleSliceToc}>
                  {t(onDemand ? "textbook.stepB2.saveToc" : "textbook.stepB2.confirmSlice")}
                </button>
                {onDemand && (
                  <button
                    type="button"
                    className="primary"
                    disabled={!pagesToRead || !ocrProfileId || reading}
                    onClick={() => void handleRecognize()}
                  >
                    {t("textbook.stepB2.recognize").replace("{count}", String(pagesToRead))}
                  </button>
                )}
              </div>
            </div>

            {onDemand && <InlineJobProgress jobs={jobs.filter((j) => !j.finished_at)} kinds={["book_ingest"]} />}
            {onDemand && !tocListCollapsed && (
              <>
                {!tocDraft.some((ch) => ch.recognized) && (
                  <ContentsReader
                    workspaceId={activeId}
                    ocrProfileId={ocrProfileId}
                    hasModel={hasTocModel}
                    busy={reading}
                    found={contentsPages}
                    preview={!tocDraft.length}
                    onStarted={() => void reloadJobs()}
                    onError={showError}
                  />
                )}
                <label className="map-row" style={{ marginBottom: 8 }}>
                  <span>{t("textbook.stepB2.defaultOffset")}</span>
                  <input
                    type="number"
                    style={{ width: 90 }}
                    value={pageOffset}
                    onChange={(e) => setPageOffset(Number(e.target.value))}
                  />
                </label>
                {detail.state?.book?.contents_note && (
                  <div className="status-inline status-inline--error">{detail.state.book.contents_note}</div>
                )}
              </>
            )}
            {!tocListCollapsed && (
              <div
                ref={onDemand ? tocPick : undefined}
                className={onDemand && tocDraft.length ? "map-split map-split--contents" : ""}
              >
              <div className="chapter-table-scroll" ref={onDemand ? chapterTableScrollRef : undefined}>
              <table>
                <thead>
                  <tr>
                    {onDemand && <th style={{ width: 46 }}>{t("textbook.stepC.col.pick")}</th>}
                    <th style={{ width: 70 }}>{t("textbook.stepB2.col.ch")}</th>
                    <th>{t("textbook.stepB2.col.title")}</th>
                    <th style={{ width: 150 }}>{t("textbook.stepB2.col.printed")}</th>
                    {onDemand && <th style={{ width: 150 }}>{t("textbook.stepB2.col.pdf")}</th>}
                    {onDemand && <th style={{ width: 90 }}>{t("textbook.stepB2.col.state")}</th>}
                    <th style={{ width: 90 }}>{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {tocDraft.length === 0 ? (
                    <tr>
                      <td colSpan={onDemand ? 7 : 4} className="muted">
                        {t(onDemand ? "textbook.stepB2.noBookmarks" : "textbook.stepB2.empty")}
                      </td>
                    </tr>
                  ) : (
                    tocDraft.map((ch, idx) => (
                      <React.Fragment key={idx}>
                      <tr
                        data-toc-index={onDemand ? idx : undefined}
                        data-pick-id={onDemand ? String(ch.chapter_no) : undefined}
                        className={pickedRow && picked?.index === idx ? "toc-row--picked" : undefined}
                        onClick={onDemand ? () => pickRow(idx) : undefined}
                      >
                        {onDemand && (
                          <td>
                            <input
                              type="checkbox"
                              data-tick="row"
                              aria-label={`${ch.chapter_no} ${ch.title}`}
                              checked={!!toRecognize[String(ch.chapter_no)] && !ch.recognized}
                              disabled={!!ch.recognized}
                              onChange={(e) =>
                                setToRecognize({ ...toRecognize, [String(ch.chapter_no)]: e.target.checked })
                              }
                            />
                          </td>
                        )}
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
                          {onDemand && ch.sections?.length > 0 && (
                            <details className="muted">
                              <summary>{t("textbook.contents.sections").replace("{count}", String(ch.sections.length))}</summary>
                              {ch.sections.map((section: any, at: number) => (
                                <div key={at}>
                                  {section.code} {section.title} · {section.page}
                                </div>
                              ))}
                            </details>
                          )}
                        </td>
                        <td>
                          <PageRange
                            label={`${ch.chapter_no} ${t("textbook.stepB2.col.printed")}`}
                            values={[ch.start_page, ch.end_page]}
                            onChange={(at, value) => {
                              const copy = [...tocDraft];
                              copy[idx] = {
                                ...ch,
                                [at === 0 ? "start_page" : "end_page"]: value ?? 0,
                                recognized: false,
                                pdf_start: undefined,
                                pdf_end: undefined,
                                pdf_source: undefined,
                              };
                              setTocDraft(copy);
                            }}
                          />
                        </td>
                        {onDemand && (
                          <td>
                            <PdfPages
                              row={ch}
                              range={unmatched(ch, unlocated) ? pdfRange(ch, unmatched(ch, unlocated)!) : ch}
                              offset={pageOffset}
                              onChange={(patch) => {
                                const copy = [...tocDraft];
                                copy[idx] = { ...ch, ...patch };
                                setTocDraft(copy);
                              }}
                            />
                          </td>
                        )}
                        {onDemand && (
                          <td>
                            <span className={`badge ${ch.recognized ? "done" : ""}`}>
                              {t(ch.recognized ? "textbook.stepB2.recognized" : "textbook.stepB2.notRecognized")}
                            </span>
                          </td>
                        )}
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
                      {unmatched(ch, unlocated) && (
                        <tr>
                          <td colSpan={7}>
                            <ChapterPages
                              workspaceId={activeId}
                              pageCount={pageCount}
                              range={pdfRange(ch, unmatched(ch, unlocated)!)}
                              onChange={(range) => {
                                const copy = [...tocDraft];
                                copy[idx] = { ...ch, ...range, pdf_source: "user" };
                                setTocDraft(copy);
                              }}
                            />
                          </td>
                        </tr>
                      )}
                      </React.Fragment>
                    ))
                  )}
                </tbody>
              </table>
              </div>
                {onDemand && tocDraft.length > 0 && (
                  <ChapterPreview
                    workspaceId={activeId}
                    // Without contents pages the first chapter holds the place, so choosing moves nothing.
                    chapter={pickedRow || (contentsPages.length ? undefined : tocDraft[0])}
                    turn={picked?.turn || 0}
                    onTurnPage={() => lockPick(picked?.index ?? 0)}
                    offset={pageOffset}
                    pageCount={pageCount}
                    contentsPages={contentsPages}
                    onShowContents={() => {
                      lockPick(picked?.index ?? 0);
                      setPicked(null);
                    }}
                  />
                )}
              </div>
            )}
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
              <div className="action-bar-nowrap">
                <MapToButtons
                  module="textbook"
                  containerId={activeId}
                  unitKeys={(detail.toc || [])
                    .map((ch: any) => String(ch.chapter_no))
                    .filter((no: string) => selectedChapters[no])}
                  kinds={["chapter_point", "chapter"]}
                  isTabVisible={isTabVisible}
                  onStartMapping={onStartMapping}
                />
              </div>
            </div>
            {!refineListCollapsed && (
              <>
                <p className="muted">{mt("stepCDest")}</p>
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

                <div ref={refinePick}>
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
                        <tr key={cno} data-pick-id={cno}>
                          <td>
                            <input
                              type="checkbox"
                              data-tick="row"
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
                </div>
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
          <SectionItemsPanel
            workspaceId={activeId}
            jobs={jobs}
            onStarted={() => void reloadJobs()}
            onReview={setReviewKey}
            onStartMapping={onStartMapping}
            isTabVisible={isTabVisible}
            onError={showError}
          />
        ),
      },
    ];
  }, [
    onStartMapping,
    isTabVisible,
    showError,
    detail,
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
    toRecognize,
    picked,
    hasTocModel,
    activeId,
    t,
    lang,
  ]);

  const { totalChapters, refinedChapters } = useMemo(() => {
    const chaptersObj = (detail?.state?.chapters || {}) as Record<string, any>;
    const chapterList = Object.values(chaptersObj);
    const tocLen = Array.isArray(detail?.toc) ? detail.toc.length : 0;
    const total = tocLen > 0 ? tocLen : Number(detail?.state?.book?.chapter_count || chapterList.length || 0);
    const refined = chapterList.filter(
      (c) => c?.status === "done" || Number(c?.version || 0) > 0
    ).length;
    return { totalChapters: total, refinedChapters: refined };
  }, [detail]);

  const loaded = Boolean(detail) && detail.id === activeId;
  // The browse view keeps its own, chapter by chapter.
  useRememberedScroll(place, activeId && !reviewKey && mode === "maintain" ? activeId : "", loaded);

  return (
    <div className="workbench-main">
      <TextbookHeaderBar
        title={activeWorkspace?.title ?? detail?.title ?? ""}
        subject={activeWorkspace?.subject ?? detail?.subject}
        hasWorkspace={Boolean(activeWorkspace || detail)}
        totalChapters={totalChapters}
        refinedChapters={refinedChapters}
        mode={mode}
        jobs={jobs}
        msg={msg}
        onToggleMode={() => chooseMode(mode === "browse" ? "maintain" : "browse")}
        onRefresh={() => {
          if (activeId) void loadDetail(activeId);
        }}
        onRenameClick={() => setRenameOpen(true)}
        onOpenSettings={() => setShowSettings(true)}
        onPublishObsidian={() => void handlePublish()}
        onResetLayout={() => {
          resetSnapBoardLayout("textbook");
          setResetSignal((n) => n + 1);
        }}
        onDeleteClick={() => setConfirmDelete(true)}
        onEnterMaintain={() => chooseMode("maintain")}
        onJobCancelled={() => {
          void reloadJobs();
          if (activeId) void loadDetail(activeId);
        }}
      />

      {!detail ? (
        <div className="panel muted">{t("textbook.selectPrompt")}</div>
      ) : reviewKey ? (
        <ItemReview workspaceId={activeId} sectionKey={reviewKey} onClose={() => setReviewKey("")} />
      ) : mode === "browse" ? (
        <TextbookBrowseView
          place={place}
          workspaceId={activeId}
          detail={detail}
          references={references}
          refinedChapters={refinedChapters}
          onNavigateTab={onNavigateTab}
          isTabVisible={isTabVisible}
          onPublishObsidian={() => void handlePublish()}
          onEnterMaintain={() => chooseMode("maintain")}
          onActivateVersion={handleActivateVersion}
        />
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
            setPicked(null);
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
