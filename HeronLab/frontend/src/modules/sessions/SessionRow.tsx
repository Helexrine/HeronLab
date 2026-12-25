import React, { useState } from "react";
import type { AgentRunStatus, ChatSession } from "../../api";
import { ArchiveIcon, PencilIcon, TrashIcon } from "../../components/framework/icons";
import { SidebarRow } from "../../components/framework/SidebarRow";
import { useI18n } from "../../i18n";
import { formatSessionTime } from "./sessionListData";

interface SessionRowProps {
  session: ChatSession;
  /** Left out where the row already stands under its workspace. */
  workspaceTitle?: string;
  modelName: string;
  runStatus?: AgentRunStatus;
  selected: boolean;
  /** `null` when rows are opened by a click instead of being picked. */
  picked: boolean | null;
  onOpen: () => void;
  onPick: () => void;
  onRename: (title: string) => void;
  onArchive: () => void;
  onDelete: () => void;
}

export const SessionRow: React.FC<SessionRowProps> = ({
  session,
  workspaceTitle,
  modelName,
  runStatus,
  selected,
  picked,
  onOpen,
  onPick,
  onRename,
  onArchive,
  onDelete,
}) => {
  const { t, lang } = useI18n();
  const [draft, setDraft] = useState<string | null>(null);
  const picking = picked !== null;
  const title = session.title || t("agent.newSession");
  const running = runStatus === "running" || runStatus === "waiting_approval";

  const commitRename = () => {
    const next = draft?.trim();
    setDraft(null);
    if (next && next !== session.title) onRename(next);
  };

  if (draft !== null) {
    return (
      <div className="side-row is-editing">
        <input
          type="text"
          value={draft}
          autoFocus
          aria-label={t("agent.renameSession")}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commitRename}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) commitRename();
            else if (e.key === "Escape") setDraft(null);
          }}
        />
      </div>
    );
  }

  return (
    <SidebarRow
      title={title}
      selected={selected && !picking}
      lead={
        picking && <input type="checkbox" data-tick="row:SessionList" checked={picked} aria-label={title} onChange={onPick} />
      }
      mark={
        running && (
          <span
            className={`session-run-dot status-${runStatus}`}
            title={t(`agent.runStatus.${runStatus}`)}
          />
        )
      }
      end={
        <time
          className="side-row-time"
          dateTime={session.updated_at}
          title={new Date(session.updated_at).toLocaleString()}
        >
          {formatSessionTime(session.updated_at, lang)}
        </time>
      }
      meta={[workspaceTitle, modelName].filter(Boolean).join(" · ")}
      onClick={picking ? onPick : onOpen}
      actions={
        !picking && (
          <>
            <button
              type="button"
              title={t("agent.renameSession")}
              aria-label={t("agent.renameSession")}
              onClick={() => setDraft(session.title)}
            >
              <PencilIcon />
            </button>
            <button
              type="button"
              title={t(session.archived ? "agent.unarchiveSession" : "agent.archiveSession")}
              aria-label={t(session.archived ? "agent.unarchiveSession" : "agent.archiveSession")}
              onClick={onArchive}
            >
              <ArchiveIcon />
            </button>
            <button
              type="button"
              className="is-danger"
              title={t("agent.deleteSession")}
              aria-label={t("agent.deleteSession")}
              onClick={onDelete}
            >
              <TrashIcon />
            </button>
          </>
        )
      }
    />
  );
};
