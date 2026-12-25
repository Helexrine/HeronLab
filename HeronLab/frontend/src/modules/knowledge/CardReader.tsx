import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, type CardMaterial, type CardVersion } from "../../api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { citationAt, PageImageModal, type PageRef } from "../../components/PageImage";
import { useI18n } from "../../i18n";
import { CardMaterialView, changesOf } from "./CardMaterialView";
import { CardVersions } from "./CardVersions";
import { ChangeMark } from "./ChangeMark";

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
  /** Goes to another card that the text names. */
  onOpenCard: (cardId: string) => void;
  onHeightChange: (height: number) => void;
  /** Called when a save starts; the promise settles when it is done. */
  onSaving: (done: Promise<void>) => void;
  onSaved: (body: string) => void;
  onSaveFailed: (body: string, message: string) => void;
  /** Opens the draft that brings the text up to date. */
  onUpdateStarted: (runId: string) => void;
  /** The text caught up with its material, or fell behind it. */
  onMaterialSettled: () => void;
  onError: (message: string) => void;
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
  onOpenCard,
  onHeightChange,
  onSaving,
  onSaved,
  onSaveFailed,
  onUpdateStarted,
  onMaterialSettled,
  onError,
}) => {
  const { t } = useI18n();
  const [view, setView] = useState<"read" | "edit" | "material" | "versions">("read");
  const [material, setMaterial] = useState<CardMaterial | null>(null);
  const [versions, setVersions] = useState<CardVersion[]>([]);
  const [busy, setBusy] = useState(false);
  const [source, setSource] = useState<PageRef | null>(null);
  const [body, setBody] = useState(draft ?? savedBody);
  /** The stored text with the names of other cards linked. */
  const [linked, setLinked] = useState<{ body: string; linked: string } | null>(null);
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

  const loadMaterial = useRef(() => {
    void api.getCardMaterial(cardId).then(setMaterial, () => undefined);
    void api.listCardVersions(cardId).then(setVersions, () => undefined);
  }).current;
  useEffect(() => loadMaterial(), [loadMaterial]);

  const loadLinks = useRef(() => {
    void api.getLinkedCardBody(cardId).then(setLinked, () => undefined);
  }).current;
  useEffect(() => loadLinks(), [loadLinks]);

  const show = async (next: typeof view) => {
    if (next !== "edit") save();
    setView(next);
    // What the text cites may have been edited just now.
    await queueRef.current;
    loadMaterial();
    loadLinks();
  };

  /** Changes the stored text only once what is typed here is stored. */
  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      save();
      await queueRef.current;
      if (latestRef.current === savedRef.current) await action();
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const restore = (id: string) =>
    act(async () => {
      const { body: text } = await api.restoreCardVersion(cardId, id);
      savedRef.current = latestRef.current = text;
      setBody(text);
      setView("read");
      onSaved(text);
      onMaterialSettled();
      loadMaterial();
      loadLinks();
    });

  return (
    <div
      className="kg-reader"
      ref={frameRef}
      role="region"
      aria-label={title}
      onClickCapture={(e) => {
        const cited = citationAt(e);
        if (cited) setSource(cited);
        const named = (e.target as HTMLElement).closest('a[href^="#card/"]');
        if (named) {
          e.preventDefault();
          e.stopPropagation();
          onOpenCard(named.getAttribute("href")!.slice("#card/".length));
        }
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
          {(["read", "edit", "material", "versions"] as const).map((mode) => {
            const count = mode === "material" ? material?.items.length : mode === "versions" ? versions.length : null;
            if (count !== null && !count) return null;
            return (
              <button
                key={mode}
                type="button"
                role="tab"
                aria-selected={view === mode}
                className={`md-mode-btn ${view === mode ? "active" : ""}`}
                onClick={() => void show(mode)}
              >
                {t(`knowledge.${mode}`)}
                {count ? ` ${count}` : ""}
                {mode === "material" && material && changesOf(material.counts) > 0 && <ChangeMark />}
              </button>
            );
          })}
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
      {view === "edit" ? (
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
      ) : view === "material" && material ? (
        <CardMaterialView
          material={material}
          busy={busy}
          onOpenPage={setSource}
          onUpdate={() => void act(async () => onUpdateStarted((await api.updateCardText(cardId)).run_id))}
          onSettle={() =>
            void act(async () => {
              setMaterial(await api.settleCardMaterial(cardId));
              onMaterialSettled();
            })
          }
        />
      ) : view === "versions" ? (
        <CardVersions versions={versions} busy={busy} onRestore={(id) => void restore(id)} />
      ) : body.trim() ? (
        <MarkdownBody className="kg-reader-body" markdown={linked?.body === body ? linked.linked : body} />
      ) : (
        <div className="kg-reader-body muted">{t("knowledge.emptyCard")}</div>
      )}
      {source &&
        createPortal(<PageImageModal source={source} onClose={() => setSource(null)} />, document.body)}
    </div>
  );
};
