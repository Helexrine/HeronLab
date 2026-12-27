import { req, jsonBody } from "./client";
import type { DoubtDecision, TextDoubt } from "../components/framework/TextDoubtList";
import type { JobRecord } from "./global";
import type { RunItem } from "./knowledge";

export interface ChapterVersionActivateResult {
  chapter_no: string;
  active_version: number;
  source_version: string;
  kp_count: number;
  stale_mappings_count: number;
  info: Record<string, any>;
}

export interface WorkspaceReferenceItem {
  target_type: string;
  target_scope_id: string;
  target_title: string;
  target_subject: string;
  total_mappings: number;
  distinct_targets: number;
  chapters: string[];
  status_counts: {
    suggested: number;
    confirmed: number;
    stale: number;
    rejected: number;
  };
  match_level_counts: {
    coarse: number;
    refined: number;
    direct: number;
  };
  stale_count: number;
  latest_updated_at: string;
}

export interface WorkspaceReferencesSummary {
  source_workspace_id: string;
  total_mappings: number;
  stale_count: number;
  reference_count: number;
  references: WorkspaceReferenceItem[];
}

export interface MaterialItemDetail {
  module: string;
  version: string;
  page: number;
  chapter_no: string;
  title: string;
  container_title: string;
  sections: { key: "core" | "derivation" | "formulas" | "pitfalls"; markdown: string }[];
}

export interface TextbookToolSettings {
  ocr_provider: "mineru_local" | "vlm_api" | "manual_import";
  default_ocr_profile_id: string;
  mineru_exe: string;
  mineru_host: string;
  mineru_port: number;
  mineru_tier: string;
  mineru_ocr_mode: string;
  vlm_profile_id: string;
  vlm_dpi: number;
  toc_profile_id: string;
  chapter_profile_id: string;
  chapter_concurrency: number;
  mapping_profile_id: string;
  default_preset_id: string;
  item_profile_id: string;
  item_prompt: string;
}

export interface ExtractionPreset {
  id: string;
  name: string;
  description: string;
  require_glossary: boolean;
  require_derivation: boolean;
  require_formula_examples: boolean;
  system_prompt: string;
  extra_instructions: string;
}

export interface BookSection {
  key: string;
  code: string;
  title: string;
  level: number;
  page_start: number;
  page_end: number;
  has_text: boolean;
  item_count: number;
  pending: number;
}

export interface MaterialItem {
  id: string;
  kind: string;
  text: string;
  page: number;
  flagged: boolean;
}

export interface Correction extends TextDoubt {
  page: number;
}

export interface SectionItems {
  key: string;
  code: string;
  title: string;
  page_start: number;
  page_end: number;
  items: MaterialItem[];
  corrections: Correction[];
}

export interface PageImageData {
  page: number;
  page_count?: number;
  image: string;
  boxes: [number, number, number, number][];
}

/** A kind of material and the module that offers it. */

export interface MaterialKind {
  module: string;
  kind: string;
}

export interface MaterialSource extends MaterialKind {
  can_prepare: boolean;
  has_settings: boolean;
  /** Wording as [Chinese, English]; empty strings if the source has none. */
  label: [string, string];
  unavailable_label: [string, string];
  hint: [string, string];
}

/** What holds the material, such as a book. */

export interface MaterialContainer {
  id: string;
  title: string;
  /** Empty for none. */
  folder_id: string;
}

/** A row of a container's contents; with an empty `key` it is only a heading. */

export interface MaterialUnit {
  key: string;
  label: string;
  page: number;
  state: "ready" | "not_prepared" | "unavailable";
  item_count: number;
  pending: number;
  children: MaterialUnit[];
}

/** A chosen unit; `workspace_id` is its container. */

export interface MaterialUnitRef extends MaterialKind {
  workspace_id: string;
  key: string;
}

export interface MaterialSettings {
  model: string;
  prompt: string;
  default_prompt: string;
}

