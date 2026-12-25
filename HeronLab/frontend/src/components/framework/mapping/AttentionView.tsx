import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, type Duplicate, type DuplicateAction, type ItemHome, type RunItem } from "../../../api";
import { useI18n } from "../../../i18n";
import { MarkdownBody } from "../../MarkdownReader";
import { useMappingText } from "../../mappingText";
import { PageThumb, type PageRef } from "../../PageImage";
import { doubtWords } from "../doubtWords";
import { doubtValue, type DoubtDecision, type TextDoubt } from "../TextDoubtList";
import { picked as dragPicked, useDragPick } from "../useDragPick";
import type { HomeChange, ReviewTarget } from "./MappingReview";

export const ATTENTION_ID = "__attention__";

export type ItemDoubt = RunItem["doubts"][number];

export interface UniqueDoubt {
  uid: string;
  item: RunItem;
  doubt: ItemDoubt;
  page: number;
  cardIds: string[];
}

export function doubtUid(item: RunItem, doubt: TextDoubt): string {
  return `${item.source.module}/${item.source.kind}/${item.workspace_id}/${item.key}/${doubt.id}`;
}

export function collectDoubts(items: RunItem[], homes: Record<string, ItemHome>): UniqueDoubt[] {
  const seen = new Map<string, UniqueDoubt>();
  for (const item of items) {
    if (item.gone) continue;
    const cids = homes[String(item.n)]?.cids ?? [];
    for (const doubt of item.doubts) {
      if (doubt.history) continue;
      const uid = doubtUid(item, doubt);
      const existing = seen.get(uid);
      if (existing) {
        for (const c of cids) {
          if (!existing.cardIds.includes(c)) existing.cardIds.push(c);
        }
      } else {
        seen.set(uid, { uid, item, doubt, page: doubt.page ?? item.page, cardIds: [...cids] });
      }
    }
  }
  return [...seen.values()];
}

export interface AttentionSummary {
  total: number;
  textCount: number;
  homeCount: number;
  dupCount: number;
  byCard: Record<string, number>;
}

/** Shared pending counts for both the sidebar and the single-page attention view. */
export function attentionSummary(
  items: RunItem[],
  homes: Record<string, ItemHome>,
  duplicates: Duplicate[],
  cardIds: string[],
  reviewUnsureDuplicates: boolean
): AttentionSummary {
  const doubts = collectDoubts(items, homes).filter((entry) => !entry.doubt.confident && !entry.doubt.decision);
  const openHomes = items.filter((item) => {
    const home = homes[String(item.n)];
    // An item whose text waits is counted once, with its doubts.
    return !item.gone && !item.blocked && home && !home.dropped && !home.approved;
  });
  const openDups = duplicates.filter((d) => !d.status);
  const byCard: Record<string, number> = Object.fromEntries(cardIds.map((id) => [id, 0]));
  for (const entry of doubts) {
    for (const c of entry.cardIds) {
      if (c in byCard) byCard[c] += 1;
    }
  }
  for (const item of openHomes) {
    for (const c of homes[String(item.n)]?.cids ?? []) {
      if (c in byCard) byCard[c] += 1;
    }
  }
  if (reviewUnsureDuplicates) {
    for (const dup of openDups) {
      const touched = new Set<string>();
      for (const n of dup.ns) {
        for (const c of homes[String(n)]?.cids ?? []) {
          if (c in byCard) touched.add(c);
        }
      }
      for (const c of touched) byCard[c] += 1;
    }
  }
  return {
    total: doubts.length + openHomes.length + (reviewUnsureDuplicates ? openDups.length : 0),
    textCount: doubts.length,
    homeCount: openHomes.length,
    dupCount: openDups.length,
    byCard,
  };
}

const toggled = <T,>(set: Set<T>, value: T) => {
  const next = new Set(set);
  if (!next.delete(value)) next.add(value);
  return next;
};

const STATE_KEY = {
  accept: "doubt.accepted",
  keep: "doubt.kept",
  custom: "doubt.edited",
} as const;

