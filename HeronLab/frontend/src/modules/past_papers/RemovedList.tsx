import React, { useEffect, useState } from "react";
import { pastPapersApi, type RemovedItem } from "./api";
import { useI18n } from "../../i18n";
import { setName } from "./names";
import { notifyBankChanged } from "./restore";

/** What was deleted lately, for the module's settings; each can be restored. */
export const RemovedList: React.FC = () => {
  const { t, lang } = useI18n();
  const [removed, setRemoved] = useState<RemovedItem[]>([]);
  const [days, setDays] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const fail = (err: unknown) => setError(err instanceof Error ? err.message : String(err));
  const load = () =>
    pastPapersApi
      .listRemoved()
      .then((data) => {
        setRemoved(data.removed);
        setDays(data.keep_days);
      })
      .catch(fail);

  useEffect(() => {
    void load();
  }, []);

  const restore = async (id: string) => {
    setBusy(true);
    setError("");
    try {
      await pastPapersApi.restoreRemoved(id);
      notifyBankChanged();
      await load();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section>
      <h3>{t("papers.removed")}</h3>
      <p className="muted">{days > 0 && t("papers.removedHint", { days })}</p>
      {error && <div className="status-inline status-inline--error">{error}</div>}
      {days > 0 && removed.length === 0 && <p className="muted">{t("papers.removedNone")}</p>}
      <ul className="pp-sets">
        {removed.map((item) => (
          <li key={item.id}>
            <div>
              <strong>
                {[
                  item.collection_title,
                  setName(item, t),
                  ...(item.question_label ? [t("papers.question", { number: item.question_label })] : []),
                ].join(" · ")}
              </strong>
              <span className="muted">
                {[
                  ...(item.question_label ? [] : [t("papers.count", { count: item.question_count })]),
                  new Date(item.deleted_at).toLocaleString(lang === "zh" ? "zh-CN" : "en-GB"),
                ].join(" · ")}
              </span>
            </div>
            <button type="button" className="pp-small" disabled={busy} onClick={() => void restore(item.id)}>
              {t("papers.restore")}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
};
