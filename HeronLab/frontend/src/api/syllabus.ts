import { req, jsonBody } from "./client";
import type { JobRecord } from "./global";
import type { ItemHome, RunItem } from "./knowledge";
import type { MaterialUnitRef, PageImageData } from "./textbook";

export interface SyllabusBookRef {
  id: string;
  title: string;
  slug: string;
}

export interface SyllabusPageRange {
  start_pdf_page: number;
  end_pdf_page: number;
  role: "content" | "glossary" | "reference";
}

export interface SyllabusPart {
  id: string;
  syllabus_id?: string;
  part_code: string;
  title: string;
  paper_codes: string[];
  requirement: "compulsory" | "optional" | "shared_meta";
  option_group: string;
  requires_part_ids: string[];
  page_ranges: SyllabusPageRange[];
  sort_order?: number;
  extract_status?: "pending" | "running" | "done" | "failed" | string;
  extract_warnings?: string[];
  preview_text?: string;
}

export interface SyllabusRouteRules {
  min_optional?: number;
  max_recommended_optional?: number | null;
  recommended_optional?: number | null;
  max_optional?: number | null;
  allow_extra_optional?: boolean;
  allow_extra?: boolean;
  [key: string]: unknown;
}

export interface SyllabusRouteValidationWarning {
  code: string;
  severity: "warning" | "info" | string;
  message: string;
  part_id?: string;
  part_code?: string;
  requires_part_id?: string;
  requires_part_code?: string;
  optional_count?: number;
  min_optional?: number;
  max_recommended_optional?: number;
  allow_extra_optional?: boolean;
}

export interface SyllabusRouteValidation {
  valid: boolean;
  warnings: SyllabusRouteValidationWarning[];
  selected_part_ids: string[];
  missing_compulsory: string[];
  missing_prerequisites: Array<{
    part_id: string;
    part_code: string;
    requires_part_id: string;
    requires_part_code: string;
  }>;
  optional_count: number;
  is_over_selected: boolean;
  allow_extra_optional: boolean;
}

export interface SyllabusRoute {
  id: string;
  syllabus_id?: string;
  name: string;
  part_ids: string[];
  is_active: boolean;
  validation?: SyllabusRouteValidation;
}

export interface SyllabusMeta {
  exam_board: string;
  spec_code: string;
  spec_version: string;
  route_rules: SyllabusRouteRules;
  schema_version: number;
}

export interface SyllabusAnalyzePartsResponse {
  syllabus_id: string;
  meta: SyllabusMeta;
  parts: SyllabusPart[];
  routes: SyllabusRoute[];
  excluded_sections: Array<Record<string, unknown> | string>;
  warnings: string[];
}

export interface SyllabusPartsResponse {
  syllabus_id: string;
  meta: SyllabusMeta;
  parts: SyllabusPart[];
}

export interface SyllabusPagePreview {
  pdf_page: number;
  exists: boolean;
  text: string;
}

export interface SyllabusPointReferenceWorkspace {
  workspace_id: string;
  title: string;
  mapping_chapter_count: number;
  kp_link_count: number;
  chapter_titles: string[];
}

export interface SyllabusPointReferences {
  syllabus_id: string;
  point_id: string;
  part_id: string;
  part_code: string;
  code: string;
  title: string;
  total_references: number;
  workspaces: SyllabusPointReferenceWorkspace[];
}

export interface SyllabusPointDeleteResult {
  deleted: boolean;
  mode: string;
  point_id: string;
  target_point_id: string;
  affected_workspaces: number;
  updated_links: number;
}

export interface SyllabusPoint {
  point_id?: string;
  part_id?: string;
  part_code?: string;
  topic_code?: string;
  topic_title?: string;
  code: string;
  parent_code?: string;
  title: string;
  description?: string;
  guidance?: string;
  pdf_pages?: number[];
}

export interface SyllabusSection {
  section_no: string;
  title: string;
  start_page: number;
  end_page: number;
  is_exam_content: boolean;
  reason?: string;
  section_md_rel?: string;
  page_count?: number;
  char_count?: number;
}

