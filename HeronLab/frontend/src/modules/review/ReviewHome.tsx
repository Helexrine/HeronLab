import React, { useCallback, useEffect, useState } from "react";
import { reviewApi, type ReviewOverview } from "./api";
import { PageHeader } from "../../components/framework/PageHeader";
import { useI18n } from "../../i18n";
import type { HeronTabModule } from "../../moduleRegistry";

/** Rough time one item takes, for the estimate under the title. */
const SECONDS_PER_ITEM = 28;

export interface ReviewHomeProps {
  sources: HeronTabModule[];
  tabs: React.ReactNode;
  reloadToken?: number;
  onStart: (only?: { module: string; group: string }) => void;
  onOpenSettings: () => void;
}

const Progress: React.FC<{ label: string; done: number; total: number }> = ({
  label,
  done,
  total,
}) => (
  <div className="rv-progress-row">
    <div className="rv-progress-label">
      <span>{label}</span>
      <strong>
        {done} / {total}
      </strong>
    </div>
    <div className="rv-progress">
      <div style={{ width: total ? `${(done / total) * 100}%` : 0 }} />
    </div>
  </div>
);

export const ReviewHome: React.FC<ReviewHomeProps> = ({
  sources,
  tabs,
  reloadToken,
  onStart,
  onOpenSettings,
}) => {
  const { lang, t } = useI18n();
  const [overview, setOverview] = useState<ReviewOverview | null>(null);
  const [error, setError] = useState("");
  const ids = sources.map((s) => s.id).join(",");

  const load = useCallback(async () => {
    try {
      setOverview(await reviewApi.getReviewOverview(ids ? ids.split(",") : []));
      setError("");
    } catch (err: unknown) {
      setError(`Error: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [ids]);

  useEffect(() => {
    const onChange = () => void load();
    onChange();
    window.addEventListener("heron:workspace-mutated", onChange);
    window.addEventListener("focus", onChange);
    return () => {
      window.removeEventListener("heron:workspace-mutated", onChange);
      window.removeEventListener("focus", onChange);
    };
  }, [load, reloadToken]);

  const labelOf = (moduleId: string) => {
    const source = sources.find((s) => s.id === moduleId);
    return source ? t(source.labelKey) : moduleId;
  };
  const listOf = (names: string[]) => names.join(lang === "zh" ? "、" : ", ");

  const total = overview?.total ?? 0;
  const meta = !overview
    ? []
    : total > 0
      ? [
          t("review.home.today", { count: total }),
          t("review.home.minutes", { count: Math.ceil((total * SECONDS_PER_ITEM) / 60) }),
        ]
      : [t("review.home.nothing")];
  const enrolled = overview?.sources.reduce((sum, s) => sum + s.items, 0) ?? 0;
  const emptyText =
    sources.length === 0
      ? t("review.home.noSource")
      : enrolled === 0
        ? t("review.home.emptyHint", { names: listOf(sources.map((s) => t(s.labelKey))) })
        : t("review.home.doneHint");
  const peak = Math.max(1, ...(overview?.forecast.map((d) => d.count) ?? []));

  return (
    <>
      <PageHeader
        title={t("review.title")}
        meta={meta}
        msg={error}
        actions={
          <>
            {tabs}
            <button type="button" onClick={onOpenSettings}>
              ⚙ {t("review.settings.title")}
            </button>
            <button type="button" className="primary" disabled={total === 0} onClick={() => onStart()}>
              {t("review.home.start", { count: total })}
            </button>
          </>
        }
      />
      {overview && (
        <div className="rv-home">
          <section className="panel">
            <h3>{t("review.home.dueTitle")}</h3>
            {overview.groups.length === 0 ? (
              <p className="muted">{emptyText}</p>
            ) : (
              <div className="rv-table-wrap">
                <table className="rv-table">
                  <thead>
                    <tr>
                      <th>{t("review.home.from")}</th>
                      <th>{t("review.home.content")}</th>
                      <th>{t("review.home.mode")}</th>
                      <th>{t("review.home.due")}</th>
                      <th>{t("review.home.new")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {overview.groups.map((group) => {
                      const count = group.due + group.new;
                      // Cards are told apart by name, questions by their section.
                      const sample = group.mode === "recall" ? group.titles : group.details;
                      const more = group.mode === "recall" && count > sample.length;
                      return (
                        <tr key={`${group.module_id}:${group.group_id}`}>
                          <td>
                            <span className="rv-chip">{labelOf(group.module_id)}</span>
                          </td>
                          <td className="rv-content-cell">
                            <strong>{group.title}</strong>
                            {sample.length > 0 && (
                              <div className="rv-sample">
                                {listOf(sample)}
                                {more ? "…" : ""}
                              </div>
                            )}
                          </td>
                          <td>{t(`review.mode.${group.mode}`)}</td>
                          <td>{group.due}</td>
                          <td>{group.new}</td>
                          <td>
                            <button
                              type="button"
                              onClick={() =>
                                onStart({ module: group.module_id, group: group.group_id })
                              }
                            >
                              {t("review.home.only")}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <div className="rv-home-side">
            <section className="panel">
              <h3>{t("review.home.progress")}</h3>
              <Progress label={t("review.home.old")} {...overview.old} />
              <Progress
                label={t("review.home.newWithLimit", { limit: overview.new.limit })}
                done={overview.new.done}
                total={overview.new.total}
              />
            </section>
            <section className="panel">
              <h3>{t("review.home.forecast")}</h3>
              <div className="rv-forecast">
                {overview.forecast.map((day, index) => (
                  <div key={day.date} className={`rv-day${index === 0 ? " is-today" : ""}`}>
                    <span>{day.count}</span>
                    <div style={{ height: `${Math.round((day.count / peak) * 64) + 2}px` }} />
                    <span>
                      {index === 0
                        ? t("review.home.todayShort")
                        : new Date(`${day.date}T12:00:00`).toLocaleDateString(
                            lang === "zh" ? "zh-CN" : "en-US",
                            { weekday: lang === "zh" ? "narrow" : "short" }
                          )}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      )}
    </>
  );
};
