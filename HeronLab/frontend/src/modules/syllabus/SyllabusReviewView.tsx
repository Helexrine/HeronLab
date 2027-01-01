import React, { useCallback, useEffect, useRef, useState } from "react";
import type { JobRecord, MaterialUnitRef } from "../../api";
import { syllabusApi, type SyllabusReview } from "./api";
import { MappingReview } from "../../components/framework/mapping/MappingReview";
import { TargetSidebar } from "../../components/framework/mapping/TargetSidebar";
import { useMappingText } from "../../components/mappingText";
import { InlineJobProgress, useJobs } from "../../components/TaskProgressCenter";
import type { AppSettings } from "../../settings/appSettings";
import { useReviewText } from "./reviewText";
import "../../components/mapping.css";
import "./syllabus.css";

/** What a review looks at: chosen units, or everything the syllabus has. */
export interface ReviewSelection {
  everything: boolean;
  units: MaterialUnitRef[];
  routeId: string;
  /** The point to show first. */
  pointId?: string;
}

interface Props {
  syllabusId: string;
  title: string;
  selection: ReviewSelection;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onClose: () => void;
}

const KINDS = ["syllabus_mapping", "syllabus_mapping_stale"];
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const SyllabusReviewView: React.FC<Props> = ({
  syllabusId,
  title,
  selection,
  settings,
  onUpdateSettings,
  onClose,
}) => {
  const rt = useReviewText();
  const mt = useMappingText();
  const [review, setReview] = useState<SyllabusReview | null>(null);
  const [pointId, setPointId] = useState(selection.pointId ?? "");
  const [onlyPending, setOnlyPending] = useState(false);
  const [onlyAuto, setOnlyAuto] = useState(false);
  // Grows when a model has answered, so that what it was sure about is ticked.
  const [answers, setAnswers] = useState(0);
  const [error, setError] = useState("");

  // Answers can overtake each other: one asked for earlier never replaces a later one.
  const asked = useRef(0);
  const shown = useRef(0);
  const show = useCallback(async (read: () => Promise<SyllabusReview>) => {
    const turn = ++asked.current;
    try {
      const next = await read();
      if (turn > shown.current) {
        shown.current = turn;
        setReview(next);
        setError("");
      }
      return next;
    } catch (e) {
      setError(message(e));
    }
  }, []);
  const load = useCallback(() => show(() => syllabusApi.getSyllabusReview(syllabusId)), [syllabusId, show]);

  useEffect(() => {
    void show(() =>
      syllabusApi.openSyllabusReview(syllabusId, {
        units: selection.units,
        everything: selection.everything,
        route_id: selection.routeId,
      })
    );
  }, [syllabusId, selection, show]);

  const onFinished = useCallback(
    (job: JobRecord) => {
      if (!KINDS.includes(job.kind)) return;
      void load().then(() => {
        setAnswers((n) => n + 1);
        if (job.status === "failed") setError(job.error || job.message);
      });
    },
    [load]
  );
  const { jobs, reload } = useJobs(syllabusId, { onFinished });
  const busy = jobs.some((j) => KINDS.includes(j.kind) && ["queued", "running", "cancelling"].includes(j.status));

  const homes = Object.values(review?.assignments ?? {});
  const targets = (review?.targets ?? []).map((t) => {
    const mine = homes.filter((h) => h.cids.includes(t.id));
    const pending = mine.filter((h) => !h.approved_cids?.includes(t.id)).length;
    const auto = mine.filter((h) => h.auto_cids?.includes(t.id)).length;
    return { ...t, count: mine.length, pending, auto };
  });
  // Stays on the point the user is at; at first, the first one with something to do.
  const active =
    targets.find((t) => t.id === pointId) ??
    targets.find((t) => t.pending > 0) ??
    targets.find((t) => t.count > 0) ??
    targets[0];
  useEffect(() => {
    if (active && active.id !== pointId) setPointId(active.id);
  }, [active?.id]);

  if (!review) return <div className="workbench-main syl-map-page muted">{error || "…"}</div>;

  return (
    <>
      <TargetSidebar
        title={rt("sidebar")}
        targets={targets
          .filter((t) => t.id === active?.id || ((!onlyPending || t.pending > 0) && (!onlyAuto || t.auto > 0)))
          .map((t) => ({
            id: t.id,
            title: t.title,
            group: t.group,
            count: t.count,
            note: [
              t.pending ? rt("pending", { count: t.pending }) : "",
              t.auto ? rt("auto", { count: t.auto }) : "",
            ]
              .filter(Boolean)
              .join(" · "),
          }))}
        activeId={active?.id ?? ""}
        onSelect={setPointId}
        settings={settings}
        onUpdateSettings={onUpdateSettings}
      >
        <label className="map-row">
          <input type="checkbox" data-tick="single" checked={onlyPending} onChange={(e) => setOnlyPending(e.target.checked)} />
          {rt("onlyPending")}
        </label>
        <label className="map-row">
          <input type="checkbox" data-tick="single" checked={onlyAuto} onChange={(e) => setOnlyAuto(e.target.checked)} />
          {rt("onlyAuto")}
        </label>
      </TargetSidebar>
      <div className="workbench-main syl-map-page">
        <div className="panel">
          <div className="map-spread">
            <div>
              <h2>
                {rt("review")}
                {active ? ` · ${active.title}` : ""}
              </h2>
              <div className="muted">
                {[title, ...review.books, rt("total", { count: review.items.length })].join(" · ")}
              </div>
            </div>
            <button type="button" onClick={onClose}>
              {rt("back")}
            </button>
          </div>
          <InlineJobProgress jobs={jobs} kinds={KINDS} onReload={() => void reload()} />
          {error && <div className="status-inline status-inline--error">{error}</div>}
          {!review.items.length && !busy && <div className="muted">{rt("empty")}</div>}
          {(review.skipped ?? 0) > 0 && <div className="status-inline">{mt("gone")}</div>}
        </div>
        {active && review.items.length > 0 && (
          <MappingReview
            reviewId={`${review.id}/${answers}`}
            items={review.items}
            targets={review.targets}
            targetId={active.id}
            targetWord={rt("pointWord")}
            homes={review.assignments}
            onHomes={async (change) => {
              await show(() => syllabusApi.changeSyllabusHomes(syllabusId, change));
              return 0;
            }}
            byRule={review.by_rule}
            onConfirmByRule={async () => void (await show(() => syllabusApi.confirmSyllabusByRule(syllabusId)))}
            onTextChanged={async () => void (await load())}
          />
        )}
      </div>
    </>
  );
};
