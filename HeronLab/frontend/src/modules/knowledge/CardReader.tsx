import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { citationAt, PageImageModal, type PageRef } from "../../components/PageImage";
import { useI18n } from "../../i18n";

const AUTOSAVE_MS = 800;

interface CardReaderProps {
  cardId: string;
  title: string;
  savedBody: string;
  /** Text that could not be saved earlier; it is shown and saved again. */
  draft?: string;
  /** Extra buttons in the bar, given by the page. */
  tools?: React.ReactNode;
  /** Missing when the card is already the centre of the map. */
  onEnter?: () => void;
  onClose: () => void;
  onHeightChange: (height: number) => void;
  /** Called when a save starts; the promise settles when it is done. */
  onSaving: (done: Promise<void>) => void;
  onSaved: (body: string) => void;
  onSaveFailed: (body: string, message: string) => void;
}

/** A card opened inside the map: reads its Markdown body, or edits it with autosave. */
export const CardReader: React.FC<CardReaderProps> = ({
  cardId,
  title,
  savedBody,
  draft,
  tools,
  onEnter,
  onClose,
  onHeightChange,
  onSaving,
  onSaved,
  onSaveFailed,
}) => {
  const { t } = useI18n();
  const [editing, setEditing] = useState(false);
  const [source, setSource] = useState<PageRef | null>(null);
  const [body, setBody] = useState(draft ?? savedBody);
  const frameRef = useRef<HTMLDivElement | null>(null);
  const savedRef = useRef(savedBody);
  const latestRef = useRef(draft ?? savedBody);
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const callbacksRef = useRef({ onSaving, onSaved, onSaveFailed, onHeightChange });
  callbacksRef.current = { onSaving, onSaved, onSaveFailed, onHeightChange };

  // Saves run one after another, so an older text never overwrites a newer one.
  const save = useRef(() => {
    queueRef.current = queueRef.current.then(async () => {
      const text = latestRef.current;
      if (text === savedRef.current) return;
      try {
        await api.saveKnowledgeCardBody(cardId, text);
        savedRef.current = text;
        callbacksRef.current.onSaved(text);
      } catch (err) {
        callbacksRef.current.onSaveFailed(
          text,
          err instanceof Error ? err.message : String(err)
        );
      }
    });
    callbacksRef.current.onSaving(queueRef.current);
  }).current;

  useEffect(() => {
    if (body === savedRef.current) return;
    const timer = window.setTimeout(save, AUTOSAVE_MS);
    return () => window.clearTimeout(timer);
  }, [body, save]);
  useEffect(() => () => save(), [save]);

  useLayoutEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    const report = () => callbacksRef.current.onHeightChange(el.offsetHeight);
    report();
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const setMode = (next: boolean) => {
    if (!next) save();
    setEditing(next);
  };

  return (
    <div
      className="kg-reader"
      ref={frameRef}
      role="region"
      aria-label={title}
      onClickCapture={(e) => {
        const cited = citationAt(e);
        if (cited) setSource(cited);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
      }}
    >
      <div className="kg-reader-bar">
        <strong className="kg-reader-title" title={title}>
          {title}
        </strong>
        <div className="md-mode-group" role="tablist">
          {([false, true] as const).map((mode) => (
            <button
              key={String(mode)}
              type="button"
              role="tab"
              aria-selected={editing === mode}
              className={`md-mode-btn ${editing === mode ? "active" : ""}`}
              onClick={() => setMode(mode)}
            >
              {t(mode ? "knowledge.edit" : "knowledge.read")}
            </button>
          ))}
        </div>
        {tools}
        {onEnter && (
          <button type="button" className="kg-reader-btn" onClick={onEnter}>
            {t("knowledge.enter")}
          </button>
        )}
        <button
          type="button"
          className="kg-reader-btn"
          autoFocus
          aria-label={t("common.close")}
          title={t("common.close")}
          onClick={onClose}
        >
          ×
        </button>
      </div>
      {editing ? (
        <textarea
          className="kg-reader-editor"
          aria-label={t("knowledge.bodyLabel", { title })}
          value={body}
          autoFocus
          spellCheck={false}
          onChange={(e) => {
            latestRef.current = e.target.value;
            setBody(e.target.value);
          }}
          onBlur={save}
        />
      ) : body.trim() ? (
        <MarkdownBody className="kg-reader-body" markdown={body} />
      ) : (
        <div className="kg-reader-body muted">{t("knowledge.emptyCard")}</div>
      )}
      {source &&
        createPortal(<PageImageModal source={source} onClose={() => setSource(null)} />, document.body)}
    </div>
  );
};
