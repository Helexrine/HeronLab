import React from "react";
import { knowledgeApi, type MappingRunSummary } from "../api";
import { useCardText } from "./cardText";

const STEPS = ["card", "assign", "draft"] as const;

interface Props {
  runs: MappingRunSummary[];
  /** Opens a pass, at a step or else where it was left. */
  onOpen: (runId: string, step?: number) => void;
  onForgotten: () => void;
}

/** Every pass over material: how far it got, what each step ran, and the way back into it. */
export const MappingRecords: React.FC<Props> = ({ runs, onOpen, onForgotten }) => {
  const mt = useCardText();
  if (!runs.length) return <div className="panel muted">{mt("noRecords")}</div>;

  const stage = (run: MappingRunSummary) => {
    if (!run.confirmed) return mt(run.cards ? "stageCards" : "stageListing");
    if (!run.assigned) return mt("stageAssign");
    if (run.waiting) return mt("stageReview", { count: run.waiting });
    return run.drafts ? mt("stageDraft", { drafts: run.drafts, written: run.written }) : mt("stageReviewed");
  };
  const took = (seconds: number) => {
    const s = Math.round(seconds);
    return s < 60 ? mt("secondsOnly", { s }) : mt("minutes", { m: Math.floor(s / 60), s: s % 60 });
  };

  return (
    <div className="panel">
      <table className="kg-records">
        <thead>
          <tr>
            <th>{mt("recordColumn")}</th>
            <th>{mt("stageColumn")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id}>
              <td>
                <strong>
                  {run.update_of ? `${mt("updateRecord", { title: run.update_of })} · ` : ""}
                  {run.sections.join(" · ")}
                </strong>
                <div className="muted">
                  {mt("recordMeta", { sections: run.sections.length, items: run.items, cards: run.cards })} ·{" "}
                  {new Date(run.created_at).toLocaleString()}
                </div>
                {STEPS.map((step) => {
                  const ran = run.steps[step];
                  return ran ? (
                    <div key={step} className="muted">
                      {mt(`s_${step}`)}：{mt("ran", { model: ran.model, time: took(ran.seconds) })}
                    </div>
                  ) : null;
                })}
              </td>
              <td>
                <span className={`badge ${run.waiting || !run.confirmed ? "running" : ""}`}>{stage(run)}</span>
              </td>
              <td>
                <div className="map-row">
                  <button type="button" className="primary" onClick={() => onOpen(run.id)}>
                    {mt("continueRun")}
                  </button>
                  <button type="button" disabled={!run.cards || Boolean(run.update_of)} onClick={() => onOpen(run.id, 2)}>
                    {mt("seeCards")}
                  </button>
                  <button
                    type="button"
                    title={mt("forgetHint")}
                    onClick={() => void knowledgeApi.deleteMappingRun(run.id).then(onForgotten)}
                  >
                    {mt("forget")}
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};