export interface SyllabusSummary {
  id: string;
  title: string;
  subject: string;
  source_file: string;
  status: "pending" | "ocr_done" | "sliced" | "done" | "ready" | "failed";
  point_count: number;
  books: SyllabusBookRef[];
  folder_id?: string;
  sort_order?: number;
  updated_at: string;
  schema_version?: number;
  exam_board?: string;
  spec_code?: string;
  spec_version?: string;
}

export interface SyllabusDetail extends SyllabusSummary {
  points: SyllabusPoint[];
  schema_version?: number;
  exam_board?: string;
  spec_code?: string;
  spec_version?: string;
  route_rules?: SyllabusRouteRules;
  parts?: SyllabusPart[];
  routes?: SyllabusRoute[];
  active_route?: SyllabusRoute | null;
  active_route_id?: string;
  route_validation?: SyllabusRouteValidation | null;
  has_raw_md?: boolean;
  has_toc_md?: boolean;
  has_points_md?: boolean;
  toc?: SyllabusSection[];
}

export type MappingStatus = "suggested" | "confirmed" | "stale" | "rejected";

export type MappingRole = "primary" | "secondary" | "example" | "prerequisite";

export type MappingMatchLevel = "coarse" | "refined" | "direct";

export interface MappingStatusCounts {
  suggested: number;
  confirmed: number;
  stale: number;
  rejected: number;
}

export interface CoverageHit {
  mapping_id?: string;
  workspace_id: string;
  book_title: string;
  slug: string;
  chapter_no?: string;
  source_type?: string;
  source_id?: string;
  source_version?: string;
  match_level?: MappingMatchLevel;
  level: "refined" | "coarse" | "direct";
  role?: MappingRole;
  status?: MappingStatus;
  evidence?: Record<string, any>;
  chapters: string[];
  kp_count: number;
}

export interface SyllabusCoveragePoint extends SyllabusPoint {
  status: "refined" | "coarse" | "uncovered";
  covered_by: CoverageHit[];
  books_evidence?: CoverageHit[];
  stale_count?: number;
  status_counts?: MappingStatusCounts;
}

export interface SyllabusCoveragePart {
  id: string;
  part_code: string;
  title: string;
  paper_codes: string[];
  requirement: string;
  option_group: string;
  extract_status: string;
  total: number;
  covered: number;
  refined: number;
  coarse: number;
  uncovered: number;
  stale_count?: number;
  status_counts?: MappingStatusCounts;
  points: SyllabusCoveragePoint[];
}

export interface SyllabusCoverage {
  syllabus_id: string;
  books: SyllabusBookRef[];
  total: number;
  covered: number;
  refined: number;
  coarse?: number;
  uncovered: number;
  stale_count?: number;
  status_counts?: MappingStatusCounts;
  route_id?: string;
  route_name?: string;
  route_validation?: SyllabusRouteValidation | null;
  parts?: SyllabusCoveragePart[];
  points: SyllabusCoveragePoint[];
}

export interface SyllabusReviewTarget {
  id: string;
  title: string;
  parent: string;
  /** The part and topic it is under. */
  group: string;
}

export interface SyllabusReview {
  id: string;
  syllabus_id: string;
  everything: boolean;
  books: string[];
  targets: SyllabusReviewTarget[];
  items: RunItem[];
  assignments: Record<string, ItemHome>;
  /** How much of what waits is certain enough to be confirmed by the rule. */
  by_rule: number;
  /** After approving: the items left out because their material is gone. */
  skipped?: number;
}

export interface SyllabusMappingSummary {
  total: number;
  pending: number;
  stale: number;
  units: (MaterialUnitRef & {
    mapped: number;
    pending: number;
    stale: number;
    /** A model has been asked about it, for the route given. */
    asked: boolean;
  })[];
}

