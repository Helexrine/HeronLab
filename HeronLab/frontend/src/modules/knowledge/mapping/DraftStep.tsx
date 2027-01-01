import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { knowledgeApi, type MappingRun, type RunCardView } from "../api";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { MarkdownBody } from "../../../components/MarkdownReader";
import { citationAt, PageImageModal, type PageRef } from "../../../components/PageImage";
import { picked, useDragPick } from "../../../components/framework/useDragPick";
import { useI18n } from "../../../i18n";
import { SplitCardDialog } from "../SplitCardDialog";
import { useCardText } from "./cardText";
import {
  asUpdate,
  updateNeedsAttention,
  UpdateChecks,
  UpdateSources,
  UpdateText,
  type UpdateTab,
} from "./UpdateDraft";

export type DraftViewMode = "reader" | "list";
type DraftListFilter = "all" | "unread" | "attention" | "written";

interface Props {
  run: MappingRun;
  cards: RunCardView[];
  cid: string;
  viewMode: DraftViewMode;
  promptWriteAll: boolean;
  busy: boolean;
  /** The name of the model that writes drafts. */
  model: string;
  act: <T extends MappingRun>(action: () => Promise<T>) => Promise<T | undefined>;
  onSelect: (cid: string) => void;
  onViewModeChange: (mode: DraftViewMode) => void;
  onDismissPrompt: () => void;
  onWrite: (targetCid: string, feedback: string) => void;
  onWriteBatch: (body: { cids?: string[]; feedback?: string; only_missing?: boolean }) => void;
  onMarkRead: (targetCid: string) => void;
}

export function cardApprovedCount(run: MappingRun, cid: string): number {
  return Object.values(run.assignments).filter((h) => h.approved && h.cids.includes(cid)).length;
}

function isWritten(card: RunCardView): boolean {
  return card.draft?.written === "replace" || card.draft?.written === "append";
}

export function needsAttention(card: RunCardView): boolean {
  const d = card.draft;
  if (!d) return false;
  if (d.unsupported.length > 0 || d.unused.length > 0) return true;
  const update = asUpdate(d);
  return update ? updateNeedsAttention(update) : !d.written && card.body.trim() !== "";
}

/** Outlines unsupported numbers where they stand in plain text. */
function mark(root: HTMLElement, values: string[]) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (!node.parentElement?.closest("a, .katex, mark")) nodes.push(node);
  }
  for (const node of nodes) {
    for (const value of values) {
      const at = node.data.indexOf(value);
      if (at < 0) continue;
      const range = document.createRange();
      range.setStart(node, at);
      range.setEnd(node, at + value.length);
      const box = document.createElement("mark");
      box.className = "map-bad";
      range.surroundContents(box);
      break;
    }
  }
}

