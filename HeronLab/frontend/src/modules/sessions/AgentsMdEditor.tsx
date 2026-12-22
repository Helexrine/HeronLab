import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import { MarkdownReader } from "../../components/MarkdownReader";
import { useI18n } from "../../i18n";

const AGENTS_MD_TEMPLATE = `# Workspace Agent Instructions

## Context
- Describe the textbook, syllabus, or study goals in this workspace.

## Rules & Preferences
- Prefer concise, structured explanations with step-by-step derivations.
- Cite chapter or syllabus point codes when referencing workspace files.
`;

interface Draft {
  /** File content the edit started from. */
  base: string;
  content: string;
}

/** Unsaved edits by target, kept while the app is open so that leaving the editor loses nothing. */
const drafts = new Map<string, Draft>();

interface LoadedFile {
  exists: boolean;
  path: string;
  content: string;
}

interface AgentsMdEditorProps {
  kind: "workspace" | "folder";
  moduleType: string;
  targetId: string;
  onSaved: () => void;
}

/** Edits one `Agents.md`. Mount with a `key` per target, so a late response can't reach another one. */
export const AgentsMdEditor: React.FC<AgentsMdEditorProps> = ({
  kind,
  moduleType,
  targetId,
  onSaved,
}) => {
  const { t } = useI18n();
  const draftKey = `${kind}:${moduleType}:${targetId}`;
  const [file, setFile] = useState<LoadedFile | null>(null);
  const [draft, setDraft] = useState<Draft | null>(() => drafts.get(draftKey) ?? null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState<"" | "saved" | "failed">("");

  const load = useCallback(
    () =>
      kind === "workspace"
        ? api.getAgentsMd(moduleType, targetId)
        : api.getFolderAgentsMd(moduleType, targetId),
    [kind, moduleType, targetId]
  );

  const reload = useCallback(() => {
    let cancelled = false;
    setLoadFailed(false);
    load()
      .then((loaded) => {
        if (!cancelled) setFile(loaded);
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [load]);

  useEffect(() => reload(), [reload]);

  // Without the current content, saving could overwrite it, so there is nothing to edit yet.
  if (!file) {
    return (
      <div className="sessions-agents-tab">
        {loadFailed && (
          <div className="sessions-agents-empty">
            <div className="status-inline status-inline--error" role="alert">
              {t("sessions.agentsMd.loadFailed")}
            </div>
            <button type="button" onClick={reload}>
              {t("common.refresh")}
            </button>
          </div>
        )}
      </div>
    );
  }

  const edit = (content: string) => {
    const next = { base: draft?.base ?? file.content, content };
    setSaveState("");
    if (file.exists && content === file.content) {
      drafts.delete(draftKey);
      setDraft(null);
    } else {
      drafts.set(draftKey, next);
      setDraft(next);
    }
  };

  const discard = () => {
    drafts.delete(draftKey);
    setDraft(null);
    setSaveState("");
  };

  const save = async () => {
    const content = draft?.content ?? file.content;
    setSaving(true);
    setSaveState("");
    try {
      const saved =
        kind === "workspace"
          ? await api.saveAgentsMd({ module_type: moduleType, workspace_id: targetId, content })
          : await api.saveFolderAgentsMd({ module_type: moduleType, folder_id: targetId, content });
      // Typing may have continued during the save, here or after the editor was reopened.
      const latest = drafts.get(draftKey);
      const remaining =
        latest && latest.content !== content ? { base: content, content: latest.content } : null;
      if (remaining) drafts.set(draftKey, remaining);
      else drafts.delete(draftKey);
      setFile(saved);
      setDraft(remaining);
      setSaveState("saved");
      onSaved();
    } catch {
      setSaveState("failed");
    } finally {
      setSaving(false);
    }
  };

  if (!file.exists && !draft) {
    return (
      <div className="sessions-agents-tab">
        <div className="sessions-agents-empty">
          <p className="muted">
            {t(kind === "folder" ? "sessions.agentsMd.folderEmpty" : "sessions.agentsMd.empty")}
          </p>
          <button type="button" className="primary" onClick={() => edit(AGENTS_MD_TEMPLATE)}>
            {t("sessions.agentsMd.create")}
          </button>
        </div>
      </div>
    );
  }

  const content = draft?.content ?? file.content;
  return (
    <div className="sessions-agents-tab">
      <div className="sessions-agents-toolbar">
        <span className="path-ellipsis muted" title={file.path}>
          {file.path}
        </span>
        <div className="sessions-agents-toolbar-actions">
          {saveState === "saved" && !draft && (
            <span className="sessions-agents-saved">{t("sessions.agentsMd.saved")}</span>
          )}
          {draft && <span className="muted">{t("sessions.agentsMd.unsaved")}</span>}
          {draft && (
            <button type="button" disabled={saving} onClick={discard}>
              {t("sessions.agentsMd.discard")}
            </button>
          )}
          <button type="button" onClick={() => edit(AGENTS_MD_TEMPLATE)}>
            {t("sessions.agentsMd.template")}
          </button>
          <button
            type="button"
            className="primary"
            disabled={saving || !draft}
            onClick={() => void save()}
          >
            {t("common.save")}
          </button>
        </div>
      </div>
      {saveState === "failed" && (
        <div className="status-inline status-inline--error" role="alert">
          {t("sessions.agentsMd.saveFailed")}
        </div>
      )}
      {draft && draft.base !== file.content && (
        <div className="status-inline status-inline--error" role="alert">
          {t("sessions.agentsMd.changedOnDisk")}
        </div>
      )}

      <div className="sessions-agents-editor-split">
        <textarea
          className="sessions-agents-textarea"
          value={content}
          onChange={(e) => edit(e.target.value)}
        />
        <div className="sessions-agents-preview">
          <MarkdownReader markdown={content} title="Agents.md" maxHeight={640} />
        </div>
      </div>
    </div>
  );
};
