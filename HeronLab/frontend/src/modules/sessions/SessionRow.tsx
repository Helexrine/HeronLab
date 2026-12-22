import React, { useState } from "react";
import type { AgentRunStatus, ChatSession } from "../../api";
import { ArchiveIcon, PencilIcon, TrashIcon } from "../../components/framework/icons";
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
      <div className="session-row is-editing">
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

  const meta = [workspaceTitle, modelName].filter(Boolean).join(" · ");
  return (
    <div className={`session-row ${selected && !picking ? "is-selected" : ""}`}>
      {picking && (
        <input type="checkbox" checked={picked} aria-label={title} onChange={onPick} />
      )}
      <button
        type="button"
        className="session-row-main"
        aria-current={selected && !picking}
        title={title}
        onClick={picking ? onPick : onOpen}
      >
        <span className="session-row-line">
          {running && (
            <span
              className={`session-run-dot status-${runStatus}`}
              title={t(`agent.runStatus.${runStatus}`)}
            />
          )}
          <span className="session-row-title">{title}</span>
          <time
            className="session-row-time"
            dateTime={session.updated_at}
            title={new Date(session.updated_at).toLocaleString()}
          >
            {formatSessionTime(session.updated_at, lang)}
          </time>
        </span>
        {meta && <span className="session-row-meta">{meta}</span>}
      </button>
      {!picking && (
        <span className="session-row-actions">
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
        </span>
      )}
    </div>
  );
};
