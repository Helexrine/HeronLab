import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, FolderItem, LLMProfile, OCRProfile } from "../../api";
import {
  syllabusApi,
  MappingStatus,
  SyllabusCoverage,
  SyllabusDetail,
  SyllabusPart,
  SyllabusPoint,
  SyllabusPointDeleteResult,
  SyllabusRoute,
  SyllabusSection,
  SyllabusSummary,
} from "./api";
import { TitleCreateForm } from "../../components/TitleCreateForm";
import { ConfirmModal } from "../../components/ConfirmModal";
import { CoverageProgress } from "../../components/CoverageProgress";
import { CustomSelect } from "../../components/CustomSelect";
import { FilePickerInput } from "../../components/FilePickerInput";
import { RenameModal } from "../../components/RenameModal";
import { MapFromButton } from "../../components/framework/materials/MapButtons";
import { resetSnapBoardLayout, SnapBoard } from "../../components/framework/SnapBoard";
import type { SnapBlockDef, SnapRow, StartMapping } from "../../components/framework/types";
import { MarkdownReader } from "../../components/MarkdownReader";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import { ItemOutline } from "../../components/framework/map/ItemOutline";
import { useI18n } from "../../i18n";
import type { HeronModuleProps } from "../../moduleRegistry";
import { type BrowseTab, type PointsView, SyllabusBrowseView } from "./SyllabusBrowseView";
import { SyllabusCoverageEvidenceTable } from "./SyllabusCoverageEvidenceTable";
import { ModuleSettingsButton } from "../../components/framework/ModuleSettingsButton";
import { SyllabusHeaderBar } from "./SyllabusHeaderBar";
import { SyllabusSettingsPanel } from "./SyllabusSettingsPanel";
import { SyllabusLogsModal } from "./SyllabusLogsModal";
import { SyllabusMappingStart } from "./SyllabusMappingStart";
import { type ReviewSelection, SyllabusReviewView } from "./SyllabusReviewView";
import { useReviewText } from "./reviewText";
import { SyllabusPagePreviewModal } from "./SyllabusPagePreviewModal";
import { SyllabusMetaDraft, SyllabusPartEditorPanel } from "./SyllabusPartEditorPanel";
import { SyllabusPointDeleteModal } from "./SyllabusPointDeleteModal";
import { SyllabusPointsEditor } from "./SyllabusPointsEditor";
import { SyllabusRouteBar, SyllabusRouteManagerModal } from "./SyllabusRouteBar";
import { CollapseHeading } from "./SyllabusShared";
import { SyllabusStep3Panel } from "./SyllabusStep3Panel";
import { buildSyllabusMap } from "./syllabusMap";
import { SYLLABUS_STORAGE_KEY, SyllabusMapView, useSyllabusMapLabels } from "./SyllabusMapView";
import { useSyllabusMapPlace } from "./useSyllabusMapPlace";
import { resume, usePlaceState, useRememberedScroll } from "../../components/framework/place";
import "./syllabus.css";
import "./syllabusMap.css";

type ResultTab = "reader" | "points" | "coverage";
type MdKind = "points" | "toc" | "raw";
type ViewMode = "browse" | "maintain";

const POINTS_VIEW_KEY = "heron.syllabus.pointsView.v1";

function readPointsView(): PointsView {
  try {
    return window.localStorage.getItem(POINTS_VIEW_KEY) === "list" ? "list" : "map";
  } catch {
    return "map";
  }
}

const SYLLABUS_DEFAULT_ROWS: SnapRow[] = [
  { type: "split", left: "step1", right: "step3" },
  { type: "full", id: "step2" },
  { type: "full", id: "results" },
];

function isReadyForBrowse(d: SyllabusDetail | null): boolean {
  if (!d) return false;
  return (d.status === "ready" || d.status === "done") && (d.points?.length ?? 0) > 0;
}

function emptyMetaDraft(): SyllabusMetaDraft {
  return { exam_board: "", spec_code: "", spec_version: "", route_rules: {} };
}

