// Typed API client for Heron backend.

export interface StorageSettings {
  data_root: string;
  obsidian_vault_path: string;
  obsidian_vault_exists: boolean;
}

export interface LLMProfile {
  id: string;
  name: string;
  base_url: string;
  model: string;
  max_concurrency: number;
  supports_vision: boolean;
  api_key_masked?: string;
}

export interface TextbookToolSettings {
  ocr_provider: "mineru_local" | "vlm_api" | "manual_import";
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

export interface JobRecord {
  id: string;
  kind: string;
  workspace_id: string;
  title: string;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  message: string;
  logs: string[];
  result?: Record<string, unknown>;
  error?: string;
}

let cachedApiBase: string | null = null;
let resolvingApiBase: Promise<string> | null = null;

async function resolveApiBase(): Promise<string> {
  if (cachedApiBase !== null) return cachedApiBase;
  if (resolvingApiBase) return resolvingApiBase;

  resolvingApiBase = (async () => {
    const tauriInternals = (window as unknown as {
      __TAURI_INTERNALS__?: { invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T> };
    }).__TAURI_INTERNALS__;

    if (tauriInternals && typeof tauriInternals.invoke === "function") {
      try {
        const base = await tauriInternals.invoke<string>("get_backend_url");
        if (base && typeof base === "string") {
          cachedApiBase = base.replace(/\/+$/, "");
          return cachedApiBase;
        }
      } catch {
        // fallback to relative URL
      }
    }
    cachedApiBase = "";
    return cachedApiBase;
  })();

  return resolvingApiBase;
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const base = await resolveApiBase();
  const targetUrl = url.startsWith("http://") || url.startsWith("https://") ? url : `${base}${url}`;
  const res = await fetch(targetUrl, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      msg = err.detail || JSON.stringify(err);
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  // Global Settings
  getStorage: () => req<StorageSettings>("/api/global/storage"),
  updateStorage: (body: { data_root: string; obsidian_vault_path: string }) =>
    req<StorageSettings>("/api/global/storage", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listLLMProfiles: () => req<LLMProfile[]>("/api/global/llm-profiles"),
  createLLMProfile: (body: Record<string, unknown>) =>
    req<LLMProfile>("/api/global/llm-profiles", {
      method: "POST",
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

  // Jobs
  listJobs: (workspaceId?: string) =>
    req<JobRecord[]>(
      workspaceId ? `/api/jobs?workspace_id=${encodeURIComponent(workspaceId)}` : "/api/jobs"
    ),

  // Textbook Module Settings & Presets
  getTextbookSettings: () => req<TextbookToolSettings>("/api/modules/textbook/settings"),
  updateTextbookSettings: (patch: Partial<TextbookToolSettings>) =>
    req<TextbookToolSettings>("/api/modules/textbook/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  checkMineruHealth: () =>
    req<{ online: boolean; base_url: string; error?: string }>(
      "/api/modules/textbook/mineru-health"
    ),
  listPresets: () => req<ExtractionPreset[]>("/api/modules/textbook/presets"),
  savePreset: (preset: ExtractionPreset) =>
    req<ExtractionPreset>("/api/modules/textbook/presets", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preset),
    }),

  // Textbook Workspaces & Pipeline
  listWorkspaces: () => req<any[]>("/api/modules/textbook/workspaces"),
  createWorkspace: (body: { title: string; subject: string; slug?: string }) =>
    req<any>("/api/modules/textbook/workspaces", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getWorkspace: (id: string) => req<any>(`/api/modules/textbook/workspaces/${id}`),
  uploadSyllabus: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<JobRecord>(`/api/modules/textbook/workspaces/${id}/syllabus/upload`, {
      method: "POST",
      body: fd,
    });
  },
  importLocalSyllabus: (id: string, filePath: string) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/syllabus/import-local`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_path: filePath }),
    }),
  uploadBook: (id: string, file: File, pageOffset: number) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("page_offset", String(pageOffset));
    return req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/upload`, {
      method: "POST",
      body: fd,
    });
  },
  importLocalBook: (id: string, filePath: string, pageOffset: number) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/book/import-local`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_path: filePath, page_offset: pageOffset }),
    }),
  sliceToc: (id: string, chapters: any[], triggerCoarseMapping: boolean) =>
    req<{ chapters: any[]; mapping_job?: JobRecord }>(
      `/api/modules/textbook/workspaces/${id}/book/slice-toc`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chapters, trigger_coarse_mapping: triggerCoarseMapping }),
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
  getChapterMarkdown: (id: string, chapterNo: string) =>
    req<{ exists: boolean; markdown: string; obsidian_uri: string; info?: any }>(
      `/api/modules/textbook/workspaces/${id}/chapters/${chapterNo}/markdown`
    ),
  rebuildMapping: (id: string) =>
    req<JobRecord>(`/api/modules/textbook/workspaces/${id}/mapping/rebuild`, {
      method: "POST",
    }),
  publishToObsidian: (id: string) =>
    req<any>(`/api/modules/textbook/workspaces/${id}/publish`, { method: "POST" }),
};
