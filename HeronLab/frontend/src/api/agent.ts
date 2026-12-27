import { req, hostBridge } from "./client";
import type { ReasoningEffort } from "./global";

export type AgentCommandPolicy = "ask" | "auto" | "disabled";

export interface AgentSettings {
  agent_max_steps: number;
}

export type AgentRunStatus = "running" | "waiting_approval" | "done" | "error" | "cancelled";

export type ApprovalRiskLevel = "normal" | "cross_workspace" | "destructive" | "locked_override";

export interface ApprovalOperation {
  action?: string;
  label?: string;
  target?: string;
  summary?: string;
  risk?: ApprovalRiskLevel;
  [key: string]: unknown;
}

export interface ApprovalDiff {
  title?: string;
  path?: string;
  before?: string;
  after?: string;
  old_text?: string;
  new_text?: string;
}

export interface AgentPendingApproval {
  approval_id: string;
  tool_name: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
  risk_level?: ApprovalRiskLevel;
  warnings?: string[];
  operations?: Array<ApprovalOperation | string>;
  diffs?: ApprovalDiff[];
  command?: string;
  cwd?: string;
  message_id?: string;
  tool_call?: ChatToolCall | null;
}

export interface AgentActiveRun {
  run_id: string;
  session_id: string;
  module_type: string;
  workspace_id: string;
  workspace_title: string;
  session_title: string;
  status: AgentRunStatus;
  started_at: string;
  finished_at: string | null;
  last_seq: number;
  step_limit_reached?: boolean;
  error?: string;
  pending_approval?: AgentPendingApproval | null;
}

export interface ChatSession {
  id: string;
  module_type: string;
  workspace_id: string;
  title: string;
  model_profile_id: string;
  archived: boolean;
  kind: "chat" | "pipeline_trace";
  engine_id: string;
  engine_model: string;
  /** Empty follows the settings. */
  reasoning_effort: ReasoningEffort | "";
  created_at: string;
  updated_at: string;
}

export interface ChatEngineStatus {
  id: string;
  name: string;
  state: "checking" | "ready" | "not_installed" | "outdated" | "signed_out" | "error";
  read_only: boolean;
  version: string;
  min_version: string;
  account: string;
  config_dir: string;
  models: string[];
  efforts: ReasoningEffort[];
  settings: ChatEngineSettings;
}

export interface ChatEngineSettings {
  enabled: boolean;
  /** Empty leaves the choice to the engine. */
  model: string;
  effort: ReasoningEffort | "";
}

export interface ChatToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status?: "pending" | "running" | "done" | "error" | "denied" | "awaiting_approval";
  output?: string;
  summary?: string;
}

export interface TokenUsage {
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  cache_hit_tokens?: number;
  cache_miss_tokens?: number;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "tool" | "system_event";
  content: string;
  reasoning: string;
  tool_calls: ChatToolCall[];
  tool_call_id?: string;
  tool_name?: string;
  status: string;
  error?: string;
  usage?: TokenUsage | null;
  created_at: string;
}

export interface AgentStreamEvent {
  type:
    | "message_start"
    | "reasoning_delta"
    | "content_delta"
    | "tool_call"
    | "tool_result"
    | "command_approval_required"
    | "tool_approval_required"
    | "workspace_mutated"
    | "usage"
    | "done"
    | "error";
  seq?: number;
  message_id?: string;
  delta?: string;
  tool_call?: ChatToolCall;
  approval_id?: string;
  tool_name?: string;
  title?: string;
  summary?: string;
  details?: Record<string, unknown>;
  risk_level?: ApprovalRiskLevel;
  warnings?: string[];
  operations?: Array<ApprovalOperation | string>;
  diffs?: ApprovalDiff[];
  command?: string;
  cwd?: string;
  module_type?: string;
  workspace_id?: string;
  step_limit_reached?: boolean;
  max_steps?: number;
  cancelled?: boolean;
  finish_reason?: string;
  error?: string;
  session?: ChatSession;
  usage?: TokenUsage | null;
}

export interface AgentPresetGoal {
  id: string;
  module_type: string;
  label_zh: string;
  label_en: string;
  prompt: string;
  target_hint?: string;
}

export interface SessionTreeWorkspace {
  id: string;
  title: string;
  subject: string;
  folder_id: string;
  has_agents_md: boolean;
  sessions: ChatSession[];
}

export interface SessionTreeFolder {
  id: string;
  name: string;
  sort_order: number;
  has_agents_md: boolean;
  workspaces: SessionTreeWorkspace[];
}

export interface SessionTreeModule {
  module_type: string;
  folders: SessionTreeFolder[];
  ungrouped_workspaces: SessionTreeWorkspace[];
}

export interface AgentsMdPayload {
  module_type: string;
  workspace_id: string;
  exists: boolean;
  path: string;
  content: string;
}

export interface FolderAgentsMdPayload {
  module_type: string;
  folder_id: string;
  exists: boolean;
  path: string;
  content: string;
}

async function consumeAgentSseStream(
  res: Response,
  onEvent: (ev: AgentStreamEvent) => void
): Promise<void> {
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
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  const emitBlock = (rawBlock: string) => {
    const block = rawBlock.trim();
    if (!block) return;
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("data:")) {
        const raw = line.slice(5).trim();
        if (!raw) continue;
        try {
          onEvent(JSON.parse(raw) as AgentStreamEvent);
        } catch {
          // ignore malformed SSE line
        }
      }
    }
  };
  const drainBuffer = (flushAll = false) => {
    let sepIdx = buf.search(/\r?\n\r?\n/);
    while (sepIdx !== -1) {
      const sepMatch = buf.slice(sepIdx).match(/^\r?\n\r?\n/);
      const sepLen = sepMatch ? sepMatch[0].length : 2;
      emitBlock(buf.slice(0, sepIdx));
      buf = buf.slice(sepIdx + sepLen);
      sepIdx = buf.search(/\r?\n\r?\n/);
    }
    if (flushAll && buf.trim()) {
      emitBlock(buf);
      buf = "";
    }
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    drainBuffer(false);
  }
  buf += decoder.decode();
  drainBuffer(true);
}

