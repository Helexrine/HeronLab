import type { ChatSession, SessionTreeModule, SessionTreeWorkspace } from "../../api";

/** What the list shows: conversations in use, archived ones, or what the pipelines recorded. */
export type SessionScope = "chats" | "archived" | "traces";

export interface SessionEntry {
  session: ChatSession;
  workspaceTitle: string;
}

export const workspaceKey = (moduleType: string, workspaceId: string) =>
  `${moduleType}:${workspaceId}`;

export const sessionWorkspaceKey = (session: ChatSession) =>
  workspaceKey(session.module_type, session.workspace_id);

export function moduleWorkspaces(module: SessionTreeModule): SessionTreeWorkspace[] {
  return [...module.folders.flatMap((f) => f.workspaces), ...module.ungrouped_workspaces];
}

/** Every session in the tree, most recent conversation first. */
export function listEntries(tree: SessionTreeModule[]): SessionEntry[] {
  return tree
    .flatMap(moduleWorkspaces)
    .flatMap((ws) => ws.sessions.map((session) => ({ session, workspaceTitle: ws.title })))
    .sort((a, b) => b.session.updated_at.localeCompare(a.session.updated_at));
}

function inScope(session: ChatSession, scope: SessionScope): boolean {
  if (session.kind === "pipeline_trace") return scope === "traces";
  return scope === (session.archived ? "archived" : "chats");
}

export function filterEntries(
  entries: SessionEntry[],
  filter: { scope: SessionScope; moduleType: string; query: string }
): SessionEntry[] {
  const words = filter.query.toLowerCase().split(/\s+/).filter(Boolean);
  return entries.filter(({ session, workspaceTitle }) => {
    if (!inScope(session, filter.scope)) return false;
    if (filter.moduleType && session.module_type !== filter.moduleType) return false;
    const text = `${session.title} ${workspaceTitle}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** The time for today, otherwise the date. */
export function formatSessionTime(iso: string, lang: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const locale = lang === "zh" ? "zh-CN" : "en-US";
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString(locale, {
    year: date.getFullYear() === now.getFullYear() ? undefined : "numeric",
    month: "short",
    day: "numeric",
  });
}