export interface SyllabusMappingItem {
  id: string;
  source_type: string;
  source_workspace_id: string;
  source_id: string;
  source_version: string;
  source_chapter_no: string;
  target_type: string;
  target_scope_id: string;
  target_id: string;
  match_level: MappingMatchLevel;
  role: MappingRole;
  status: MappingStatus;
  evidence: Record<string, any>;
  created_at: string;
  updated_at: string;
  book_title?: string;
  part_code?: string;
  point_code?: string;
  point_title?: string;
}

export interface SyllabusMappingListResponse {
  syllabus_id: string;
  total: number;
  stale_count: number;
  items: SyllabusMappingItem[];
}

export interface SyllabusPublishOutlineResult {
  syllabus_id: string;
  output_path: string;
  manifest_path: string;
  manifest: Record<string, any>;
  stats: {
    total_points: number;
    covered_points: number;
    refined_points: number;
    coarse_points: number;
    uncovered_points: number;
    mapping_count: number;
    route_id: string;
    route_name: string;
  };
  publish: {
    published?: number;
    skipped?: number;
    warnings?: string[];
    vault_path?: string;
    [key: string]: any;
  };
}

export interface SyllabusToolSettings {
  default_ocr_profile_id: string;
  extract_profile_id: string;
  mapping_profile_id: string;
  /** Whether certain mappings are confirmed without the user. */
  auto_confirm: "on" | "off";
}