export const agentApi = {
  getAgentSettings: () => req<AgentSettings>("/api/global/agent"),
  updateAgentSettings: (body: AgentSettings) =>
    req<AgentSettings>("/api/global/agent", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getAgentTree: (includeArchived = false) =>
    req<SessionTreeModule[]>(`/api/agent/tree?include_archived=${includeArchived ? "true" : "false"}`),
  checkChatEngines: () => req<ChatEngineStatus[]>("/api/agent/engines?refresh=true"),
  listChatEngines: () => req<ChatEngineStatus[]>("/api/agent/engines?probe=false"),
  updateChatEngineSettings: (id: string, body: ChatEngineSettings) =>
    req<ChatEngineSettings>(`/api/agent/engines/${encodeURIComponent(id)}/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  listAgentSessions: (moduleType: string, workspaceId: string, includeArchived = false) =>
    req<ChatSession[]>(
      `/api/agent/sessions?module_type=${encodeURIComponent(moduleType)}&workspace_id=${encodeURIComponent(
        workspaceId
      )}&include_archived=${includeArchived ? "true" : "false"}`
    ),
  createAgentSession: (body: {
    module_type: string;
    workspace_id: string;
    title?: string;
    model_profile_id?: string;
    engine_id?: string;
    reasoning_effort?: ReasoningEffort | "";
  }) =>
    req<ChatSession>("/api/agent/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateAgentSession: (
    id: string,
    body: {
      title?: string;
      archived?: boolean;
      model_profile_id?: string;
      engine_id?: string;
      reasoning_effort?: ReasoningEffort | "";
    }
  ) =>
    req<ChatSession>(`/api/agent/sessions/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  batchAgentSessions: (sessionIds: string[], action: "archive" | "unarchive" | "delete") =>
    req<{ changed: number }>("/api/agent/sessions/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_ids: sessionIds, action }),
    }),
  listAgentMessages: (sessionId: string) =>
    req<ChatMessage[]>(`/api/agent/sessions/${encodeURIComponent(sessionId)}/messages`),
  approveAgentCommand: (
    sessionId: string,
    approvalId: string,
    approved: boolean,
    reason?: string
  ) => {
    const cleanReason = reason?.trim() || "";
    const payload = cleanReason
      ? { approval_id: approvalId, approved, reason: cleanReason }
      : { approval_id: approvalId, approved };
    return req<{ ok: boolean }>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/approve-command`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
  },
  approveAgentTool: (
    sessionId: string,
    approvalId: string,
    approved: boolean,
    reason?: string
  ) => {
    const cleanReason = reason?.trim() || "";
    const payload = cleanReason
      ? { approval_id: approvalId, approved, reason: cleanReason }
      : { approval_id: approvalId, approved };
    return req<{ ok: boolean }>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/approve-tool`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
  },
  listActiveAgentRuns: () => req<AgentActiveRun[]>("/api/agent/runs/active"),
  cancelAgentRun: (sessionId: string) =>
    req<{ ok: boolean; cancelled: boolean }>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: "POST" }
    ),
  listAgentPresets: (moduleType: string) =>
    req<AgentPresetGoal[]>(`/api/agent/presets?module_type=${encodeURIComponent(moduleType)}`),
  getAgentsMd: (moduleType: string, workspaceId: string) =>
    req<AgentsMdPayload>(
      `/api/agent/agents-md?module_type=${encodeURIComponent(moduleType)}&workspace_id=${encodeURIComponent(
        workspaceId
      )}`
    ),
  saveAgentsMd: (body: { module_type: string; workspace_id: string; content: string }) =>
    req<AgentsMdPayload>("/api/agent/agents-md", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  getFolderAgentsMd: (moduleType: string, folderId: string) =>
    req<FolderAgentsMdPayload>(
      `/api/agent/folder-agents-md?module_type=${encodeURIComponent(moduleType)}&folder_id=${encodeURIComponent(
        folderId
      )}`
    ),
  saveFolderAgentsMd: (body: { module_type: string; folder_id: string; content: string }) =>
    req<FolderAgentsMdPayload>("/api/agent/folder-agents-md", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  async streamAgentChat(
    sessionId: string,
    body: {
      message: string;
      model_profile_id: string;
      command_policy: AgentCommandPolicy;
      preset_goal_id?: string;
      ui_context?: Record<string, unknown>;
    },
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const base = await hostBridge.getBackendUrl();
    const res = await fetch(`${base}/api/agent/sessions/${encodeURIComponent(sessionId)}/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    await consumeAgentSseStream(res, onEvent);
  },
  async resumeAgentStream(
    sessionId: string,
    afterSeq: number,
    onEvent: (ev: AgentStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const base = await hostBridge.getBackendUrl();
    const res = await fetch(
      `${base}/api/agent/sessions/${encodeURIComponent(sessionId)}/stream?after_seq=${encodeURIComponent(
        String(Math.max(0, afterSeq))
      )}`,
      {
        method: "GET",
        signal,
      }
    );
    await consumeAgentSseStream(res, onEvent);
  },
};
