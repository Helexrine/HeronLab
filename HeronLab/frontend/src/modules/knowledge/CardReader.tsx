import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { knowledgeApi, type CardMaterial, type CardVersion } from "./api";
import { MarkdownBody } from "../../components/MarkdownReader";
import { citationAt, type PageRef } from "../../components/PageImage";
import { ItemMenu } from "../../components/framework/map/ItemMenu";
import type { PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import { CardMaterialView, changesOf } from "./CardMaterialView";
import { CardVersions } from "./CardVersions";
import { ChangeMark } from "./ChangeMark";
import { insertMarkdownAtBlock, splitMarkdownBlocks } from "./markdownBlocks";
import { PageImageCard } from "./PageImageCard";
import { ResizeCorner } from "../../components/framework/ResizeCorner";
import { SplitCardDialog } from "./SplitCardDialog";

const AUTOSAVE_MS = 800;

interface SidecarPage {
  id: string;
  ref: PageRef;
  pinned: boolean;
  size?: { width: number; height: number };
}

interface CardReaderProps {
  cardId: string;
  title: string;
  savedBody: string;
  /** Text that could not be saved earlier; it is shown and saved again. */
  draft?: string;
  /** Optional review action rendered as a button in two-row mode or inside `…` in single-row mode. */
  reviewAction?: PageHeaderMenuItem;
  headerStyle?: "two-row" | "single-row";
  /** Missing when the card is already the centre of the map. */
  onEnter?: () => void;
  onClose: () => void;
  onHeightChange: (height: number, width?: number) => void;
  /** Called when a save starts; the promise settles when it is done. */
  onSaving: (done: Promise<void>) => void;
  onSaved: (body: string) => void;
  onSaveFailed: (body: string, message: string) => void;
  /** Opens the draft that brings the text up to date. */
  onUpdateStarted: (runId: string) => void;
  /** The text caught up with its material, or fell behind it. */
  onMaterialSettled: () => void;
  onSplitApplied?: (parentSummary: string) => void;
  onDraftChange?: (draft: string | undefined) => void;
  /** The side towards which this reader and its sidecars expand. */
  expandSide?: "left" | "right";
  onError: (message: string) => void;
}

/** A card opened inside the map: reads its Markdown body, or edits it with autosave and sidecars. */
export const CardReader: React.FC<CardReaderProps> = ({
  cardId,
  title,
  savedBody,
  draft,
  reviewAction,
  headerStyle = "two-row",
  onEnter,
  onClose,
  onHeightChange,
  onSaving,
  onSaved,
  onSaveFailed,
  onUpdateStarted,
  onMaterialSettled,
  onSplitApplied,
  onDraftChange,
  expandSide = "right",
  onError,
}) => {
  const { t } = useI18n();
  const [view, setView] = useState<"read" | "edit" | "material" | "versions">("read");
  const [material, setMaterial] = useState<CardMaterial | null>(null);
  const [versions, setVersions] = useState<CardVersion[]>([]);
  const [busy, setBusy] = useState(false);
  const [body, setBody] = useState(draft ?? savedBody);
  const [externalConflictBody, setExternalConflictBody] = useState<string | null>(null);
  const [splitOpen, setSplitOpen] = useState(false);
  const [pendingInsert, setPendingInsert] = useState<string | null>(null);

  // Layout & Size
  const [mainSize, setMainSize] = useState<{ width: number; height: number } | null>(null);
  const [isTextClosed, setIsTextClosed] = useState(false);
  const [sidecarPages, setSidecarPages] = useState<SidecarPage[]>([]);
  const unpinnedSizeRef = useRef<{ width: number; height: number } | null>(null);

  const groupRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const savedRef = useRef(savedBody);
  const latestRef = useRef(draft ?? savedBody);
  const conflictRef = useRef<string | null>(null);
  conflictRef.current = externalConflictBody;
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const callbacksRef = useRef({ onSaving, onSaved, onSaveFailed, onHeightChange, onDraftChange });
  callbacksRef.current = { onSaving, onSaved, onSaveFailed, onHeightChange, onDraftChange };

  useEffect(() => {
    if (savedBody !== savedRef.current) {
      if (latestRef.current === savedRef.current) {
        savedRef.current = savedBody;
        latestRef.current = savedBody;
        setBody(savedBody);
        setExternalConflictBody(null);
        conflictRef.current = null;
        void knowledgeApi.getCardMaterial(cardId).then(setMaterial, () => undefined);
        void knowledgeApi.listCardVersions(cardId).then(setVersions, () => undefined);
      } else {
        conflictRef.current = savedBody;
        setExternalConflictBody(savedBody);
      }
    }
  }, [savedBody, cardId]);

  // Saves run one after another, so an older text never overwrites a newer one.
  const save = useRef(() => {
    queueRef.current = queueRef.current.then(async () => {
      if (conflictRef.current !== null) return;
      const text = latestRef.current;
      if (text === savedRef.current) return;
      try {
        await knowledgeApi.saveKnowledgeCardBody(cardId, text, savedRef.current);
        savedRef.current = text;
        callbacksRef.current.onSaved(text);
        callbacksRef.current.onDraftChange?.(latestRef.current === text ? undefined : latestRef.current);
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        if (message.includes("BODY_CONFLICT")) {
          try {
            const fresh = await knowledgeApi.getKnowledgeCardBody(cardId);
            conflictRef.current = fresh.body;
            setExternalConflictBody(fresh.body);
          } catch {
            conflictRef.current = savedRef.current;
            setExternalConflictBody(savedRef.current);
          }
          callbacksRef.current.onDraftChange?.(text);
          return;
        }
        callbacksRef.current.onSaveFailed(text, message);
      }
    });
    callbacksRef.current.onSaving(queueRef.current);
  }).current;

  const overwriteWithDraft = async () => {
    setBusy(true);
    try {
      const text = latestRef.current;
      await knowledgeApi.saveKnowledgeCardBody(cardId, text);
      savedRef.current = text;
      conflictRef.current = null;
      setExternalConflictBody(null);
      callbacksRef.current.onSaved(text);
      callbacksRef.current.onDraftChange?.(undefined);
      loadMaterial();
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const discardDraftAndReload = () => {
    if (conflictRef.current === null) return;
    const latest = conflictRef.current;
    savedRef.current = latest;
    latestRef.current = latest;
    conflictRef.current = null;
    setExternalConflictBody(null);
    setBody(latest);
    callbacksRef.current.onDraftChange?.(undefined);
    callbacksRef.current.onSaved(latest);
    loadMaterial();
  };

  useEffect(() => {
    if (body === savedRef.current || externalConflictBody !== null) return;
    const timer = window.setTimeout(save, AUTOSAVE_MS);
    return () => window.clearTimeout(timer);
  }, [body, save, externalConflictBody]);
  useEffect(() => () => save(), [save]);

  // Report height and total width to mapLayout
  useLayoutEffect(() => {
    const el = groupRef.current;
    if (!el) return;
    const report = () => {
      callbacksRef.current.onHeightChange(el.offsetHeight, el.offsetWidth);
    };
    report();
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
  }, [sidecarPages.length, isTextClosed, mainSize, view, headerStyle, pendingInsert]);

  const loadMaterial = useRef(() => {
    void knowledgeApi.getCardMaterial(cardId).then(setMaterial, () => undefined);
    void knowledgeApi.listCardVersions(cardId).then(setVersions, () => undefined);
  }).current;
  useEffect(() => loadMaterial(), [loadMaterial]);

  const bookShorts = useMemo(() => {
    const map = new Map<string, string>();
    if (material) {
      for (const item of material.items) {
        if (item.workspace_id && item.short) {
          map.set(item.workspace_id, item.short);
        }
      }
    }
    return map;
  }, [material]);

  const bodyBlocks = useMemo(() => splitMarkdownBlocks(body), [body]);
  const hasMaterialChanges = Boolean(material && changesOf(material.counts) > 0);

  const show = async (next: typeof view) => {
    if (next !== "edit") save();
    if (next !== "read") setPendingInsert(null);
    setView(next);
    await queueRef.current;
    loadMaterial();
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
      const { body: text } = await knowledgeApi.restoreCardVersion(cardId, id);
      savedRef.current = latestRef.current = text;
      setBody(text);
      setView("read");
      onSaved(text);
      onMaterialSettled();
      loadMaterial();
    });

  const commitInsertAtBlock = (slotIndex: number) => {
    if (pendingInsert === null) return;
    const next = insertMarkdownAtBlock(body, slotIndex, pendingInsert);
    latestRef.current = next;
    setBody(next);
    setPendingInsert(null);
    save();
  };

  const insertText = (chunk: string) => {
    const ta = textareaRef.current;
    if (view === "edit" && ta) {
      const start = ta.selectionStart ?? body.length;
      const end = ta.selectionEnd ?? body.length;
      const next = body.slice(0, start) + chunk + body.slice(end);
      latestRef.current = next;
      setBody(next);
      save();
      window.requestAnimationFrame(() => {
        ta.focus();
        const caret = start + chunk.length;
        ta.setSelectionRange(caret, caret);
      });
    } else {
      setIsTextClosed(false);
      setView("read");
      setPendingInsert(chunk.trim());
    }
  };

  const uploadAndInsert = async (file: File) => {
    try {
      const res = await knowledgeApi.uploadCardAsset(cardId, file);
      insertText(`![](${res.url})`);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    }
  };

  // Sidecar handlers
  const handleCitationClick = (cited: PageRef) => {
    setSidecarPages((prev) => {
      const unpinnedIdx = prev.findIndex((p) => !p.pinned);
      if (unpinnedIdx >= 0) {
        const cur = prev[unpinnedIdx];
        const next = [...prev];
        next[unpinnedIdx] = {
          ...cur,
          ref: cited,
          size: cur.size || unpinnedSizeRef.current || undefined,
        };
        return next;
      }
      return [
        ...prev,
        {
          id: `page_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          ref: cited,
          pinned: false,
          size: unpinnedSizeRef.current || undefined,
        },
      ];
    });
  };

  const handleTogglePin = (pageId: string) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        const nextPinned = !p.pinned;
        if (!nextPinned && p.size) {
          unpinnedSizeRef.current = p.size;
        }
        return { ...p, pinned: nextPinned };
      })
    );
  };

  const handlePageChange = (pageId: string, newPage: number) => {
    setSidecarPages((prev) =>
      prev.map((p) => (p.id === pageId ? { ...p, ref: { ...p.ref, page: newPage } } : p))
    );
  };

  const handleResizeSidecar = (pageId: string, nextSize: { width: number; height: number }) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        if (!p.pinned) unpinnedSizeRef.current = nextSize;
        return { ...p, size: nextSize };
      })
    );
  };

  const handleResetSidecarSize = (pageId: string) => {
    setSidecarPages((prev) =>
      prev.map((p) => {
        if (p.id !== pageId) return p;
        if (!p.pinned) unpinnedSizeRef.current = null;
        return { ...p, size: undefined };
      })
    );
  };

  const handleCloseSidecar = (pageId: string) => {
    setSidecarPages((prev) => {
      const next = prev.filter((p) => p.id !== pageId);
      if (isTextClosed && next.length === 0) {
        onClose();
      }
      return next;
    });
  };

  const handleCloseTextCard = () => {
    const pinned = sidecarPages.filter((p) => p.pinned);
    if (pinned.length > 0) {
      setIsTextClosed(true);
      setSidecarPages(pinned);
    } else {
      onClose();
    }
  };

  const uploadBtn = (
    <button
      type="button"
      className="kg-reader-btn"
      title={t("knowledge.uploadImage")}
      aria-label={t("knowledge.uploadImage")}
      onClick={() => fileInputRef.current?.click()}
    >
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <rect x="2" y="3" width="12" height="10" />
        <path d="M4 11l3-3 2 2 3-3 2 2" />
        <circle cx="5.5" cy="6" r="1" />
      </svg>
    </button>
  );

  const resetSizeBtn = (
    <button
      type="button"
      className="kg-reader-btn"
      title={t("pageCard.resetSize")}
      aria-label={t("pageCard.resetSize")}
      onClick={() => setMainSize(null)}
    >
      <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <path d="M3 8a5 5 0 1 1 1.5 3.6M3 4v4h4" />
      </svg>
    </button>
  );

  const closeBtn = (
    <button
      type="button"
      className="kg-reader-btn"
      autoFocus
      aria-label={t("common.close")}
      title={t("common.close")}
      onClick={handleCloseTextCard}
    >
      ×
    </button>
  );

  const splitMenuItem: PageHeaderMenuItem = {
    id: "split",
    label: t("knowledge.split"),
    disabled: !body.trim(),
    onSelect: () => setSplitOpen(true),
  };

  const twoRowMenuItems: PageHeaderMenuItem[] = [
    splitMenuItem,
    {
      id: "upload-image",
      label: t("knowledge.uploadImage"),
      onSelect: () => fileInputRef.current?.click(),
    },
  ];

  const singleRowMenuItems: PageHeaderMenuItem[] = [
    ...(material?.items.length
      ? [
          {
            id: "material",
            label: `${t("knowledge.material")} ${material.items.length}`,
            onSelect: () => void show("material"),
          },
        ]
      : []),
    ...(versions.length
      ? [
          {
            id: "versions",
            label: `${t("knowledge.versions")} ${versions.length}`,
            onSelect: () => void show("versions"),
          },
        ]
      : []),
    ...(reviewAction ? [reviewAction] : []),
    ...(onEnter
      ? [
          {
            id: "enter",
            label: t("knowledge.enter"),
            onSelect: onEnter,
          },
        ]
      : []),
    splitMenuItem,
  ];

  const mainStyle: React.CSSProperties | undefined = mainSize
    ? { width: `${mainSize.width}px`, height: `${mainSize.height}px` }
    : undefined;

  return (
    <div
      className={`kg-reader-group ${expandSide === "left" ? "kg-reader-group--left" : ""}`}
      ref={groupRef}
      onClickCapture={(e) => {
        const cited = citationAt(e);
        if (cited) handleCitationClick(cited);
      }}
      onKeyDown={(e) => {
        if (splitOpen) return;
        if (e.key === "Escape") {
          if (pendingInsert !== null) {
            e.stopPropagation();
            setPendingInsert(null);
            return;
          }
          onClose();
        }
      }}
    >
      {!isTextClosed && (
        <div
          className={`kg-reader kg-reader--main ${mainSize ? "is-resized" : ""}`}
          ref={frameRef}
          role="region"
          aria-label={title}
          style={mainStyle}
        >
          <input
            type="file"
            ref={fileInputRef}
            accept="image/*"
            style={{ display: "none" }}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) {
                void uploadAndInsert(f);
                e.target.value = "";
              }
            }}
          />
          {headerStyle === "single-row" ? (
            <div className="kg-reader-bar kg-reader-bar--single">
              <strong className="kg-reader-title" title={title}>
                {title}
              </strong>
              <div className="md-mode-group" role="tablist">
                {(["read", "edit"] as const).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    role="tab"
                    aria-selected={view === mode}
                    className={`md-mode-btn ${view === mode ? "active" : ""}`}
                    onClick={() => void show(mode)}
                  >
                    {t(`knowledge.${mode}`)}
                  </button>
                ))}
              </div>
              {view === "edit" && uploadBtn}
              {resetSizeBtn}
              <span className="kg-reader-menu-wrap">
                <ItemMenu
                  className="kg-reader-btn kg-reader-menu-btn"
                  label={t("map.manage", { title })}
                  items={singleRowMenuItems}
                />
                {hasMaterialChanges && <ChangeMark />}
              </span>
              {closeBtn}
            </div>
          ) : (
            <div className="kg-reader-bar kg-reader-bar--two-row">
              <div className="kg-reader-bar-top">
                <strong className="kg-reader-title" title={title}>
                  {title}
                </strong>
                {onEnter && (
                  <button type="button" className="kg-reader-btn" onClick={onEnter}>
                    {t("knowledge.enter")}
                  </button>
                )}
                {resetSizeBtn}
                <ItemMenu
                  className="kg-reader-btn kg-reader-menu-btn"
                  label={t("map.manage", { title })}
                  items={twoRowMenuItems}
                />
                {closeBtn}
              </div>
              <div className="kg-reader-bar-sub">
                <div className="md-mode-group kg-reader-modes" role="tablist">
                  {(["read", "edit", "material", "versions"] as const).map((mode) => {
                    const count =
                      mode === "material"
                        ? material?.items.length
                        : mode === "versions"
                          ? versions.length
                          : null;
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
                        {mode === "material" && hasMaterialChanges && <ChangeMark />}
                      </button>
                    );
                  })}
                </div>
                <div className="kg-reader-bar-sub-actions">
                  {view === "edit" && uploadBtn}
                  {reviewAction && (
                    <button
                      type="button"
                      className="kg-reader-btn"
                      disabled={reviewAction.disabled}
                      title={reviewAction.title}
                      onClick={reviewAction.onSelect}
                    >
                      {reviewAction.label}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {externalConflictBody !== null && (
            <div className="kg-reader-conflict" role="alert">
              <span>{t("knowledge.draftConflict")}</span>
              <div className="kg-reader-conflict-actions">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void overwriteWithDraft()}
                >
                  {t("knowledge.draftConflictOverwrite")}
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={discardDraftAndReload}
                >
                  {t("knowledge.draftConflictReload")}
                </button>
              </div>
            </div>
          )}

          {view === "edit" ? (
            <textarea
              ref={textareaRef}
              className="kg-reader-editor"
              aria-label={t("knowledge.bodyLabel", { title })}
              value={body}
              autoFocus
              spellCheck={false}
              onPaste={(e) => {
                const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
                if (file) {
                  e.preventDefault();
                  void uploadAndInsert(file);
                }
              }}
              onChange={(e) => {
                const next = e.target.value;
                latestRef.current = next;
                setBody(next);
                callbacksRef.current.onDraftChange?.(next === savedRef.current ? undefined : next);
              }}
              onBlur={save}
            />
          ) : view === "material" && material ? (
            <CardMaterialView
              material={material}
              busy={busy}
              onOpenPage={handleCitationClick}
              onUpdate={() => void act(async () => onUpdateStarted((await knowledgeApi.updateCardText(cardId)).run_id))}
              onSettle={() =>
                void act(async () => {
                  setMaterial(await knowledgeApi.settleCardMaterial(cardId));
                  onMaterialSettled();
                })
              }
            />
          ) : view === "versions" ? (
            <CardVersions versions={versions} busy={busy} onRestore={(id) => void restore(id)} />
          ) : pendingInsert !== null ? (
            <div className="kg-reader-body kg-insert-picker">
              <div className="kg-insert-bar" role="toolbar" aria-label={t("knowledge.insertPosition")}>
                <span>{t("knowledge.insertPosition")}</span>
                <div className="kg-insert-actions">
                  <button
                    type="button"
                    className="kg-reader-btn"
                    onClick={() => commitInsertAtBlock(bodyBlocks.length)}
                  >
                    {t("knowledge.insertAtEnd")}
                  </button>
                  <button
                    type="button"
                    className="kg-reader-btn"
                    onClick={() => setPendingInsert(null)}
                  >
                    {t("knowledge.cancel")}
                  </button>
                </div>
              </div>
              <button
                type="button"
                className="kg-insert-slot"
                data-insert-slot={0}
                onClick={() => commitInsertAtBlock(0)}
              >
                {t("knowledge.insertHere")}
              </button>
              {bodyBlocks.map((block, idx) => (
                <React.Fragment key={`${idx}-${block.slice(0, 12)}`}>
                  <MarkdownBody className="kg-insert-block" markdown={block} />
                  <button
                    type="button"
                    className="kg-insert-slot"
                    data-insert-slot={idx + 1}
                    onClick={() => commitInsertAtBlock(idx + 1)}
                  >
                    {t("knowledge.insertHere")}
                  </button>
                </React.Fragment>
              ))}
            </div>
          ) : body.trim() ? (
            <MarkdownBody className="kg-reader-body" markdown={body} />
          ) : (
            <div className="kg-reader-body muted">{t("knowledge.emptyCard")}</div>
          )}

          <ResizeCorner
            targetRef={frameRef}
            minWidth={360}
            minHeight={260}
            onResize={setMainSize}
            onReset={() => setMainSize(null)}
            title={t("pageCard.resetSize")}
          />
        </div>
      )}

      {sidecarPages.map((pageItem) => (
        <React.Fragment key={pageItem.id}>
          <div className="kg-sidecar-connector" />
          <PageImageCard
            cardId={cardId}
            refData={pageItem.ref}
            bookShort={bookShorts.get(pageItem.ref.workspaceId)}
            pinned={pageItem.pinned}
            size={pageItem.size}
            onPageChange={(p) => handlePageChange(pageItem.id, p)}
            onTogglePin={() => handleTogglePin(pageItem.id)}
            onClose={() => handleCloseSidecar(pageItem.id)}
            onResize={(s) => handleResizeSidecar(pageItem.id, s)}
            onResetSize={() => handleResetSidecarSize(pageItem.id)}
            onInsertCrop={(cropMd) => insertText(cropMd)}
          />
        </React.Fragment>
      ))}

      {splitOpen && (
        <SplitCardDialog
          cardId={cardId}
          cardTitle={title}
          open={splitOpen}
          onClose={() => setSplitOpen(false)}
          onApplied={(res) => {
            savedRef.current = latestRef.current = res.parent_summary;
            setBody(res.parent_summary);
            loadMaterial();
            onSplitApplied?.(res.parent_summary);
          }}
        />
      )}
    </div>
  );
};
