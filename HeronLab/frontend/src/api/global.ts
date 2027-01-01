import { req, jsonBody } from "./client";

export interface StorageSettings {
  data_root: string;
  obsidian_vault_path: string;
  obsidian_vault_exists: boolean;
}

/** How hard a model thinks before it answers. */

export type ReasoningEffort = "none" | "low" | "medium" | "high" | "xhigh" | "max";

export interface LLMProfile {
  id: string;
  name: string;
  base_url: string;
  model: string;
  max_concurrency: number;
  agent_max_steps?: number | null;
  /** Empty leaves the choice to the model. */
  reasoning_effort: ReasoningEffort | "";
  /** Levels the model accepts; empty when they are unknown. */
  efforts: ReasoningEffort[];
  supports_vision: boolean;
  api_key_masked?: string;
}

export interface SpeechSettings {
  engine: "whisper" | "api";
  api_base_url: string;
  api_model: string;
  root: string;
  model_dir: string;
  model: string;
  device: string;
  language: string;
}

/** The saved choices, and what is really used on this computer. */

export interface SpeechStatus {
  settings: SpeechSettings;
  has_api_key: boolean;
  /** The online service that gets the audio; empty when it stays on this computer. */
  upload_host: string;
  root: string;
  model_dir: string;
  model: string;
  /** "cuda", "cpu" or the host name of the service. */
  device: string;
  models: string[];
  parts: Record<string, boolean>;
  ready: boolean;
}

export interface SpeechCheck {
  ok: boolean;
  /** Empty when there is no usable GPU. */
  gpu: string;
  error: string;
}

export type OCRProviderType = "mineru_local" | "vlm_api" | "custom_http" | "local_cli" | "paddle_vl";

export interface OCRProfile {
  id: string;
  name: string;
  provider_type: OCRProviderType;
  config: Record<string, any>;
  is_default: boolean;
  api_key_masked?: string;
}

export interface OCRServiceStatus {
  online: boolean;
  base_url: string;
  managed: boolean;
  pid: number | null;
  error?: string;
  recent_output: string[];
}

export interface ReasoningTrace {
  id: string;
  model: string;
  profile_name: string;
  label: string;
  module_type?: string;
  workspace_id?: string;
  status: "thinking" | "answering" | "done" | "failed";
  reasoning: string;
  content_preview: string;
  started_at: string;
  updated_at: string;
  finished_at: string | null;
  error?: string;
}

export interface StorageMigrationResult {
  migrated: boolean;
  old_path: string;
  new_path: string;
  warnings: string[];
  storage: StorageSettings;
}

export interface FolderItem {
  id: string;
  module_type: string;
  name: string;
  sort_order: number;
  collapsed: boolean;
  created_at: string;
  updated_at: string;
}

export interface FolderReorderPayload {
  module_type: string;
  folder_orders: Array<{ id: string; sort_order: number }>;
  item_orders: Array<{ id: string; folder_id: string; sort_order: number }>;
}

export interface JobRecord {
  id: string;
  kind: string;
  workspace_id: string;
  title: string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "done" | "failed";
  progress: number;
  indeterminate?: boolean;
  progress_current?: number | null;
  progress_total?: number | null;
  progress_unit?: string;
  cancellable?: boolean;
  supports_rollback?: boolean;
  message: string;
  stage?: string;
  started_at?: string;
  finished_at?: string;
  created_at?: string;
  /** Seconds spent running, and waiting for something another job holds. */
  run_seconds?: number;
  wait_seconds?: number;
  wait_reason?: string;
  logs: string[];
  result?: Record<string, unknown>;
  error?: string;
}

/** Where an item is in review; modules send it with their own items. */
export interface ReviewState {
  status: "active" | "paused";
  reps: number;
  due_at: string;
}

