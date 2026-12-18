import React, { useState } from "react";
import type { ChatSession, ReasoningTrace } from "../../api";
import { useI18n } from "../../i18n";

interface SessionCardStripProps {
  sessions: ChatSession[];
  selectedId: string;
  liveTraces?: ReasoningTrace[];
  layout?: "strip" | "grid";
  collapsible?: boolean;
  onSelect: (id: string) => void;
  onCreateSession?: () => void;
  onRename?: (sessionId: string, newTitle: string) => void | Promise<void>;
  onArchive?: (session: ChatSession) => void | Promise<void>;
  onDelete?: (session: ChatSession) => void;
}

export const SessionCardStrip: React.FC<SessionCardStripProps> = ({
  sessions,
  selectedId,
  liveTraces = [],
  layout = "strip",
  collapsible = false,
  onSelect,
  onCreateSession,
  onRename,
  onArchive,
  onDelete,
}) => {
  const { t, lang } = useI18n();
  const [editingId, setEditingId] = useState<string>("");
  const [draftTitle, setDraftTitle] = useState<string>("");
  const [gridExpanded, setGridExpanded] = useState<boolean>(false);
  const stripRef = React.useRef<HTMLDivElement | null>(null);

  const latestLiveTrace = React.useMemo(() => {
    if (!liveTraces.length) return null;
    return liveTraces.find((tr) => tr.status === "thinking" || tr.status === "answering") || null;
  }, [liveTraces]);

  const startRename = (e: React.MouseEvent, session: ChatSession) => {
    e.stopPropagation();
    setEditingId(session.id);
    setDraftTitle(session.title || "");
  };

  const commitRename = async (session: ChatSession) => {
    const trimmed = draftTitle.trim();
    setEditingId("");
    if (!trimmed || trimmed === session.title || !onRename) return;
    await onRename(session.id, trimmed);
  };

  const cancelRename = () => {
    setEditingId("");
    setDraftTitle("");
  };

  const isGridLayout = layout === "grid";
  const isCollapsibleRow = collapsible && isGridLayout && !gridExpanded;

  React.useEffect(() => {
    if (!isCollapsibleRow) return;
    const strip = stripRef.current;
    if (!strip) return;

    const handleWheel = (e: WheelEvent) => {
      if (strip.scrollWidth <= strip.clientWidth) return;
      if (e.deltaY === 0) return;
      e.preventDefault();
      strip.scrollLeft += e.deltaY;
    };

    strip.addEventListener("wheel", handleWheel, { passive: false });
    return () => strip.removeEventListener("wheel", handleWheel);
  }, [isCollapsibleRow]);

  const newSessionCard = onCreateSession ? (
    <button
      type="button"
      className="session-card session-card--new"
      onClick={onCreateSession}
      title={t("agent.newSession")}
      aria-label={t("agent.newSession")}
    >
      <span className="session-card-new-plus">+</span>
    </button>
  ) : null;

  const stripBody = (
    <div
      ref={stripRef}
      className={`session-card-strip session-card-strip--${
        isCollapsibleRow ? "single-row" : layout
      }`}
      role="listbox"
      aria-label={t("sessions.title")}
    >
      {isGridLayout && newSessionCard}

      {latestLiveTrace && (
        <div
          role="option"
          aria-selected={selectedId === "__live__" || selectedId === latestLiveTrace.id}
          tabIndex={0}
          className={`session-card session-card--live-trace ${
            selectedId === "__live__" || selectedId === latestLiveTrace.id ? "is-selected" : ""
          }`}
          onClick={() => onSelect("__live__")}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              onSelect("__live__");
            }
          }}
          title={`${t("agent.liveTrace")}: ${latestLiveTrace.label}`}
        >
          <div className="session-card-live-badge">
            <span className={`session-card-live-dot status-${latestLiveTrace.status}`} />
            <span>{t("agent.liveTrace")}</span>
          </div>
          <div className="session-card-title">{latestLiveTrace.label || latestLiveTrace.model}</div>
        </div>
      )}

      {sessions.map((s) => {
        const isSelected = selectedId === s.id;
        const isEditing = editingId === s.id;

        return (
          <div
            key={s.id}
            role="option"
            aria-selected={isSelected}
            tabIndex={0}
            className={`session-card ${isSelected ? "is-selected" : ""} ${
              s.archived ? "is-archived" : ""
            }`}
            onClick={() => {
              if (!isEditing) onSelect(s.id);
            }}
            onKeyDown={(e) => {
              if (!isEditing && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                onSelect(s.id);
              }
            }}
            title={s.title || t("agent.newSession")}
          >
            {isEditing ? (
              <input
                type="text"
                className="session-card-rename-input"
                value={draftTitle}
                autoFocus
                onClick={(e) => e.stopPropagation()}
                onChange={(e) => setDraftTitle(e.target.value)}
                onBlur={() => void commitRename(s)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void commitRename(s);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    cancelRename();
                  }
                }}
              />
            ) : (
              <div className="session-card-title">{s.title || t("agent.newSession")}</div>
            )}

            {!isEditing && (onRename || onArchive || onDelete) && (
              <div className="session-card-hover-actions" onClick={(e) => e.stopPropagation()}>
                {onRename && (
                  <button
                    type="button"
                    className="session-card-action-btn"
                    title={t("agent.renameSession")}
                    aria-label={t("agent.renameSession")}
                    onClick={(e) => startRename(e, s)}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z" strokeLinejoin="round" />
                    </svg>
                  </button>
                )}
                {onArchive && (
                  <button
                    type="button"
                    className="session-card-action-btn"
                    title={s.archived ? t("agent.unarchiveSession") : t("agent.archiveSession")}
                    aria-label={s.archived ? t("agent.unarchiveSession") : t("agent.archiveSession")}
                    onClick={(e) => {
                      e.stopPropagation();
                      void onArchive(s);
                    }}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <rect x="2" y="3" width="12" height="3" rx="0.6" />
                      <path d="M3 6v7h10V6" />
                      <path d="M6.5 9h3" strokeLinecap="round" />
                    </svg>
                  </button>
                )}
                {onDelete && (
                  <button
                    type="button"
                    className="session-card-action-btn session-card-action-btn--danger"
                    title={t("agent.deleteSession")}
                    aria-label={t("agent.deleteSession")}
                    onClick={(e) => {
                      e.stopPropagation();
                      onDelete(s);
                    }}
                  >
                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5">
                      <path d="M3 4.5h10M6 4.5V3h4v1.5M5 4.5l.5 8.5h5l.5-8.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}

      {!isGridLayout && newSessionCard}
    </div>
  );

  if (!collapsible || layout !== "grid") {
    return stripBody;
  }

  return (
    <div className="session-card-strip-wrap">
      <div className="session-card-strip-bar">{stripBody}</div>
      <button
        type="button"
        className="session-strip-expand-bar"
        aria-expanded={gridExpanded}
        onClick={() => setGridExpanded((v) => !v)}
      >
        <svg viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true">
          {gridExpanded ? (
            <polygon points="4,17 20,17 12,6" />
          ) : (
            <polygon points="4,7 20,7 12,18" />
          )}
        </svg>
        <span>
          {gridExpanded
            ? lang === "zh"
              ? "收起会话"
              : "Collapse sessions"
            : lang === "zh"
              ? `展开全部会话 (${sessions.length})`
              : `Expand all sessions (${sessions.length})`}
        </span>
      </button>
    </div>
  );
};
