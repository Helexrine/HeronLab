import React, { useCallback, useEffect, useRef, useState } from "react";
import { reviewApi, type ReviewQueue, type ReviewQueueItem, type ReviewSettings } from "./api";
import { PageHeader, type PageHeaderMenuItem } from "../../components/framework/PageHeader";
import { offerUndo } from "../../components/framework/undo";
import { useI18n, type Translate } from "../../i18n";
import type { HeronTabModule } from "../../moduleRegistry";
import { matchesShortcut, type ReviewShortcutSettings } from "../../settings/appSettings";
import { notifyReviewChanged } from "./reviewSources";

type Rating = 1 | 2 | 3;
const RATINGS: Rating[] = [1, 2, 3];
const VIEW_KEY = "heron.review.view";

function ratingFromChoice(choice: "again" | "hard" | "good"): Rating {
  if (choice === "again") return 1;
  if (choice === "hard") return 2;
  return 3;
}

function effectiveSuggestion(
  raw: Rating | undefined,
  settings: Pick<ReviewSettings, "suggest_on_correct" | "suggest_on_wrong"> | null
): Rating | undefined {
  if (!raw) return undefined;
  if (raw === 3) return ratingFromChoice(settings?.suggest_on_correct ?? "good");
  if (raw === 1) return ratingFromChoice(settings?.suggest_on_wrong ?? "again");
  return raw;
}

/** What has happened to one item on screen. */
interface Row {
  item: ReviewQueueItem;
  revealed: boolean;
  suggestion?: Rating;
  rated?: Rating;
  /** Bumped by undo, so that the face starts over. */
  round: number;
}

const keyOf = (item: { module_id: string; item_id: string }) =>
  `${item.module_id}:${item.item_id}`;
const rowFor = (item: ReviewQueueItem, round = 0): Row => ({ item, revealed: false, round });
const gridKey = (item: ReviewQueueItem) => `${item.module_id}:${item.group_id}`;

/** Image items, one grid to a group, in the order the groups first appear. */
function gridsOf(rows: Row[]): [string, Row[]][] {
  const grids = new Map<string, Row[]>();
  for (const row of rows.filter((r) => r.item.tile)) {
    grids.set(gridKey(row.item), [...(grids.get(gridKey(row.item)) ?? []), row]);
  }
  return [...grids];
}

/** The order a list shows: text rows first, then one image grid after another. */
const inListOrder = (rows: Row[]) => [
  ...rows.filter((r) => !r.item.tile),
  ...gridsOf(rows).flatMap(([, grid]) => grid),
];

function intervalText(t: Translate, seconds: number): string {
  if (seconds < 3600) return t("review.in.minutes", { count: Math.max(1, Math.round(seconds / 60)) });
  if (seconds < 86400) return t("review.in.hours", { count: Math.round(seconds / 3600) });
  return t("review.in.days", { count: Math.round(seconds / 86400) });
}

function shortcutLabel(t: Translate, binding: string): string {
  return binding === "Space" ? t("review.shortcut.space") : binding;
}

export interface ReviewSessionProps {
  sources: HeronTabModule[];
  only?: { module: string; group: string };
  shortcuts: ReviewShortcutSettings;
  onExit: () => void;
  onOpenSource: (moduleId: string, itemId: string) => void;
}

