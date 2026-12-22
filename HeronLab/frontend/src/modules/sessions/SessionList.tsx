import React, { useEffect, useMemo, useState } from "react";
import type {
  AgentRunStatus,
  ChatSession,
  SessionTreeFolder,
  SessionTreeModule,
  SessionTreeWorkspace,
} from "../../api";
import { CustomSelect } from "../../components/CustomSelect";
import { CaretIcon } from "../../components/framework/icons";
import { useI18n } from "../../i18n";
import { SessionRow } from "./SessionRow";
import {
  filterEntries,
  listEntries,
  moduleWorkspaces,
  sessionWorkspaceKey,
  workspaceKey,
  type SessionEntry,
  type SessionScope,
} from "./sessionListData";

const STORAGE_KEY = "heron.sessionList.v1";
const PAGE_SIZE = 200;

export type SessionBatchAction = "archive" | "unarchive" | "delete";

interface ListPrefs {
  grouped: boolean;
  /** Keys of the closed groups. */
  closed: string[];
}

function loadPrefs(): ListPrefs {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "{}");
    return {
      grouped: stored?.grouped === true,
      closed: Array.isArray(stored?.closed) ? stored.closed.map(String) : [],
    };
  } catch {
    return { grouped: false, closed: [] };
  }
}

interface SessionListProps {
  tree: SessionTreeModule[];
  scope: SessionScope;
  runStatuses: Record<string, AgentRunStatus>;
  selectedSessionId: string;
  /** Key of the workspace or folder whose `Agents.md` is open. */
  selectedAgentsMdKey: string;
  moduleLabel: (moduleType: string) => string;
  modelName: (session: ChatSession) => string;
  onChangeScope: (scope: SessionScope) => void;
  onOpen: (session: ChatSession) => void;
  onNewSession: (moduleType: string, workspace: SessionTreeWorkspace) => void;
  onOpenWorkspaceAgentsMd: (moduleType: string, workspace: SessionTreeWorkspace) => void;
  onOpenFolderAgentsMd: (moduleType: string, folder: SessionTreeFolder) => void;
  onRename: (session: ChatSession, title: string) => void;
  /** Resolves to whether it was done; a delete can be called off. */
  onBatch: (sessions: ChatSession[], action: SessionBatchAction) => Promise<boolean>;
}

