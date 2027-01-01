import { req, jsonBody } from "./client";

export interface ImportSourceState {
  id: string;
  enabled: boolean;
  count: number;
  /** Empty when nothing has come in through it. */
  last_used: string;
}

export interface ModuleAttentionStatus {
  module_id: string;
  count: number;
  remind: boolean;
  /** For a count made of other modules' items: how many belong to each. */
  parts?: Record<string, number>;
}

/** How spaced repetition stands for one item; only the fields pages use. */

export type ModuleRole = "framework" | "source" | "target" | "tool";

export interface ManagedModuleSummary {
  id: string;
  name: string;
  description: string;
  role: ModuleRole;
  api_prefix: string;
  status: string;
  uses: string[];
  /** The kinds of material it offers for mapping. */
  materials: string[];
  mapping_target: { target_type: string; accepts: string[] } | null;
  supports_workspaces: boolean;
  supports_agent_dock: boolean;
  supports_directory_sidebar: boolean;
  has_module_settings: boolean;
  togglable: boolean;
  has_mcp: boolean;
  has_ai_tools: boolean;
  supported_engines?: string[] | null;
  active_count: number;
  archived_count: number;
}

export type ModuleToolGroup = "module" | "shared_file" | "shared_material";
export type ModuleToolAccess = "read" | "write";
export type ModuleToolPolicyMode = "auto" | "ask";

export interface ModuleAgentToolItem {
  name: string;
  group: ModuleToolGroup;
  access: ModuleToolAccess;
  destructive: boolean;
  enabled: boolean;
  policy: ModuleToolPolicyMode;
  default_enabled: boolean;
  default_policy: ModuleToolPolicyMode;
  min_policy: ModuleToolPolicyMode;
  overridden: boolean;
  label_zh: string;
  label_en: string;
  description_zh: string;
  description_en: string;
}

export interface ModuleMcpToolItem {
  name: string;
  description: string;
  enabled: boolean;
  default_enabled: boolean;
  overridden: boolean;
}

export interface ModuleAiToolsResponse {
  module_id: string;
  has_agent_tools: boolean;
  has_mcp: boolean;
  mcp_server_name: string;
  effective_command_policy: "disabled" | "ask" | "auto" | null;
  agent_tools: ModuleAgentToolItem[];
  mcp_tools: ModuleMcpToolItem[];
}

export interface UpdateModuleAiToolRequest {
  kind: "agent" | "mcp";
  name: string;
  enabled?: boolean;
  policy?: ModuleToolPolicyMode;
}

export interface ModuleActiveItem {
  id: string;
  title: string;
  slug: string;
  subject: string;
  status: string;
  updated_at: string;
  session_count: number;
}

export interface ModuleArchivedItem {
  archive_name: string;
  module_type: string;
  original_id: string;
  title: string;
  slug: string;
  subject: string;
  archived_at: string;
  has_meta_file: boolean;
  session_count: number;
}

export interface ModuleItemsResponse {
  module_id: string;
  active: ModuleActiveItem[];
  archived: ModuleArchivedItem[];
}

export type RestoreConflictReason =
  | "slug_exists"
  | "title_exists"
  | "id_exists"
  | "dir_exists";

export interface RestoreConflictItem {
  id: string;
  title: string;
  slug: string;
}

export interface ArchiveRestoreCheckResult {
  archive_name: string;
  can_restore_directly: boolean;
  has_conflict: boolean;
  conflict_reason: RestoreConflictReason | null;
  conflicting_active_item: RestoreConflictItem | null;
  suggested_title: string;
  suggested_slug: string;
  will_preserve_id: boolean;
  linked_session_count: number;
}

export type ArchiveRestoreStrategy =
  | "direct"
  | "rename"
  | "auto_suffix"
  | "archive_and_overwrite";

export interface ArchiveRestoreRequest {
  strategy: ArchiveRestoreStrategy;
  new_title?: string | null;
  new_slug?: string | null;
}

export interface ArchiveRestoreResult {
  ok: boolean;
  module_id: string;
  restored_item: {
    id: string;
    title: string;
    slug: string;
    subject: string;
    status: string;
  };
  preserved_original_id: boolean;
  displaced_archive_name: string | null;
}

export interface ArchiveLinkedSession {
  id: string;
  title: string;
  archived: boolean;
  message_count: number;
  updated_at: string;
}

export interface ArchiveSessionsPreview {
  archive_name: string;
  module_id: string;
  original_id: string;
  sessions: ArchiveLinkedSession[];
}

export interface ArchivePurgeResult {
  ok: boolean;
  archive_name: string;
  deleted_sessions_count: number;
}