export const ReviewSession: React.FC<ReviewSessionProps> = ({
  sources,
  only,
  shortcuts,
  onExit,
  onOpenSource,
}) => {
  const { t } = useI18n();
  const [queue, setQueue] = useState<ReviewQueue | null>(null);
  const [reviewSettings, setReviewSettings] = useState<ReviewSettings | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<"card" | "list">(() =>
    window.localStorage.getItem(VIEW_KEY) === "list" ? "list" : "card"
  );
  // Card view shows one of these; list view shows a fixed batch of rows.
  const [card, setCard] = useState<Row | null>(null);
  const [batch, setBatch] = useState<Row[]>([]);
  const [activeKey, setActiveKey] = useState("");
  const busy = useRef(false);
  const [working, setWorking] = useState(false);
  const request = useRef(0);
  const rounds = useRef<Record<string, number>>({});
  const listRef = useRef<HTMLDivElement | null>(null);
  const ids = sources.map((s) => s.id).join(",");
  const onlyModule = only?.module;
  const onlyGroup = only?.group;

  const loadSettings = useCallback(async () => {
    try {
      setReviewSettings(await reviewApi.getReviewSettings());
    } catch {
      // Keep built-in defaults if settings cannot be fetched.
    }
  }, []);

  const reload = useCallback(async (): Promise<ReviewQueue | null> => {
    const mine = ++request.current;
    try {
      const next = await reviewApi.getReviewQueue(
        ids ? ids.split(",") : [],
        onlyModule !== undefined ? { module: onlyModule, group: onlyGroup ?? "" } : undefined
      );
      if (mine !== request.current) return null;
      setQueue(next);
      return next;
    } catch (err: unknown) {
      setError(`Error: ${err instanceof Error ? err.message : String(err)}`);
      return null;
    }
  }, [ids, onlyModule, onlyGroup]);

  useEffect(() => {
    void reload();
    void loadSettings();
  }, [reload, loadSettings]);

  const focusRow = (key: string) => {
    window.requestAnimationFrame(() => {
      const row = Array.from(
        listRef.current?.querySelectorAll<HTMLElement>("[data-review-row]") ?? []
      ).find((el) => el.dataset.reviewRow === key);
      row?.querySelector<HTMLElement>("input:not(:disabled), textarea:not(:disabled)")?.focus();
      row?.scrollIntoView({ block: "nearest" });
    });
  };

  const run = useCallback(async (action: () => Promise<void>) => {
    if (busy.current) return;
    busy.current = true;
    setWorking(true);
    setError("");
    try {
      await action();
    } catch (err: unknown) {
      setError(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      busy.current = false;
      setWorking(false);
    }
  }, []);

  const listable = queue?.items.filter((i) => i.listable) ?? [];
  // Items a list cannot show (maps, cards to recall) follow one at a time.
  const asList = view === "list" && (batch.length > 0 || listable.length > 0);

  // Keep the card on screen in step with the queue.
  useEffect(() => {
    if (!queue || asList) return;
    setCard((current) => {
      const same =
        current &&
        queue.items.find(
          (i) => keyOf(i) === keyOf(current.item) && i.reps === current.item.reps
        );
      if (current && same) return { ...current, item: same };
      const first = queue.items[0];
      return first ? rowFor(first, rounds.current[keyOf(first)] ?? 0) : null;
    });
  }, [queue, asList]);

  // A batch starts from what is listable now and keeps its rows until it is finished.
  useEffect(() => {
    if (!queue || view !== "list" || batch.length > 0) return;
    const rows = inListOrder(
      queue.items
        .filter((i) => i.listable)
        .map((i) => rowFor(i, rounds.current[keyOf(i)] ?? 0))
    );
    if (rows.length === 0) return;
    setBatch(rows);
    focusRow(keyOf(rows[0].item));
  }, [queue, view, batch.length]);

  const changeView = (next: "card" | "list") => {
    window.localStorage.setItem(VIEW_KEY, next);
    setView(next);
    setBatch([]);
    setCard(null);
    setActiveKey("");
  };

  const patchRow = useCallback((key: string, patch: Partial<Row>) => {
    setCard((current) => (current && keyOf(current.item) === key ? { ...current, ...patch } : current));
    setBatch((rows) => rows.map((r) => (keyOf(r.item) === key ? { ...r, ...patch } : r)));
  }, []);

  const batchRef = useRef(batch);
  batchRef.current = batch;

  const unrated = batch.filter((r) => !r.rated);
  const active = asList
    ? (unrated.find((r) => keyOf(r.item) === activeKey) ?? unrated[0])
    : (card ?? undefined);

  const rateRows = (rows: { row: Row; rating: Rating }[]) =>
    run(async () => {
      const rated = new Set<string>();
      const together = rows.length > 1 ? crypto.randomUUID() : undefined;
      try {
        for (const { row, rating } of rows) {
          const { item } = row;
          await reviewApi.rateReview({
            module_id: item.module_id,
            item_id: item.item_id,
            rating,
            reps: item.reps,
            batch: together,
          });
          if (asList) patchRow(keyOf(item), { rated: rating });
          rated.add(keyOf(item));
        }
      } catch (err) {
        // Another window or a double press got there first: show what is true now.
        setBatch([]);
        setCard(null);
        await reload();
        throw err;
      }
      if (asList) {
        const last = keyOf(rows[rows.length - 1].row.item);
        const index = batch.findIndex((r) => keyOf(r.item) === last);
        const next = [...batch.slice(index + 1), ...batch.slice(0, index)].find(
          (r) => !r.rated && !rated.has(keyOf(r.item))
        );
        if (next) {
          setActiveKey(keyOf(next.item));
          focusRow(keyOf(next.item));
        }
      }
      notifyReviewChanged();
      await reload();
    });

  const rate = (row: Row, rating: Rating) => rateRows([{ row, rating }]);

  /** A judged tile hands the typing on to the next one that is still closed. */
  const revealRow = (row: Row) => {
    const key = keyOf(row.item);
    patchRow(key, { revealed: true });
    if (!asList || !row.item.tile) return;
    const current = batchRef.current;
    const index = current.findIndex((r) => keyOf(r.item) === key);
    const next = [...current.slice(index + 1), ...current.slice(0, index)].find(
      (r) => r.item.tile && !r.revealed && !r.rated
    );
    // Leave the focus alone when the user has already moved somewhere else.
    const focused = document.activeElement;
    if (focused && focused !== document.body) {
      if (focused.closest<HTMLElement>("[data-review-row]")?.dataset.reviewRow !== key) return;
    }
    if (next) {
      setActiveKey(keyOf(next.item));
      focusRow(keyOf(next.item));
    } else {
      window.requestAnimationFrame(() =>
        listRef.current?.querySelector<HTMLElement>(`[data-rate-grid="${gridKey(row.item)}"]`)?.focus()
      );
    }
  };

  const undo = () =>
    run(async () => {
      let undone: Awaited<ReturnType<typeof reviewApi.undoReview>>;
      try {
        undone = await reviewApi.undoReview(
          sources.map((s) => s.id),
          onlyModule !== undefined ? { module: onlyModule, group: onlyGroup ?? "" } : undefined
        );
      } catch {
        setError(t("review.session.nothingToUndo"));
        return;
      }
      const keys = undone.items.map(keyOf);
      for (const key of keys) rounds.current[key] = (rounds.current[key] ?? 0) + 1;
      notifyReviewChanged();
      const next = await reload();
      const back = keys.flatMap((key) => next?.items.find((i) => keyOf(i) === key) ?? []);
      const listed = view === "list" ? back.filter((i) => i.listable) : [];
      // A paused item is not in the queue, and a list has no room for what it cannot
      // show while it still has rows: name it, so that the undo is not invisible.
      const hidden =
        back.length < keys.length ||
        (view === "list" && listed.length < back.length && next!.items.some((i) => i.listable));
      if (hidden) {
        setError(
          keys.length > 1
            ? t("review.session.undoneMany", { count: keys.length })
            : t("review.session.undone", { title: undone.title })
        );
      }
      const fresh = new Map(
        (listed.length ? listed : back.slice(0, 1)).map((item) => [
          keyOf(item),
          rowFor(item, rounds.current[keyOf(item)]),
        ])
      );
      if (fresh.size === 0) return;
      // The one rated first comes first again.
      const first = [...fresh.keys()].pop()!;
      if (listed.length) {
        setBatch((rows) => [
          ...[...fresh.values()].reverse().filter((f) => !rows.some((r) => keyOf(r.item) === keyOf(f.item))),
          ...rows.map((r) => fresh.get(keyOf(r.item)) ?? r),
        ]);
        setActiveKey(first);
        focusRow(first);
      } else {
        setBatch([]);
        setCard(fresh.get(first)!);
      }
    });

  const pause = (row: Row) =>
    run(async () => {
      const target = { module_id: row.item.module_id, item_id: row.item.item_id };
      await reviewApi.pauseReview(target);
      offerUndo({
        groupKey: "review-pause",
        message: (count) => t("review.session.paused", { count }),
        undo: async () => {
          await reviewApi.resumeReview(target);
          notifyReviewChanged();
        },
      });
      setBatch((rows) => rows.filter((r) => keyOf(r.item) !== keyOf(row.item)));
      setCard(null);
      notifyReviewChanged();
      await reload();
    });

  // The undo offer of a pause outlives this page's own reloads.
  useEffect(() => {
    const onChange = () => {
      if (!busy.current) {
        void reload();
        void loadSettings();
      }
    };
    window.addEventListener("heron:workspace-mutated", onChange);
    return () => window.removeEventListener("heron:workspace-mutated", onChange);
  }, [reload, loadSettings]);

  const continueList = () => {
    setBatch([]);
    setActiveKey("");
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey) {
        return;
      }
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      // A focused button or link handles Enter and Space itself.
      if ((tag === "BUTTON" || tag === "A") && (e.key === "Enter" || e.key === " ")) return;
      const editable =
        tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || !!target?.isContentEditable;
      const inRow = target?.closest<HTMLElement>("[data-review-row]")?.dataset.reviewRow;
      const row = inRow ? batch.find((r) => keyOf(r.item) === inRow) : active;
      if (asList && batch.length > 0 && unrated.length === 0) {
        if (e.key === "Enter") {
          e.preventDefault();
          continueList();
        }
        return;
      }
      if (!row || row.rated) return;
      if (!row.revealed) {
        if (!matchesShortcut(e, shortcuts.reveal)) return;
        // Typing is never intercepted; Space still reveals from an empty box.
        const typed =
          e.key.length === 1 && (e.key !== " " || (target as HTMLInputElement).value !== "");
        if (editable && (e.key === "Enter" || typed)) return;
        e.preventDefault();
        revealRow(row);
        return;
      }
      if (editable) return;
      const bindings = [shortcuts.again, shortcuts.hard, shortcuts.good];
      const picked = bindings.findIndex((binding) => matchesShortcut(e, binding));
      if (picked >= 0) {
        e.preventDefault();
        void rate(row, RATINGS[picked]);
      } else if (e.key === "Enter") {
        const suggested = effectiveSuggestion(row.suggestion, reviewSettings);
        if (suggested) {
          e.preventDefault();
          void rate(row, suggested);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const sourceOf = (moduleId: string) => sources.find((s) => s.id === moduleId);
  const done = queue?.done ?? 0;
  const remaining = queue?.items.length ?? 0;
  const total = done + remaining;
  const shown = asList ? undefined : card?.item;
  const crumbs = (item: ReviewQueueItem) =>
    [item.group_title, item.detail].filter(Boolean).join(" › ");
  const labelOf = (moduleId: string) => {
    const source = sourceOf(moduleId);
    return source ? t(source.labelKey) : moduleId;
  };

  const menuItems: PageHeaderMenuItem[] = active
    ? [
        {
          id: "pause",
          label: t("review.session.pause"),
          onSelect: () => void pause(active),
        },
        {
          id: "open",
          label: t("review.session.open"),
          onSelect: () => onOpenSource(active.item.module_id, active.item.item_id),
        },
      ]
    : [];

  const ratingButtons = (row: Row, compact: boolean) => {
    const suggested = effectiveSuggestion(row.suggestion, reviewSettings);
    return (
      <div className={compact ? "rv-ratings rv-ratings--row" : "rv-ratings"}>
        {RATINGS.map((rating) => (
          <button
            key={rating}
            type="button"
            disabled={working}
            className={`rv-rate rv-rate--${rating}${suggested === rating ? " is-suggested" : ""}`}
            onClick={() => void rate(row, rating)}
          >
            <span className="rv-rate-name">
              {t(`review.rating.${rating}`)}
              {!compact && (
                <span className="rv-kbd">
                  {shortcutLabel(t, [shortcuts.again, shortcuts.hard, shortcuts.good][rating - 1])}
                </span>
              )}
            </span>
            <span className="rv-rate-when">{intervalText(t, row.item.intervals[String(rating)])}</span>
          </button>
        ))}
      </div>
    );
  };

  const face = (row: Row, layout: "card" | "row" | "tile") => {
    const Face = sourceOf(row.item.module_id)?.reviewFace;
    const key = keyOf(row.item);
    if (!Face) return null;
    return (
      <Face
        key={`${key}:${row.item.reps}:${row.round}`}
        itemId={row.item.item_id}
        revealed={row.revealed}
        layout={layout}
        onReveal={() => revealRow(row)}
        onSuggest={(suggestion) => patchRow(key, { suggestion })}
      />
    );
  };

  const listRow = (row: Row, layout: "row" | "tile") => {
    const key = keyOf(row.item);
    return (
      <div
        key={key}
        data-review-row={key}
        className={`${layout === "tile" ? "rv-tile" : "rv-row"}${
          active && keyOf(active.item) === key ? " is-active" : ""
        }${row.rated ? ` is-rated is-rated--${row.rated}` : ""}`}
        onFocus={() => setActiveKey(key)}
        onClick={() => setActiveKey(key)}
      >
        {layout === "row" && (
          <div className="rv-row-meta">
            <span className="rv-chip">{labelOf(row.item.module_id)}</span>
            <span>{crumbs(row.item)}</span>
          </div>
        )}
        {face(row, layout)}
        <div className="rv-row-actions">
          {row.rated ? (
            <span className="rv-row-result">
              {t(`review.rating.${row.rated}`)} ·{" "}
              {intervalText(t, row.item.intervals[String(row.rated)])}
            </span>
          ) : row.revealed ? (
            ratingButtons(row, true)
          ) : (
            <button type="button" className="btn-compact" onClick={() => revealRow(row)}>
              {t("review.session.reveal")}
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <>
      <PageHeader
        title={t("review.title")}
        back={{ label: t("review.session.back"), onClick: onExit }}
        meta={shown ? [labelOf(shown.module_id), crumbs(shown)] : []}
        msg={error}
        actions={
          <>
            {total > 0 && (
              <strong className="rv-count">
                {Math.min(done + 1, total)} / {total}
              </strong>
            )}
            {(listable.length > 0 || batch.length > 0) && (
              <div className="rv-views" role="group" aria-label={t("review.session.viewLabel")}>
                {(["card", "list"] as const).map((name) => (
                  <button
                    key={name}
                    type="button"
                    className={view === name ? "primary" : ""}
                    aria-pressed={view === name}
                    onClick={() => view !== name && changeView(name)}
                  >
                    {t(name === "card" ? "review.session.viewCard" : "review.session.viewList")}
                  </button>
                ))}
              </div>
            )}
            <button type="button" disabled={working} onClick={() => void undo()}>
              {t("review.session.undo")}
            </button>
          </>
        }
        menuItems={menuItems}
        banner={
          <div className="rv-progress">
            <div style={{ width: total ? `${(done / total) * 100}%` : "100%" }} />
          </div>
        }
      />

      {queue && !asList && !card && remaining === 0 && (
        <section className="panel rv-finished">
          <h3>{t("review.session.done")}</h3>
          <button type="button" className="primary" onClick={onExit}>
            {t("review.session.back")}
          </button>
        </section>
      )}

      {!asList && card && (
        <section
          className={`panel rv-card${
            !card.revealed && card.item.mode === "recall" ? " rv-card--closed" : ""
          }`}
        >
          <div className="rv-card-face">
            {card.revealed && sourceOf(card.item.module_id) && (
              <button
                type="button"
                className="rv-open"
                onClick={() => onOpenSource(card.item.module_id, card.item.item_id)}
              >
                {t("review.session.openIn", { name: labelOf(card.item.module_id) })}
              </button>
            )}
            {face(card, "card")}
          </div>
          <div className="rv-card-foot">
            {card.revealed ? (
              <>
                <p className="muted">
                  {t(
                    card.suggestion
                      ? "review.session.answerRate"
                      : card.item.mode === "recall"
                        ? "review.session.recallRate"
                        : "review.session.plainRate"
                  )}
                </p>
                {ratingButtons(card, false)}
              </>
            ) : (
              <>
                {card.item.mode === "recall" && (
                  <p className="muted">{t("review.session.recallPrompt")}</p>
                )}
                <button
                  type="button"
                  className={`rv-reveal${card.item.mode === "recall" ? " primary" : ""}`}
                  onClick={() => patchRow(keyOf(card.item), { revealed: true })}
                >
                  {t("review.session.reveal")}
                  <span className="rv-kbd">{shortcutLabel(t, shortcuts.reveal)}</span>
                </button>
              </>
            )}
          </div>
        </section>
      )}

      {asList && (
        <section className="panel rv-list" ref={listRef}>
          {batch
            .filter((row) => !row.item.tile)
            .map((row) => listRow(row, "row"))}
          {gridsOf(batch).map(([key, rows]) => {
            const showSuggested = reviewSettings?.show_suggested_scoring ?? true;
            const suggested = rows
              .filter((r) => r.revealed && r.suggestion && !r.rated)
              .map((row) => ({
                row,
                rating: effectiveSuggestion(row.suggestion, reviewSettings)!,
              }));
            const summary = ([3, 2, 1] as Rating[])
              .map((r) => [r, suggested.filter((s) => s.rating === r).length] as const)
              .filter(([, count]) => count > 0)
              .map(([r, count]) => `${t(`review.rating.${r}`)} ${count}`)
              .join(" · ");
            const { item } = rows[0];
            return (
              <div key={key} className="rv-grid-group">
                <div className="rv-grid-head">
                  <span className="rv-chip">{labelOf(item.module_id)}</span>
                  <span>{item.group_title}</span>
                  {showSuggested && (
                    <button
                      type="button"
                      className="btn-compact rv-grid-rate"
                      data-rate-grid={key}
                      disabled={working || suggested.length === 0}
                      onClick={() => void rateRows(suggested)}
                    >
                      {summary
                        ? t("review.session.rateSuggestedDetail", { detail: summary })
                        : t("review.session.rateSuggestedEmpty")}
                    </button>
                  )}
                </div>
                <div className="rv-grid">{rows.map((row) => listRow(row, "tile"))}</div>
              </div>
            );
          })}
          {batch.length > 0 && unrated.length === 0 && (
            <div className="rv-list-foot">
              <button type="button" className="primary" onClick={continueList}>
                {t(remaining > 0 ? "review.session.nextBatch" : "review.session.finish")}
              </button>
            </div>
          )}
        </section>
      )}
    </>
  );
};