export const SessionList: React.FC<SessionListProps> = ({
  tree,
  scope,
  runStatuses,
  selectedSessionId,
  selectedAgentsMdKey,
  moduleLabel,
  modelName,
  onChangeScope,
  onOpen,
  onNewSession,
  onOpenWorkspaceAgentsMd,
  onOpenFolderAgentsMd,
  onRename,
  onBatch,
}) => {
  const { t } = useI18n();
  const [prefs, setPrefs] = useState<ListPrefs>(loadPrefs);
  const [query, setQuery] = useState("");
  const [moduleType, setModuleType] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  /** `null` while rows open on click. */
  const [picked, setPicked] = useState<Set<string> | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
    } catch {
      // ignore storage errors
    }
  }, [prefs]);

  // What is hidden by a new filter must not stay picked for deletion.
  useEffect(() => {
    setPicked((prev) => prev && new Set());
    setLimit(PAGE_SIZE);
  }, [scope, moduleType, query]);

  const entries = useMemo(() => listEntries(tree), [tree]);
  const matching = useMemo(
    () => filterEntries(entries, { scope, moduleType, query }),
    [entries, scope, moduleType, query]
  );
  const shown = matching.slice(0, limit);
  const pickedSessions = matching
    .map((entry) => entry.session)
    .filter((session) => picked?.has(session.id));
  const allPicked = matching.length > 0 && pickedSessions.length === matching.length;

  const isClosed = (key: string) => prefs.closed.includes(key);
  const toggleGroup = (key: string) =>
    setPrefs((prev) => ({
      ...prev,
      closed: prev.closed.includes(key)
        ? prev.closed.filter((k) => k !== key)
        : [...prev.closed, key],
    }));

  const togglePicked = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const runBatch = async (action: SessionBatchAction) => {
    if (await onBatch(pickedSessions, action)) setPicked(null);
  };

  const renderRow = ({ session, workspaceTitle }: SessionEntry) => (
    <SessionRow
      key={session.id}
      session={session}
      workspaceTitle={prefs.grouped ? undefined : workspaceTitle}
      modelName={modelName(session)}
      runStatus={runStatuses[session.id]}
      selected={session.id === selectedSessionId}
      picked={picked && picked.has(session.id)}
      onOpen={() => onOpen(session)}
      onPick={() => togglePicked(session.id)}
      onRename={(title) => onRename(session, title)}
      onArchive={() => void onBatch([session], session.archived ? "unarchive" : "archive")}
      onDelete={() => void onBatch([session], "delete")}
    />
  );

  const agentsMdButton = (key: string, exists: boolean, onClick: () => void) => (
    <button
      type="button"
      className={`side-group-agents ${exists ? "has-file" : ""} ${
        selectedAgentsMdKey === key ? "is-selected" : ""
      }`}
      onClick={onClick}
    >
      Agents.md
    </button>
  );

  const renderGroups = () => {
    const rows = new Map<string, SessionEntry[]>();
    for (const entry of shown) {
      const key = sessionWorkspaceKey(entry.session);
      rows.set(key, [...(rows.get(key) ?? []), entry]);
    }
    // Empty workspaces are only of use for starting a chat or editing their Agents.md.
    const showEmpty = scope === "chats" && !query.trim() && !picked;

    const renderWorkspace = (type: string, ws: SessionTreeWorkspace) => {
      const key = workspaceKey(type, ws.id);
      const own = rows.get(key) ?? [];
      if (own.length === 0 && !showEmpty) return null;
      const open = !isClosed(key);
      return (
        <section key={key} className="side-group">
          <header className="side-group-header">
            <button
              type="button"
              className="side-group-toggle"
              aria-expanded={open}
              title={ws.title}
              onClick={() => toggleGroup(key)}
            >
              <CaretIcon direction={open ? "down" : "right"} />
              <span className="side-group-title">{ws.title}</span>
              {own.length > 0 && <span className="side-group-count">{own.length}</span>}
            </button>
            {agentsMdButton(`workspace:${key}`, ws.has_agents_md, () =>
              onOpenWorkspaceAgentsMd(type, ws)
            )}
            <button
              type="button"
              className="side-group-new"
              title={t("agent.newSession")}
              aria-label={`${t("agent.newSession")}: ${ws.title}`}
              onClick={() => onNewSession(type, ws)}
            >
              +
            </button>
          </header>
          {open && own.map(renderRow)}
        </section>
      );
    };

    return tree
      .filter((mod) => !moduleType || mod.module_type === moduleType)
      .map((mod) => {
        const type = mod.module_type;
        const hasContent = showEmpty
          ? mod.folders.length + mod.ungrouped_workspaces.length > 0
          : moduleWorkspaces(mod).some((ws) => rows.has(workspaceKey(type, ws.id)));
        if (!hasContent) return null;
        return (
          <div key={type} className="session-module">
            <h3 className="side-list-heading">{moduleLabel(type)}</h3>
            {mod.folders.map((folder) => {
              const children = folder.workspaces.map((ws) => renderWorkspace(type, ws));
              if (!showEmpty && children.every((child) => child === null)) return null;
              const key = `folder:${type}:${folder.id}`;
              const open = !isClosed(key);
              return (
                <div key={key} className="session-folder">
                  <header className="side-group-header">
                    <button
                      type="button"
                      className="side-group-toggle"
                      aria-expanded={open}
                      title={folder.name}
                      onClick={() => toggleGroup(key)}
                    >
                      <CaretIcon direction={open ? "down" : "right"} />
                      <span className="side-group-title">{folder.name}</span>
                    </button>
                    {agentsMdButton(key, folder.has_agents_md, () =>
                      onOpenFolderAgentsMd(type, folder)
                    )}
                  </header>
                  {open && <div className="session-folder-children">{children}</div>}
                </div>
              );
            })}
            {mod.ungrouped_workspaces.map((ws) => renderWorkspace(type, ws))}
          </div>
        );
      });
  };

  const groups = prefs.grouped ? renderGroups() : null;
  const isEmpty = groups ? groups.every((group) => group === null) : shown.length === 0;

  return (
    <>
      <div className="session-filters">
        <input
          type="search"
          className="side-list-search"
          value={query}
          placeholder={t("sessions.search")}
          aria-label={t("sessions.search")}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="session-filter-row">
          <CustomSelect
            compact
            ariaLabel={t("sessions.filter.module")}
            value={moduleType}
            options={[
              { value: "", label: t("sessions.filter.allModules") },
              ...tree.map((mod) => ({ value: mod.module_type, label: moduleLabel(mod.module_type) })),
            ]}
            onChange={setModuleType}
          />
          <CustomSelect
            compact
            ariaLabel={t("sessions.filter.scope")}
            value={scope}
            options={(["chats", "archived", "traces"] as const).map((value) => ({
              value,
              label: t(`sessions.scope.${value}`),
            }))}
            onChange={(value) => onChangeScope(value as SessionScope)}
          />
        </div>
        <div className="session-filter-row">
          <div className="session-view-switch" role="group" aria-label={t("sessions.view")}>
            {[false, true].map((grouped) => (
              <button
                key={String(grouped)}
                type="button"
                aria-pressed={prefs.grouped === grouped}
                className={prefs.grouped === grouped ? "active" : ""}
                onClick={() => setPrefs((prev) => ({ ...prev, grouped }))}
              >
                {t(grouped ? "sessions.view.grouped" : "sessions.view.recent")}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="session-pick-toggle"
            aria-pressed={picked !== null}
            onClick={() => setPicked(picked ? null : new Set())}
          >
            {t(picked ? "sessions.pick.done" : "sessions.pick.start")}
          </button>
        </div>
      </div>

      <div className="side-list">
        {groups ?? shown.map(renderRow)}
        {isEmpty && (
          <div className="session-list-empty muted">
            {t(query.trim() || moduleType || scope !== "chats" ? "sessions.noMatch" : "sessions.empty")}
          </div>
        )}
        {matching.length > shown.length && (
          <button type="button" onClick={() => setLimit(limit + PAGE_SIZE)}>
            {t("sessions.showMore", { count: matching.length - shown.length })}
          </button>
        )}
      </div>

      {picked && (
        <div className="session-batch-bar">
          <label>
            <input
              type="checkbox"
              checked={allPicked}
              disabled={matching.length === 0}
              onChange={() =>
                setPicked(new Set(allPicked ? [] : matching.map((entry) => entry.session.id)))
              }
            />
            {t("sessions.pick.count", { count: pickedSessions.length, total: matching.length })}
          </label>
          {scope !== "traces" && (
            <button
              type="button"
              disabled={pickedSessions.length === 0}
              onClick={() => void runBatch(scope === "archived" ? "unarchive" : "archive")}
            >
              {t(scope === "archived" ? "sessions.pick.unarchive" : "sessions.pick.archive")}
            </button>
          )}
          <button
            type="button"
            className="danger"
            disabled={pickedSessions.length === 0}
            onClick={() => void runBatch("delete")}
          >
            {t("common.delete")}
          </button>
        </div>
      )}
    </>
  );
};
