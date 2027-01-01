import React, { useCallback, useEffect, useMemo, useState } from "react";
import { reviewApi, type ReviewBatchAction, type ReviewItemRow } from "./api";
import { CustomSelect } from "../../components/CustomSelect";
import { PageHeader } from "../../components/framework/PageHeader";
import { offerUndo } from "../../components/framework/undo";
import { picked, useDragPick } from "../../components/framework/useDragPick";
import { useI18n } from "../../i18n";
import type { HeronTabModule } from "../../moduleRegistry";
import { notifyReviewChanged } from "./reviewSources";

/** Rows drawn at a time: thousands at once would make every click slow. */
const PAGE_SIZE = 200;
const ACTIONS: ReviewBatchAction[] = ["pause", "resume", "due_today", "remove"];

const keyOf = (item: ReviewItemRow) => `${item.module_id}:${item.item_id}`;
const groupKeyOf = (item: ReviewItemRow) => `${item.module_id}:${item.group_id}`;
const statusOf = (item: ReviewItemRow) =>
  item.status === "paused" ? "paused" : item.reps === 0 ? "new" : "active";

function isDue(item: ReviewItemRow, range: string): boolean {
  if (!range) return true;
  const days = item.due_in;
  if (days === null) return false;
  if (range === "now") return days <= 0;
  if (range === "week") return days <= 7;
  return days > 7;
}

export interface ReviewManageProps {
  sources: HeronTabModule[];
  tabs: React.ReactNode;
  reloadToken?: number;
  onOpenSource: (moduleId: string, itemId: string) => void;
}