export const SyllabusToolPage: React.FC<HeronModuleProps> = ({
  place,
  settings,
  onUpdateSettings,
  registerDirectory,
  onActiveWorkspaceChange,
  reloadToken,
  isTabVisible,
  onNavigateTab,
  startMapping,
  onConsumeStartMapping,
  initialWorkspaceId,
  onConsumeInitialWorkspace,
}) => {
  const { t } = useI18n();
  /** A syllabus another page asked to see; it comes before the one left open. */
  const wantedRef = useRef(initialWorkspaceId || startMapping?.containerId);
  const rt = useReviewText();
  const openSource = (moduleId: string, containerId: string) =>
    onNavigateTab?.(moduleId, containerId);
  const [list, setList] = useState<SyllabusSummary[]>([]);
  const [folders, setFolders] = useState<FolderItem[]>([]);
  const [activeId, setActiveId] = useState("");
  const [detail, setDetail] = useState<SyllabusDetail | null>(null);
  const [coverage, setCoverage] = useState<SyllabusCoverage | null>(null);
  const [routes, setRoutes] = useState<SyllabusRoute[]>([]);
  const [activeRouteId, setActiveRouteId] = useState("");
  const [msg, setMsg] = useState("");
  const [resetSignal, setResetSignal] = useState(0);
  const [viewMode, setViewMode] = useState<ViewMode>("maintain");
  const lastAutoModeIdRef = useRef<string>("");
  const [browseTab, setBrowseTab] = usePlaceState<BrowseTab>(place, "browseTab", "points");
  const [pointsView, setPointsView] = useState<PointsView>(readPointsView);
  /** The directory of syllabuses, asked for while the outline takes its place. */
  const [showDirectory, setShowDirectory] = useState(false);
  const [mapFull, setMapFull] = useState(false);

  // Create & delete syllabus
  const [createOpen, setCreateOpen] = useState(false);
  const [newSubject] = useState("AL-Mathematics");
  const [confirmDelete, setConfirmDelete] = useState(false);

  // Models
  const [ocrProfiles, setOcrProfiles] = useState<OCRProfile[]>([]);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfile[]>([]);
  const [ocrProfileId, setOcrProfileId] = useState("");
  const [llmProfileId, setLlmProfileId] = useState("");
  const [defaultMappingProfileId, setDefaultMappingProfileId] = useState("");

  // Step 1: Digitize inputs
  const [pageOffset, setPageOffset] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [localPath, setLocalPath] = useState("");
  const [fileKey, setFileKey] = useState(0);

  // Step 2: Part draft (v2) + TOC draft (legacy fallback)
  const [metaDraft, setMetaDraft] = useState<SyllabusMetaDraft>(emptyMetaDraft());
  const [partsDraft, setPartsDraft] = useState<SyllabusPart[]>([]);
  const [partsDirty, setPartsDirty] = useState(false);
  const [analyzingParts, setAnalyzingParts] = useState(false);
  const [savingParts, setSavingParts] = useState(false);
  const [useLlmAnalyze, setUseLlmAnalyze] = useState(true);
  const [analysisWarnings, setAnalysisWarnings] = useState<string[]>([]);
  const [excludedSections, setExcludedSections] = useState<Array<Record<string, unknown> | string>>([]);
  const [tocDraft, setTocDraft] = useState<SyllabusSection[]>([]);

  // Modals & Mapping state
  const [routeModalOpen, setRouteModalOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [logsModalOpen, setLogsModalOpen] = useState(false);
  /** The picker of material, open for a start from another page or from here. */
  const [picking, setPicking] = useState<StartMapping | "open" | null>(null);
  const [reviewing, setReviewing] = useState<ReviewSelection | null>(null);
  const [previewPage, setPreviewPage] = useState<number | null>(null);
  const [deletePointTarget, setDeletePointTarget] = useState<SyllabusPoint | null>(null);
  const [busyMappingId, setBusyMappingId] = useState("");
  const [publishingOutline, setPublishingOutline] = useState(false);

  // Isolate status banner per syllabus and auto-dismiss non-error messages
  useEffect(() => {
    setMsg("");
  }, [activeId]);

  useEffect(() => {
    if (!msg || msg.startsWith("Error:")) return;
    const timer = window.setTimeout(() => setMsg(""), 5000);
    return () => window.clearTimeout(timer);
  }, [msg]);

  // Maintain results tabs & editor
  const [resultTab, setResultTab] = usePlaceState<ResultTab>(place, "resultTab", "coverage");
  const [mdKind, setMdKind] = useState<MdKind>("points");
  const [mdContent, setMdContent] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editSubject, setEditSubject] = useState("");
  const [editPoints, setEditPoints] = useState<SyllabusPoint[]>([]);
  const [savingPoints, setSavingPoints] = useState(false);
  const [coverageTableCollapsed, setCoverageTableCollapsed] = useState(false);

  const loadList = useCallback(async (keepId?: string) => {
    const [items, folderList, ocrs, llms, cfg] = await Promise.all([
      syllabusApi.listSyllabi(),
      api.listFolders("syllabus"),
      api.listOCRProfiles(),
      api.listLLMProfiles(),
      syllabusApi.getSyllabusSettings(),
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
    setDefaultMappingProfileId(cfg.mapping_profile_id || "");

    setActiveId((prev) => {
      const target = resume(items, keepId, prev, wantedRef.current, place.read("item", ""));
      if (!target) {
        setDetail(null);
        setCoverage(null);
        setRoutes([]);
        setActiveRouteId("");
      }
      return target;
    });
  }, []);

  const loadMarkdown = useCallback(async (id: string, kind: MdKind) => {
    if (!id) return;
    try {
      const res = await syllabusApi.getSyllabusMarkdown(id, kind);
      setMdContent(res.markdown || "");
    } catch {
      setMdContent("");
    }
  }, []);

  const loadDetail = useCallback(
    async (id: string, overrideRouteId?: string) => {
      if (!id) return;
      const d = await syllabusApi.getSyllabus(id);
      const nextRouteId =
        overrideRouteId !== undefined
          ? overrideRouteId
          : d.active_route_id || d.active_route?.id || "";
      const [cov, routeRes] = await Promise.all([
        syllabusApi.syllabusCoverage(id, nextRouteId || undefined),
        (d.parts?.length ?? 0) > 0
          ? syllabusApi.listSyllabusRoutes(id).catch(() => ({
              syllabus_id: id,
              active_route_id: nextRouteId,
              routes: d.routes || [],
            }))
          : Promise.resolve({
              syllabus_id: id,
              active_route_id: "",
              routes: d.routes || [],
            }),
      ]);

      setDetail(d);
      setCoverage(cov);
      setRoutes(routeRes.routes || d.routes || []);
      setActiveRouteId(
        overrideRouteId !== undefined
          ? overrideRouteId
          : routeRes.active_route_id || d.active_route_id || ""
      );
      setMetaDraft({
        exam_board: d.exam_board || "",
        spec_code: d.spec_code || "",
        spec_version: d.spec_version || "",
        route_rules: d.route_rules || {},
      });
      setPartsDraft(d.parts || []);
      setPartsDirty(false);
      setTocDraft(d.toc || []);
      setEditTitle(d.title);
      setEditSubject(d.subject);
      setEditPoints(d.points || []);

      if (lastAutoModeIdRef.current !== id) {
        lastAutoModeIdRef.current = id;
        setViewMode(place.read<ViewMode>("mode", isReadyForBrowse(d) ? "browse" : "maintain", id));
        setAnalysisWarnings([]);
        setExcludedSections([]);
      }

      const preferredKind: MdKind = d.has_points_md ? "points" : d.has_toc_md ? "toc" : "raw";
      setMdKind((cur) => {
        const next = cur === "points" && !d.has_points_md ? preferredKind : cur;
        void loadMarkdown(id, next);
        return next;
      });
    },
    [loadMarkdown]
  );

  const { jobs, reload: reloadJobs } = useJobs(activeId || undefined, {
    onFinished: () => {
      if (activeId) {
        void loadDetail(activeId);
        void loadList(activeId);
      }
    },
  });

  useEffect(() => {
    void loadList();
  }, [loadList, reloadToken]);

  useEffect(() => {
    if (!initialWorkspaceId || !list.some((s) => s.id === initialWorkspaceId)) return;
    lastAutoModeIdRef.current = initialWorkspaceId === activeId ? activeId : "";
    setActiveId(initialWorkspaceId);
    place.write("item", initialWorkspaceId);
    onConsumeInitialWorkspace?.();
  }, [initialWorkspaceId, list, activeId, onConsumeInitialWorkspace]);

  useEffect(() => {
    if (!startMapping) return;
    setReviewing(null);
    setPicking(startMapping);
    onConsumeStartMapping?.();
  }, [startMapping, onConsumeStartMapping]);

  useEffect(() => {
    setReviewing(null);
  }, [activeId]);

  useEffect(() => {
    if (activeId) void loadDetail(activeId);
  }, [activeId, loadDetail]);

  const handleSelectRoute = useCallback(
    async (routeId: string) => {
      if (!activeId || !routeId) return;
      try {
        await syllabusApi.activateSyllabusRoute(activeId, routeId);
        const target = routes.find((r) => r.id === routeId);
        await loadDetail(activeId, routeId);
        setMsg(`${t("syllabus.route.activated")}${target?.name || routeId}`);
      } catch (err) {
        setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [activeId, routes, loadDetail, t]
  );

  const chooseMode = (next: ViewMode, id = activeId) => {
    setViewMode(next);
    if (id) place.write("mode", next, id);
  };

  const handleCreate = async (title: string) => {
    try {
      const created = await syllabusApi.createSyllabus({
        title,
        subject: newSubject.trim() || "General",
      });
      setCreateOpen(false);
      lastAutoModeIdRef.current = "";
      await loadList(created.id);
      setActiveId(created.id);
      place.write("item", created.id);
      chooseMode("maintain", created.id);
      setMsg(`Created: ${created.title}`);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleDigitize = async () => {
    if (!activeId || (!file && !localPath.trim())) return;
    try {
      if (file) {
        await syllabusApi.digitizeSyllabusUpload(activeId, file, pageOffset, ocrProfileId);
      } else {
        await syllabusApi.digitizeSyllabusLocal(activeId, localPath.trim(), pageOffset, ocrProfileId);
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

  const handleAnalyzeParts = async () => {
    if (!activeId) return;
    setAnalyzingParts(true);
    try {
      const res = await syllabusApi.analyzeSyllabusParts(activeId, {
        llm_profile_id: useLlmAnalyze ? llmProfileId : "",
        use_llm: useLlmAnalyze,
      });
      setAnalysisWarnings(res.warnings || []);
      setExcludedSections(res.excluded_sections || []);
      await loadDetail(activeId);
      setMsg(`${t("syllabus.part.analyzed")} (${res.parts.length})`);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setAnalyzingParts(false);
    }
  };

  const handleSaveParts = async () => {
    if (!activeId) return;
    setSavingParts(true);
    try {
      await syllabusApi.saveSyllabusParts(activeId, {
        exam_board: metaDraft.exam_board,
        spec_code: metaDraft.spec_code,
        spec_version: metaDraft.spec_version,
        route_rules: metaDraft.route_rules,
        parts: partsDraft.map((p, idx) => ({
          id: p.id.startsWith("tmp-") ? "" : p.id,
          part_code: p.part_code.trim(),
          title: p.title.trim() || p.part_code.trim(),
          paper_codes: p.paper_codes || [],
          requirement: p.requirement,
          option_group: p.option_group || "",
          requires_part_ids: (p.requires_part_ids || []).filter((rid) => !rid.startsWith("tmp-")),
          page_ranges: p.page_ranges || [],
          sort_order: idx,
        })),
      });
      setPartsDirty(false);
      setMsg(t("syllabus.part.saved"));
      await loadDetail(activeId);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSavingParts(false);
    }
  };

  const handleSlice = async () => {
    if (!activeId) return;
    try {
      const res = await syllabusApi.sliceSyllabus(activeId, tocDraft);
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
      await syllabusApi.extractSyllabus(activeId, llmProfileId);
      setMsg(t("syllabus.step3.started"));
      await reloadJobs();
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleExtractPart = async (part: SyllabusPart) => {
    if (!activeId) return;
    try {
      await syllabusApi.extractSyllabusPart(activeId, part.id, llmProfileId);
      setMsg(`${t("syllabus.step3.partStarted")}${part.part_code}`);
      await reloadJobs();
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleSavePoints = async () => {
    if (!activeId) return;
    setSavingPoints(true);
    try {
      await syllabusApi.updateSyllabus(activeId, {
        title: editTitle,
        subject: editSubject,
        points: editPoints,
      });
      setMsg(t("syllabus.library.saved"));
      await loadList(activeId);
      await loadDetail(activeId);
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSavingPoints(false);
    }
  };

  const handlePointDeleted = async (
    result: SyllabusPointDeleteResult,
    mode: "unbind" | "migrate"
  ) => {
    setDeletePointTarget(null);
    const base =
      mode === "migrate"
        ? t("syllabus.pointDelete.doneMigrate")
        : t("syllabus.pointDelete.doneUnbind");
    setMsg(
      `${base} (${t("syllabus.pointDelete.affectedMeta")}: ${result.affected_workspaces}, ${t("syllabus.pointDelete.updatedLinksMeta")}: ${result.updated_links})`
    );
    await loadList(activeId);
    await loadDetail(activeId);
  };

  const handleDelete = async () => {
    if (!activeId) return;
    setConfirmDelete(false);
    try {
      const res = await syllabusApi.deleteSyllabus(activeId);
      lastAutoModeIdRef.current = "";
      await loadList();
      setDetail(null);
      setCoverage(null);
      setRoutes([]);
      setActiveRouteId("");
      setMsg(res.archived_to ? "Syllabus archived." : "Syllabus deleted.");
    } catch (err: unknown) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const switchMdKind = (kind: MdKind) => {
    setMdKind(kind);
    if (activeId) void loadMarkdown(activeId, kind);
  };

  const handleRecomputeStale = useCallback(async () => {
    if (!activeId) return;
    try {
      await syllabusApi.recomputeStaleMappings(activeId, {
        llm_profile_id: defaultMappingProfileId,
      });
      setMsg(t("syllabus.mapping.recomputeStarted"));
      await reloadJobs();
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [activeId, defaultMappingProfileId, reloadJobs, t]);

  const handleUpdateMappingStatus = useCallback(
    async (mappingId: string, status: MappingStatus) => {
      if (!activeId || !mappingId) return;
      setBusyMappingId(mappingId);
      try {
        await syllabusApi.updateSyllabusMappingStatus(activeId, mappingId, { status });
        await loadDetail(activeId, activeRouteId || undefined);
        setMsg(t("syllabus.mapping.statusUpdated"));
      } catch (err) {
        setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
      } finally {
        setBusyMappingId("");
      }
    },
    [activeId, activeRouteId, loadDetail, t]
  );

  const handleRecomputeChapter = useCallback(
    async (workspaceId: string, chapterNo: string) => {
      if (!activeId || !workspaceId || !chapterNo) return;
      try {
        await syllabusApi.runSyllabusMappings(activeId, {
          workspace_ids: [workspaceId],
          mode: "refined",
          chapter_nos_by_workspace: { [workspaceId]: [chapterNo] },
          llm_profile_id: defaultMappingProfileId,
          route_id: activeRouteId,
        });
        setMsg(t("syllabus.mapping.runStarted"));
        await reloadJobs();
      } catch (err) {
        setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
      }
    },
    [activeId, activeRouteId, defaultMappingProfileId, reloadJobs, t]
  );

  const handlePublishOutline = useCallback(async () => {
    if (!activeId) return;
    setPublishingOutline(true);
    try {
      const res = await syllabusApi.publishSyllabusOutline(activeId, {
        route_id: activeRouteId,
        include_unconfirmed: true,
      });
      const warnCount = res.publish?.warnings?.length ?? 0;
      const warnSuffix = warnCount > 0 ? ` (${warnCount} warnings)` : "";
      setMsg(
        `${t("syllabus.mapping.publishDone")} (${res.stats.covered_points}/${res.stats.total_points})${warnSuffix}`
      );
    } catch (err) {
      setMsg(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setPublishingOutline(false);
    }
  }, [activeId, activeRouteId, t]);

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

  const mapData = useMemo(() => {
    if (!detail || !detail.points?.length) return null;
    const route = routes.find((r) => r.id === activeRouteId);
    const loaded = coverage?.syllabus_id === detail.id ? coverage : null;
    return buildSyllabusMap(detail, loaded, route?.part_ids ?? [], t);
  }, [detail, coverage, routes, activeRouteId, t]);
  const map = useSyllabusMapPlace(place, detail?.id ?? "", activeRouteId, mapData);
  const mapLabels = useSyllabusMapLabels();
  const mapShown =
    Boolean(mapData) && viewMode === "browse" && browseTab === "points" && pointsView === "map";
  const outlineShown = mapShown && !showDirectory && !reviewing;
  useRememberedScroll(
    place,
    reviewing || !activeId ? "" : `${activeId}.${viewMode}.${browseTab}`,
    detail?.id === activeId && coverage?.syllabus_id === activeId
  );
  const reviewAll = (pointId?: string) => setReviewing({ everything: true, units: [], routeId: "", pointId });
  const closeReview = () => {
    setReviewing(null);
    if (activeId) void loadDetail(activeId, activeRouteId || undefined);
  };

  const changePointsView = (view: PointsView) => {
    setShowDirectory(false);
    setMapFull(false);
    setPointsView(view);
    try {
      window.localStorage.setItem(POINTS_VIEW_KEY, view);
    } catch {
      // ignore storage errors
    }
  };

  useEffect(() => {
    if (!registerDirectory) return;
    // The page draws the outline, or the points of a review, where the directory would be.
    if (outlineShown || reviewing) {
      registerDirectory(null);
      return;
    }
    registerDirectory({
      moduleType: "syllabus",
      title: t("syllabus.library.title"),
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
      onSelect: (id) => {
        setShowDirectory(false);
        if (id !== activeId) {
          lastAutoModeIdRef.current = "";
        }
        setActiveId(id);
        place.write("item", id);
      },
      onCreateItemClick: () => setCreateOpen((o) => !o),
      createItemTitle: t("syllabus.newBtn"),
      createFormNode: createOpen ? (
        <TitleCreateForm
          placeholder={t("syllabus.titlePlaceholder")}
          onCreate={handleCreate}
          onCancel={() => setCreateOpen(false)}
        />
      ) : null,
      onFoldersChanged: () => void loadList(),
    });
  }, [
    registerDirectory,
    list,
    folders,
    activeId,
    createOpen,
    t,
    loadList,
    outlineShown,
    reviewing,
  ]);

  useEffect(() => {
    return () => {
      registerDirectory?.(null);
    };
  }, [registerDirectory]);

  const parts = detail?.parts || [];
  const multiPart = parts.length > 1;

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
                <span className="field-label" title={t("syllabus.stepB.pageOffset")}>
                  {t("syllabus.stepB.pageOffset")}
                </span>
                <input
                  type="number"
                  value={pageOffset}
                  onChange={(e) => setPageOffset(Number(e.target.value))}
                />
              </label>
              <label className="field" style={{ flex: 1, marginBottom: 0, minWidth: 0 }}>
                <span className="field-label" title={t("syllabus.stepB.ocrModel")}>
                  {t("syllabus.stepB.ocrModel")}
                </span>
                <CustomSelect
                  value={ocrProfileId}
                  options={ocrProfiles.map((o) => ({ value: o.id, label: o.name }))}
                  onChange={(val) => setOcrProfileId(val)}
                />
              </label>
            </div>
            <label className="field">
              <span className="field-label">{t("syllabus.stepA.upload")}</span>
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
                placeholder={t("syllabus.stepA.localPlaceholder")}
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
                {t("syllabus.stepB.startBtn")}
              </button>
            </div>
            <InlineJobProgress jobs={jobs} kinds={["syllabus_digitize", "syllabus_ingest"]} />
          </div>
        ),
      },
      {
        id: "step3",
        render: () => (
          <SyllabusStep3Panel
            detail={detail}
            parts={parts}
            llmProfiles={llmProfiles}
            llmProfileId={llmProfileId}
            jobs={jobs}
            onChangeLlmProfile={setLlmProfileId}
            onExtractAll={handleExtract}
            onExtractPart={handleExtractPart}
          />
        ),
      },
      {
        id: "step2",
        render: () => (
          <SyllabusPartEditorPanel
            hasRawMd={Boolean(detail.has_raw_md)}
            metaDraft={metaDraft}
            partsDraft={partsDraft}
            partsDirty={partsDirty}
            analyzing={analyzingParts}
            saving={savingParts}
            analysisWarnings={analysisWarnings}
            excludedSections={excludedSections}
            tocDraft={tocDraft}
            useLlmAnalyze={useLlmAnalyze}
            llmProfileId={llmProfileId}
            onChangeUseLlm={setUseLlmAnalyze}
            onChangeMeta={(next) => {
              setMetaDraft(next);
              setPartsDirty(true);
            }}
            onChangeParts={(next) => {
              setPartsDraft(next);
              setPartsDirty(true);
            }}
            onAnalyzeParts={handleAnalyzeParts}
            onSaveParts={handleSaveParts}
            onPreviewPage={(p) => setPreviewPage(p)}
            onChangeToc={setTocDraft}
            onSliceLegacy={handleSlice}
          />
        ),
      },
      {
        id: "results",
        render: () => (
          <div className="panel">
            {parts.length > 0 && (
              <SyllabusRouteBar
                routes={routes}
                activeRouteId={activeRouteId}
                validation={coverage?.route_validation ?? detail.route_validation ?? null}
                routeRules={detail.route_rules}
                onSelectRoute={handleSelectRoute}
                onOpenManage={() => setRouteModalOpen(true)}
              />
            )}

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
              <SyllabusPointsEditor
                editTitle={editTitle}
                editSubject={editSubject}
                editPoints={editPoints}
                parts={parts}
                saving={savingPoints}
                onChangeTitle={setEditTitle}
                onChangeSubject={setEditSubject}
                onChangePoints={setEditPoints}
                onSave={handleSavePoints}
                onRequestDeleteExisting={(pt) => setDeletePointTarget(pt)}
              />
            )}

            {resultTab === "coverage" && coverage && (
              <>
                <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    <span className="muted">{t("syllabus.library.books")}:</span>
                    {coverage.books.length === 0 ? (
                      <span className="muted">{t("syllabus.library.noBooks")}</span>
                    ) : (
                      coverage.books.map((b) => (
                        <span key={b.id} className="badge">
                          {b.title}
                        </span>
                      ))
                    )}
                  </div>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      disabled={publishingOutline}
                      onClick={() => void handlePublishOutline()}
                    >
                      {publishingOutline
                        ? t("syllabus.mapping.publishing")
                        : t("syllabus.mapping.publishOutlineBtn")}
                    </button>
                  </div>
                </div>
                <CoverageProgress
                  total={coverage.total}
                  covered={coverage.covered}
                  refined={coverage.refined}
                />
                <InlineJobProgress jobs={jobs} kinds={["syllabus_mapping", "syllabus_mapping_stale"]} />
                {(coverage.stale_count ?? 0) > 0 && (
                  <div className="syl-stale-banner" style={{ marginTop: 10 }}>
                    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                      <span className="badge syl-badge-stale">
                        {t("syllabus.mapping.status.stale")} · {coverage.stale_count}
                      </span>
                      <span>
                        {coverage.stale_count} {t("syllabus.mapping.staleBanner")}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="syl-range-btn"
                      onClick={() => void handleRecomputeStale()}
                    >
                      {t("syllabus.mapping.recomputeStaleBtn")}
                    </button>
                  </div>
                )}
                <div className="panel-header-bar" style={{ marginTop: 10, marginBottom: coverageTableCollapsed ? 0 : 12 }}>
                  <CollapseHeading
                    collapsed={coverageTableCollapsed}
                    title={t("syllabus.library.tab.coverage")}
                    onToggle={() => setCoverageTableCollapsed((v) => !v)}
                  />
                </div>
                {!coverageTableCollapsed && (
                  <SyllabusCoverageEvidenceTable
                    points={coverage.points}
                    multiPart={multiPart}
                    busyMappingId={busyMappingId}
                    onUpdateStatus={(mid, st) => void handleUpdateMappingStatus(mid, st)}
                    onRecomputeChapter={(wsId, ch) => void handleRecomputeChapter(wsId, ch)}
                    onOpenSource={openSource}
                  />
                )}
              </>
            )}
          </div>
        ),
      },
    ];
  }, [
    detail,
    parts,
    multiPart,
    pageOffset,
    ocrProfileId,
    ocrProfiles,
    fileKey,
    file,
    localPath,
    jobs,
    llmProfileId,
    llmProfiles,
    metaDraft,
    partsDraft,
    partsDirty,
    analyzingParts,
    savingParts,
    analysisWarnings,
    excludedSections,
    tocDraft,
    useLlmAnalyze,
    routes,
    activeRouteId,
    resultTab,
    mdKind,
    mdContent,
    editTitle,
    editSubject,
    editPoints,
    savingPoints,
    coverage,
    coverageTableCollapsed,
    busyMappingId,
    publishingOutline,
    handleSelectRoute,
    handleRecomputeStale,
    handleUpdateMappingStatus,
    handleRecomputeChapter,
    handlePublishOutline,
    t,
  ]);

  if (reviewing && detail) {
    return (
      <SyllabusReviewView
        key={detail.id}
        syllabusId={detail.id}
        title={detail.title}
        selection={reviewing}
        settings={settings}
        onUpdateSettings={onUpdateSettings}
        onClose={closeReview}
      />
    );
  }

  return (
    <>
    {outlineShown && detail && mapData && map.place && (
      <ItemOutline
        key={detail.id}
        items={mapData.items}
        centerId={map.place.center}
        previousId={map.previousId}
        labels={mapLabels}
        storageKey={SYLLABUS_STORAGE_KEY}
        onEnter={map.enter}
        header={
          <button type="button" className="syl-all-btn" onClick={() => setShowDirectory(true)}>
            {t("syllabus.map.allSyllabi")}
          </button>
        }
        collapsed={settings.directorySidebarCollapsed}
        width={settings.sidebarWidth}
        hoverExpand={settings.directorySidebarHoverExpand}
        onToggleCollapsed={() =>
          onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })
        }
        onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
      />
    )}
    <div
      className={`workbench-main ${mapShown ? "syl-map-page" : ""} ${
        mapShown && mapFull ? "syl-map-full" : ""
      }`}
    >
      <SyllabusHeaderBar
        detail={detail}
        mode={viewMode}
        jobs={jobs}
        msg={msg}
        onToggleMode={() => chooseMode(viewMode === "browse" ? "maintain" : "browse")}
        onRefresh={() => {
          if (activeId) void loadDetail(activeId, activeRouteId || undefined);
        }}
        onRenameClick={() => setRenameOpen(true)}
        onViewLogsClick={() => setLogsModalOpen(true)}
        onResetLayout={() => {
          resetSnapBoardLayout("syllabus");
          setResetSignal((n) => n + 1);
        }}
        onDeleteClick={() => setConfirmDelete(true)}
        onEnterMaintain={() => chooseMode("maintain")}
        moduleActions={
          <ModuleSettingsButton
            title={t("syllabus.settings.title")}
            panel={SyllabusSettingsPanel}
            settings={settings}
            onUpdateSettings={onUpdateSettings}
          />
        }
        extraActions={
          detail &&
          (detail.points?.length ?? 0) > 0 && (
            <>
              <MapFromButton module="syllabus" isTabVisible={isTabVisible} onClick={() => setPicking("open")} />
              <button type="button" onClick={() => reviewAll()}>
                {rt("reviewExisting")}
              </button>
            </>
          )
        }
      />

      {!detail ? (
        <div className="panel muted">{t("syllabus.selectPrompt")}</div>
      ) : viewMode === "browse" ? (
        <SyllabusBrowseView
          detail={detail}
          coverage={coverage}
          routes={routes}
          activeRouteId={activeRouteId}
          mdKind={mdKind}
          mdContent={mdContent}
          jobs={jobs}
          tab={browseTab}
          onChangeTab={(tab) => {
            setShowDirectory(false);
            setBrowseTab(tab);
          }}
          pointsView={pointsView}
          onChangePointsView={changePointsView}
          renderMap={
            mapData
              ? (viewSwitch) => (
                  <SyllabusMapView
                    syllabusId={detail.id}
                    data={mapData}
                    viewSwitch={viewSwitch}
                    full={mapFull}
                    onToggleFull={() => setMapFull((v) => !v)}
                    map={map}
                    busyMappingId={busyMappingId}
                    onPreviewPage={setPreviewPage}
                    onUpdateMappingStatus={(mid, st) => void handleUpdateMappingStatus(mid, st)}
                    onRecomputeChapter={(wsId, ch) => void handleRecomputeChapter(wsId, ch)}
                    onOpenSource={openSource}
                    onReview={reviewAll}
                  />
                )
              : undefined
          }
          busyMappingId={busyMappingId}
          publishingOutline={publishingOutline}
          onSelectRoute={handleSelectRoute}
          onOpenRouteManager={() => setRouteModalOpen(true)}
          onSwitchMdKind={switchMdKind}
          onRecomputeStale={() => void handleRecomputeStale()}
          onPublishOutline={() => void handlePublishOutline()}
          onUpdateMappingStatus={(mid, st) => void handleUpdateMappingStatus(mid, st)}
          onRecomputeChapter={(wsId, ch) => void handleRecomputeChapter(wsId, ch)}
          onOpenSource={openSource}
        />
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
        title={t("syllabus.library.deleteConfirmTitle")}
        message={t("syllabus.library.deleteConfirmMsg")}
        detail={detail?.title}
        confirmLabel={t("common.delete")}
        cancelLabel={t("common.cancel")}
        danger
        onConfirm={handleDelete}
        onCancel={() => setConfirmDelete(false)}
      />

      {detail && (
        <>
          <SyllabusRouteManagerModal
            open={routeModalOpen}
            syllabusId={detail.id}
            parts={parts}
            routes={routes}
            routeRules={detail.route_rules}
            onClose={() => setRouteModalOpen(false)}
            onChanged={(nextActiveId, nextMsg) => {
              if (nextMsg) setMsg(nextMsg);
              void loadDetail(detail.id, nextActiveId);
            }}
          />

          <SyllabusPagePreviewModal
            open={previewPage !== null}
            syllabusId={detail.id}
            initialPdfPage={previewPage ?? 1}
            onClose={() => setPreviewPage(null)}
          />

          <SyllabusPointDeleteModal
            open={deletePointTarget !== null}
            syllabusId={detail.id}
            point={deletePointTarget}
            allPoints={editPoints}
            multiPart={multiPart}
            onClose={() => setDeletePointTarget(null)}
            onDeleted={handlePointDeleted}
          />

          <RenameModal
            open={renameOpen}
            title={t("syllabus.rename.title")}
            currentName={detail.title}
            onCancel={() => setRenameOpen(false)}
            onConfirm={async (nextName) => {
              await syllabusApi.updateSyllabus(detail.id, {
                title: nextName,
                subject: detail.subject,
                points: detail.points,
              });
              setRenameOpen(false);
              await loadList(detail.id);
              await loadDetail(detail.id, activeRouteId || undefined);
              setMsg(t("syllabus.rename.done"));
            }}
          />

          <SyllabusLogsModal
            open={logsModalOpen}
            jobs={jobs}
            parts={parts}
            onClose={() => setLogsModalOpen(false)}
          />

          {picking && (
            <SyllabusMappingStart
              syllabusId={detail.id}
              title={detail.title}
              routeId={activeRouteId}
              routeName={routes.find((r) => r.id === activeRouteId)?.name}
              start={picking === "open" ? null : picking}
              isTabVisible={isTabVisible}
              llmProfiles={llmProfiles}
              defaultProfileId={defaultMappingProfileId}
              onClose={() => setPicking(null)}
              onOpen={(selection) => {
                setPicking(null);
                setReviewing(selection);
                void reloadJobs();
              }}
            />
          )}
        </>
      )}
    </div>
    </>
  );
};
