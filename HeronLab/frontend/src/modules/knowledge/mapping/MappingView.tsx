import React, { useCallback, useEffect, useState } from "react";
import { api, type JobRecord, type MappingRun } from "../../../api";
import { useMappingText } from "../../../components/mappingText";
import { SidebarFrame } from "../../../components/framework/SidebarFrame";
import { InlineJobProgress, useJobs } from "../../../components/TaskProgressCenter";
import type { AppSettings } from "../../../settings/appSettings";
import { cardTree, CardListStep } from "./CardListStep";
import { DraftStep } from "./DraftStep";
import { MappingSettings } from "./MappingSettings";
import { ReviewStep } from "./ReviewStep";
import "../../../components/mapping.css";

interface Props {
  runId: string;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onClose: () => void;
}

const KINDS = ["kg_cards", "kg_chat", "kg_assign", "kg_draft"];
const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** One pass from textbook items to card text, in four steps. */
export const MappingView: React.FC<Props> = ({ runId, settings, onUpdateSettings, onClose }) => {
  const mt = useMappingText();
  const [run, setRun] = useState<MappingRun | null>(null);
  const [step, setStep] = useState(0);
  const [cid, setCid] = useState("");
  const [error, setError] = useState("");
  const [showSettings, setShowSettings] = useState(false);

  const load = useCallback(async () => {
    try {
      setRun(await api.getMappingRun(runId));
    } catch (e) {
      setError(text(e));
    }
  }, [runId]);

  const onFinished = useCallback(
    (job: JobRecord) => {
      setError(job.status === "failed" ? job.error || job.message : "");
      void load();
    },
    [load]
  );
  const { jobs, reload } = useJobs(runId, { onFinished });
  const busy = jobs.some((j) => ["queued", "running", "cancelling"].includes(j.status));

  useEffect(() => {
    void load();
  }, [load]);
  // Opens at the step the pass has reached.
  useEffect(() => {
    if (run && !step) setStep(run.confirmed ? 3 : 2);
  }, [run, step]);

  const act = async (action: () => Promise<MappingRun>) => {
    try {
      setRun(await action());
      setError("");
    } catch (e) {
      setError(text(e));
    }
  };
  const start = async (action: () => Promise<unknown>) => {
    try {
      await action();
      setError("");
    } catch (e) {
      setError(text(e));
    }
    await load();
    await reload();
  };

  if (!run) return <div className="panel muted">{error || "…"}</div>;

  const cards = cardTree(run.cards.filter((c) => c.include && c.card_id)).map((t) => t.card);
  const active = cards.some((c) => c.cid === cid) ? cid : cards[0]?.cid ?? "";
  const count = (id: string) => Object.values(run.assignments).filter((h) => h.cids.includes(id)).length;
  const meta = run.sections.map((s) => `${s.book} ${s.code || s.title}`).join(" · ");
  const labels = [mt("step1"), mt("step2"), mt("step3"), mt("step4")];
  const reachable = [false, true, run.confirmed, run.assigned];
  const waiting = !run.confirmed ? !run.cards.length : !run.assigned;

  return (
    <>
      {step >= 3 && (
        <SidebarFrame
          title={mt("thisRun")}
          collapsed={settings.directorySidebarCollapsed}
          width={settings.sidebarWidth}
          onToggleCollapsed={() =>
            onUpdateSettings({ directorySidebarCollapsed: !settings.directorySidebarCollapsed })
          }
          onWidthChange={(sidebarWidth) => onUpdateSettings({ sidebarWidth })}
          collapsedList={null}
        >
          <div className="side-list">
            {cards.map((c) => (
              <button
                key={c.cid}
                type="button"
                className={`map-side-card ${c.cid === active ? "primary" : ""}`}
                onClick={() => setCid(c.cid)}
              >
                <span className="map-spread">
                  <strong>{c.title}</strong>
                  <small>{mt("nItems", { count: count(c.cid) })}</small>
                </span>
                <small>
                  {c.existing_id && !c.as_new ? mt("mergeInto", { title: c.existing_title }) : mt("isNew")}
                  {c.draft?.written ? ` · ${mt(`written_${c.draft.written}`)}` : ""}
                </small>
              </button>
            ))}
          </div>
        </SidebarFrame>
      )}
      <div className="kg-page map-page">
        <div className="panel">
          <div className="map-spread">
            <div>
              <h2>{mt("fromBooks")}</h2>
              <div className="muted">
                {meta} · {mt("total", { count: run.items.length })}
                {run.missing > 0 ? ` · ${mt("missing", { count: run.missing })}` : ""}
              </div>
            </div>
            <div className="map-row">
              <button type="button" onClick={() => setShowSettings(true)}>
                ⚙ {mt("settings")}
              </button>
              <button type="button" onClick={onClose}>
                {mt("backToMap")}
              </button>
            </div>
          </div>
          <div className="map-steps">
            {labels.map((label, i) => (
              <button
                key={label}
                type="button"
                className={step === i + 1 ? "primary" : ""}
                disabled={!reachable[i]}
                onClick={() => setStep(i + 1)}
              >
                {i + 1 < step ? "✓ " : ""}
                {i + 1} {label}
              </button>
            ))}
          </div>
          <InlineJobProgress jobs={jobs} kinds={KINDS} onReload={() => void reload()} />
          {error && <div className="status-inline status-inline--error">{error}</div>}
          {waiting && !busy && (
            <button
              type="button"
              onClick={() =>
                void start(() => (run.confirmed ? api.assignRunItems(run.id) : api.proposeRunCards(run.id)))
              }
            >
              {mt("retry")}
            </button>
          )}
        </div>

        {step === 2 && run.cards.length > 0 && (
          <CardListStep
            run={run}
            busy={busy}
            onSave={(next) => void act(() => api.saveRunCards(run.id, next))}
            onChat={(message) => void start(() => api.sendRunChat(run.id, message))}
            onDecide={(index, apply) => void act(() => api.decideRunChat(run.id, index, apply))}
            onConfirm={() =>
              void start(async () => {
                await api.confirmRunCards(run.id);
                setStep(3);
              })
            }
          />
        )}
        {step === 3 && run.assigned && (
          <ReviewStep run={run} cid={active} act={act} onNext={() => setStep(4)} />
        )}
        {step === 4 && (
          <DraftStep
            run={run}
            cid={active}
            busy={busy}
            act={act}
            onWrite={(feedback) => void start(() => api.writeRunDraft(run.id, active, feedback))}
          />
        )}
      </div>
      {showSettings && <MappingSettings onClose={() => setShowSettings(false)} />}
    </>
  );
};