const TEXTBOOK_WS = "/api/modules/textbook/workspaces";
const MATERIALS_API = "/api/materials";
const materialUrl = (source: MaterialKind) =>
  `${MATERIALS_API}/${encodeURIComponent(source.module)}/${encodeURIComponent(source.kind)}`;
const sectionUrl = (ws: string, key: string) =>
  `${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections/${encodeURIComponent(key)}`;

export const textbookApi = {
  listSections: (ws: string) => req<BookSection[]>(`${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections`),
  extractSections: (ws: string, keys: string[]) =>
    req<JobRecord>(`${TEXTBOOK_WS}/${encodeURIComponent(ws)}/sections/extract`, jsonBody("POST", { keys })),
  getSectionItems: (ws: string, key: string) => req<SectionItems>(`${sectionUrl(ws, key)}/items`),
  decideCorrection: (ws: string, key: string, id: string, decision: DoubtDecision, custom = "") =>
    req<SectionItems>(
      `${sectionUrl(ws, key)}/corrections/${encodeURIComponent(id)}`,
      jsonBody("POST", { decision, custom })
    ),
  decideCorrections: (ws: string, key: string, ids: string[], decision: "accept" | "keep" | "") =>
    req<SectionItems>(`${sectionUrl(ws, key)}/decide-corrections`, jsonBody("POST", { ids, decision })),
  acceptConfident: (ws: string, key: string) =>
    req<SectionItems>(`${sectionUrl(ws, key)}/accept-confident`, { method: "POST" }),
  getDefaultItemPrompt: () => req<{ default: string }>("/api/modules/textbook/item-prompt"),
  listMaterialSources: () => req<MaterialSource[]>(`${MATERIALS_API}/sources`),
  listMaterialContainers: (source: MaterialKind) =>
    req<{ groups: { id: string; name: string }[]; containers: MaterialContainer[] }>(
      `${materialUrl(source)}/containers`
    ),
  listMaterialUnits: (source: MaterialKind, container: string) =>
    req<MaterialUnit[]>(`${materialUrl(source)}/containers/${encodeURIComponent(container)}/units`),
  prepareMaterial: (source: MaterialKind, container: string, keys: string[]) =>
    req<JobRecord>(
      `${materialUrl(source)}/containers/${encodeURIComponent(container)}/prepare`,
      jsonBody("POST", { keys })
    ),
  decideMaterialDoubt: (item: RunItem, doubtId: string, decision: string, custom = "") =>
    req<{ ok: boolean }>(
      `${materialUrl(item.source)}/containers/${encodeURIComponent(item.workspace_id)}/units/${encodeURIComponent(item.key)}/doubts/${encodeURIComponent(doubtId)}`,
      jsonBody("POST", { decision, custom })
    ),
  getMaterialPage: (container: string, page: number, find = "") =>
    req<PageImageData>(
      `${MATERIALS_API}/containers/${encodeURIComponent(container)}/pages/${page}/image?find=${encodeURIComponent(find)}`
    ),
  getMaterialSettings: (source: MaterialKind) => req<MaterialSettings>(`${materialUrl(source)}/settings`),
  saveMaterialSettings: (source: MaterialKind, values: { model: string; prompt: string }) =>
    req<MaterialSettings>(`${materialUrl(source)}/settings`, jsonBody("PUT", values)),
  getTextbookSettings: () => req<TextbookToolSettings>("/api/modules/textbook/settings"),
  updateTextbookSettings: (patch: Partial<TextbookToolSettings>) =>
    req<TextbookToolSettings>("/api/modules/textbook/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  listPresets: () => req<ExtractionPreset[]>("/api/modules/textbook/presets"),
  savePreset: (preset: ExtractionPreset) =>
    req<ExtractionPreset>("/api/modules/textbook/presets", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preset),
    }),
  listWorkspaces: () => req<any[]>("/api/modules/textbook/workspaces"),
  createWorkspace: (body: { title: string; subject: string; slug?: string }) =>
    req<any>("/api/modules/textbook/workspaces", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getWorkspace: (id: string) => req<any>(`/api/modules/textbook/workspaces/${id}`),
  uploadBook: (id: string, file: File, pageOffset: number, ocrProfileId: string, onDemand = false) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("page_offset", String(pageOffset));
    fd.append("ocr_profile_id", ocrProfileId);
    fd.append("on_demand", String(onDemand));
    return req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/upload`, {
      method: "POST",
      body: fd,
    });
  },
  importLocalBook: (id: string, filePath: string, pageOffset: number, ocrProfileId: string, onDemand = false) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/import-local`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_path: filePath,
        page_offset: pageOffset,
        ocr_profile_id: ocrProfileId,
        on_demand: onDemand,
      }),
    }),
  findContents: (id: string, ocrProfileId: string) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/find-contents`,
      jsonBody("POST", { ocr_profile_id: ocrProfileId })
    ),
  readContents: (id: string, firstPage: number, lastPage: number, ocrProfileId: string) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/read-contents`,
      jsonBody("POST", { first_page: firstPage, last_page: lastPage, ocr_profile_id: ocrProfileId })
    ),
  getPdfPageImage: (id: string, page: number) =>
    req<{ image: string }>(`/api/modules/textbook/workspaces/${id}/book/pdf-pages/${page}/image`),
  recognizeChapters: (
    id: string,
    chapters: any[],
    chapterNos: string[],
    ocrProfileId: string,
    pageOffset: number
  ) =>
    req<JobRecord>(
      `/api/modules/textbook/workspaces/${id}/book/recognize`,
      jsonBody("POST", {
        chapters,
        chapter_nos: chapterNos,
        ocr_profile_id: ocrProfileId,
        page_offset: pageOffset,
      })
    ),
  sliceToc: (id: string, chapters: any[], triggerCoarseMapping: boolean, pageOffset?: number) =>
    req<{ chapters: any[]; mapping_job?: JobRecord }>(
      `/api/modules/textbook/workspaces/${id}/book/slice-toc`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chapters,
          trigger_coarse_mapping: triggerCoarseMapping,
          page_offset: pageOffset,
        }),
      }
    ),
  refineChapters: (
    id: string,
    body: {
      chapter_nos: string[];
      preset_id: string;
      custom_feedback: string;
      auto_update_mapping: boolean;
    }
  ) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/chapters/refine`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getChapterMarkdown: (id: string, chapterNo: string, version?: number) =>
    req<{ exists: boolean; markdown: string; obsidian_uri: string; file_path?: string; info?: any }>(
      `/api/modules/textbook/workspaces/${id}/chapters/${chapterNo}/markdown${
        version !== undefined ? `?version=${version}` : ""
      }`
    ),
  activateChapterVersion: (id: string, chapterNo: string, version: number) =>
    req<ChapterVersionActivateResult>(
      `/api/modules/textbook/workspaces/${id}/chapters/${encodeURIComponent(chapterNo)}/versions/${version}/activate`,
      { method: "POST" }
    ),
  getWorkspaceReferences: (id: string) =>
    req<WorkspaceReferencesSummary>(
      `/api/modules/textbook/workspaces/${id}/references`
    ),
  publishToObsidian: (id: string) =>
    req<any>(`/api/modules/textbook/workspaces/${id}/publish`, { method: "POST" }),
  renameWorkspace: (id: string, body: { title: string; subject?: string }) =>
    req<any>(`/api/modules/textbook/workspaces/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteWorkspace: (id: string) =>
    req<{ deleted: boolean; archived_to?: string }>(`/api/modules/textbook/workspaces/${id}`, {
      method: "DELETE",
    }),
  getMaterialItemDetail: (query: {
    source_type: string;
    match_level: string;
    container: string;
    item: string;
  }) => req<MaterialItemDetail>(`${MATERIALS_API}/item-detail?${new URLSearchParams(query)}`),
};