/** Step 4: batch draft writing, single-card reader, and multi-select list application. */
export const DraftStep: React.FC<Props> = ({
  run,
  cards,
  cid,
  viewMode,
  promptWriteAll,
  busy,
  model,
  act,
  onSelect,
  onViewModeChange,
  onDismissPrompt,
  onWrite,
  onWriteBatch,
  onMarkRead,
}) => {
  const mt = useCardText();
  const { t } = useI18n();
  const [tab, setTab] = useState<UpdateTab>("changes");
  const [editing, setEditing] = useState<string | null>(null);
  const [rewriting, setRewriting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [source, setSource] = useState<PageRef | null>(null);
  const [listFilter, setListFilter] = useState<DraftListFilter>("all");
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [notice, setNotice] = useState("");
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleInput, setTitleInput] = useState("");
  const [titleError, setTitleError] = useState<string | null>(null);
  const [splitOpen, setSplitOpen] = useState(false);
  /** A step that loses or publishes something doubtful, waiting for the user's yes. */
  const [asking, setAsking] = useState<{ message: string; detail?: string; go: () => void } | null>(null);
  const draftRef = useRef<HTMLDivElement | null>(null);
  const attentionRef = useRef<HTMLDivElement | null>(null);
  const markedReadRef = useRef<Set<string>>(new Set());

  const index = cards.findIndex((c) => c.cid === cid);
  const safeIndex = index >= 0 ? index : 0;
  const card = cards[safeIndex] ?? null;
  const draft = card?.draft ?? null;
  const update = asUpdate(draft);

  const approvedCards = useMemo(() => cards.filter((c) => cardApprovedCount(run, c.cid) > 0), [cards, run]);
  const missingCards = useMemo(() => approvedCards.filter((c) => !c.draft), [approvedCards]);
  const draftedCount = useMemo(() => cards.filter((c) => Boolean(c.draft)).length, [cards]);

  useEffect(() => {
    setEditing(null);
    setRewriting(false);
    setFeedback("");
    setTab("changes");
    setEditingTitle(false);
    setTitleError(null);
  }, [cid]);

  const handleSaveTitle = async () => {
    const next = titleInput.trim();
    if (!next || !card || next === card.title) {
      setEditingTitle(false);
      return;
    }
    try {
      await act(() => knowledgeApi.renameRunCard(run.id, card.cid, next));
      setEditingTitle(false);
    } catch (err) {
      setTitleError(err instanceof Error ? err.message : String(err));
    }
  };

  useLayoutEffect(() => {
    if (viewMode === "reader" && editing === null && draftRef.current && draft) {
      mark(draftRef.current, draft.unsupported);
    }
  });

  // Writing over drafts cannot be taken back, so it is always asked for.
  const rewrite = (targets: RunCardView[], go: () => void) => {
    const drafted = targets.filter((c) => c.draft);
    if (!drafted.length) return go();
    const edited = drafted.filter((c) => c.draft?.edited).map((c) => c.title);
    setAsking({
      message: mt("confirmRewrite", { count: drafted.length }),
      detail: edited.length ? mt("confirmRewriteEdited", { names: edited.join("、") }) : undefined,
      go,
    });
  };
  const publish = (targets: RunCardView[], go: () => void) => {
    const doubtful = targets.filter((c) => c.draft?.unsupported.length);
    if (!doubtful.length) return go();
    setAsking({
      message: mt("confirmUnsupported", { count: doubtful.length }),
      detail: doubtful.map((c) => `${c.title}：${c.draft?.unsupported.join("、")}`).join("；"),
      go,
    });
  };

  // Auto-mark draft as read when entering or switching to it in reader view.
  useEffect(() => {
    if (viewMode !== "reader" || !card || !draft || draft.read) return;
    const key = `${run.id}:${card.cid}:${draft.md}`;
    if (markedReadRef.current.has(key)) return;
    markedReadRef.current.add(key);
    onMarkRead(card.cid);
  }, [viewMode, run.id, card, draft, onMarkRead]);

  // ArrowLeft / ArrowRight navigation in reader view when not editing or typing.
  useEffect(() => {
    if (viewMode !== "reader" || cards.length <= 1) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (editing !== null || source !== null) return;
      if (document.querySelector('[role="dialog"]')) return;
      const target = e.target as HTMLElement | null;
      if (target && target.closest("input, textarea, select, [contenteditable='true']")) return;
      if (e.key === "ArrowLeft" && safeIndex > 0) {
        e.preventDefault();
        onSelect(cards[safeIndex - 1].cid);
      } else if (e.key === "ArrowRight" && safeIndex + 1 < cards.length) {
        e.preventDefault();
        onSelect(cards[safeIndex + 1].cid);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [viewMode, cards, safeIndex, editing, source, onSelect]);

  // Clear selection whenever cards vanish from current run or filter changes.
  const counts = useMemo(() => {
    const unread = cards.filter((c) => Boolean(c.draft && !c.draft.read)).length;
    const attention = cards.filter(needsAttention).length;
    const written = cards.filter(isWritten).length;
    return { all: cards.length, unread, attention, written };
  }, [cards]);

  const filteredCards = useMemo(() => {
    if (listFilter === "unread") return cards.filter((c) => Boolean(c.draft && !c.draft.read));
    if (listFilter === "attention") return cards.filter(needsAttention);
    if (listFilter === "written") return cards.filter(isWritten);
    return cards;
  }, [cards, listFilter]);

  const pickRef = useDragPick((ids, checked) => {
    setSelected((prev) => picked(prev, ids, checked));
  });

  const handleFilterChange = (next: DraftListFilter) => {
    setListFilter(next);
    setSelected(new Set());
  };

  const toggleRow = (targetCid: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(targetCid)) next.delete(targetCid);
      else next.add(targetCid);
      return next;
    });
  };

  const visibleIds = filteredCards.map((c) => c.cid);
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id));
  const toggleAllVisible = () => {
    setSelected(allVisibleSelected ? new Set() : new Set(visibleIds));
  };

  const selectedCards = filteredCards.filter((c) => selected.has(c.cid));
  const rewriteTargets = selectedCards.filter((c) => cardApprovedCount(run, c.cid) > 0).map((c) => c.cid);
  const applyTargets = selectedCards.filter((c) => Boolean(c.draft && !c.draft.written)).map((c) => c.cid);

  const summaryText =
    missingCards.length === 0 && draftedCount > 0
      ? mt("allDraftsReady", { count: draftedCount })
      : draftedCount > 0
        ? mt("someDraftsReady", { done: draftedCount, total: approvedCards.length || draftedCount })
        : mt("noDraftsYet");

  const startWriteAll = () => {
    setNotice("");
    onDismissPrompt();
    onWriteBatch({ only_missing: true });
  };

  const applyMany = async () => {
    const res = await act(() => knowledgeApi.applyManyDrafts(run.id, applyTargets));
    if (!res) return;
    setSelected(new Set());
    const skippedNames = res.skipped_existing
      .map((id) => cards.find((c) => c.cid === id)?.title ?? id)
      .join("、");
    if (res.skipped_existing.length > 0) {
      setNotice(
        mt(res.written_count > 0 ? "applyManySkipped" : "applyManyNone", {
          written: res.written_count,
          skipped: res.skipped_existing.length,
          names: skippedNames,
        })
      );
    } else {
      setNotice(mt("applyManyDone", { written: res.written_count }));
    }
  };

  const handleApplyMany = () => {
    if (!applyTargets.length) return;
    // Drafts that do not know the text of their card are skipped, so they are not at stake.
    const known = (c: RunCardView) => {
      const u = asUpdate(c.draft);
      return u ? !u.outdated : !c.body.trim();
    };
    publish(selectedCards.filter((c) => applyTargets.includes(c.cid) && known(c)), () => void applyMany());
  };

  const handleRewriteSelected = () => {
    if (!rewriteTargets.length) return;
    rewrite(selectedCards.filter((c) => rewriteTargets.includes(c.cid)), () => {
      setNotice("");
      onWriteBatch({ cids: rewriteTargets, only_missing: false });
    });
  };

  const goPrev = () => {
    if (safeIndex > 0) onSelect(cards[safeIndex - 1].cid);
  };
  const goNext = () => {
    if (safeIndex + 1 < cards.length) onSelect(cards[safeIndex + 1].cid);
  };

  const decideAndAdvance = (mode: "replace" | "append" | "keep") => {
    if (!card) return;
    const go = async () => {
      const res = await act(() => knowledgeApi.decideRunDraft(run.id, card.cid, mode));
      if (res) goNext();
    };
    if (mode === "keep") return void go();
    const outside = card.draft?.outside ?? 0;
    if (mode === "replace" && outside > 0) {
      setAsking({ message: mt("confirmReplaceOutside", { count: outside }), go: () => publish([card], () => void go()) });
    } else publish([card], () => void go());
  };

  const jumpToUnsupported = () => {
    const first = draftRef.current?.querySelector<HTMLElement>(".map-bad");
    if (first) {
      first.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    attentionRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const renderStatusBadges = (c: RunCardView) => {
    const d = c.draft;
    const items: React.ReactNode[] = [];
    if (!d) {
      items.push(
        <span key="none" className="muted">
          {cardApprovedCount(run, c.cid) > 0 ? mt("notWrittenYet") : mt("noItemsBadge")}
        </span>
      );
      if (c.body.trim()) {
        items.push(
          <span key="body" className="badge">
            {mt("hasBodyBadge")}
          </span>
        );
      }
      return items;
    }
    if (d.written) {
      items.push(
        <span key="written" className="badge done">
          {mt(`written_${d.written}`)}
        </span>
      );
    }
    if (d.unsupported.length > 0) {
      items.push(
        <span key="unsup" className="badge failed">
          {mt("unsupportedCount", { count: d.unsupported.length })}
        </span>
      );
    }
    if (d.unused.length > 0) {
      items.push(
        <span key="unused" className="badge running">
          {mt("unusedCount", { count: d.unused.length })}
        </span>
      );
    }
    const u = asUpdate(d);
    if (u) {
      items.push(
        <span key="update" className="badge">
          {u.added.total ? mt("updateNote", { count: u.added.total }) : mt("updateNoteNone")}
        </span>
      );
      if (u.outdated) {
        items.push(
          <span key="outdated" className="badge failed">
            {mt("outdatedBadge")}
          </span>
        );
      } else if (updateNeedsAttention(u)) {
        items.push(
          <span key="check" className="badge running">
            {mt("needsCheck")}
          </span>
        );
      }
    } else if (!d.written && c.body.trim()) {
      items.push(
        <span key="hasbody" className="badge running">
          {mt("hasBodyBadge")}
        </span>
      );
    }
    if (!items.length) {
      items.push(
        <span key="ready" className="badge">
          {mt("readyToWrite")}
        </span>
      );
    }
    return items;
  };

  const showPromptBanner = promptWriteAll && missingCards.length > 0;
  const approved = card ? cardApprovedCount(run, card.cid) > 0 : false;
  const hasExistingBody = Boolean(card?.body.trim());

  return (
    <div className="panel" onClickCapture={(e) => setSource((old) => citationAt(e) ?? old)}>
      {/* Step 4 top bar */}
      <div className="map-spread map-draft-topbar">
        <div className="map-row">
          <div className="map-row" role="tablist" aria-label={mt("step4")}>
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "reader"}
              className={viewMode === "reader" ? "primary" : ""}
              onClick={() => onViewModeChange("reader")}
            >
              {mt("viewReader")}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "list"}
              className={viewMode === "list" ? "primary" : ""}
              onClick={() => onViewModeChange("list")}
            >
              {mt("viewList")}
            </button>
          </div>
          <span className="muted">{summaryText}</span>
          {missingCards.length > 0 && <span className="muted">{mt("writeModel", { model })}</span>}
        </div>
        {missingCards.length > 0 && !showPromptBanner && (
          <button type="button" className="primary" disabled={busy} onClick={startWriteAll}>
            {mt("writeAllRemaining", { count: missingCards.length })}
          </button>
        )}
      </div>

      {showPromptBanner && (
        <div className="map-spread map-draft-prompt">
          <span>{mt("writeAllPromptHint", { count: missingCards.length })}</span>
          <div className="map-row">
            <button type="button" className="primary" disabled={busy} onClick={startWriteAll}>
              {mt("writeAllRemaining", { count: missingCards.length })}
            </button>
            <button type="button" onClick={onDismissPrompt}>
              ×
            </button>
          </div>
        </div>
      )}

      {viewMode === "reader" && card && (
        <>
          <div className="map-spread map-draft-reader-head">
            <div className="map-row map-draft-nav">
              <button type="button" disabled={safeIndex <= 0} onClick={goPrev}>
                {"< " + mt("prevCard")}
              </button>
              <span className="map-draft-pos">
                {safeIndex + 1} / {cards.length}
              </span>
              <button type="button" disabled={safeIndex + 1 >= cards.length} onClick={goNext}>
                {mt("nextCard") + " >"}
              </button>
              {editingTitle ? (
                <div className="map-card-title-inline">
                  <input
                    type="text"
                    className="map-card-title-input"
                    value={titleInput}
                    autoFocus
                    onChange={(e) => {
                      setTitleInput(e.target.value);
                      setTitleError(null);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void handleSaveTitle();
                      if (e.key === "Escape") setEditingTitle(false);
                    }}
                  />
                  <button
                    type="button"
                    className="primary btn-compact"
                    disabled={!titleInput.trim() || titleInput.trim() === card.title}
                    onClick={() => void handleSaveTitle()}
                  >
                    ✓
                  </button>
                  <button
                    type="button"
                    className="btn-compact"
                    onClick={() => setEditingTitle(false)}
                  >
                    ✕
                  </button>
                  {titleError && <span className="status-inline status-inline--error">{titleError}</span>}
                </div>
              ) : (
                <div className="map-card-title-inline">
                  <h3>{card.title}</h3>
                  <button
                    type="button"
                    className="btn-link"
                    title={t("knowledge.rename")}
                    onClick={() => {
                      setTitleInput(card.title);
                      setTitleError(null);
                      setEditingTitle(true);
                    }}
                  >
                    ✎
                  </button>
                </div>
              )}
            </div>
            {draft && (
              <div className="map-row">
                {draft.unsupported.length > 0 && (
                  <button
                    type="button"
                    className="badge failed map-draft-jump"
                    onClick={jumpToUnsupported}
                  >
                    {mt("unsupportedJump", { count: draft.unsupported.length })}
                  </button>
                )}
                {draft.unused.length > 0 && (
                  <span className="badge running">
                    {mt("unusedCount", { count: draft.unused.length })}
                  </span>
                )}
                <button type="button" disabled={busy} onClick={() => setRewriting((v) => !v)}>
                  {mt("rewrite")}
                </button>
                {(card.card_id || card.existing_id) && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setSplitOpen(true)}
                  >
                    {t("knowledge.split")}
                  </button>
                )}
                {editing === null ? (
                  <button
                    type="button"
                    disabled={Boolean(draft.written)}
                    onClick={() => setEditing(draft.md)}
                  >
                    {mt("editDraft")}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      const text = editing;
                      setEditing(null);
                      void act(() => knowledgeApi.editRunDraft(run.id, card.cid, text));
                    }}
                  >
                    {mt("doneEditing")}
                  </button>
                )}
              </div>
            )}
          </div>

          {update && (
            <div className="map-spread" style={{ marginBottom: 10 }}>
              <UpdateSources draft={update} />
              {editing === null && (
                <div className="map-row" role="tablist" aria-label={card.title}>
                  {(["changes", "whole", "current"] as const).map((key) => (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      aria-selected={tab === key}
                      className={tab === key ? "primary" : ""}
                      onClick={() => setTab(key)}
                    >
                      {mt(key === "changes" ? "seeChanges" : key === "whole" ? "seeWhole" : "seeCurrent")}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          {update?.outdated && <div className="status-inline status-inline--error">{mt("outdated")}</div>}

          {!draft ? (
            <div className="map-draft-single">
              {!approved && <p className="muted">{mt("noApproved")}</p>}
              <button
                type="button"
                className="primary"
                disabled={!approved || busy}
                onClick={() => onWrite(card.cid, "")}
              >
                {mt("writeText")}
              </button>
            </div>
          ) : (
            <>
              {rewriting && (
                <div className="map-row" style={{ marginBottom: 10 }}>
                  <input
                    type="text"
                    autoFocus
                    style={{ flex: 1 }}
                    placeholder={mt("rewriteHint")}
                    value={feedback}
                    onChange={(e) => setFeedback(e.target.value)}
                  />
                  <button
                    type="button"
                    className="primary"
                    disabled={busy}
                    onClick={() =>
                      rewrite([card], () => {
                        setRewriting(false);
                        onWrite(card.cid, feedback);
                      })
                    }
                  >
                    {mt("apply")}
                  </button>
                </div>
              )}

              {update ? (
                <div className="map-draft-single">
                  {editing !== null ? (
                    <textarea rows={18} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
                  ) : tab === "current" ? (
                    <MarkdownBody markdown={card.body} />
                  ) : (
                    <div ref={draftRef} key={`${tab}${draft.rendered}`}>
                      <UpdateText draft={update} whole={tab === "whole"} />
                    </div>
                  )}
                </div>
              ) : hasExistingBody ? (
                <div className="map-cols">
                  <div className="map-box">
                    <div className="muted" style={{ marginBottom: 6 }}>
                      {mt("currentText")}
                    </div>
                    <MarkdownBody markdown={card.body} />
                  </div>
                  <div className="map-box">
                    <div className="muted" style={{ marginBottom: 6 }}>
                      {mt("draft")} · {mt("draftHint")}
                    </div>
                    {editing === null ? (
                      <div ref={draftRef} key={draft.rendered}>
                        <MarkdownBody markdown={draft.rendered} />
                      </div>
                    ) : (
                      <textarea rows={18} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
                    )}
                  </div>
                </div>
              ) : (
                <div className="map-draft-single">
                  <div className="muted" style={{ marginBottom: 6 }}>
                    {mt("draft")} · {mt("draftHint")}
                  </div>
                  {editing === null ? (
                    <div ref={draftRef} key={draft.rendered}>
                      <MarkdownBody markdown={draft.rendered} />
                    </div>
                  ) : (
                    <textarea rows={18} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
                  )}
                </div>
              )}

              {update && <UpdateChecks draft={update} />}
              {(draft.unsupported.length > 0 || draft.unused.length > 0) && (
                <div className="map-box" ref={attentionRef}>
                  <strong>{mt("attention")}</strong>
                  {draft.unsupported.map((value) => (
                    <div key={value}>{mt("unsupportedHint", { value })}</div>
                  ))}
                  {draft.unused.length > 0 && (
                    <div className="map-unused-section">
                      <div className="muted" style={{ marginBottom: 6 }}>{mt("unused")}</div>
                      <ul className="map-unused-list">
                        {draft.unused.map((i) => (
                          <li key={i.n} className="map-unused-item">
                            <span className="badge map-unused-badge">#{i.n}</span>
                            <div className="map-unused-text">
                              <MarkdownBody markdown={i.text} />
                            </div>
                            <button
                              type="button"
                              className="btn-link map-unused-page"
                              onClick={() => setSource({ workspaceId: i.workspace_id, page: i.page, find: i.text.slice(0, 40) })}
                            >
                              {i.short} p.{i.page}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              <div className="map-spread map-draft-footer">
                <span className="muted">
                  {draft.written ? mt(`written_${draft.written}`) : mt(update ? "keepsOld" : "beforeWrite")}
                </span>
                {!draft.written && editing === null && (
                  <div className="map-row">
                    {hasExistingBody && !update ? (
                      <>
                        <button type="button" onClick={() => decideAndAdvance("keep")}>
                          {mt("keepCurrent")}
                        </button>
                        <button
                          type="button"
                          className={draft.outside > 0 ? "primary" : ""}
                          onClick={() => decideAndAdvance("append")}
                        >
                          {mt("appendText")}
                        </button>
                        <button
                          type="button"
                          className={draft.outside > 0 ? "" : "primary"}
                          onClick={() => decideAndAdvance("replace")}
                        >
                          {mt("replaceText")}
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          disabled={safeIndex + 1 >= cards.length}
                          onClick={goNext}
                        >
                          {mt("skipAndNext")}
                        </button>
                        <button
                          type="button"
                          className="primary"
                          disabled={update?.outdated}
                          onClick={() => decideAndAdvance("replace")}
                        >
                          {mt("writeCard")}
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </>
      )}

      {viewMode === "list" && (
        <>
          <div className="map-spread">
            <div className="map-row" role="tablist">
              {(["all", "unread", "attention", "written"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  role="tab"
                  aria-selected={listFilter === key}
                  className={listFilter === key ? "primary" : ""}
                  onClick={() => handleFilterChange(key)}
                >
                  {mt(
                    key === "all"
                      ? "tabAll"
                      : key === "unread"
                        ? "tabUnread"
                        : key === "attention"
                          ? "tabAttention"
                          : "tabWritten",
                    { count: counts[key] }
                  )}
                </button>
              ))}
            </div>
            <div className="map-row">
              <button
                type="button"
                disabled={busy || rewriteTargets.length === 0}
                onClick={handleRewriteSelected}
              >
                {mt("rewriteSelected", { count: rewriteTargets.length })}
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy || applyTargets.length === 0}
                onClick={handleApplyMany}
              >
                {mt("applySelected", { count: applyTargets.length })}
              </button>
            </div>
          </div>

          {notice && (
            <div className="status-inline" style={{ marginTop: 8 }}>
              {notice}
            </div>
          )}

          <div className="map-draft-table-wrap" ref={pickRef}>
            <table className="map-draft-table">
              <thead>
                <tr>
                  <th className="is-pick" data-pick-column>
                    <input
                      type="checkbox"
                      data-tick="single"
                      aria-label={mt("colPick")}
                      checked={allVisibleSelected}
                      onChange={toggleAllVisible}
                    />
                  </th>
                  <th>{mt("colCard")}</th>
                  <th className="is-num">{mt("count")}</th>
                  <th className="is-read">{mt("colRead")}</th>
                  <th>{mt("colDraftStatus")}</th>
                  <th className="is-action" />
                </tr>
              </thead>
              <tbody>
                {filteredCards.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      {mt("noMatchingCards")}
                    </td>
                  </tr>
                ) : (
                  filteredCards.map((c) => {
                    const checked = selected.has(c.cid);
                    return (
                      <tr key={c.cid} data-pick-id={c.cid} className={checked ? "is-selected" : ""}>
                        <td className="is-pick" data-pick-column>
                          <input
                            type="checkbox"
                            data-tick="row"
                            aria-label={c.title}
                            checked={checked}
                            onChange={() => toggleRow(c.cid)}
                          />
                        </td>
                        <td>
                          <strong>{c.title}</strong>
                        </td>
                        <td className="is-num">{cardApprovedCount(run, c.cid)}</td>
                        <td className="is-read">
                          {c.draft ? (
                            <span className={c.draft.read ? "muted" : "badge running"}>
                              {c.draft.read ? mt("readBadge") : mt("unreadBadge")}
                            </span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td>
                          <span className="map-draft-badges">{renderStatusBadges(c)}</span>
                        </td>
                        <td className="is-action">
                          <button
                            type="button"
                            onClick={() => {
                              onSelect(c.cid);
                              onViewModeChange("reader");
                            }}
                          >
                            {mt("readBtn")}
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      <PageImageModal source={source} onClose={() => setSource(null)} />
      {splitOpen && card && (card.card_id || card.existing_id) && (
        <SplitCardDialog
          cardId={card.card_id || card.existing_id}
          cardTitle={card.title}
          runId={run.id}
          open={splitOpen}
          onClose={() => setSplitOpen(false)}
          onApplied={() => {
            void act(() => knowledgeApi.getMappingRun(run.id));
          }}
        />
      )}
      <ConfirmModal
        open={Boolean(asking)}
        title={mt("confirmTitle")}
        message={asking?.message ?? ""}
        detail={asking?.detail}
        onConfirm={() => {
          setAsking(null);
          asking?.go();
        }}
        onCancel={() => setAsking(null)}
      />
    </div>
  );
};