/** Every scheduled item in one table. It changes schedules only, never the items. */
export const ReviewManage: React.FC<ReviewManageProps> = ({
  sources,
  tabs,
  reloadToken,
  onOpenSource,
}) => {
  const { t } = useI18n();
  const [items, setItems] = useState<ReviewItemRow[] | null>(null);
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("");
  const [group, setGroup] = useState("");
  const [status, setStatus] = useState("");
  const [due, setDue] = useState("");
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [limit, setLimit] = useState(PAGE_SIZE);
  const ids = sources.map((s) => s.id).join(",");

  const load = useCallback(async () => {
    try {
      setItems((await reviewApi.getReviewItems(ids ? ids.split(",") : [])).items);
    } catch (err: unknown) {
      setError(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [ids]);

  useEffect(() => {
    const onChange = () => void load();
    onChange();
    window.addEventListener("heron:workspace-mutated", onChange);
    return () => window.removeEventListener("heron:workspace-mutated", onChange);
  }, [load, reloadToken]);

  const labelOf = (moduleId: string) => {
    const tab = sources.find((s) => s.id === moduleId);
    return tab ? t(tab.labelKey) : moduleId;
  };

  const groups = useMemo(() => {
    const names = new Map<string, string>();
    for (const item of items ?? []) {
      if (!source || item.module_id === source) names.set(groupKeyOf(item), item.group_title);
    }
    return [...names].sort((a, b) => a[1].localeCompare(b[1]));
  }, [items, source]);

  const filtered = useMemo(() => {
    const wanted = search.trim().toLocaleLowerCase();
    return (items ?? []).filter(
      (item) =>
        (!source || item.module_id === source) &&
        (!group || groupKeyOf(item) === group) &&
        (!status || statusOf(item) === status) &&
        isDue(item, due) &&
        (!wanted || `${item.title}\n${item.group_title}`.toLocaleLowerCase().includes(wanted))
    );
  }, [items, search, source, group, status, due]);

  useEffect(() => setLimit(PAGE_SIZE), [search, source, group, status, due]);

  // What an action applies to: nothing that the filters have hidden.
  const chosen = filtered.filter((item) => ticked.has(keyOf(item)));
  const all = filtered.length > 0 && chosen.length === filtered.length;
  const dragPick = useDragPick((keys, on) => setTicked((old) => picked(old, keys, on)));

  const apply = async (action: ReviewBatchAction) => {
    setWorking(true);
    setError("");
    try {
      const res = await reviewApi.batchReview(
        action,
        chosen.map(({ module_id, item_id }) => ({ module_id, item_id }))
      );
      if (res.changed === 0) {
        setError(t("review.manage.nothing"));
        return;
      }
      offerUndo({
        groupKey: `review-manage-${action}`,
        count: res.changed,
        message: (count) => t(`review.manage.done.${action}`, { count }),
        undo: async () => {
          await reviewApi.undoReviewBatch(res.undo);
          notifyReviewChanged();
        },
      });
      setTicked(new Set());
      notifyReviewChanged();
    } catch (err: unknown) {
      setError(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setWorking(false);
    }
  };

  const dueText = (item: ReviewItemRow) => {
    if (item.due_in === null || !item.due_at) return "—";
    if (item.due_in === 0) return t("review.manage.today");
    if (item.due_in < 0) return t("review.manage.overdue", { count: -item.due_in });
    return new Date(item.due_at).toLocaleDateString();
  };

  const select = (
    label: string,
    value: string,
    onChange: (value: string) => void,
    options: [string, string][]
  ) => (
    <CustomSelect
      compact
      ariaLabel={label}
      value={value}
      onChange={onChange}
      options={[{ value: "", label }, ...options.map(([v, l]) => ({ value: v, label: l }))]}
      placeholder={label}
    />
  );

  return (
    <>
      <PageHeader
        title={t("review.title")}
        meta={items ? [t("review.manage.count", { count: filtered.length })] : []}
        msg={error}
        actions={tabs}
      />
      {items && (
        <section className="panel">
          <div className="rv-manage-filters">
            <input
              type="text"
              value={search}
              aria-label={t("review.manage.search")}
              placeholder={t("review.manage.search")}
              onChange={(e) => setSearch(e.target.value)}
            />
            {select(
              t("review.manage.allSources"),
              source,
              (value) => {
                setSource(value);
                setGroup("");
              },
              sources.map((s) => [s.id, t(s.labelKey)])
            )}
            {select(t("review.manage.allGroups"), group, setGroup, groups)}
            {select(
              t("review.manage.allStatus"),
              status,
              setStatus,
              (["new", "active", "paused"] as const).map((s) => [s, t(`review.manage.status.${s}`)])
            )}
            {select(
              t("review.manage.allDue"),
              due,
              setDue,
              (["now", "week", "later"] as const).map((d) => [d, t(`review.manage.due.${d}`)])
            )}
          </div>
          <div className="rv-manage-bar">
            <span className="muted">{t("review.manage.chosen", { count: chosen.length })}</span>
            {ACTIONS.map((action) => (
              <button
                key={action}
                type="button"
                className="btn-compact"
                disabled={working || chosen.length === 0}
                onClick={() => void apply(action)}
              >
                {t(`review.manage.action.${action}`)}
              </button>
            ))}
          </div>
          {filtered.length === 0 ? (
            <p className="muted">{t("review.manage.empty")}</p>
          ) : (
            <div className="rv-table-wrap" ref={dragPick}>
              <table className="rv-table">
                <thead>
                  <tr>
                    <th className="rv-manage-check">
                      <input
                        type="checkbox"
                        data-tick="single"
                        aria-label={t("review.manage.selectAll")}
                        checked={all}
                        onChange={() => setTicked(new Set(all ? [] : filtered.map(keyOf)))}
                      />
                    </th>
                    {(["title", "source", "group", "status", "due", "reps", "lapses"] as const).map(
                      (column) => (
                        <th key={column}>{t(`review.manage.col.${column}`)}</th>
                      )
                    )}
                  </tr>
                </thead>
                <tbody>
                  {filtered.slice(0, limit).map((item) => {
                    const key = keyOf(item);
                    return (
                      <tr key={key} data-pick-id={key}>
                        <td className="rv-manage-check">
                          <input
                            type="checkbox"
                            data-tick="row"
                            aria-label={t("review.manage.select", { title: item.title })}
                            checked={ticked.has(key)}
                            onChange={(e) =>
                              setTicked((old) => picked(old, [key], e.target.checked))
                            }
                          />
                        </td>
                        <td className="rv-content-cell">
                          <button
                            type="button"
                            className="rv-manage-title"
                            title={t("review.session.open")}
                            onClick={() => onOpenSource(item.module_id, item.item_id)}
                          >
                            {item.title}
                          </button>
                        </td>
                        <td>
                          <span className="rv-chip">{labelOf(item.module_id)}</span>
                        </td>
                        <td>{item.group_title}</td>
                        <td>{t(`review.manage.status.${statusOf(item)}`)}</td>
                        <td>{dueText(item)}</td>
                        <td>{item.reps}</td>
                        <td>{item.lapses}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {filtered.length > limit && (
            <div className="rv-list-foot">
              <button type="button" onClick={() => setLimit(limit + PAGE_SIZE)}>
                {t("review.manage.more", { count: Math.min(PAGE_SIZE, filtered.length - limit) })}
              </button>
            </div>
          )}
        </section>
      )}
    </>
  );
};
