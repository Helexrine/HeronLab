import { req, jsonBody } from "./client";
import type { JobRecord } from "./global";
import type { RunItem } from "./mapping";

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

export interface MaterialItem {
  id: string;
  kind: string;
  text: string;
  page: number;
  flagged: boolean;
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

export interface MaterialSettings {
  model: string;
  prompt: string;
  default_prompt: string;
}

export interface PageImageData {
  page: number;
  page_count?: number;
  image: string;
  boxes: [number, number, number, number][];
}

const MATERIALS_API = "/api/materials";
const materialUrl = (source: MaterialKind) =>
  `${MATERIALS_API}/${encodeURIComponent(source.module)}/${encodeURIComponent(source.kind)}`;

export const materialsApi = {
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
  getMaterialItemDetail: (query: {
    source_type: string;
    match_level: string;
    container: string;
    item: string;
  }) => req<MaterialItemDetail>(`${MATERIALS_API}/item-detail?${new URLSearchParams(query)}`),
  getMaterialSettings: (source: MaterialKind) => req<MaterialSettings>(`${materialUrl(source)}/settings`),
  saveMaterialSettings: (source: MaterialKind, values: { model: string; prompt: string }) =>
    req<MaterialSettings>(`${materialUrl(source)}/settings`, jsonBody("PUT", values)),
};