/** A module installed on its own, next to those that come with the application. */
export interface InstalledModule {
  id: string;
  name: { zh: string; en: string };
  version: string;
  /** ``unused``: this build already has the module. ``new``: it is there from the next start. */
  state: "ready" | "failed" | "unused" | "new";
  /** Why it is not in use; ``error_code`` is set where there is a text for it. */
  error: string;
  error_code: string;
  /** Empty if there is none to go back to. */
  previous_version: string;
  /** What happens at the next start, and the version it leads to. */
  pending: { action: "install" | ModuleChange; version: string } | null;
  script: string;
  style: string;
}

export type ModuleChange = "rollback" | "remove" | "retry";

/** What a package holds. */
export interface ModulePackageInfo {
  id: string;
  name: { zh: string; en: string };
  version: string;
  /** Empty if the module is not installed. */
  installed_version: string;
}

/** The desktop app names the file, a browser sends it. */
const packageForm = (source: File | string): RequestInit => {
  const body = new FormData();
  body.append(typeof source === "string" ? "file_path" : "file", source);
  return { method: "POST", body };
};

export const modulesApi = {
  inspectModulePackage: (source: File | string) =>
    req<ModulePackageInfo>("/api/installed-modules/inspect", packageForm(source)),
  importModulePackage: (source: File | string) =>
    req<{ id: string }>("/api/installed-modules/import", packageForm(source)),
  changeInstalledModule: (id: string, action: ModuleChange) =>
    req<{ ok: boolean }>(`/api/installed-modules/${id}/change`, jsonBody("POST", { action })),
  cancelModuleChange: (id: string) =>
    req<{ ok: boolean }>(`/api/installed-modules/${id}/change`, { method: "DELETE" }),
  listInstalledModules: () => req<InstalledModule[]>("/api/installed-modules"),
  listModuleAttention: () =>
    req<ModuleAttentionStatus[]>("/api/modules-manager/attention"),
  listManagedModules: () =>
    req<ManagedModuleSummary[]>("/api/modules-manager/modules"),
  listModuleItems: (moduleId: string) =>
    req<ModuleItemsResponse>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/items`
    ),
  archiveModuleItem: (moduleId: string, itemId: string) =>
    req<{ deleted: boolean; id: string; archived_to: string }>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/items/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  checkArchiveRestore: (
    moduleId: string,
    archiveName: string,
    body?: ArchiveRestoreRequest
  ) =>
    req<ArchiveRestoreCheckResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/check-restore`,
      body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : { method: "POST" }
    ),
  restoreArchive: (
    moduleId: string,
    archiveName: string,
    body: ArchiveRestoreRequest
  ) =>
    req<ArchiveRestoreResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/restore`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }
    ),
  previewArchiveSessions: (moduleId: string, archiveName: string) =>
    req<ArchiveSessionsPreview>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}/sessions`
    ),
  purgeArchive: (
    moduleId: string,
    archiveName: string,
    deleteSessions = false
  ) =>
    req<ArchivePurgeResult>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/archives/${encodeURIComponent(archiveName)}?delete_sessions=${deleteSessions ? "true" : "false"}`,
      { method: "DELETE" }
    ),
  getMcpConfig: (module: string) => req<Record<string, unknown>>(`/api/mcp-config/${module}`),
  listImportSources: (module: string) =>
    req<{ sources: ImportSourceState[] }>(`/api/import-sources/${module}`),
  setImportSource: (module: string, source: string, enabled: boolean) =>
    req<{ sources: ImportSourceState[] }>(
      `/api/import-sources/${module}/${source}`,
      jsonBody("PUT", { enabled })
    ),
  getModuleAiTools: (moduleId: string, commandPolicy?: string) => {
    const qs = commandPolicy ? `?command_policy=${encodeURIComponent(commandPolicy)}` : "";
    return req<ModuleAiToolsResponse>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/ai-tools${qs}`
    );
  },
  updateModuleAiTool: (
    moduleId: string,
    body: UpdateModuleAiToolRequest,
    commandPolicy?: string
  ) => {
    const qs = commandPolicy ? `?command_policy=${encodeURIComponent(commandPolicy)}` : "";
    return req<ModuleAiToolsResponse>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/ai-tools${qs}`,
      jsonBody("PATCH", body)
    );
  },
  resetModuleAiTools: (moduleId: string, commandPolicy?: string) => {
    const qs = commandPolicy ? `?command_policy=${encodeURIComponent(commandPolicy)}` : "";
    return req<ModuleAiToolsResponse>(
      `/api/modules-manager/modules/${encodeURIComponent(moduleId)}/ai-tools/reset${qs}`,
      { method: "POST" }
    );
  },
};