export const globalApi = {
  getStorage: () => req<StorageSettings>("/api/global/storage"),
  getSpeech: () => req<SpeechStatus>("/api/global/speech"),
  updateSpeech: (body: Partial<SpeechSettings & { api_key: string }>) =>
    req<SpeechStatus>("/api/global/speech", jsonBody("PUT", body)),
  checkSpeech: () => req<SpeechCheck>("/api/global/speech/check", { method: "POST" }),
  updateStorage: (body: { data_root: string; obsidian_vault_path: string }) =>
    req<StorageSettings>("/api/global/storage", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  migrateDataRoot: (targetPath: string) =>
    req<StorageMigrationResult>("/api/global/storage/migrate-data-root", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_path: targetPath }),
    }),
  migrateObsidianVault: (targetPath: string) =>
    req<StorageMigrationResult>("/api/global/storage/migrate-obsidian", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target_path: targetPath }),
    }),
  pickFolderFallback: (initialDir?: string) =>
    req<{ path: string | null }>("/api/global/pick-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial_dir: initialDir || "" }),
    }),
  listLLMProfiles: () => req<LLMProfile[]>("/api/global/llm-profiles"),
  createLLMProfile: (body: Record<string, unknown>) =>
    req<LLMProfile>("/api/global/llm-profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateLLMProfile: (id: string, body: Record<string, unknown>) =>
    req<LLMProfile>(`/api/global/llm-profiles/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteLLMProfile: (id: string) =>
    req<{ deleted: boolean }>(`/api/global/llm-profiles/${id}`, { method: "DELETE" }),
  testLLMProfile: (id: string) =>
    req<{ ok: boolean; reply?: string; latency_ms?: number; error?: string }>(
      `/api/global/llm-profiles/${id}/test`,
      { method: "POST" }
    ),
  listOCRProfiles: () => req<OCRProfile[]>("/api/global/ocr-profiles"),
  createOCRProfile: (body: Partial<OCRProfile>) =>
    req<OCRProfile>("/api/global/ocr-profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateOCRProfile: (id: string, body: Partial<OCRProfile>) =>
    req<OCRProfile>(`/api/global/ocr-profiles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteOCRProfile: (id: string) =>
    req<{ deleted: boolean }>(`/api/global/ocr-profiles/${id}`, { method: "DELETE" }),
  testOCRProfile: (id: string) =>
    req<{ ok: boolean; detail?: string }>(`/api/global/ocr-profiles/${id}/test`, { method: "POST" }),
  ocrServiceStatus: (id: string) => req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/service`),
  ocrServiceStart: (id: string) =>
    req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/start`, { method: "POST" }),
  ocrServiceStop: (id: string) =>
    req<OCRServiceStatus>(`/api/global/ocr-profiles/${id}/stop`, { method: "POST" }),
  getJob: (id: string) => req<JobRecord>(`/api/jobs/${encodeURIComponent(id)}`),
  listJobs: (workspaceId?: string) =>
    req<JobRecord[]>(
      workspaceId ? `/api/jobs?workspace_id=${encodeURIComponent(workspaceId)}` : "/api/jobs"
    ),
  cancelJob: (jobId: string, rollback = false) =>
    req<JobRecord>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rollback }),
    }),
  listReasoning: (limit = 30) => req<ReasoningTrace[]>(`/api/jobs/reasoning?limit=${limit}`),
  clearReasoning: () => req<{ cleared: boolean }>("/api/jobs/reasoning", { method: "DELETE" }),
  listFolders: (moduleType: string) =>
    req<FolderItem[]>(`/api/folders?module_type=${encodeURIComponent(moduleType)}`),
  createFolder: (body: { module_type: string; name: string }) =>
    req<FolderItem>("/api/folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateFolder: (id: string, body: { name?: string; collapsed?: boolean }) =>
    req<FolderItem>(`/api/folders/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteFolder: (id: string) =>
    req<{ deleted: boolean }>(`/api/folders/${encodeURIComponent(id)}`, { method: "DELETE" }),
  reorderFolders: (payload: FolderReorderPayload) =>
    req<{ ok: boolean }>("/api/folders/reorder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