interface AttentionViewProps {
  items: RunItem[];
  targets: ReviewTarget[];
  targetWord: string;
  changeTargetLabel: string;
  homes: Record<string, ItemHome>;
  duplicates: Duplicate[];
  otherItems: RunItem[];
  reviewUnsureDuplicates: boolean;
  byRule: number;
  skipped: number;
  onHomes: (change: HomeChange) => Promise<void>;
  onDuplicates?: (ids: string[], action: DuplicateAction) => void;
  onConfirmByRule: () => Promise<void>;
  onOpenMove: (numbers: number[], cids: string[]) => void;
  onOpenNew?: (numbers: number[]) => void;
  onOpenPage: (ref: PageRef) => void;
  onTextChanged: () => Promise<void>;
}

export const AttentionView: React.FC<AttentionViewProps> = ({
  items,
  targets,
  targetWord,
  changeTargetLabel,
  homes,
  duplicates,
  otherItems,
  reviewUnsureDuplicates,
  byRule,
  skipped,
  onHomes,
  onDuplicates,
  onConfirmByRule,
  onOpenMove,
  onOpenNew,
  onOpenPage,
  onTextChanged,
}) => {
  const mt = useMappingText();
  const { t } = useI18n();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<"needs" | "all">("needs");
  const [showConfirmed, setShowConfirmed] = useState(false);
  const [autoAdvance, setAutoAdvance] = useState(true);
  const [dupsOpen, setDupsOpen] = useState(reviewUnsureDuplicates);
  const [showDecided, setShowDecided] = useState(false);
  const [sessionDecided, setSessionDecided] = useState<string[]>([]);
  const [tickedDoubts, setTickedDoubts] = useState<Set<string>>(new Set());
  const [tickedHomes, setTickedHomes] = useState<Set<number>>(new Set());
  const [focusedKey, setFocusedKey] = useState("");
  const [customDraft, setCustomDraft] = useState<{ uid: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setDupsOpen(reviewUnsureDuplicates);
  }, [reviewUnsureDuplicates]);

  const titles = useMemo(() => Object.fromEntries(targets.map((x) => [x.id, x.title])), [targets]);
  const byNumber = useMemo(
    () => new Map([...items, ...otherItems].map((i) => [i.n, i])),
    [items, otherItems]
  );
  const allDoubts = useMemo(() => collectDoubts(items, homes), [items, homes]);
  const doubtByUid = useMemo(() => new Map(allDoubts.map((d) => [d.uid, d])), [allDoubts]);
  const openDoubts = useMemo(
    () => allDoubts.filter((entry) => !entry.doubt.confident && !entry.doubt.decision),
    [allDoubts]
  );
  const decidedHere = useMemo(
    () =>
      sessionDecided
        .map((uid) => doubtByUid.get(uid))
        .filter((x): x is UniqueDoubt => Boolean(x && x.doubt.decision)),
    [sessionDecided, doubtByUid]
  );

  const nonGoneItems = useMemo(() => items.filter((i) => !i.gone), [items]);
  const confirmedItems = useMemo(
    () => nonGoneItems.filter((i) => homes[String(i.n)]?.approved),
    [nonGoneItems, homes]
  );
  const unconfirmedItems = useMemo(
    () => nonGoneItems.filter((i) => !homes[String(i.n)]?.approved),
    [nonGoneItems, homes]
  );
  const openHomes = useMemo(
    () => unconfirmedItems.filter((i) => !i.blocked && homes[String(i.n)] && !homes[String(i.n)].dropped),
    [unconfirmedItems, homes]
  );
  const openDups = useMemo(() => duplicates.filter((d) => !d.status), [duplicates]);

  const queue = useMemo(
    () => [
      ...openDoubts.map((entry) => `d:${entry.uid}`),
      ...openHomes.map((item) => `h:${item.n}`),
      ...(reviewUnsureDuplicates ? openDups.map((d) => `p:${d.id}`) : []),
    ],
    [openDoubts, openHomes, openDups, reviewUnsureDuplicates]
  );

  useEffect(() => {
    if (!queue.length) {
      if (focusedKey) setFocusedKey("");
      return;
    }
    if (!queue.includes(focusedKey)) setFocusedKey(queue[0]);
  }, [queue, focusedKey]);

  const currentPos = queue.indexOf(focusedKey);
  const activeKey = currentPos >= 0 ? focusedKey : queue[0] ?? "";
  const activeIndex = currentPos >= 0 ? currentPos : queue.length ? 0 : -1;

  const focusAndScroll = (key: string) => {
    setView("needs");
    setFocusedKey(key);
    if (key.startsWith("p:")) setDupsOpen(true);
    window.requestAnimationFrame(() => {
      const escaped = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(key) : key;
      rootRef.current?.querySelector(`[data-focus-key="${escaped}"]`)?.scrollIntoView({
        block: "nearest",
        behavior: "smooth",
      });
    });
  };

  const stepFocus = (delta: number) => {
    if (!queue.length) return;
    const nextIdx = (activeIndex + delta + queue.length) % queue.length;
    focusAndScroll(queue[nextIdx]);
  };

  // Text doubt selection metrics & skip hints
  const chosenDoubts = openDoubts.filter((entry) => tickedDoubts.has(entry.uid));
  const toAcceptDoubts = chosenDoubts.filter(
    (entry) => entry.doubt.to && (entry.doubt.decision !== "accept" || entry.doubt.auto)
  );
  const toKeepDoubts = chosenDoubts.filter((entry) => !entry.doubt.decision);
  const noSuggestionCount = chosenDoubts.filter((entry) => !entry.doubt.to).length;
  const alreadyAcceptedCount = chosenDoubts.filter(
    (entry) => entry.doubt.to && entry.doubt.decision === "accept" && !entry.doubt.auto
  ).length;
  const skipAcceptCount = noSuggestionCount + alreadyAcceptedCount;
  const skipAcceptReasons = [
    noSuggestionCount ? t("doubt.skipNoSuggestion", { count: noSuggestionCount }) : "",
    alreadyAcceptedCount ? t("doubt.skipAlreadyAccepted", { count: alreadyAcceptedCount }) : "",
  ]
    .filter(Boolean)
    .join("，");

  // Home selection metrics & skip hint
  const chosenHomes = openHomes.filter((item) => tickedHomes.has(item.n));
  const approvableHomes = chosenHomes.filter(
    (item) => !item.blocked && (homes[String(item.n)]?.cids.length ?? 0) > 0
  );
  const skippedHomeCount = chosenHomes.length - approvableHomes.length;

  const decideDoubts = async (
    entries: UniqueDoubt[],
    decision: DoubtDecision,
    custom = "",
    fromFocused = false
  ) => {
    if (!entries.length) return;
    const nextAfter =
      fromFocused && autoAdvance && decision !== "" && activeIndex >= 0
        ? queue.slice(activeIndex + 1).find((k) => !entries.some((e) => `d:${e.uid}` === k)) ??
          queue.slice(0, activeIndex).find((k) => !entries.some((e) => `d:${e.uid}` === k)) ??
          ""
        : "";
    setBusy(true);
    setError("");
    try {
      for (const entry of entries) {
        await api.decideMaterialDoubt(entry.item, entry.doubt.id, decision, custom);
      }
      if (decision) {
        setSessionDecided((old) => [...new Set([...old, ...entries.map((e) => e.uid)])]);
        setTickedDoubts((old) => {
          const next = new Set(old);
          for (const e of entries) next.delete(e.uid);
          return next;
        });
      }
      setCustomDraft(null);
      await onTextChanged();
      if (nextAfter) focusAndScroll(nextAfter);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const pickDoubts = useDragPick((ids, on) => setTickedDoubts((old) => dragPicked(old, ids, on)));
  const pickHomes = useDragPick((ids, on) =>
    setTickedHomes((old) => dragPicked(old, ids.map(Number), on))
  );

  const openPageBadge = (item: RunItem, find = "") =>
    item.page > 0 ? (
      <button
        type="button"
        className="badge"
        onClick={(e) => {
          e.stopPropagation();
          onOpenPage({ workspaceId: item.workspace_id, page: item.page, find });
        }}
      >
        {item.short} {item.page}
      </button>
    ) : (
      <span className="badge">{item.short}</span>
    );

  const jumpToItemDoubt = (item: RunItem) => {
    const first = openDoubts.find(
      (entry) =>
        entry.item.workspace_id === item.workspace_id &&
        entry.item.key === item.key &&
        item.doubts.some((d) => d.id === entry.doubt.id)
    );
    if (first) focusAndScroll(`d:${first.uid}`);
  };

  const renderItemRow = (item: RunItem) => {
    const home = homes[String(item.n)];
    const hasCids = (home?.cids.length ?? 0) > 0;
    const isApproved = Boolean(home?.approved);
    return (
      <div
        key={item.n}
        data-focus-key={`h:${item.n}`}
        data-pick-id={view === "needs" ? item.n : undefined}
        className={`map-attn-row${activeKey === `h:${item.n}` && view === "needs" ? " is-focused" : ""}`}
        onClick={() => view === "needs" && setFocusedKey(`h:${item.n}`)}
      >
        {view === "needs" && (
          <input
            type="checkbox"
            data-tick="row"
            aria-label={item.text}
            checked={tickedHomes.has(item.n)}
            onChange={(e) => {
              e.stopPropagation();
              setTickedHomes((s) => toggled(s, item.n));
            }}
          />
        )}
        <div className="map-attn-main">
          <div className="map-attn-text">
            <MarkdownBody className="md-inline" markdown={item.text} />
          </div>
          <div className="map-row map-attn-meta">
            <span className="badge">{mt(`kind_${item.kind}` as "kind_fact")}</span>
            {openPageBadge(item)}
            {isApproved && (
              <span className="badge done">{mt(home?.auto ? "auto" : "approved")}</span>
            )}
            {home?.dropped && <span className="badge">{mt("dropped")}</span>}
            {item.blocked && (
              <button
                type="button"
                className="badge running"
                onClick={(e) => {
                  e.stopPropagation();
                  jumpToItemDoubt(item);
                }}
              >
                {mt("checkFirst")}
              </button>
            )}
            {hasCids ? (
              <span className="muted">
                {mt("aiSuggestedTarget")}: {home.cids.map((c) => titles[c] || c).join(", ")}
              </span>
            ) : (
              <span className="muted">{home?.reason || mt("unassigned", { count: 1 })}</span>
            )}
          </div>
        </div>
        <div className="map-row map-attn-actions">
          {home?.dropped ? (
            <button
              type="button"
              className="doubt-btn"
              onClick={(e) => {
                e.stopPropagation();
                void onHomes({ action: "restore", numbers: [item.n] });
              }}
            >
              {mt("restore")}
            </button>
          ) : (
            <>
              <button
                type="button"
                className="doubt-btn"
                onClick={(e) => {
                  e.stopPropagation();
                  onOpenMove([item.n], home?.cids ?? []);
                }}
              >
                {hasCids ? changeTargetLabel : mt("moveTo")}
              </button>
              {!hasCids && onOpenNew && (
                <button
                  type="button"
                  className="doubt-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenNew([item.n]);
                  }}
                >
                  {mt("newTarget", { target: targetWord })}
                </button>
              )}
              {!hasCids && (
                <button
                  type="button"
                  className="doubt-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    void onHomes({ action: "drop", numbers: [item.n] });
                  }}
                >
                  {mt("drop")}
                </button>
              )}
              {isApproved && (
                <button
                  type="button"
                  className="doubt-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    void onHomes({ action: "reopen", numbers: [item.n] });
                  }}
                >
                  {mt("reopen", { count: 1 })}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    );
  };

  const renderDuplicate = (d: Duplicate) => (
    <div
      key={d.id}
      data-focus-key={`p:${d.id}`}
      className={`map-box${activeKey === `p:${d.id}` ? " is-selected" : ""}`}
      onClick={() => setFocusedKey(`p:${d.id}`)}
    >
      <div className="map-spread">
        <div className="map-row">
          <span className={`badge ${d.type === "same" ? "done" : "running"}`}>{mt(d.type)}</span>
          <span className="muted">{d.note || mt(d.type === "same" ? "sameHint" : "differsHint")}</span>
        </div>
        {onDuplicates && (
          <div className="map-row">
            <button
              type="button"
              className="doubt-btn"
              onClick={(e) => {
                e.stopPropagation();
                onDuplicates([d.id], "approve");
              }}
            >
              {mt("approve", { count: 1 })}
            </button>
            <button
              type="button"
              className="doubt-btn"
              onClick={(e) => {
                e.stopPropagation();
                onDuplicates([d.id], "reject");
              }}
            >
              {mt("notDup")}
            </button>
            <button
              type="button"
              className="doubt-btn"
              onClick={(e) => {
                e.stopPropagation();
                onDuplicates([d.id], d.type === "same" ? "differs" : "same");
              }}
            >
              {mt(d.type === "same" ? "makeDiffers" : "makeSame")}
            </button>
          </div>
        )}
      </div>
      <div className="map-cols">
        {d.ns.map((n) => {
          const item = byNumber.get(n);
          return item ? (
            <div key={n} className="map-box">
              <div className="map-row">
                <strong>{item.book}</strong>
                {openPageBadge(item)}
                {otherItems.includes(item) && <span className="badge">{mt("hadBefore")}</span>}
              </div>
              <MarkdownBody className="md-inline" markdown={item.text} />
            </div>
          ) : null;
        })}
      </div>
    </div>
  );

  return (
    <div className="panel map-attention" ref={rootRef}>
      {byRule > 0 && (
        <div className="map-spread map-box">
          <span>{mt("byRuleHint", { count: byRule })}</span>
          <button type="button" onClick={() => void onConfirmByRule()}>
            {mt("byRule", { count: byRule })}
          </button>
        </div>
      )}
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {skipped > 0 && <div className="status-inline">{mt("skipped", { count: skipped })}</div>}

      <div className="map-spread map-attn-topbar">
        <div className="map-row">
          <button type="button" className={view === "needs" ? "primary" : ""} onClick={() => setView("needs")}>
            {mt("needsYouTab", { count: queue.length })}
          </button>
          <button type="button" className={view === "all" ? "primary" : ""} onClick={() => setView("all")}>
            {mt(showConfirmed ? "allItemsExpandedTab" : "allItemsTab", {
              total: nonGoneItems.length,
              confirmed: confirmedItems.length,
            })}
          </button>
        </div>
        {view === "needs" && (
          <div className="map-row map-attn-stepper">
            <button
              type="button"
              className="doubt-btn"
              disabled={!queue.length}
              onClick={() => stepFocus(-1)}
            >
              ‹ {mt("prevPlace")}
            </button>
            <span className="map-attn-pos">
              {queue.length ? `${activeIndex + 1} / ${queue.length}` : "0 / 0"}
            </span>
            <button
              type="button"
              className="doubt-btn"
              disabled={!queue.length}
              onClick={() => stepFocus(1)}
            >
              {mt("nextPlace")} ›
            </button>
          </div>
        )}
      </div>

      {view === "needs" ? (
        <>
          {queue.length === 0 && decidedHere.length === 0 && openDups.length === 0 && (
            <p className="muted map-attn-empty">{mt("allClear")}</p>
          )}

          {/* Section 1: Text doubts */}
          {(openDoubts.length > 0 || decidedHere.length > 0) && (
            <section className="map-attn-section" ref={pickDoubts}>
              <div className="map-spread map-attn-head">
                <div className="map-row">
                  <h3>{mt("textToCheck", { count: openDoubts.length })}</h3>
                  <label className="map-row muted map-attn-opt">
                    <input
                      type="checkbox"
                      data-tick="single"
                      checked={autoAdvance}
                      onChange={(e) => setAutoAdvance(e.target.checked)}
                    />
                    {mt("autoAdvance")}
                  </label>
                </div>
                {openDoubts.length > 0 && (
                  <div className="map-row">
                    <label className="map-row muted map-attn-opt">
                      <input
                        type="checkbox"
                        data-tick="single"
                        checked={chosenDoubts.length === openDoubts.length}
                        onChange={() =>
                          setTickedDoubts(
                            chosenDoubts.length === openDoubts.length
                              ? new Set()
                              : new Set(openDoubts.map((d) => d.uid))
                          )
                        }
                      />
                      {mt("selectAll")}
                    </label>
                    <button
                      type="button"
                      className="doubt-btn"
                      disabled={busy || !toKeepDoubts.length}
                      onClick={() => void decideDoubts(toKeepDoubts, "keep")}
                    >
                      {mt("keepTicked", { count: toKeepDoubts.length })}
                    </button>
                    <button
                      type="button"
                      className="doubt-btn"
                      disabled={busy || !toAcceptDoubts.length}
                      onClick={() => void decideDoubts(toAcceptDoubts, "accept")}
                    >
                      {mt("acceptTicked", { count: toAcceptDoubts.length })}
                    </button>
                  </div>
                )}
              </div>
              {skipAcceptCount > 0 && (
                <div className="doubt-skip-hint">
                  {t("doubt.skipAcceptHint", { count: skipAcceptCount, reasons: skipAcceptReasons })}
                </div>
              )}

              {openDoubts.map((entry) => {
                const { uid, item, doubt, page } = entry;
                const key = `d:${uid}`;
                const isFocused = activeKey === key;
                const isEditing = customDraft?.uid === uid;
                return (
                  <div
                    key={uid}
                    data-focus-key={key}
                    data-doubt={doubt.id}
                    data-pick-id={uid}
                    className={`map-attn-doubt${isFocused ? " is-focused" : ""}`}
                    onClick={() => setFocusedKey(key)}
                  >
                    <div className="map-attn-doubt-row">
                      <input
                        type="checkbox"
                        data-tick="row"
                        aria-label={t("doubt.tick", { text: doubt.from })}
                        checked={tickedDoubts.has(uid)}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => setTickedDoubts((s) => toggled(s, uid))}
                      />
                      <span className="doubt-word">
                        <span className="doubt-in">{doubt.from}</span>
                        {doubt.to ? (
                          <>
                            {" → "}
                            <span>{doubt.to}</span>
                          </>
                        ) : null}
                      </span>
                      {page > 0 && (
                        <button
                          type="button"
                          className="badge"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenPage({ workspaceId: item.workspace_id, page, find: doubt.from });
                          }}
                        >
                          {mt("pageNo", { page })}
                        </button>
                      )}
                      <span className="badge running">{t("doubt.unsure")}</span>
                    </div>

                    {isFocused && (
                      <div className="map-attn-doubt-detail" onClick={(e) => e.stopPropagation()}>
                        {page > 0 && (
                          <div className="map-attn-thumb">
                            <PageThumb
                              workspaceId={item.workspace_id}
                              page={page}
                              find={doubt.from}
                              label={mt("enlargePage")}
                              onOpen={onOpenPage}
                            />
                            <div className="muted map-attn-thumb-hint">{mt("enlargePage")}</div>
                          </div>
                        )}
                        <div className="map-attn-doubt-body">
                          {doubt.context && (
                            <blockquote className="doubt-context">
                              {doubtWords(doubt.context.before)}
                              <strong>{doubtWords(doubt.context.word)}</strong>
                              {doubtWords(doubt.context.after)}
                            </blockquote>
                          )}
                          <div className="doubt-hint">
                            {doubt.reason}
                            {!doubt.to && `${doubt.reason ? " · " : ""}${t("doubt.noSuggestion")}`}
                          </div>
                          {!isEditing ? (
                            <div className="doubt-actions">
                              {doubt.to && (
                                <button
                                  type="button"
                                  className="doubt-btn primary"
                                  disabled={busy}
                                  onClick={() => void decideDoubts([entry], "accept", "", true)}
                                >
                                  {t("doubt.accept")}
                                </button>
                              )}
                              <button
                                type="button"
                                className="doubt-btn"
                                disabled={busy}
                                onClick={() => void decideDoubts([entry], "keep", "", true)}
                              >
                                {t("doubt.keep")}
                              </button>
                              <button
                                type="button"
                                className="doubt-btn"
                                disabled={busy}
                                onClick={() =>
                                  setCustomDraft({ uid, text: doubt.custom || doubt.to || doubt.from })
                                }
                              >
                                {t("doubt.own")}
                              </button>
                            </div>
                          ) : (
                            <form
                              className="doubt-actions"
                              onSubmit={(e) => {
                                e.preventDefault();
                                void decideDoubts([entry], "custom", customDraft.text, true);
                              }}
                            >
                              <input
                                type="text"
                                autoFocus
                                aria-label={t("doubt.replacement", { text: doubt.from })}
                                value={customDraft.text}
                                onChange={(e) => setCustomDraft({ uid, text: e.target.value })}
                              />
                              <button
                                type="submit"
                                className="doubt-btn primary"
                                disabled={busy || !customDraft.text.trim()}
                              >
                                {t("doubt.apply")}
                              </button>
                              <button
                                type="button"
                                className="doubt-btn"
                                onClick={() => setCustomDraft(null)}
                              >
                                {t("common.cancel")}
                              </button>
                            </form>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}

              {decidedHere.length > 0 && (
                <div className="map-attn-decided">
                  <button
                    type="button"
                    className="panel-collapse-heading"
                    aria-expanded={showDecided}
                    onClick={() => setShowDecided((v) => !v)}
                  >
                    <svg viewBox="0 0 24 24" width="13" height="13" fill="currentColor" aria-hidden="true">
                      {showDecided ? (
                        <polygon points="4,7 20,7 12,18" />
                      ) : (
                        <polygon points="7,4 18,12 7,20" />
                      )}
                    </svg>
                    <span>{mt("decidedHere", { count: decidedHere.length })}</span>
                  </button>
                  {showDecided &&
                    decidedHere.map((entry) => (
                      <div key={entry.uid} data-doubt={entry.doubt.id} className="map-spread map-attn-decided-row">
                        <span>
                          {entry.doubt.from} → {doubtValue(entry.doubt)}{" "}
                          <span className="badge">
                            {t(STATE_KEY[entry.doubt.decision as Exclude<DoubtDecision, "">])}
                          </span>
                        </span>
                        <button
                          type="button"
                          className="doubt-btn"
                          disabled={busy}
                          onClick={() => void decideDoubts([entry], "")}
                        >
                          {t("doubt.undo")}
                        </button>
                      </div>
                    ))}
                </div>
              )}
            </section>
          )}

          {/* Section 2: Uncertain / unapproved homes */}
          {openHomes.length > 0 && (
            <section className="map-attn-section" ref={pickHomes}>
              <div className="map-spread map-attn-head">
                <h3>{mt("homeUnsure", { count: openHomes.length })}</h3>
                <div className="map-row">
                  <label className="map-row muted map-attn-opt">
                    <input
                      type="checkbox"
                      data-tick="single"
                      checked={chosenHomes.length === openHomes.length}
                      onChange={() =>
                        setTickedHomes(
                          chosenHomes.length === openHomes.length
                            ? new Set()
                            : new Set(openHomes.map((i) => i.n))
                        )
                      }
                    />
                    {mt("selectAll")}
                  </label>
                  <button
                    type="button"
                    className="doubt-btn primary"
                    disabled={!approvableHomes.length}
                    onClick={() =>
                      void onHomes({
                        action: "approve",
                        numbers: approvableHomes.map((i) => i.n),
                      }).then(() => setTickedHomes(new Set()))
                    }
                  >
                    {mt("acceptHomeSelected", { count: approvableHomes.length })}
                  </button>
                </div>
              </div>
              {skippedHomeCount > 0 && (
                <div className="doubt-skip-hint">{mt("skipHomeHint", { count: skippedHomeCount })}</div>
              )}
              {openHomes.map(renderItemRow)}
            </section>
          )}

          {/* Section 3: Possible duplicates */}
          {openDups.length > 0 && (
            <section className="map-attn-section">
              <div className="map-spread map-attn-head">
                <button
                  type="button"
                  className="panel-collapse-heading"
                  aria-expanded={dupsOpen}
                  onClick={() => setDupsOpen((v) => !v)}
                >
                  <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                    {dupsOpen ? (
                      <polygon points="4,7 20,7 12,18" />
                    ) : (
                      <polygon points="7,4 18,12 7,20" />
                    )}
                  </svg>
                  <h3>
                    {mt(reviewUnsureDuplicates ? "possibleDupsRequired" : "possibleDups", {
                      count: openDups.length,
                    })}
                  </h3>
                </button>
              </div>
              {dupsOpen && openDups.map(renderDuplicate)}
            </section>
          )}
        </>
      ) : (
        <section className="map-attn-section">
          {unconfirmedItems.map(renderItemRow)}
          {confirmedItems.length > 0 && (
            <div className="map-attn-decided">
              <button
                type="button"
                className="panel-collapse-heading"
                aria-expanded={showConfirmed}
                onClick={() => setShowConfirmed((v) => !v)}
              >
                <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
                  {showConfirmed ? (
                    <polygon points="4,7 20,7 12,18" />
                  ) : (
                    <polygon points="7,4 18,12 7,20" />
                  )}
                </svg>
                <span>
                  {mt(showConfirmed ? "collapseConfirmed" : "expandConfirmed", {
                    count: confirmedItems.length,
                  })}
                </span>
              </button>
              {showConfirmed && confirmedItems.map(renderItemRow)}
            </div>
          )}
        </section>
      )}
    </div>
  );
};