export const syllabusApi = {
  getSyllabusSettings: () => req<SyllabusToolSettings>("/api/modules/syllabus/settings"),
  updateSyllabusSettings: (body: Partial<SyllabusToolSettings>) =>
    req<SyllabusToolSettings>("/api/modules/syllabus/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listSyllabi: () => req<SyllabusSummary[]>("/api/modules/syllabus"),
  createSyllabus: (body: { title: string; subject: string }) =>
    req<SyllabusDetail>("/api/modules/syllabus", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getSyllabus: (id: string) => req<SyllabusDetail>(`/api/modules/syllabus/${id}`),
  digitizeSyllabusUpload: (id: string, file: File, pageOffset: number, ocrProfileId: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("page_offset", String(pageOffset));
    fd.append("ocr_profile_id", ocrProfileId);
    return req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      `/api/modules/syllabus/${id}/digitize-upload`,
      { method: "POST", body: fd }
    );
  },
  digitizeSyllabusLocal: (id: string, filePath: string, pageOffset: number, ocrProfileId: string) =>
    req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      `/api/modules/syllabus/${id}/digitize-local`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_path: filePath, page_offset: pageOffset, ocr_profile_id: ocrProfileId }),
      }
    ),
  sliceSyllabus: (id: string, sections: SyllabusSection[]) =>
    req<{ sections: SyllabusSection[]; exam_section_count: number }>(
      `/api/modules/syllabus/${id}/slice`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sections }),
      }
    ),
  extractSyllabus: (id: string, llmProfileId: string) =>
    req<JobRecord>(`/api/modules/syllabus/${id}/extract`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ llm_profile_id: llmProfileId }),
    }),
  getSyllabusMarkdown: (id: string, kind: "points" | "raw" | "toc" = "points") =>
    req<{ kind: string; exists: boolean; markdown: string }>(
      `/api/modules/syllabus/${id}/markdown?kind=${encodeURIComponent(kind)}`
    ),
  updateSyllabus: (id: string, body: { title: string; subject: string; points: SyllabusPoint[] }) =>
    req<SyllabusDetail>(`/api/modules/syllabus/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteSyllabus: (id: string) =>
    req<{ deleted: boolean; archived_to?: string }>(`/api/modules/syllabus/${id}`, {
      method: "DELETE",
    }),
  analyzeSyllabusParts: (id: string, body: { llm_profile_id?: string; use_llm?: boolean } = {}) =>
    req<SyllabusAnalyzePartsResponse>(`/api/modules/syllabus/${id}/analyze-parts`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ llm_profile_id: body.llm_profile_id ?? "", use_llm: body.use_llm ?? true }),
    }),
  getSyllabusParts: (id: string) =>
    req<SyllabusPartsResponse>(`/api/modules/syllabus/${id}/parts`),
  saveSyllabusParts: (
    id: string,
    body: {
      exam_board?: string;
      spec_code?: string;
      spec_version?: string;
      route_rules?: SyllabusRouteRules;
      parts: Array<{
        id?: string;
        part_code: string;
        title: string;
        paper_codes: string[];
        requirement: "compulsory" | "optional" | "shared_meta";
        option_group: string;
        requires_part_ids: string[];
        page_ranges: SyllabusPageRange[];
        sort_order: number;
      }>;
    }
  ) =>
    req<SyllabusPartsResponse>(`/api/modules/syllabus/${id}/parts`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        exam_board: body.exam_board ?? "",
        spec_code: body.spec_code ?? "",
        spec_version: body.spec_version ?? "",
        route_rules: body.route_rules ?? {},
        parts: body.parts,
      }),
    }),
  extractSyllabusPart: (id: string, partId: string, llmProfileId = "") =>
    req<JobRecord>(
      `/api/modules/syllabus/${id}/parts/${encodeURIComponent(partId)}/extract`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm_profile_id: llmProfileId }),
      }
    ),
  getSyllabusPagePreview: (id: string, pdfPage: number, maxChars = 1200) =>
    req<SyllabusPagePreview>(
      `/api/modules/syllabus/${id}/page-preview?pdf_page=${encodeURIComponent(String(pdfPage))}&max_chars=${encodeURIComponent(String(maxChars))}`
    ),
  getSyllabusPdfPage: (id: string, page: number, find = "") =>
    req<PageImageData>(
      `/api/modules/syllabus/${id}/pdf-page?page=${encodeURIComponent(String(page))}${
        find ? `&find=${encodeURIComponent(find)}` : ""
      }`
    ),
  listSyllabusRoutes: (id: string) =>
    req<{ syllabus_id: string; active_route_id: string; routes: SyllabusRoute[] }>(
      `/api/modules/syllabus/${id}/routes`
    ),
  createSyllabusRoute: (
    id: string,
    body: { name: string; part_ids: string[]; is_active?: boolean }
  ) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: body.name,
          part_ids: body.part_ids,
          is_active: body.is_active ?? false,
        }),
      }
    ),
  updateSyllabusRoute: (
    id: string,
    routeId: string,
    body: { name: string; part_ids: string[]; is_active?: boolean }
  ) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: body.name,
          part_ids: body.part_ids,
          is_active: body.is_active ?? false,
        }),
      }
    ),
  deleteSyllabusRoute: (id: string, routeId: string) =>
    req<{ deleted: boolean; route_id: string }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}`,
      { method: "DELETE" }
    ),
  activateSyllabusRoute: (id: string, routeId: string) =>
    req<{ route: SyllabusRoute; validation: SyllabusRouteValidation }>(
      `/api/modules/syllabus/${id}/routes/${encodeURIComponent(routeId)}/activate`,
      { method: "POST" }
    ),
  getSyllabusPointReferences: (id: string, pointId: string) =>
    req<SyllabusPointReferences>(
      `/api/modules/syllabus/${id}/points/${encodeURIComponent(pointId)}/references`
    ),
  deleteSyllabusPoint: (
    id: string,
    pointId: string,
    body: { mode: "unbind" | "migrate"; target_point_id?: string }
  ) =>
    req<SyllabusPointDeleteResult>(
      `/api/modules/syllabus/${id}/points/${encodeURIComponent(pointId)}`,
      {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  syllabusCoverage: (id: string, routeId?: string) =>
    req<SyllabusCoverage>(
      routeId
        ? `/api/modules/syllabus/${id}/coverage?route_id=${encodeURIComponent(routeId)}`
        : `/api/modules/syllabus/${id}/coverage`
    ),
  getSyllabusMappingSummary: (id: string, routeId = "") =>
    req<SyllabusMappingSummary>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/summary?route_id=${encodeURIComponent(routeId)}`
    ),
  openSyllabusReview: (id: string, body: { units: MaterialUnitRef[]; everything: boolean; route_id: string }) =>
    req<SyllabusReview>(`/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review`, jsonBody("POST", body)),
  getSyllabusReview: (id: string) =>
    req<SyllabusReview>(`/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review`),
  changeSyllabusHomes: (
    id: string,
    body: { action: string; numbers: number[]; cids?: string[]; cid?: string }
  ) =>
    req<SyllabusReview>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review/homes`,
      jsonBody("POST", body)
    ),
  confirmSyllabusByRule: (id: string) =>
    req<SyllabusReview>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mapping/review/confirm-by-rule`,
      { method: "POST" }
    ),
  listSyllabusMappings: (
    id: string,
    params?: {
      workspace_id?: string;
      point_id?: string;
      status?: MappingStatus | "";
      match_level?: MappingMatchLevel | "";
      route_id?: string;
    }
  ) => {
    const qs = new URLSearchParams();
    if (params?.workspace_id) qs.set("workspace_id", params.workspace_id);
    if (params?.point_id) qs.set("point_id", params.point_id);
    if (params?.status) qs.set("status", params.status);
    if (params?.match_level) qs.set("match_level", params.match_level);
    if (params?.route_id) qs.set("route_id", params.route_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return req<SyllabusMappingListResponse>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings${suffix}`
    );
  },
  runSyllabusMappings: (
    id: string,
    body: {
      workspace_ids: string[];
      mode: "coarse" | "refined" | "both" | "stale_only";
      chapter_nos_by_workspace?: Record<string, string[]>;
      llm_profile_id?: string;
      route_id?: string;
    } | {
      /** Only what has not been asked about is, unless `remap`. */
      units: MaterialUnitRef[];
      remap: boolean;
      llm_profile_id: string;
      route_id: string;
    }
  ) =>
    req<JobRecord>(`/api/modules/syllabus/${encodeURIComponent(id)}/mappings/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  recomputeStaleMappings: (
    id: string,
    body?: { workspace_ids?: string[]; llm_profile_id?: string }
  ) =>
    req<JobRecord>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings/recompute-stale`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workspace_ids: body?.workspace_ids ?? [],
          llm_profile_id: body?.llm_profile_id ?? "",
        }),
      }
    ),
  updateSyllabusMappingStatus: (
    id: string,
    mappingId: string,
    body: { status: MappingStatus; role?: MappingRole }
  ) =>
    req<SyllabusMappingItem>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/mappings/${encodeURIComponent(mappingId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  publishSyllabusOutline: (
    id: string,
    body?: {
      route_id?: string;
      workspace_ids?: string[];
      include_unconfirmed?: boolean;
    }
  ) =>
    req<SyllabusPublishOutlineResult>(
      `/api/modules/syllabus/${encodeURIComponent(id)}/publish-outline`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          route_id: body?.route_id ?? "",
          workspace_ids: body?.workspace_ids ?? [],
          include_unconfirmed: body?.include_unconfirmed ?? true,
        }),
      }
    ),
  createSyllabusFromFile: (
    file: File,
    opts: { title: string; subject: string; ocrProfileId: string; bindWorkspaceId: string }
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", opts.title);
    fd.append("subject", opts.subject);
    fd.append("ocr_profile_id", opts.ocrProfileId);
    fd.append("bind_workspace_id", opts.bindWorkspaceId);
    return req<{ syllabus: SyllabusSummary; job: JobRecord }>(
      "/api/modules/syllabus/upload",
      { method: "POST", body: fd }
    );
  },
  createSyllabusFromPath: (opts: {
    filePath: string;
    title: string;
    subject: string;
    ocrProfileId: string;
    bindWorkspaceId: string;
  }) =>
    req<{ syllabus: SyllabusSummary; job: JobRecord }>("/api/modules/syllabus/import-local", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_path: opts.filePath,
        title: opts.title,
        subject: opts.subject,
        ocr_profile_id: opts.ocrProfileId,
        bind_workspace_id: opts.bindWorkspaceId,
      }),
    }),
};
